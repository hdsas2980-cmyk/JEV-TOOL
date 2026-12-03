"""Dedicated DingTalk record sink. No NX delivery or attendance calculations."""
from __future__ import annotations

import hashlib
import json
import os
import re
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from .db_drivers import sqlite_connect
from .storage_external import connect_external

DATABASE = "JEV_SC"
TABLE = "DingDingAttendanceRecordTable"
# Preserve DingTalk milliseconds/identifiers, not inferred local dates or calculated results.
NUMBER_FIELDS = ("id", "recordId", "groupId", "planId", "workDate", "baseCheckTime", "userCheckTime")
TEXT_FIELDS = ("userId", "checkType", "sourceType", "timeResult", "locationResult", "approveId", "procInstId")
COLUMNS = ("recordKey", "sourceNamespace", *NUMBER_FIELDS, *TEXT_FIELDS, "collectedAt", "updatedAt", "payloadJson")


class CollectionError(ValueError):
    pass


def database_name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", value) or value.casefold() in {"sqlite", "cache", "master", "model", "msdb", "tempdb", "mysql", "sys", "information_schema", "performance_schema"}:
        raise CollectionError("采集库名须为1～64位英文字母、数字或下划线，以字母开头，不能使用系统库或核心配置/缓存库名。")
    return value


def quote_database(value, engine):
    value = database_name(value)
    return f"[{value}]" if engine == "mssql" else f"`{value}`" if engine == "mysql" else f'"{value}"'


def configuration(saved):
    engine = saved.get("JEV_COLLECTION_ENGINE", "sqlite")
    if engine not in {"sqlite", "mssql", "mysql"}:
        raise CollectionError("采集数据库类型无效。")
    result = {"JEV_STORAGE_TARGET": engine, "JEV_STORAGE_DATABASE": database_name(saved.get("JEV_COLLECTION_DATABASE", DATABASE))}
    for name in ("HOST", "PORT", "USERNAME", "PASSWORD", "TLS_CA"):
        result["JEV_STORAGE_" + name] = saved.get("JEV_COLLECTION_" + name, "0" if name == "PORT" else "")
    if engine == "mssql" and "JEV_COLLECTION_TLS_MODE" in saved:
        result["JEV_STORAGE_TLS_MODE"] = saved["JEV_COLLECTION_TLS_MODE"]
        result["JEV_STORAGE_TLS_SERVER_NAME"] = saved.get("JEV_COLLECTION_TLS_SERVER_NAME", "")
    return result


def quote(name, engine):
    if name not in {*COLUMNS, TABLE, DATABASE, "_jev_collection_schema", "version"}:
        raise CollectionError("采集存储标识符无效。")
    return f"[{name}]" if engine == "mssql" else f"`{name}`" if engine == "mysql" else f'"{name}"'


def table_name(engine):
    return "[dbo].[" + TABLE + "]" if engine == "mssql" else quote(TABLE, engine)


def column_type(name, engine):
    if name in NUMBER_FIELDS:
        return "BIGINT"
    if name == "payloadJson":
        return {"sqlite": "TEXT", "mssql": "NVARCHAR(MAX)", "mysql": "LONGTEXT"}[engine]
    size = 64 if name == "recordKey" else 160 if name == "sourceNamespace" else 40 if name in {"collectedAt", "updatedAt"} else 255
    return "TEXT" if engine == "sqlite" else f"NVARCHAR({size})" if engine == "mssql" else f"VARCHAR({size})"


def create_sql(engine):
    definitions = []
    for name in COLUMNS:
        required = name in {"recordKey", "sourceNamespace", "userId", "collectedAt", "updatedAt", "payloadJson"}
        definitions.append(quote(name, engine) + " " + column_type(name, engine) + (" NOT NULL" if required else " NULL"))
    definitions.append("PRIMARY KEY (" + quote("recordKey", engine) + ")")
    return "CREATE TABLE " + table_name(engine) + " (" + ",".join(definitions) + ")" + (" ENGINE=InnoDB DEFAULT CHARSET=utf8mb4" if engine == "mysql" else "")


