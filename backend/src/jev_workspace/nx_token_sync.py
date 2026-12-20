"""Publish JEV JWTs to a configured NX JU_VER row for template reuse."""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import UTC, datetime

from jev_workspace import mssql_tls
from jev_workspace.db_drivers import mssql_connect

from .integration_credentials import credential

_LOG = logging.getLogger(__name__)
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_INTERVALS = {1, 6, 12}
_TOKEN_LIFETIME = 86400


def _utc(ts=None):
    return datetime.fromtimestamp(ts or time.time(), UTC).isoformat(timespec="seconds")


def _quote(value):
    value = str(value or "").strip()
    if not _IDENTIFIER.fullmatch(value):
        raise ValueError("表名、字段名仅支持字母、数字和下划线，且不能以数字开头。")
    return "[" + value.replace("]", "]]") + "]"


def validate_config(config):
    if not isinstance(config, dict):
        config = {}
    enabled = bool(config.get("enabled"))
    schema = str(config.get("schema", "dbo")).strip() or "dbo"
    table = str(config.get("table", "JU_VER")).strip() or "JU_VER"
    token_field = (
        str(config.get("token_field", "access_token")).strip() or "access_token"
    )
    expires_field = (
        str(config.get("expires_field", "expires_in")).strip() or "expires_in"
    )
    key_field = str(config.get("key_field", "")).strip()
    key_value = str(config.get("key_value", "")).strip()
    interval = config.get("refresh_interval_hours", 12)
    for value in (schema, table, token_field, expires_field):
        _quote(value)
    if key_field:
        _quote(key_field)
    if enabled:
        if not key_field:
            raise ValueError("请填写用于唯一定位JU_VER记录的字段名。")
        distinct_fields = {
            token_field.casefold(),
            expires_field.casefold(),
            key_field.casefold(),
        }
        if len(distinct_fields) != 3:
            raise ValueError("令牌字段、到期时间字段和行定位字段必须各不相同。")
        if not key_value or len(key_value) > 256:
            raise ValueError("请填写唯一行定位字段的值。")
        if type(interval) is not int or interval not in _INTERVALS:
            raise ValueError("刷新周期仅支持每1小时、6小时或12小时。")
    elif type(interval) is not int or interval not in _INTERVALS:
        interval = 12
    return {
        "enabled": enabled,
        "schema": schema,
        "table": table,
        "token_field": token_field,
        "expires_field": expires_field,
        "key_field": key_field,
        "key_value": key_value,
        "refresh_interval_hours": interval,
    }


