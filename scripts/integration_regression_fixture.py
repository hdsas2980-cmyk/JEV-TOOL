"""Explicit, isolated SQL Server regression fixtures; never mutate source tables.

Only use after authorization to copy test samples. This is not an NX creation API
and does not execute NX workflow, auditing, stock posting or source writeback.
"""
from __future__ import annotations

import hashlib
import json
import re

from jev_workspace.core.kingdee.source_reader import identifier


def fixture_database(name: str, source: str) -> str:
    if not re.fullmatch(r'JEV_REG_[0-9]{8}_[0-9]{6}', name) or name.casefold() == source.casefold():
        raise ValueError('Fixture database must be a fresh JEV_REG_YYYYMMDD_HHMMSS database')
    return identifier(name)


def changed_copy(row: dict, changes: dict) -> tuple[dict, dict]:
    unknown = set(changes) - set(row)
    if unknown:
        raise ValueError('Fixture change names unknown columns: ' + ', '.join(sorted(unknown)))
    copied = dict(row)
    copied.update(changes)
    delta = {key: {'before': row[key], 'after': value} for key, value in changes.items() if row[key] != value}
    return copied, delta


def row_digest(rows: list[dict]) -> str:
    normalized = sorted(json.dumps(row, ensure_ascii=False, sort_keys=True, default=str) for row in rows)
    return hashlib.sha256('\n'.join(normalized).encode('utf8')).hexdigest()


def insert_row(cursor, database: str, table: str, row: dict, *, source_database: str):
    db = fixture_database(database, source_database)
    if not row:
        raise ValueError('Empty fixture row')
    columns = ','.join(identifier(key) for key in row)
    cursor.execute(f'INSERT INTO {db}.[dbo].{identifier(table)} ({columns}) VALUES (' + ','.join('%s' for _ in row) + ')', tuple(row.values()))


def assert_fresh_database(cursor, name: str, source: str):
    fixture_database(name, source)
    cursor.execute('SELECT name FROM sys.databases WHERE name=%s', (name,))
    if cursor.fetchall():
        raise ValueError('Fixture database already exists; refusing to overwrite/reuse')