class CollectionStore:
    def __init__(self, root: Path, saved=None):
        self.root = Path(root).resolve()
        self.saved = dict(saved if saved is not None else os.environ)
        self.config = configuration(self.saved)
        self.engine = self.config["JEV_STORAGE_TARGET"]
        from .data_management import safe_path
        self.database = self.config["JEV_STORAGE_DATABASE"]
        self.path = safe_path(self.root, self.database + ".db")

    def connect(self, *, server=False, autocommit=False):
        if self.engine == "sqlite":
            self.root.mkdir(parents=True, exist_ok=True)
            db = sqlite_connect(self.path, timeout=30)
            db.execute("PRAGMA busy_timeout=30000")
            return db
        saved = dict(self.config)
        if server:
            saved["JEV_STORAGE_DATABASE"] = "master" if self.engine == "mssql" else "information_schema"
        return connect_external(saved, autocommit=autocommit)

    def table_columns(self, db):
        with closing(db.cursor()) as cursor:
            if self.engine == "sqlite":
                cursor.execute('PRAGMA table_info("DingDingAttendanceRecordTable")')
                rows = cursor.fetchall()
                return {r[1]: {"type": r[2].lower(), "primary": bool(r[5]), "nullable": not bool(r[3]), "length": None} for r in rows}
            if self.engine == "mssql":
                cursor.execute("SELECT c.COLUMN_NAME,c.DATA_TYPE,c.IS_NULLABLE,c.CHARACTER_MAXIMUM_LENGTH FROM INFORMATION_SCHEMA.COLUMNS c WHERE c.TABLE_SCHEMA='dbo' AND c.TABLE_NAME=%s", (TABLE,))
            else:
                cursor.execute("SELECT COLUMN_NAME,DATA_TYPE,IS_NULLABLE,CHARACTER_MAXIMUM_LENGTH FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s", (self.database, TABLE))
            rows = cursor.fetchall()
            result = {r[0]: {"type": r[1].lower(), "primary": False, "nullable": r[2] == "YES", "length": r[3]} for r in rows}
            if self.engine == "mssql":
                cursor.execute("SELECT k.COLUMN_NAME FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS t JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE k ON t.CONSTRAINT_NAME=k.CONSTRAINT_NAME AND t.TABLE_SCHEMA=k.TABLE_SCHEMA WHERE t.CONSTRAINT_TYPE='PRIMARY KEY' AND t.TABLE_SCHEMA='dbo' AND t.TABLE_NAME=%s", (TABLE,))
            else:
                cursor.execute("SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s AND CONSTRAINT_NAME='PRIMARY'", (self.database, TABLE))
            primary = [r[0] for r in cursor.fetchall()]
            if primary == ["recordKey"] and "recordKey" in result:
                result["recordKey"]["primary"] = True
            return result

    def verify_schema(self, db):
        columns = self.table_columns(db)
        if set(columns) != set(COLUMNS) or not columns.get("recordKey", {}).get("primary"):
            raise CollectionError("采集表缺失或结构不兼容；请初始化空库，现有数据不会被覆盖。")
        for name, meta in columns.items():
            allowed = {"bigint"} if name in NUMBER_FIELDS else {"text"} if self.engine == "sqlite" else {"nvarchar"} if self.engine == "mssql" else {"varchar", "longtext"}
            if meta["type"] not in allowed:
                raise CollectionError("采集表字段类型不兼容；未改动原表。")
            required = name in {"recordKey", "sourceNamespace", "userId", "collectedAt", "updatedAt", "payloadJson"}
            if meta["nullable"] == required:
                raise CollectionError("采集表字段空值约束不兼容；未改动原表。")
            if self.engine != "sqlite" and name not in NUMBER_FIELDS:
                expected = column_type(name, self.engine)
                length = meta["length"]
                if name == "payloadJson":
                    valid = length == -1 if self.engine == "mssql" else meta["type"] == "longtext"
                else:
                    minimum = int(expected.split("(")[1].rstrip(")"))
                    valid = length is not None and (length == -1 or length >= minimum)
                if not valid:
                    raise CollectionError("采集表字符串长度不足；未改动原表。")

    def initialize(self):
        """Explicit non-destructive DDL. Never switches active storage settings."""
        try:
            if self.engine != "sqlite":
                with closing(self.connect(server=True, autocommit=True)) as server, closing(server.cursor()) as cursor:
                    if self.engine == "mssql":
                        cursor.execute("SELECT DB_ID(%s)", (self.database,))
                        exists = cursor.fetchone()[0] is not None
                    else:
                        cursor.execute("SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME=%s", (self.database,))
                        exists = cursor.fetchone() is not None
                    if not exists:
                        cursor.execute("CREATE DATABASE " + quote_database(self.database, self.engine) + (" CHARACTER SET utf8mb4" if self.engine == "mysql" else ""))
            with closing(self.connect()) as db:
                if not self.table_columns(db):
                    with closing(db.cursor()) as cursor:
                        cursor.execute(create_sql(self.engine))
                    db.commit()
                self.verify_schema(db)
            return self.status() | {"initialized": True}
        except CollectionError:
            raise
        except Exception:  # noqa: BLE001 - secret/driver boundary must fail closed without leaking details
            raise CollectionError("采集存储初始化失败。请核对建库/建表权限、连接及TLS；未切换运行存储。") from None

    def test(self):
        try:
            if self.engine == "sqlite":
                return {"connected": True, "engine": "sqlite", "target": str(self.path), "message": "本地SQLite驱动可用；未建表或切换配置。"}
            with closing(self.connect(server=True)) as db, closing(db.cursor()) as cursor:
                cursor.execute("SELECT 1")
                ok = cursor.fetchone()[0] == 1
                db.rollback()
            return {"connected": ok, "engine": self.engine, "target": self.target, "message": "服务器连接成功；未建库建表或切换运行存储。"}
        except Exception:  # noqa: BLE001 - secret/driver boundary must fail closed without leaking details
            raise CollectionError("采集数据库连接失败，请核对网络、账号和TLS。") from None

    @property
    def target(self):
        return str(self.path) + " · " + TABLE if self.engine == "sqlite" else self.database + (".dbo." if self.engine == "mssql" else ".") + TABLE

    def status(self):
        if self.engine == "sqlite" and not self.path.exists():
            return {"engine": self.engine, "target": self.target, "ready": False, "rows": 0}
        try:
            with closing(self.connect()) as db:
                self.verify_schema(db)
                with closing(db.cursor()) as cursor:
                    cursor.execute("SELECT COUNT(*) FROM " + table_name(self.engine))
                    count = cursor.fetchone()[0]
            return {"engine": self.engine, "target": self.target, "ready": True, "rows": count}
        except Exception:  # noqa: BLE001 - secret/driver boundary must fail closed without leaking details
            return {"engine": self.engine, "target": self.target, "ready": False, "message": "未初始化、结构不符或连接不可用。"}

    @staticmethod
    def record(record, namespace, now):
        raw = record.get("payload", record)
        if not isinstance(raw, dict):
            raise CollectionError("采集记录原始数据不是对象。")
        userid = raw.get("userId") or record.get("ding_userid")
        if not userid or len(str(userid)) > 255:
            raise CollectionError("采集记录缺少有效userId，未写入此批记录。")
        identity = next(([name, str(raw[name])] for name in ("id", "recordId") if raw.get(name) not in (None, "")), None)
        if identity is None and record.get("source_record_id") not in (None, ""):
            identity = ["recordId", str(record["source_record_id"])]
        if identity is None:
            identity = [userid, raw.get("workDate", record.get("work_date")), raw.get("checkType"), raw.get("userCheckTime", record.get("check_time")), raw.get("planId")]
            if not identity[3]:
                raise CollectionError("采集记录缺少记录ID和打卡时间，未写入此批记录。")
        key = hashlib.sha256(json.dumps([namespace, identity], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        value = {name: None for name in COLUMNS}
        for name in NUMBER_FIELDS:
            item = raw.get(name)
            if item is not None and item != "":
                try:
                    if isinstance(item, bool) or (isinstance(item, float) and not item.is_integer()):
                        raise ValueError()
                    item = int(item)
                    if not -(2**63) <= item < 2**63:
                        raise ValueError()
                except (ValueError, TypeError, OverflowError):
                    raise CollectionError("钉钉记录数字字段格式异常；原始响应未被截断写入。") from None
                value[name] = item
        for name in TEXT_FIELDS:
            item = userid if name == "userId" else raw.get(name)
            if item is not None:
                if len(str(item)) > 255:
                    raise CollectionError("钉钉记录文本字段过长；未截断写入。")
                value[name] = str(item)
        value.update(recordKey=key, sourceNamespace=namespace, collectedAt=now, updatedAt=now,
                     payloadJson=json.dumps(raw, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False))
        return value

    def write_records(self, records, namespace):
        if not namespace or len(namespace) > 160:
            raise CollectionError("采集来源标识无效。")
        now = datetime.now(UTC).isoformat(timespec="milliseconds")
        values = [self.record(record, namespace, now) for record in records]
        if self.engine == "sqlite" and not self.path.exists():
            self.initialize()
        try:
            with closing(self.connect()) as db:
                self.verify_schema(db)
                try:
                    with closing(db.cursor()) as cursor:
                        marker = "?" if self.engine == "sqlite" else "%s"
                        table = table_name(self.engine)
                        updates = [name for name in COLUMNS if name not in {"recordKey", "collectedAt"}]
                        if self.engine == "sqlite":
                            cursor.execute("BEGIN IMMEDIATE")
                        for value in values:
                            # SQL Server range lock prevents concurrent insert race for the same key.
                            hint = " WITH (UPDLOCK,HOLDLOCK)" if self.engine == "mssql" else ""
                            suffix = " FOR UPDATE" if self.engine == "mysql" else ""
                            cursor.execute("SELECT " + quote("recordKey", self.engine) + " FROM " + table + hint + " WHERE " + quote("recordKey", self.engine) + "=" + marker + suffix, (value["recordKey"],))
                            if cursor.fetchone():
                                cursor.execute("UPDATE " + table + " SET " + ",".join(quote(n, self.engine) + "=" + marker for n in updates) + " WHERE " + quote("recordKey", self.engine) + "=" + marker, tuple(value[n] for n in updates) + (value["recordKey"],))
                            else:
                                cursor.execute("INSERT INTO " + table + " (" + ",".join(quote(n, self.engine) for n in COLUMNS) + ") VALUES (" + ",".join([marker] * len(COLUMNS)) + ")", tuple(value[n] for n in COLUMNS))
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            return len(values)
        except CollectionError:
            raise
        except Exception:  # noqa: BLE001 - secret/driver boundary must fail closed without leaking details
            raise CollectionError("采集目标写入失败，本批事务已回滚。请核对目标连接/权限/字段；不会回退到其他库。") from None

    def migrate_cache(self, attendance_store, namespace):
        cursor, total = None, 0
        while True:
            page, cursor = attendance_store.list_records(cursor=cursor, limit=500)
            records = [{"payload": row.get("payload", {}), "ding_userid": row.get("ding_userid"),
                        "source_record_id": row.get("source_record_id"), "check_time": row.get("check_time"),
                        "work_date": row.get("work_date")} for row in page]
            total += self.write_records(records, namespace)
            if not cursor:
                break
        return {"migrated": total, "source_retained": True, **self.status()}
