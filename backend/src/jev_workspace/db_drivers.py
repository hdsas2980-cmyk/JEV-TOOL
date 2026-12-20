"""Shared driver factories. Domain SQL and transaction ownership remain with callers."""
from __future__ import annotations

import importlib
import importlib.metadata
import ipaddress
import os
import sqlite3
import ssl
from pathlib import Path

from . import mssql_tls


class DriverError(ValueError):
    """Sanitized connection-test error safe to show in the local GUI."""


def sqlite_connect(path, **kwargs):
    return sqlite3.connect(path, **kwargs)


_TLS_UNSET = object()


def mssql_connect(*, local_compat=False, tls_ca=_TLS_UNSET, tls_mode="verify", tls_server_name="", **kwargs):
    from .mssql_tls import CONNECT_LOCK, connection_options
    # All modules share this lock; legacy callers keep their current policy.
    with CONNECT_LOCK:
        connect = importlib.import_module("pymssql").connect
        if local_compat:
            if kwargs.get('server') != '127.0.0.1' or tls_ca is not _TLS_UNSET:
                raise DriverError('本机兼容仅允许 127.0.0.1 核心库。')
            with mssql_tls.isolated_environment():
                from .mssql_legacy import CoreConnection
                return CoreConnection(connect(**kwargs))
        if tls_ca is _TLS_UNSET:
            return connect(**kwargs)
        with connection_options(kwargs, ca_file=tls_ca, mode=tls_mode, server_name=tls_server_name) as options:
            return connect(**options)


def mysql_connect(**kwargs):
    return importlib.import_module("pymysql").connect(**kwargs)


def mysql_ssl_context(saved):
    """Build a verified TLS context; loopback certificates may omit IP SANs."""
    ca_value = str(saved.get("JEV_STORAGE_TLS_CA", "")).strip()
    if not ca_value:
        raise DriverError("MySQL连接必须配置TLS CA证书。")
    ca_path = Path(ca_value).expanduser().resolve()
    if not ca_path.is_file():
        raise DriverError("MySQL TLS CA证书不存在。")
    context = ssl.create_default_context(cafile=str(ca_path))
    host = str(saved.get("JEV_STORAGE_HOST", "")).strip().casefold()
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if loopback:
        # MySQL's generated local certificate is CA-verified but commonly has
        # no localhost/IP subjectAltName.  Never relax hostname checks remotely.
        context.check_hostname = False
    return context


def runtime_storage_config() -> dict[str, str]:
    engine = os.getenv("JEV_STORAGE_ENGINE", "sqlite").strip().lower() or "sqlite"
    saved = {
        "JEV_STORAGE_TARGET": engine,
        "JEV_STORAGE_HOST": os.getenv("JEV_STORAGE_HOST", "").strip(),
        "JEV_STORAGE_PORT": os.getenv("JEV_STORAGE_PORT", "0").strip() or "0",
        "JEV_STORAGE_DATABASE": os.getenv("JEV_STORAGE_DATABASE", "").strip(),
        "JEV_STORAGE_USERNAME": os.getenv("JEV_STORAGE_USERNAME", "").strip(),
        "JEV_STORAGE_PASSWORD": os.getenv("JEV_STORAGE_PASSWORD", ""),
        "JEV_STORAGE_TLS_CA": os.getenv("JEV_STORAGE_TLS_CA", "").strip(),
    }
    if engine == "mssql":
        saved[mssql_tls.CORE_KEY] = os.getenv(mssql_tls.CORE_KEY, mssql_tls.STRICT)
        mssql_tls.core_options(saved)
    if engine not in {"sqlite", "mssql", "mysql"}:
        raise DriverError("运行数据库类型无效。")
    if engine != "sqlite" and not all(
        saved[key]
        for key in ("JEV_STORAGE_HOST", "JEV_STORAGE_DATABASE", "JEV_STORAGE_USERNAME")
    ):
        raise DriverError("运行数据库配置不完整。")
    return saved


def driver_status():
    result = [{"id": "sqlite", "name": "SQLite", "version": sqlite3.sqlite_version,
               "available": True, "usage": "核心库、采集缓存、备份、网关验证源"}]
    for name, usage in [("pymssql", "集成只读来源、网关SQL Server、MSSQL运行仓储与备份恢复"),
                        ("pymysql", "网关MySQL、MySQL运行仓储与备份恢复")]:
        try:
            module = importlib.import_module(name)
            version = getattr(module, "VERSION_STRING", "") or getattr(module, "__version__", "") or importlib.metadata.version(name)
            result.append({"id": name, "name": name, "version": version, "available": True, "usage": usage})
        except (ImportError, importlib.metadata.PackageNotFoundError):
            result.append({"id": name, "name": name, "version": "未安装", "available": False, "usage": usage})
    return result


def test_target(saved):
    engine = saved.get("JEV_STORAGE_TARGET", "sqlite")
    if engine == "sqlite":
        with sqlite_connect(":memory:") as db:
            assert db.execute("SELECT 1").fetchone()[0] == 1
        return {"engine": engine, "connected": True, "message": "SQLite驱动可用；当前运行库仍为SQLite。"}
    if engine not in {"mssql", "mysql"}:
        raise DriverError("不支持的数据库类型。")
    if not all(saved.get("JEV_STORAGE_" + k) for k in ("HOST", "DATABASE", "USERNAME")):
        raise DriverError("请先填写数据库主机、库名和账号。")
    db = None
    try:
        kw = {"host": saved["JEV_STORAGE_HOST"], "user": saved["JEV_STORAGE_USERNAME"],
              "password": saved.get("JEV_STORAGE_PASSWORD", ""), "database": saved["JEV_STORAGE_DATABASE"],
              "autocommit": False}
        port = int(saved.get("JEV_STORAGE_PORT", "0"))
        if not 0 <= port <= 65535:
            raise DriverError("Invalid port")
        if engine == "mssql":
            kw["server"] = kw.pop("host")
            db = mssql_connect(**kw, port=port or 1433, login_timeout=5, timeout=10,
                               **mssql_tls.core_options(saved), charset="UTF-8",
                               read_only=True, appname="JEV storage test")
        else:
            db = mysql_connect(**kw, port=port or 3306, connect_timeout=5, read_timeout=10,
                               write_timeout=10, charset="utf8mb4", local_infile=False,
                               ssl=mysql_ssl_context(saved))
        cursor = db.cursor()
        try:
            cursor.execute("SELECT 1")
            if cursor.fetchone()[0] != 1:
                raise DriverError("Unexpected connection response")
        finally:
            cursor.close()
        return {"engine": engine, "connected": True,
                "message": "连接成功；仅测试SELECT 1，未迁移数据或切换业务存储。"
                           + (mssql_tls.profile_note(saved) if engine == "mssql" else "")}
    except Exception:  # noqa: BLE001 - driver errors may contain credentials
        raise DriverError("连接失败。请检查驱动、网络、账号、数据库及TLS配置；未修改运行存储。") from None
    finally:
        if db is not None:
            try:
                db.rollback()
            except Exception:  # noqa: BLE001 - driver errors may contain credentials
                import logging
                logging.getLogger(__name__).warning("Database connection cleanup failed")
            finally:
                try:
                    db.close()
                except Exception:  # noqa: BLE001 - driver errors may contain credentials
                    import logging
                    logging.getLogger(__name__).warning("Database connection close failed")
