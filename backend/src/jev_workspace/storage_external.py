"""Explicit external storage connection, schema and acceptance primitives."""
from __future__ import annotations

from contextlib import closing
from typing import Any

from .db_drivers import mssql_connect, mysql_connect, mysql_ssl_context
from .storage_schema import (
    CREATE_ORDER,
    GENERATED_COLUMNS,
    PORTABLE_TABLES,
    TARGET_AUXILIARY_TABLES,
    render_schema,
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
        return mssql_connect(
            server=saved["JEV_STORAGE_HOST"],
            port=port or 1433,
            login_timeout=5,
            timeout=30,
            tds_version="7.4",
            encryption="require",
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
        return {row[0] if not isinstance(row, dict) else row["TABLE_NAME"] for row in cursor.fetchall()}


def create_target_schema(connection: Any, engine: str, *, require_empty: bool = True) -> dict[str, Any]:
    existing = target_tables(connection, engine)
    business_existing = existing & (set(PORTABLE_TABLES) | set(TARGET_AUXILIARY_TABLES))
    if require_empty and business_existing:
        raise ExternalStorageError("目标数据库已包含JEV业务表，未覆盖。")
    plan = render_schema(engine)
    cursor = connection.cursor()
    try:
        for statement in plan["statements"]:
            cursor.execute(statement)
        counters = sorted(
            table
            for (table, _column), strategy in GENERATED_COLUMNS.items()
            if strategy == "monotonic"
        )
        quote = (lambda value: f"[{value}]") if engine == "mssql" else (lambda value: f"`{value}`")
        for counter in counters:
            cursor.execute(
                f"INSERT INTO {quote('_jev_sequence_counters')} "
                f"({quote('name')},{quote('value')}) VALUES (%s,%s)",
                (counter, 0),
            )
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        cursor.close()
    report = verify_target_schema(connection, engine)
    return {
        **report,
        "ddl_digest": plan["ddl_digest"],
        "contract_version": plan["contract_version"],
        "seeded_counters": len(counters),
    }


def verify_target_schema(connection: Any, engine: str) -> dict[str, Any]:
    found = target_tables(connection, engine)
    expected_tables = {**TARGET_AUXILIARY_TABLES, **PORTABLE_TABLES}
    missing = sorted(set(expected_tables) - found)
    columns: dict[str, list[str]] = {}
    cursor = connection.cursor()
    try:
        for table in (*TARGET_AUXILIARY_TABLES, *CREATE_ORDER):
            if engine == "mssql":
                cursor.execute(
                    "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
                    "WHERE TABLE_CATALOG=DB_NAME() AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION",
                    (table,),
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
        "business_tables": len(PORTABLE_TABLES),
        "auxiliary_tables": len(TARGET_AUXILIARY_TABLES),
        "found_tables": len(set(expected_tables) & found),
        "missing_tables": missing,
        "column_drift": drift,
        "contract_ok": not missing and not drift,
    }
