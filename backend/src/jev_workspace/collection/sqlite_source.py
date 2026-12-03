"""SQLite source adapter: existing local files, read-only, no extension/attach.

SQLite has dynamic typing. Stable collection identity is restricted to actual
integer keys; declared affinity alone is not proof that a value is an integer.
"""
import hashlib
import json
import sqlite3
import time
from pathlib import Path

from ..db_drivers import sqlite_connect
from .database_reader import quote_identifier
from .database_source import DatabaseReadError

_READ_PRAGMAS = {"table_xinfo", "index_list", "index_xinfo"}


def open_readonly(file_path):
    path = Path(file_path).resolve()
    if not path.is_file():
        raise DatabaseReadError("SQLite来源文件不存在；不会自动创建空库。")
    db = sqlite_connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2_000_000)
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        deadline = time.monotonic() + 10
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        # Fail closed: SELECT and metadata only. No ATTACH, writes, extension
        # loading, schema mutations or writable PRAGMA survive this boundary.
        def authorize(action, arg1, arg2, database, trigger):
            if action == sqlite3.SQLITE_PRAGMA:
                return sqlite3.SQLITE_OK if str(arg1).lower() in _READ_PRAGMAS else sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_FUNCTION:
                return sqlite3.SQLITE_DENY if str(arg2).lower() in {"load_extension", "writefile", "readfile"} else sqlite3.SQLITE_OK
            if action in {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE}:
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY
        db.set_authorizer(authorize)
        return db
    except Exception:
        db.close()
        raise


def tables(db):
    rows = db.execute("SELECT name,type FROM main.sqlite_schema WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name LIMIT 301").fetchall()
    return {"items": [{"namespace": "main", "table": r[0], "kind": "VIEW" if r[1] == "view" else "BASE TABLE"} for r in rows[:300]], "truncated": len(rows) > 300}


def _type(declared):
    value = declared.upper().strip()
    if "INT" in value:
        return "int"
    if any(t in value for t in ("CHAR", "CLOB", "TEXT")):
        return "varchar"
    if "BLOB" in value or not value:
        return "blob"
    if any(t in value for t in ("REAL", "FLOA", "DOUB")):
        return "float"
    return "numeric"


def describe(db, namespace, table):
    if namespace not in {None, "main"}:
        raise DatabaseReadError("SQLite来源仅允许main，不允许附加库或跨库读取。")
    quoted = quote_identifier(table, "sqlite")
    definition = db.execute("SELECT type,sql FROM main.sqlite_schema WHERE name=? AND type IN ('table','view')", (table,)).fetchone()
    if not definition:
        raise DatabaseReadError("来源表不存在或不可读取。")
    rows = db.execute("PRAGMA main.table_xinfo(" + quoted + ")").fetchall()
    if not rows or len(rows) > 512:
        raise DatabaseReadError("来源字段为空或过多。")
    indexes = db.execute("PRAGMA main.index_list(" + quoted + ")").fetchall()
    keys = []
    for index in indexes:
        if not index[2] or index[4]:  # nonunique / partial
            continue
        # Index names are server metadata and may contain punctuation; escape
        # with SQL string literal quoting, never user-derived interpolation.
        name = "'" + index[1].replace("'", "''") + "'"
        entries = db.execute("PRAGMA main.index_xinfo(" + name + ")").fetchall()
        fields = [e[2] for e in entries if e[5]]
        if fields and all(fields):  # expressions are not stable field identities
            keys.append(fields)
    primary = sorted((r for r in rows if r[5]), key=lambda r: r[5])
    alias = (definition[0] == "table" and len(primary) == 1
             and primary[0][2].upper().strip() == "INTEGER"
             and not any(i[3] == "pk" for i in indexes))
    if alias:
        keys.insert(0, [primary[0][1]])
    columns = [{"name": r[1], "type": _type(r[2]), "nullable": not bool(r[3] or alias and r[5]),
                "length": None, "precision": None, "scale": None, "collation": None,
                "datetime_precision": None} for r in rows if r[6] != 1]
    # Include original DDL so collation/type/generated-expression changes are
    # detected, not just the coarse affinity returned to the field editor.
    ddl = db.execute("SELECT name,sql FROM main.sqlite_schema WHERE tbl_name=? AND type IN ('table','view','index') ORDER BY type,name", (table,)).fetchall()
    result = {"namespace": "main", "table": table, "columns": columns, "unique_keys": keys,
              "definition_hash": hashlib.sha256(json.dumps(ddl, ensure_ascii=False).encode()).hexdigest()}
    result["fingerprint"] = hashlib.sha256(json.dumps(result, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return result


def validate_values(spec, row):
    for name in spec.key_fields:
        if name in row and type(row[name]) is not int:
            raise DatabaseReadError("SQLite来源唯一键含非整数实际值，已拒绝读取，未推进水位。")
    for name in spec.cursor_fields:
        value = row[name]
        if type(value) is not int:
            raise DatabaseReadError("SQLite水位值须为非空整数，未推进水位。")


def bounded_rows(cursor, limit):
    rows, size = [], 0
    for _ in range(limit + 1):
        row = cursor.fetchone()
        if row is None:
            break
        size += sum(len(v.encode("utf-8")) if isinstance(v, str) else len(v) if isinstance(v, bytes) else 32 for v in row)
        if size > 2_000_000:
            raise DatabaseReadError("SQLite来源单批结果超过2MB，请减少字段或每批记录数；未推进水位。")
        rows.append(row)
    return rows
