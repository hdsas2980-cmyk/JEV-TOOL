"""Real isolated SQLite source regression; no installed/runtime data touched."""
import sqlite3

import pytest

from jev_workspace.collection.contracts import DatabaseSource
from jev_workspace.collection.database_source import (
    DatabaseConnection,
    DatabaseReader,
    DatabaseReadError,
)


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "source #中文.db"
    with sqlite3.connect(path) as db:
        db.executescript("CREATE TABLE Facts(id INTEGER PRIMARY KEY, name TEXT NOT NULL, changed INTEGER NOT NULL);"
                         "INSERT INTO Facts VALUES(1,'一',10),(2,'二',20),(3,'三',30);"
                         "CREATE VIEW Names AS SELECT id,name FROM Facts;")
    return DatabaseReader({"name": "local", "engine": "sqlite", "file_path": str(path)}, "")


def spec_for(source, **kw):
    metadata = source.describe(None, "Facts")
    values = {"connection_ref": "local", "table": "Facts", "columns": ["id", "name", "changed"],
              "key_fields": ["id"], "schema_fingerprint": metadata["fingerprint"], "batch_size": 2}
    values.update(kw)
    return DatabaseSource(**values)


def test_real_metadata_preview_pagination_and_bounds(source):
    assert source.test()["connected"]
    assert source.tables()["items"] == [{"namespace": "main", "table": "Facts", "kind": "BASE TABLE"},
                                       {"namespace": "main", "table": "Names", "kind": "VIEW"}]
    spec = spec_for(source)
    metadata = source.validate(spec)
    assert metadata["unique_keys"] == [["id"]]
    assert metadata["columns"][0]["nullable"] is False
    assert source.upper_bound(spec) == [3]
    assert [row["id"] for row in source.read_page(spec, through=[3])] == [1, 2]
    assert source.read_page(spec, after=[2], through=[3]) == [{"id": 3, "name": "三", "changed": 30}]
    assert source.read_page(spec, after=[3]) == []


def test_incremental_read(source):
    spec = spec_for(source, mode="incremental", cursor_fields=["changed", "id"], acknowledge_polling_limits=True)
    source.validate(spec)
    assert source.upper_bound(spec) == [30, 3]
    assert [r["id"] for r in source.read_page(spec, after=[10, 1], through=[30, 3])] == [2, 3]


@pytest.mark.parametrize("sql", ["DELETE FROM Facts", "CREATE TABLE evil(id)", "ATTACH ':memory:' AS other",
                                  "PRAGMA query_only=OFF", "PRAGMA writable_schema=ON", "SELECT load_extension('x')"])
def test_readonly_connection_refuses_mutation(source, sql):
    with pytest.raises(DatabaseReadError), source.connect() as db:
        db.execute(sql)
    assert source.upper_bound(spec_for(source)) == [3]


def test_missing_database_is_not_created(tmp_path):
    path = tmp_path / "missing.db"
    reader = DatabaseReader({"name": "missing", "engine": "sqlite", "file_path": str(path)}, "")
    with pytest.raises(DatabaseReadError, match="不存在"):
        reader.test()
    assert not path.exists()


@pytest.mark.parametrize("change", [{"file_path": "relative.db"}, {"file_path": ":memory:"},
    {"host": "127.0.0.1"}, {"username": "sa"}, {"password": "secret"}, {"database": "other"},
    {"file_path": "//server/share/data.db"}, {"file_path": "C:/example.txt"}])
def test_connection_fields_are_engine_specific(source, change):
    values = source.profile.model_dump()
    values.update(change)
    with pytest.raises(ValueError):
        DatabaseConnection.model_validate(values)


def test_no_cross_database_or_identifier_injection(source):
    for namespace, table in [("other", "Facts"), ("main", 'Facts";DELETE FROM Facts;--')]:
        with pytest.raises(ValueError):
            source.describe(namespace, table)


def test_schema_change_invalidates_confirmation(source):
    spec = spec_for(source)
    with sqlite3.connect(source.profile.file_path) as db:
        db.execute("ALTER TABLE Facts ADD COLUMN note TEXT")
    with pytest.raises(DatabaseReadError, match="结构"):
        source.validate(spec)


def test_nullable_non_alias_pk_partial_and_expression_indexes_not_accepted(source):
    with sqlite3.connect(source.profile.file_path) as db:
        db.executescript("CREATE TABLE Unsafe(id INT PRIMARY KEY, n TEXT);"
                         "CREATE UNIQUE INDEX partial ON Unsafe(n) WHERE n IS NOT NULL;"
                         "CREATE UNIQUE INDEX expr ON Unsafe(lower(n));")
    metadata = source.describe(None, "Unsafe")
    assert metadata["unique_keys"] == [["id"]]
    assert metadata["columns"][0]["nullable"] is True
    spec = DatabaseSource(connection_ref="local", table="Unsafe", columns=["id"], key_fields=["id"], schema_fingerprint=metadata["fingerprint"])
    with pytest.raises(DatabaseReadError, match="非空"):
        source.validate(spec)


def test_dynamic_noninteger_identity_rejected(source):
    with sqlite3.connect(source.profile.file_path) as db:
        db.executescript("CREATE TABLE Dynamic(id INT NOT NULL UNIQUE); INSERT INTO Dynamic VALUES('bad');")
    metadata = source.describe(None, "Dynamic")
    spec = DatabaseSource(connection_ref="local", table="Dynamic", columns=["id"], key_fields=["id"], schema_fingerprint=metadata["fingerprint"])
    source.validate(spec)
    with pytest.raises(DatabaseReadError, match="非整数"):
        source.read_page(spec)
    with pytest.raises(DatabaseReadError, match="非整数"):
        source.upper_bound(spec)


