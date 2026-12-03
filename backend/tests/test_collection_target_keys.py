"""Destination identity is independent of source paging; no implicit ALTER."""
import json
from contextlib import closing

import pytest
from pydantic import ValidationError

from jev_workspace.collection.checkpoints import EditorCheckpoint
from jev_workspace.collection.contracts import TaskDefinition
from jev_workspace.collection.record_store import RecordStore
from jev_workspace.collection.target_schema import TableSchema
from jev_workspace.collection_store import CollectionError
from jev_workspace.releases.data_compatibility import (
    collection_capabilities,
    mapping_capabilities,
)


def spec(**key_options):
    return {"table": "BusinessRows", "columns": [
        {"name": "Code", "source_field": "code", "type": "integer", "unique_key": True, "conversion": "coerce", **key_options},
        {"name": "Value", "source_field": "value", "type": "text", "max_length": 80}]}


def rows(store):
    with closing(store.connect()) as db:
        return db.execute('SELECT Code,Value FROM BusinessRows ORDER BY Code').fetchall()


def test_converted_business_key_updates_across_source_tasks(tmp_path):
    store = RecordStore(tmp_path, {}, spec())
    assert store.preview()["identity_scope"] == "whole-target-table"
    assert not store.path.exists()
    store.initialize()
    assert store.write_rows("task-a", [{"id": 10, "code": "001", "value": "first"}], ["id"])["inserted"] == 1
    assert store.write_rows("task-b", [{"id": 99, "code": "1", "value": "second"}], ["id"])["updated"] == 1
    # Unmapped source/cursor changes must not rewrite an unchanged target row.
    assert store.write_rows("task-c", [{"id": 200, "code": 1, "value": "second"}], ["id"])["duplicates"] == 1
    assert rows(store) == [(1, "second")]
    with pytest.raises(CollectionError, match="仅用于数据库"):
        store.write_events("task", "topic", [{"code": 1, "value": "x"}], ["code"])


@pytest.mark.parametrize("bad", [None, "", "bad", True, 1.2])
def test_invalid_key_never_partially_writes(tmp_path, bad):
    store = RecordStore(tmp_path, {}, spec())
    store.initialize()
    with pytest.raises(CollectionError):
        store.write_rows("task", [{"id": 1, "code": 1, "value": "first"}, {"id": 2, "code": bad, "value": "second"}], ["id"])
    assert rows(store) == []


@pytest.mark.parametrize("patch", [{"nullable": True}, {"default_enabled": True, "default_value": "1"},
    {"type": "text", "max_length": 226}])
def test_key_contract_rejects_nullable_default_and_oversized_keys(patch):
    with pytest.raises(ValidationError):
        TableSchema.model_validate(spec(**patch))


def test_key_budget_and_composite_count():
    value = spec(type="text", max_length=225)
    assert TableSchema.model_validate(value).key_columns()[0].max_length == 225
    value["columns"].append({"name": "Second", "source_field": "second", "type": "integer", "unique_key": True})
    with pytest.raises(ValidationError, match="900"):
        TableSchema.model_validate(value)
    with pytest.raises(ValidationError, match="8个"):
        TableSchema(table="TooMany", columns=[{"name": f"Key{i}", "source_field": f"k{i}", "type": "integer", "unique_key": True} for i in range(9)])


@pytest.mark.parametrize("index", [None, 'CREATE INDEX invalid ON BusinessRows(Code)',
    'CREATE UNIQUE INDEX invalid ON BusinessRows(Code) WHERE Code>0',
    'CREATE UNIQUE INDEX invalid ON BusinessRows(abs(Code))'])
def test_existing_table_requires_real_complete_unique_constraint(tmp_path, index):
    old = spec()
    old["columns"][0].pop("unique_key")
    legacy = RecordStore(tmp_path, {}, old)
    legacy.initialize()
    if index:
        with closing(legacy.connect()) as db:
            db.execute(index)
            db.commit()
    new = RecordStore(tmp_path, {}, spec())
    with pytest.raises(CollectionError, match="唯一键约束"):
        new.initialize()
    with pytest.raises(CollectionError, match="唯一键约束"):
        new.write_rows("task", [{"code": 1, "value": "x"}], ["id"])
    assert rows(new) == []


def test_table_collation_is_used_for_lookup_not_python_hash(tmp_path):
    store = RecordStore(tmp_path, {}, spec(type="text", max_length=40))
    with closing(store.connect()) as db:
        db.execute(store._ddl().replace('"Code" TEXT NOT NULL', '"Code" TEXT COLLATE NOCASE NOT NULL'))
        db.commit()
    store.ready()
    assert store.write_rows("one", [{"code": "ABC", "value": "old"}], ["id"])["inserted"] == 1
    assert store.write_rows("two", [{"code": "abc", "value": "new"}], ["id"])["updated"] == 1
    assert rows(store) == [("abc", "new")]


