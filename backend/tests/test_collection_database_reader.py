"""Keyset planning only; source runner and durable watermark are separate gates."""
from contextlib import closing

import pytest
from pydantic import ValidationError

from jev_workspace.collection.contracts import DatabaseSource
from jev_workspace.collection.database_reader import page_query
from jev_workspace.db_drivers import sqlite_connect


def source(**patch):
    return DatabaseSource.model_validate({"kind": "database.reader", "connection_ref": "readonly", "table": "Facts",
        "columns": ["id", "changed", "value"], "key_fields": ["id"], "mode": "incremental",
        "cursor_fields": ["changed", "id"], "batch_size": 2, **patch})


def test_compound_watermark_does_not_skip_same_timestamp_keys(tmp_path):
    with closing(sqlite_connect(tmp_path / "source.db")) as db:
        db.execute("CREATE TABLE Facts(id INTEGER PRIMARY KEY, changed INTEGER NOT NULL, value TEXT)")
        db.executemany("INSERT INTO Facts VALUES (?,?,?)", [(n, 100 if n < 5 else 101, str(n)) for n in range(1, 8)])
        db.commit()
        after, received = None, []
        while True:
            query = page_query(source(), "sqlite", after=after, through=(101, 6))
            rows = db.execute(query.sql, query.parameters).fetchall()
            if not rows:
                break
            received.extend(row[0] for row in rows)
            after = (rows[-1][1], rows[-1][0])
        assert received == [1, 2, 3, 4, 5, 6]
        assert db.execute("SELECT COUNT(*) FROM Facts").fetchone()[0] == 7


def test_full_reader_keyset_is_bounded_and_never_offset():
    query = page_query(source(mode="full", cursor_fields=[]), "mssql", after=[5])
    assert query.sql.startswith("SELECT TOP (2)")
    assert "[dbo].[Facts]" in query.sql
    assert "OFFSET" not in query.sql
    assert query.ordered_fields == ("id",)
    assert query.parameters == (5,)


@pytest.mark.parametrize("engine", ["mssql", "mysql", "sqlite"])
def test_values_are_bound_not_interpolated(engine):
    attack = "x'; DROP TABLE Facts;--"
    query = page_query(source(), engine, after=(attack, 10), through=("z", 90))
    assert attack not in query.sql and attack in query.parameters
    assert query.sql.startswith("SELECT ")
    assert not any(token in query.sql for token in ("DELETE", "INSERT", "UPDATE", "MERGE", "DROP"))


@pytest.mark.parametrize("cursor", [[1], [1, None], [float("nan"), 1], [True, 1], [{"value": 1}, 1], []])
def test_null_or_unstable_cursor_is_rejected(cursor):
    with pytest.raises(ValueError):
        page_query(source(), "mysql", after=cursor)


def test_database_identifiers_and_required_unique_tiebreaker_are_validated():
    with pytest.raises(ValidationError):
        source(table="Facts;DROP")
    with pytest.raises(ValidationError):
        source(cursor_fields=["changed"])