def test_view_has_no_false_unique_identity(source):
    assert source.describe("main", "Names")["unique_keys"] == []


def test_sqlite_resource_api_without_secret_and_readonly_discovery(admin, source):
    body = {"expected_revision": 0, "definition": source.profile.model_dump(exclude={"password"})}
    result = admin.put('/v1/collection/databases/item?identifier=local', json=body)
    assert result.status_code == 200, result.text
    state = admin.app.state.collection_service.resources.read()
    assert state['databases']['local']['protected_secret'] == ''
    from jev_workspace.collection.credentials import rotatable
    assert not rotatable('databases', state['databases']['local'])
    result = admin.post('/v1/collection/databases/test?identifier=local', json={})
    assert result.status_code == 200, result.text
    result = admin.get('/v1/collection/databases/tables?identifier=local')
    assert result.status_code == 200, result.text
    assert len(result.json()['items']) == 2


def test_real_source_to_target_upsert_and_progress(source, tmp_path):
    from contextlib import closing
    from threading import Event

    from jev_workspace.collection.contracts import TaskDefinition
    from jev_workspace.collection.database_job import ProgressStore, collect_database
    from jev_workspace.collection.record_store import RecordStore
    from jev_workspace.core.kingdee.storage import KingdeeStore

    spec = spec_for(source, mode='incremental', cursor_fields=['changed', 'id'], acknowledge_polling_limits=True)
    definition = TaskDefinition.model_validate({'name': 'sqlite source', 'source': spec.model_dump(), 'sink': {
        'connection_ref': 'localtarget', 'table': 'FactsCopy', 'write_mode': 'upsert', 'table_schema': {
            'table': 'FactsCopy', 'columns': [{'name': 'Id', 'source_field': 'id', 'type': 'integer'},
                                           {'name': 'Label', 'source_field': 'name', 'type': 'text', 'max_length': 80}]}}})
    core = KingdeeStore(tmp_path / 'core.db')
    try:
        progress = ProgressStore(core)
        sink = RecordStore(tmp_path, {'JEV_COLLECTION_ENGINE': 'sqlite'}, definition.sink.table_schema)
        sink.initialize()
        run = lambda: collect_database('sqlitejob', definition, source, sink, progress, cancel=Event())
        assert run()['stored'] == 3
        assert run()['stored'] == 0
        with sqlite3.connect(source.profile.file_path) as db:
            db.execute("UPDATE Facts SET name='更新',changed=40 WHERE id=1")
            db.execute("INSERT INTO Facts VALUES(4,'新增',50)")
        result = run()
        assert result['stored'] == 1 and result['updated'] == 1
        with closing(sink.connect()) as db:
            assert db.execute('SELECT COUNT(*) FROM FactsCopy').fetchone()[0] == 4
            assert db.execute('SELECT Label FROM FactsCopy WHERE Id=1').fetchone()[0] == '更新'
        assert progress.public('sqlitejob')['unfinished_scan'] is False
    finally:
        core.close()


def test_large_batch_is_rejected_without_truncation(source):
    with sqlite3.connect(source.profile.file_path) as db:
        db.execute('UPDATE Facts SET name=?', ('x' * 1_100_000,))
    with pytest.raises(DatabaseReadError, match='2MB'):
        source.read_page(spec_for(source))


def test_sqlite_preview_masks_text_and_never_returns_oversized_text(admin, source):
    resources = admin.app.state.collection_service.resources
    resources.save_resource(0, 'databases', 'local', source.profile.model_dump())
    from jev_workspace.collection.database_preview import (
        DatabasePreviewRequest,
        preview,
    )
    body = DatabasePreviewRequest(expected_revision=1, source=spec_for(source), confirm=True)
    result = preview(resources, body)
    assert result['record_count'] == 3 and not result['persisted']
    assert '一' not in str(result['samples'])
    with sqlite3.connect(source.profile.file_path) as db:
        db.execute('UPDATE Facts SET name=? WHERE id=1', ('x' * 2049,))
    with pytest.raises(DatabaseReadError, match='2048'):
        preview(resources, body)


@pytest.mark.parametrize('hardlink', [False, True])
def test_preflight_refuses_same_sqlite_table_even_with_file_alias(source, admin, monkeypatch, hardlink):
    from types import SimpleNamespace

    from jev_workspace.collection.contracts import TaskDefinition
    service = admin.app.state.collection_service
    path = __import__('pathlib').Path(source.profile.file_path)
    if hardlink:
        alias = path.with_name('linked.db')
        alias.hardlink_to(path)
        path = alias
    sink = SimpleNamespace(engine='sqlite', path=path, ready=lambda: pytest.fail('must fail before sink write/readiness'))
    definition = TaskDefinition.model_validate({'name': 'unsafe', 'source': spec_for(source).model_dump(), 'sink': {
        'connection_ref': 'target', 'table': 'Facts', 'write_mode': 'upsert', 'table_schema': {
            'table': 'Facts', 'columns': [{'name': 'Id', 'source_field': 'id', 'type': 'integer'}]}}})
    monkeypatch.setattr(service.resources, 'database_reader', lambda *args, **kw: source)
    monkeypatch.setattr(service.resources, 'record_store', lambda *args, **kw: sink)
    with pytest.raises(ValueError, match='同一表'):
        service._preflight(definition)
