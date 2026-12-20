"""Bounded database access. SQLite is an isolated development/acceptance driver."""
from __future__ import annotations

import base64
import json
import logging
import sqlite3
import time
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from jev_workspace import mssql_tls
from jev_workspace.db_drivers import (
    mssql_connect,
    mysql_connect,
    mysql_ssl_context,
    sqlite_connect,
)

from .arrays import array_lengths
from .sql import (
    GatewayError,
    active_condition_names,
    compile_endpoint_sql,
    parameter_values,
)


def json_value(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, bytes):
        return {"base64": base64.b64encode(value).decode("ascii")}
    if isinstance(value, int) and abs(value) > 9007199254740991:
        return str(value)
    return value


QUERY_TIMEOUT_SECONDS = 10
RESULT_MAX_BYTES = 2_000_000
RESULT_METADATA_RESERVE = 512
LOGGER = logging.getLogger(__name__)


class DatabaseRunner:
    def __init__(self, root: Path, development=False, allow_writes=False):
        self.root, self.development, self.allow_writes = root, development, allow_writes

    @contextmanager
    def connect(self, source, write=False):
        db = None
        if write and not (self.allow_writes and source.get("allow_writes")):
            raise GatewayError("写入尚未启用；需要网关总开关和数据源同时允许。", 403, "write_disabled")
        try:
            if source["driver"] == "sqlite":
                if not self.development:
                    raise GatewayError("SQLite 验证数据源仅允许在隔离开发环境使用。", 403)
                sandbox = (self.root / "gateway" / "sandbox").resolve()
                path = (sandbox / source["database"]).resolve()
                if path.parent != sandbox or not path.is_file():
                    raise GatewayError("验证数据库不存在；仅允许 gateway/sandbox 中的已有文件。")
                db = sqlite_connect(
                    path.as_uri() + ("?mode=rw" if write else "?mode=ro"),
                    uri=True,
                    timeout=2,
                )
                db.row_factory = sqlite3.Row
                deadline = time.monotonic() + 10
                db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
                if not write:
                    db.execute("PRAGMA query_only=ON")
                denied = {sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_PRAGMA,
                          sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_DROP_TABLE,
                          sqlite3.SQLITE_ALTER_TABLE, sqlite3.SQLITE_CREATE_TRIGGER, sqlite3.SQLITE_DROP_TRIGGER}
                def authorize(action, arg1, arg2, database, trigger):
                    if action in denied or (action == sqlite3.SQLITE_FUNCTION and str(arg2).lower() == "load_extension"):
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK
                db.set_authorizer(authorize)
            elif source["driver"] == "sqlserver":
                from jev_workspace.core.kingdee.source_reader import protect_secret
                # Match existing JEV process-wide FreeTDS timeouts. Never vary by API.
                db = mssql_connect(server=source["host"], port=source["port"], user=source["username"],
                    password=protect_secret(source["password_encrypted"], decrypt=True), database=source["database"],
                    login_timeout=5, timeout=10, charset="UTF-8", as_dict=True,
                     **mssql_tls.source_options(), read_only=not write,
                     appname="JEV gateway", autocommit=False)
            else:
                from pymysql.cursors import DictCursor

                from jev_workspace.core.kingdee.source_reader import protect_secret

                tls = {
                    "JEV_STORAGE_HOST": source["host"],
                    "JEV_STORAGE_TLS_CA": source.get("tls_ca", ""),
                }
                db = mysql_connect(
                    host=source["host"],
                    port=source["port"],
                    user=source["username"],
                    password=protect_secret(source["password_encrypted"], decrypt=True),
                    database=source["database"],
                    autocommit=False,
                    connect_timeout=5,
                    read_timeout=10,
                    write_timeout=10,
                    charset="utf8mb4",
                    local_infile=False,
                    ssl=mysql_ssl_context(tls),
                    cursorclass=DictCursor,
                )
                if not write:
                    cursor = db.cursor()
                    try:
                        cursor.execute("SET SESSION TRANSACTION READ ONLY")
                    finally:
                        cursor.close()
            yield db
        except GatewayError:
            raise
        except Exception:  # noqa: BLE001 - all driver details must remain sanitized
            raise GatewayError("数据库操作失败或超时，请检查连接、权限和 SQL；未返回驱动敏感信息。", 502, "database_error") from None
        finally:
            if db is not None:
                try:
                    db.rollback()
                except Exception:
                    LOGGER.debug("Gateway database rollback cleanup failed", exc_info=True)
                finally:
                    try:
                        db.close()
                    except Exception:
                        LOGGER.debug("Gateway database close cleanup failed", exc_info=True)

    def test(self, source):
        with self.connect(source) as db:
            cursor = db.cursor()
            cursor.execute("SELECT 1 AS connection_ok")
            cursor.fetchone()
        return {"connected": True, "message": "连接成功"}

    def catalog(self, source, table=None, query=""):
        with self.connect(source) as db:
            cursor = db.cursor()
            if source["driver"] == "sqlite":
                if table:
                    # table-valued pragma, not SQL concatenation; approved only here.
                    db.set_authorizer(None)
                    cursor.execute("SELECT name,type FROM pragma_table_info(?)", (table,))
                    return [{"name": r[0], "type": r[1]} for r in cursor.fetchall()]
                cursor.execute("SELECT name,type FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' AND instr(lower('main.' || name), lower(?)) > 0 ORDER BY name LIMIT 301", (query,))
                return [{"name": r[0], "schema": "main", "type": r[1]} for r in cursor.fetchall()]
            if source["driver"] == "mysql":
                if table:
                    schema, separator, name = table.partition(".")
                    if not separator:
                        schema, name = source["database"], schema
                    cursor.execute(
                        "SELECT COLUMN_NAME AS name, DATA_TYPE AS type "
                        "FROM INFORMATION_SCHEMA.COLUMNS "
                        "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION",
                        (schema, name),
                    )
                else:
                    cursor.execute(
                        "SELECT TABLE_SCHEMA AS `schema`, TABLE_NAME AS name, TABLE_TYPE AS type "
                        "FROM INFORMATION_SCHEMA.TABLES "
                        "WHERE TABLE_SCHEMA=DATABASE() "
                        "AND LOCATE(LOWER(%s),LOWER(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME)))>0 "
                        "ORDER BY TABLE_SCHEMA,TABLE_NAME LIMIT 301",
                        (query,),
                    )
                return list(cursor.fetchall())
            if table:
                schema, _, name = table.partition(".")
                cursor.execute("SELECT COLUMN_NAME AS name, DATA_TYPE AS type FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION", (schema, name))
            else:
                # SQL Server CHARINDEX('', value) is 0: an empty search must not filter.
                sql = "SELECT TOP (301) TABLE_SCHEMA AS [schema], TABLE_NAME AS name, TABLE_TYPE AS type FROM INFORMATION_SCHEMA.TABLES"
                if query:
                    sql += " WHERE CHARINDEX(LOWER(%s), LOWER(TABLE_SCHEMA + '.' + TABLE_NAME)) > 0"
                sql += " ORDER BY TABLE_SCHEMA,TABLE_NAME"
                cursor.execute(sql, (query,) if query else ())
            return list(cursor.fetchall())

    def execute(self, source, endpoint, values):
        # One deadline for connection + all statements + fetch/conversion; never reset per set.
        deadline = time.monotonic() + QUERY_TIMEOUT_SECONDS
        def check_deadline():
            if time.monotonic() >= deadline:
                raise GatewayError("查询总执行预算已耗尽；没有返回部分结果。", 504, "gateway_timeout")

        multiple = endpoint.get("multiple_queries", False)
        definitions = endpoint.get("parameters", [])
        declared = {item["name"] for item in definitions}
        if set(values) - declared:
            raise GatewayError("请求包含未声明参数。", 422, "invalid_parameters")
        conditions = endpoint.get("conditions", [])
        active = active_condition_names(conditions, definitions, values)
        plan = compile_endpoint_sql(
            endpoint["sql"], source["driver"], endpoint["mode"],
            multiple_queries=multiple,
            array_lengths=array_lengths(definitions),
            conditions=conditions,
            active_names=active,
        )
        filtered_values = {name: value for name, value in values.items() if name in plan.names}
        bound = parameter_values(definitions, filtered_values, plan.names)
        lengths = array_lengths(definitions, bound)
        if lengths:
            plan = compile_endpoint_sql(
                endpoint["sql"], source["driver"], endpoint["mode"],
                multiple_queries=multiple,
                array_lengths=lengths,
                conditions=conditions,
                active_names=active,
            )
        write = endpoint["mode"] == "command"
        limit = endpoint.get("max_rows", 200)
        with self.connect(source, write) as db:
            # Keep the existing DML transaction contract, including its uncertainty on HTTP timeout.
            if not write:
                check_deadline()
                if source["driver"] == "sqlite":
                    db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
            result_sets, affected, total_rows = [], 0, 0
            # Reserve service trace/duration fields and aggregate envelope before reading rows.
            size = RESULT_METADATA_RESERVE
            for index, (text, names) in enumerate(zip(plan.statements, plan.statement_names), 1):
                cursor = db.cursor()
                try:
                    # The compiler repeats each array name once per generated placeholder.
                    offsets, args_list = {}, []
                    for n in names:
                        if n in lengths:
                            offset = offsets.get(n, 0)
                            args_list.append(bound[n][offset % lengths[n]])
                            offsets[n] = offset + 1
                        else:
                            args_list.append(bound[n])
                    args = tuple(args_list)
                    if source["driver"] == "sqlite":
                        args = tuple(v.isoformat() if isinstance(v, date) else str(v) if isinstance(v, Decimal) else v for v in args)
                    if not write:
                        check_deadline()
                    cursor.execute(text, args)
                    if write:
                        affected += max(0, cursor.rowcount)
                        if affected > limit:
                            raise GatewayError("写入影响行数超过接口上限，事务已回滚。", 409, "row_limit")
                        continue
                    check_deadline()
                    columns = [str(d[0]) for d in cursor.description or []]
                    if len(columns) != len(set(columns)):
                        raise GatewayError("结果存在同名列，请使用列别名。")
                    fields = endpoint.get("result_fields", [])
                    if fields:
                        missing = [item["source"] for item in fields if item["source"] not in columns]
                        if missing:
                            raise GatewayError(
                                "结果字段映射引用了查询未返回的列，请重新测试并保存。",
                                409,
                                "result_transform_mismatch",
                            )
                        output_columns = [item["target"] for item in fields]
                    else:
                        output_columns = columns
                    result = {"index": index, "columns": output_columns, "rows": [], "row_count": 0, "truncated": False}
                    size += len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 32
                    if size > RESULT_MAX_BYTES:
                        raise GatewayError("全部结果超过 2MB，请缩小查询范围。", 413, "result_limit")
                    # Even at zero remaining rows, execute later SELECTs and probe for truncation/errors.
                    while True:
                        check_deadline()
                        row = cursor.fetchone()
                        check_deadline()
                        if row is None:
                            break
                        if total_rows >= limit:
                            result["truncated"] = True
                            break
                        converted = {k: json_value(v) for k, v in dict(row).items()}
                        if fields:
                            converted = {item["target"]: converted[item["source"]] for item in fields}
                        size += len(json.dumps(converted, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
                        if size > RESULT_MAX_BYTES:
                            raise GatewayError("全部结果超过 2MB，请缩小查询范围。", 413, "result_limit")
                        check_deadline()
                        result["rows"].append(converted)
                        total_rows += 1
                    result["row_count"] = len(result["rows"])
                    result_sets.append(result)
                except sqlite3.OperationalError:
                    if not write:
                        check_deadline()  # Map progress-handler interruption to the shared deadline.
                    raise
                finally:
                    # pymssql / sqlite own cursors; mocks and legacy adapters may lack close().
                    close = getattr(cursor, "close", None)
                    if close:
                        close()
            if write:
                db.commit()
                return {"columns": [], "rows": [], "row_count": affected, "affected_rows": affected, "truncated": False, "committed": True}
            check_deadline()
            if multiple:
                return {"result_sets": result_sets, "row_count": total_rows,
                        "truncated": any(r["truncated"] for r in result_sets), "committed": False}
            return {k: v for k, v in result_sets[0].items() if k != "index"} | {"committed": False}