class NxTokenSynchronizer:
    """One deployment-owned refresh loop; previous JWTs overlap until expiry."""

    def __init__(self, store, auth, *, connection_factory=None, interval_seconds=15):
        self.store, self.auth = store, auth
        self.connection_factory = connection_factory or mssql_connect
        self.interval_seconds = interval_seconds
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._thread = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="jev-nx-token-sync", daemon=True
        )
        self._thread.start()

    def close(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=15)

    def _status_key(self, source_id):
        return "nx-token-sync-status:" + source_id

    def status(self, source_id):
        source = self.store.setting("source:" + source_id)
        if not source:
            raise ValueError("来源连接不存在。")
        config = validate_config(source.get("nx_token_sync", {}))
        state = self.store.setting(self._status_key(source_id)) or {}
        return {
            "enabled": config["enabled"],
            "configured": bool(config["key_value"]),
            "refresh_interval_hours": config["refresh_interval_hours"],
            "last_success_at": state.get("last_success_at"),
            "expires_at": state.get("expires_at"),
            "next_refresh_at": state.get("next_refresh_at"),
            "status": "disabled"
            if not config["enabled"]
            else state.get("status", "pending"),
            "last_error": state.get("last_error", ""),
        }

    def refresh(self, source_id):
        with self._lock:
            source = self.store.setting("source:" + source_id)
            if not source:
                raise ValueError("来源连接不存在。")
            config = validate_config(source.get("nx_token_sync", {}))
            if not config["enabled"]:
                raise ValueError("请先启用NX令牌同步并保存来源连接。")
            token, expires = self.auth.issue_admin_token(_TOKEN_LIFETIME)
            try:
                self._write_token(source, config, token, expires, source_id=source_id)
            except Exception as exc:  # revoke a token that was not published
                self.auth.logout(token)
                current = self.store.setting(self._status_key(source_id)) or {}
                message = (
                    str(exc)
                    if isinstance(exc, ValueError)
                    else "NX令牌写入失败，请检查数据库连接及JU_VER字段和更新权限。"
                )
                self.store.put_setting(
                    self._status_key(source_id),
                    current
                    | {
                        "status": "error",
                        "last_error": message[:300],
                        "next_refresh_at": _utc(time.time() + 60),
                    },
                )
                raise
            now = time.time()
            state = {
                "status": "ready",
                "last_success_at": _utc(now),
                "expires_at": _utc(expires),
                "next_refresh_at": _utc(now + config["refresh_interval_hours"] * 3600),
                "identity_version": self.auth.store.read()["version"],
                "last_error": "",
            }
            self.store.put_setting(self._status_key(source_id), state)
            return self.status(source_id)

    def _write_token(self, source, config, token, expires, *, source_id=None):
        table = f"{_quote(config['schema'])}.{_quote(config['table'])}"
        token_field, expires_field, key_field = (
            _quote(config["token_field"]),
            _quote(config["expires_field"]),
            _quote(config["key_field"]),
        )
        password = credential(self.store, "source", source.get("password_encrypted", ""), decrypt=True)
        db = cursor = None
        try:
            db = self.connection_factory(
                server=source["server"],
                port=int(source["port"]),
                user=source["username"],
                password=password,
                database=source["database"],
                login_timeout=5,
                timeout=10,
                charset="UTF-8",
                **mssql_tls.source_options(source.get("tds_version")),
                read_only=False,
                appname="JEV NX token publisher",
                autocommit=False,
            )
            cursor = db.cursor()
            cursor.execute(
                "SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH "
                "FROM INFORMATION_SCHEMA.COLUMNS "
                "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s AND COLUMN_NAME IN (%s,%s)",
                (
                    config["schema"],
                    config["table"],
                    config["token_field"],
                    config["expires_field"],
                ),
            )
            columns = {
                str(name).casefold(): (str(data_type).casefold(), maximum)
                for name, data_type, maximum in cursor.fetchall()
            }
            token_metadata = columns.get(config["token_field"].casefold())
            expiry_metadata = columns.get(config["expires_field"].casefold())
            if token_metadata is None:
                raise ValueError("JU_VER令牌字段不存在，请核对字段配置。")
            if expiry_metadata is None:
                raise ValueError(
                    "JU_VER到期时间字段不存在，请先新增 expires_in 日期时间字段。"
                )
            data_type, maximum = token_metadata
            if data_type not in {
                "char",
                "varchar",
                "nchar",
                "nvarchar",
            }:
                raise ValueError("令牌字段必须为CHAR、VARCHAR、NCHAR或NVARCHAR类型。")
            if maximum not in (None, -1) and int(maximum) < len(token):
                raise ValueError(
                    f"令牌字段容量不足，当前JWT需要至少{len(token)}个字符。"
                )
            if expiry_metadata[0] not in {"datetime", "datetime2"}:
                raise ValueError(
                    "expires_in字段必须为DATETIME或DATETIME2，需保留到期日期和时间。"
                )
            # Write local wall time because NX's DATEDIFF/GETDATE uses SQL Server local time.
            expires_local = datetime.fromtimestamp(expires).replace(microsecond=0)
            # Lock and count the configured row before changing both fields.
            cursor.execute(
                f"SELECT 1 FROM {table} WITH (UPDLOCK, HOLDLOCK) WHERE {key_field}=%s",
                (config["key_value"],),
            )
            rows = cursor.fetchall()
            if source_id is not None:
                current_source = self.store.setting("source:" + source_id)
                if current_source != source:
                    db.rollback()
                    raise ValueError("来源连接或令牌配置已变化，请重新保存后再刷新。")
            if len(rows) != 1:
                db.rollback()
                raise ValueError("JU_VER定位条件必须且只能匹配一行；未写入令牌。")
            cursor.execute(
                f"UPDATE {table} SET {token_field}=%s, {expires_field}=%s "
                f"WHERE {key_field}=%s",
                (token, expires_local, config["key_value"]),
            )
            if cursor.rowcount != 1:
                db.rollback()
                raise ValueError("令牌与到期时间更新未确认恰好一行，已回滚。")
            db.commit()
        except ValueError:
            if db is not None:
                try:
                    db.rollback()
                except Exception:  # noqa: BLE001
                    _LOG.debug("NX token sync rollback cleanup failed")
            raise
        except Exception:  # noqa: BLE001 - sanitize driver failures at the database boundary
            if db is not None:
                try:
                    db.rollback()
                except Exception:  # noqa: BLE001
                    _LOG.debug("NX token sync rollback cleanup failed")
            # Never expose database diagnostics, which may include host/account data.
            raise ValueError(
                "NX令牌写入失败，请检查数据库连接及JU_VER字段和更新权限。"
            ) from None
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:  # noqa: BLE001
                    _LOG.debug("NX token sync cursor cleanup failed")
            if db is not None:
                try:
                    db.close()
                except Exception:  # noqa: BLE001
                    _LOG.debug("NX token sync connection cleanup failed")

    def _run(self):
        while not self._stop.is_set():
            try:
                for source in self.store.settings("source:"):
                    source_id = str(source.get("id", ""))
                    try:
                        config = validate_config(source.get("nx_token_sync", {}))
                        if not config["enabled"]:
                            continue
                        state = self.store.setting(self._status_key(source_id)) or {}
                        identity_version = self.auth.store.read()["version"]
                        due = (
                            not state.get("next_refresh_at")
                            or state.get("identity_version") != identity_version
                        )
                        if not due:
                            try:
                                due = (
                                    datetime.fromisoformat(
                                        state["next_refresh_at"]
                                    ).timestamp()
                                    <= time.time()
                                )
                            except (ValueError, TypeError):
                                due = True
                        if due:
                            self.refresh(source_id)
                    except Exception as exc:  # noqa: BLE001 - keep scheduler alive for other NX links
                        message = (
                            str(exc)
                            if isinstance(exc, ValueError)
                            else "同步失败，请检查数据库连接和写入权限。"
                        )
                        _LOG.warning("NX token sync failed for source %s", source_id)
                        current = self.store.setting(self._status_key(source_id)) or {}
                        self.store.put_setting(
                            self._status_key(source_id),
                            current
                            | {
                                "status": "error",
                                "last_error": message[:300],
                                "next_refresh_at": _utc(time.time() + 60),
                            },
                        )
            except Exception:  # noqa: BLE001 - keep the service scheduler alive
                _LOG.exception("NX token sync scheduler scan failed")
            self._stop.wait(self.interval_seconds)