def test_composite_keys_and_real_database_constraint(tmp_path):
    value = spec()
    value["columns"].append({"name": "Region", "source_field": "region", "type": "integer", "unique_key": True})
    store = RecordStore(tmp_path, {}, value)
    store.initialize()
    assert store.write_rows("task", [{"code": 1, "region": 1, "value": "a"}, {"code": 1, "region": 2, "value": "b"}], ["id"])["inserted"] == 2
    assert store.write_rows("task2", [{"code": 1, "region": 1, "value": "c"}], ["id"])["updated"] == 1
    with closing(store.connect()) as db:
        assert db.execute('SELECT Code,Region,Value FROM BusinessRows ORDER BY Region').fetchall() == [(1, 1, "c"), (1, 2, "b")]
        with pytest.raises(Exception, match="UNIQUE"):
            db.execute("INSERT INTO BusinessRows SELECT Code,Value,Region,'other',_jev_payload_hash,_jev_collected_at FROM BusinessRows WHERE Region=1")


def test_sql_failure_rolls_back_prior_update(tmp_path):
    store = RecordStore(tmp_path, {}, spec())
    store.initialize()
    store.write_rows("t", [{"code": 1, "value": "before"}], ["id"])
    with closing(store.connect()) as db:
        db.execute("CREATE TRIGGER reject_second BEFORE INSERT ON BusinessRows WHEN NEW.Code=2 BEGIN SELECT RAISE(ABORT,'test'); END")
        db.commit()
    with pytest.raises(CollectionError):
        store.write_rows("t", [{"code": 1, "value": "after"}, {"code": 2, "value": "bad"}], ["id"])
    assert rows(store) == [(1, "before")]


def test_source_paging_key_need_not_be_written_when_target_key_explicit():
    item = {"name": "Mapping", "source": {"kind": "database.reader", "connection_ref": "readonly", "table": "SourceRows", "columns": ["id", "code", "value"], "key_fields": ["id"], "mode": "full"},
        "sink": {"connection_ref": "target", "table": "BusinessRows", "write_mode": "upsert", "table_schema": spec()}}
    TaskDefinition.model_validate(item)
    item["sink"]["table_schema"]["columns"][0].pop("unique_key")
    with pytest.raises(ValidationError):
        TaskDefinition.model_validate(item)


@pytest.mark.parametrize("location", ["draft", "release", "checkpoint"])
def test_key_capability_survives_archive_and_checkpoint(location):
    definition = {"source": {"kind": "database.reader"}, "sink": {"table_schema": spec()}}
    task = {"archived": True, "draft": definition if location == "draft" else {"source": {"kind": "database.reader"}}, "releases": [{"definition": definition}] if location == "release" else []}
    state = {"schema": 1, "tasks": {"t": task}}
    if location == "checkpoint":
        editor = {"kind": "database.reader", "columns": [{"name": "Code", "source_field": "code", "unique_key": True}]}
        assert EditorCheckpoint.model_validate(editor).columns[0].unique_key
        state["checkpoints"] = {"c": {"editor": editor}}
    assert "collection_target_business_key_v1" in collection_capabilities(json.dumps(state))
    assert mapping_capabilities(spec()["columns"]) == {"collection_target_business_key_v1", "collection_mapping_defaults_v1"}
    assert mapping_capabilities([{"unique_key": False}]) == set()


def test_concurrent_business_batches_share_one_target_row(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    store = RecordStore(tmp_path, {}, spec())
    store.initialize()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda i: store.write_rows(f"task-{i}", [{"code": 1, "value": "same"}], ["id"]), range(12)))
    assert sum(r["inserted"] for r in results) == 1
    assert sum(r["duplicates"] for r in results) == 11
    assert rows(store) == [(1, "same")]


@pytest.mark.parametrize("kind,value", [("boolean", False), ("decimal", "1.250"), ("timestamp", "2026-12-03T08:00:00+08:00")])
def test_typed_destination_keys_are_normalized(tmp_path, kind, value):
    store = RecordStore(tmp_path, {}, spec(type=kind))
    store.initialize()
    assert store.write_rows("one", [{"code": value, "value": "x"}], ["id"])["inserted"] == 1
    assert store.write_rows("two", [{"code": value, "value": "x"}], ["id"])["duplicates"] == 1


@pytest.mark.parametrize("engine,index_rows,accepted", [
    ("mssql", [(1, "Code")], True), ("mssql", [(1, "Other")], False),
    ("mysql", [("business", "Code", None)], True),
    ("mysql", [("business", "Code", 10)], False),
    ("mysql", [("business", None, None)], False),
])
def test_external_index_metadata_contract(tmp_path, engine, index_rows, accepted):
    # Query construction only, not a live MSSQL/MySQL acceptance claim.
    class Cursor:
        def execute(self, sql, params):
            assert params == ("BusinessRows",)
            if engine == "mssql":
                assert "i.has_filter=0" in sql and "i.is_disabled=0" in sql
                assert "k.key_ordinal>0" in sql
            else:
                assert "NON_UNIQUE=0" in sql and "SUB_PART" in sql
        def fetchall(self):
            return index_rows
        def close(self):
            pass
    class DB:
        def cursor(self):
            return Cursor()
    store = RecordStore(tmp_path, {}, spec())
    store.engine = engine
    if accepted:
        store.verify_business_key(DB())
    else:
        with pytest.raises(CollectionError, match="唯一键约束"):
            store.verify_business_key(DB())


