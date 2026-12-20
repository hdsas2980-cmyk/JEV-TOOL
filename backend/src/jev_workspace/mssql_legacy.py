"""TDS 7.0 core-store adapter. Never applied to arbitrary business queries.

SQL Server sends BIGINT as numeric(19,0) on this protocol. The portable
core schema has BIGINT, BIT and FLOAT but no DECIMAL fields. Restore exact
integers at the driver boundary, before hashing, SQLite binding or JSON.
"""
from decimal import Decimal


def _value(value):
    if (isinstance(value, Decimal) and value.as_tuple().exponent == 0
            and -(2**63) <= value < 2**63):
        return int(value)
    return value


def _row(row):
    if row is None:
        return None
    if isinstance(row, dict):
        return {key: _value(value) for key, value in row.items()}
    return tuple(_value(value) for value in row)


class _CoreCursor:
    def __init__(self, cursor):
        self._cursor = cursor

    def __getattr__(self, key):
        return getattr(self._cursor, key)

    def __enter__(self):
        self._cursor.__enter__()
        return self

    def __exit__(self, *args):
        return self._cursor.__exit__(*args)

    def fetchone(self):
        return _row(self._cursor.fetchone())

    def fetchmany(self, *args, **kwargs):
        return [_row(row) for row in self._cursor.fetchmany(*args, **kwargs)]

    def fetchall(self):
        return [_row(row) for row in self._cursor.fetchall()]

    def __iter__(self):
        for row in self._cursor:
            yield _row(row)


class CoreConnection:
    def __init__(self, connection):
        self._connection = connection

    def __getattr__(self, key):
        return getattr(self._connection, key)

    def __enter__(self):
        self._connection.__enter__()
        return self

    def __exit__(self, *args):
        return self._connection.__exit__(*args)

    def cursor(self, *args, **kwargs):
        return _CoreCursor(self._connection.cursor(*args, **kwargs))
