"""Explicit external storage connection, schema and acceptance primitives."""
from __future__ import annotations

from contextlib import closing
from typing import Any

from .mssql_tls import core_options
from .storage_names import logical, physical
from .db_drivers import mssql_connect, mysql_connect, mysql_ssl_context
from .storage_schema import (
    GENERATED_COLUMNS,
    LEGACY_ATTENDANCE_TABLES,
    PORTABLE_TABLES,
    TARGET_AUXILIARY_TABLES,
    render_schema,
    selected_tables,
)


class ExternalStorageError(ValueError):
    """Sanitized external storage setup or verification failure."""


def connect_external(saved: dict[str, str], *, autocommit: bool = False, dict_rows: bool = False):
    engine = saved.get("JEV_STORAGE_TARGET", "")
    required = ("JEV_STORAGE_HOST", "JEV_STORAGE_DATABASE", "JEV_STORAGE_USERNAME")
    if engine not in {"mssql", "mysql"} or not all(saved.get(key) for key in required):
        raise ExternalStorageError("外部数据库配置不完整。")
    try:
        port = int(saved.get("JEV_STORAGE_PORT", "0"))
    except ValueError:
        raise ExternalStorageError("数据库端口无效。") from None
    common = {
        "user": saved["JEV_STORAGE_USERNAME"],
        "password": saved.get("JEV_STORAGE_PASSWORD", ""),
        "database": saved["JEV_STORAGE_DATABASE"],
        "autocommit": autocommit,
    }
    if engine == "mssql":
        if "JEV_STORAGE_TLS_MODE" in saved:
            common.update(tls_ca=saved.get("JEV_STORAGE_TLS_CA", ""), tls_mode=saved["JEV_STORAGE_TLS_MODE"],
                          tls_server_name=saved.get("JEV_STORAGE_TLS_SERVER_NAME", ""))
        return mssql_connect(
            server=saved["JEV_STORAGE_HOST"],
            port=port or 1433,
            login_timeout=5,
            timeout=30,
            **core_options(saved),
            charset="UTF-8",
            appname="JEV business storage",
            as_dict=dict_rows,
            **common,
        )
    if dict_rows:
        from pymysql.cursors import DictCursor

        common["cursorclass"] = DictCursor
    return mysql_connect(
        host=saved["JEV_STORAGE_HOST"],
        port=port or 3306,
        connect_timeout=5,
        read_timeout=30,
        write_timeout=30,
        charset="utf8mb4",
        local_infile=False,
        ssl=mysql_ssl_context(saved),
        **common,
    )


def target_tables(connection: Any, engine: str) -> set[str]:
    with closing(connection.cursor()) as cursor:
        if engine == "mssql":
            cursor.execute(
                "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
                "WHERE TABLE_TYPE='BASE TABLE' AND TABLE_CATALOG=DB_NAME()"
            )
        elif engine == "mysql":
            cursor.execute(
                "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
                "WHERE TABLE_TYPE='BASE TABLE' AND TABLE_SCHEMA=DATABASE()"
            )
        else:
            raise ExternalStorageError("不支持的外部数据库类型。")
        names = {row[0] if not isinstance(row, dict) else row["TABLE_NAME"] for row in cursor.fetchall()}
        return {logical(name) for name in names} if engine == "mssql" else names


def create_target_schema(connection: Any, engine: str, *, require_empty: bool = True, include_legacy: bool = False,
                         commit: bool = True) -> dict[str, Any]:
    existing = target_tables(connection, engine)
    business_existing = existing & (set(PORTABLE_TABLES) | set(TARGET_AUXILIARY_TABLES))
    if require_empty and (business_existing or any(n.startswith("unregistered:") for n in existing)):
        raise ExternalStorageError("目标数据库已包含JEV业务表，未覆盖。")
    plan = render_schema(engine, include_legacy=include_legacy)
    cursor = connection.cursor()
    try:
        for statement in plan["statements"]:
            cursor.execute(statement)
        counters = sorted(
            table
            for (table, _column), strategy in GENERATED_COLUMNS.items()
            if strategy == "monotonic" and table in plan["copy_order"]
        )
        quote = (lambda value: f"[{physical(value)}]") if engine == "mssql" else (lambda value: f"`{value}`")
        for counter in counters:
            cursor.execute(
                f"INSERT INTO {quote('_jev_sequence_counters')} "
                f"({quote('name')},{quote('value')}) VALUES (%s,%s)",
                (counter, 0),
            )
        if commit:
            connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        cursor.close()
    report = verify_target_schema(connection, engine, include_legacy=include_legacy)
    return {
        **report,
        "ddl_digest": plan["ddl_digest"],
        "contract_version": plan["contract_version"],
        "seeded_counters": len(counters),
    }


def verify_target_schema(connection: Any, engine: str, *, include_legacy: bool | None = None) -> dict[str, Any]:
    found = target_tables(connection, engine)
    if include_legacy is None:
        include_legacy = bool(found & LEGACY_ATTENDANCE_TABLES)
    tables = selected_tables(include_legacy=include_legacy)
    expected_tables = {**TARGET_AUXILIARY_TABLES, **tables}
    missing = sorted(set(expected_tables) - found)
    columns: dict[str, list[str]] = {}
    cursor = connection.cursor()
    try:
        for table in expected_tables:
            if engine == "mssql":
                cursor.execute(
                    "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
                    "WHERE TABLE_CATALOG=DB_NAME() AND TABLE_SCHEMA='dbo' AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION",
                    (physical(table),),
                )
            else:
                cursor.execute(
                    "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
                    "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION",
                    (table,),
                )
            columns[table] = [
                row[0] if not isinstance(row, dict) else row["COLUMN_NAME"]
                for row in cursor.fetchall()
            ]
    finally:
        cursor.close()
    drift = {
        table: {
            "expected": [column.name for column in expected_tables[table].columns],
            "found": columns[table],
        }
        for table in expected_tables
        if columns[table] != [column.name for column in expected_tables[table].columns]
    }
    return {
        "engine": engine,
        "expected_tables": len(expected_tables),
        "business_tables": len(tables),
        "auxiliary_tables": len(TARGET_AUXILIARY_TABLES),
        "found_tables": len(set(expected_tables) & found),
        "missing_tables": missing,
        "column_drift": drift,
        "contract_ok": not missing and not drift,
    }


def core_identity(connection, engine):
    """Physical core identity for migration evidence; never a source/target probe."""
    with closing(connection.cursor()) as cursor:
        if engine == 'mssql':
            cursor.execute("SELECT CONVERT(nvarchar(128),SERVERPROPERTY('ServerName')),DB_NAME(),DB_ID(),CONVERT(varchar(40),create_date,126),OBJECT_ID(N'dbo.JEV_KingdeeSettings') FROM sys.databases WHERE database_id=DB_ID()")
            row = cursor.fetchone()
            if row is None or row[-1] is None: raise ExternalStorageError('无法确认外部核心数据库身份。')
            return list(row)
        if engine != 'mysql': raise ExternalStorageError('不支持的外部核心身份类型。')
        cursor.execute('SELECT @@server_uuid,DATABASE(),VERSION()')
        row = cursor.fetchone()
        cursor.execute("SELECT TABLE_ID FROM INFORMATION_SCHEMA.INNODB_TABLES WHERE NAME=CONCAT(DATABASE(),'/kingdee_settings')")
        core = cursor.fetchall()
        if row is None or len(core) != 1: raise ExternalStorageError('无法确认MySQL核心表物理身份或缺少元数据读取权限。')
        return [*row, int(core[0][0])]