def test_unused_key_not_serialized_in_old_editor_checkpoint():
    from jev_workspace.collection.checkpoints import EditorColumn
    assert "unique_key" not in EditorColumn().model_dump()
    assert "unique_key" not in EditorColumn(unique_key=False).model_dump()
    assert EditorColumn(unique_key=True).model_dump()["unique_key"] is True


@pytest.mark.parametrize("engine", ["mssql", "mysql"])
def test_external_business_keys_real_unique_constraint_and_upsert(tmp_path, engine):
    import os
    from pathlib import Path
    from uuid import uuid4

    from jev_workspace.collection.record_store import quoted
    from jev_workspace.storage_external import connect_external

    config_path = os.getenv("COLLECTION_TEST_TARGET_CONFIG")
    if not config_path:
        pytest.skip("Explicit synthetic external-target config required; never read production jev.env")
    config = json.loads(Path(config_path).read_text("utf-8"))[engine]
    database = "JEVCollectionKeyTest" + uuid4().hex

    class IsolatedStore(RecordStore):
        def connect(self, *, server=False, autocommit=False):
            settings = dict(self.config)
            settings["JEV_STORAGE_DATABASE"] = ("master" if engine == "mssql" else "information_schema") if server else database
            return connect_external(settings, autocommit=autocommit)
        def _ensure_database(self):
            pass  # Only use the random database explicitly created by this test.

    store = IsolatedStore(tmp_path, config, spec(type="text", max_length=40))
    created = False
    try:
        with closing(store.connect(server=True, autocommit=True)) as db, closing(db.cursor()) as cursor:
            cursor.execute("CREATE DATABASE " + quoted(database, engine) + (" CHARACTER SET utf8mb4" if engine == "mysql" else ""))
            created = True
        store.initialize()
        assert store.ready()
        assert store.write_rows("one", [{"id": 1, "code": "KEY", "value": "old"}], ["id"])["inserted"] == 1
        assert store.write_rows("two", [{"id": 2, "code": "KEY", "value": "new"}], ["id"])["updated"] == 1
        assert store.write_rows("three", [{"id": 3, "code": "KEY", "value": "new"}], ["id"])["duplicates"] == 1
        with closing(store.connect()) as db, closing(db.cursor()) as cursor:
            cursor.execute("SELECT " + quoted("Code", engine) + "," + quoted("Value", engine) + " FROM " + store.table)
            assert list(cursor.fetchall()) == [("KEY", "new")]
        mismatch = spec(type="text", max_length=40)
        mismatch["columns"][1]["unique_key"] = True
        with pytest.raises(CollectionError, match="唯一键约束"):
            IsolatedStore(tmp_path, config, mismatch).ready()
    finally:
        if created:
            assert database.startswith("JEVCollectionKeyTest") and len(database) == 52
            with closing(store.connect(server=True, autocommit=True)) as db, closing(db.cursor()) as cursor:
                cursor.execute("DROP DATABASE " + quoted(database, engine))
                cursor.execute("SELECT DB_ID(%s)" if engine == "mssql" else "SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME=%s", (database,))
                row = cursor.fetchone()
                assert not row or row[0] is None


@pytest.mark.parametrize("column_collation,index_collation,first,second,expected", [
    ("NOCASE", "BINARY", "ABC", "abc", "inserted"),
    ("BINARY", "NOCASE", "ABC", "abc", "updated"),
    ("BINARY", "RTRIM", "abc ", "abc", "updated"),
])
def test_lookup_follows_unique_index_not_column_default(tmp_path, column_collation, index_collation, first, second, expected):
    store = RecordStore(tmp_path, {}, spec(type="text", max_length=40))
    ddl = store._ddl().replace('"Code" TEXT NOT NULL', f'"Code" TEXT COLLATE {column_collation} NOT NULL').replace(',UNIQUE ("Code")', '')
    with closing(store.connect()) as db:
        db.execute(ddl)
        db.execute(f'CREATE UNIQUE INDEX business ON BusinessRows(Code COLLATE {index_collation})')
        db.commit()
    store.ready()
    store.write_rows("a", [{"code": first, "value": "first"}], ["id"])
    assert store.write_rows("b", [{"code": second, "value": "second"}], ["id"])[expected] == 1
    assert len(rows(store)) == (2 if expected == "inserted" else 1)


def test_conflicting_unique_index_collations_rejected(tmp_path):
    store = RecordStore(tmp_path, {}, spec(type="text", max_length=40))
    store.initialize()
    with closing(store.connect()) as db:
        db.execute('CREATE UNIQUE INDEX inconsistent ON BusinessRows(Code COLLATE NOCASE)')
        db.commit()
    with pytest.raises(CollectionError, match="排序规则冲突"):
        store.write_rows("a", [{"code": "A", "value": "x"}], ["id"])
    assert rows(store) == []
