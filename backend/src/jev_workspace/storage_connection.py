"""Small DB-API compatibility layer for JEV repository adapters."""
from __future__ import annotations

import re

from .storage_names import repository_sql
from collections.abc import Iterator, Mapping
from typing import Any

from .storage_external import connect_external


class PortableRow(Mapping[str, Any]):
    def __init__(self, columns: tuple[str, ...], values: tuple[Any, ...]):
        self._columns = columns
        self._values = values
        self._mapping = dict(zip(columns, values, strict=True))

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return self._mapping[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._columns)

    def __len__(self) -> int:
        return len(self._columns)


def _replace_qmarks(sql: str) -> str:
    if "?" not in sql:
        return sql
    output: list[str] = []
    quoted = False
    index = 0
    while index < len(sql):
        char = sql[index]
        if char == "'":
            output.append(char)
            if quoted and index + 1 < len(sql) and sql[index + 1] == "'":
                output.append("'")
                index += 2
                continue
            quoted = not quoted
        elif char == "?" and not quoted:
            output.append("%s")
        else:
            output.append(char)
        index += 1
    return "".join(output)


def translate_sql(sql: str, engine: str) -> str:
    value = sql.strip()
    upper = value.upper()
    if upper in {"BEGIN", "BEGIN IMMEDIATE", "BEGIN TRANSACTION"}:
        return "" if engine == "mssql" else "START TRANSACTION"
    value = _replace_qmarks(value)
    if engine == "mssql":
        value = repository_sql(value)
        value = re.sub(r"\bsubstr\s*\(", "SUBSTRING(", value, flags=re.IGNORECASE)
        value = re.sub(
            r"\s+LIMIT\s+(%s|\d+)\s*$",
            r" OFFSET 0 ROWS FETCH NEXT \1 ROWS ONLY",
            value,
            flags=re.IGNORECASE,
        )
    return value


def translate_statement(sql: str, params, engine: str):
    value = translate_sql(sql, engine)
    values = tuple(params)
    if engine == "mssql":
        match = re.search(r"\s+LIMIT\s+%s\s+OFFSET\s+%s\s*$", value, flags=re.IGNORECASE)
        if match:
            value = value[: match.start()] + " OFFSET %s ROWS FETCH NEXT %s ROWS ONLY"
            if len(values) < 2:
                raise ValueError("pagination parameters are missing")
            values = (*values[:-2], values[-1], values[-2])
    return value, values


class PortableCursor:
    def __init__(self, raw, engine: str):
        self.raw = raw
        self.engine = engine

    @property
    def rowcount(self):
        return self.raw.rowcount

    @property
    def lastrowid(self):
        return getattr(self.raw, "lastrowid", None)

    def execute(self, sql: str, params=()):
        translated, params = translate_statement(sql, params, self.engine)
        if translated:
            self.raw.execute(translated, params)
        return self

    def executemany(self, sql: str, rows):
        self.raw.executemany(translate_sql(sql, self.engine), rows)
        return self

    def _columns(self) -> tuple[str, ...]:
        return tuple(column[0] for column in (self.raw.description or ()))

    def fetchone(self):
        row = self.raw.fetchone()
        return None if row is None else PortableRow(self._columns(), tuple(row))

    def fetchall(self):
        columns = self._columns()
        return [PortableRow(columns, tuple(row)) for row in self.raw.fetchall()]

    def close(self):
        self.raw.close()

    def __iter__(self):
        columns = self._columns()
        for row in self.raw:
            yield PortableRow(columns, tuple(row))


class PortableConnection:
    def __init__(self, raw, engine: str):
        self.raw = raw
        self.engine = engine

    def cursor(self):
        return PortableCursor(self.raw.cursor(), self.engine)

    def execute(self, sql: str, params=()):
        cursor = self.cursor()
        return cursor.execute(sql, params)

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, _exc, _tb):
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        return False


def external_repository_connection(saved: dict[str, str]) -> PortableConnection:
    engine = saved["JEV_STORAGE_TARGET"]
    raw = connect_external(saved)
    if engine == "mysql":
        # Long-lived read-only repository calls must not retain a stale snapshot.
        cursor = raw.cursor()
        try:
            cursor.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
        except BaseException:
            raw.close()
            raise
        finally:
            cursor.close()
    return PortableConnection(raw, engine)
