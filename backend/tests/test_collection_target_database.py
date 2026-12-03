"""Configurable collection database preserves default contracts and isolation."""
from contextlib import closing

import pytest

from jev_workspace.collection.record_store import RecordStore
from jev_workspace.collection.resources import Resources, Target
from jev_workspace.collection.target_schema import TableSchema
from jev_workspace.collection_store import CollectionStore, configuration
from jev_workspace.core.kingdee.storage import KingdeeStore


@pytest.mark.parametrize('engine', ['sqlite', 'mssql', 'mysql'])
def test_default_and_selected_database_config(engine):
    assert configuration({'JEV_COLLECTION_ENGINE': engine})['JEV_STORAGE_DATABASE'] == 'JEV_SC'
    assert configuration({'JEV_COLLECTION_ENGINE': engine, 'JEV_COLLECTION_DATABASE': 'ProjectData'})['JEV_STORAGE_DATABASE'] == 'ProjectData'


@pytest.mark.parametrize('name', ['', '../sqlite', 'sqlite', 'CACHE', 'master', 'mysql', 'JEV_SC;DROP', 'A.db', 'A'*65])
def test_protected_or_unsafe_database_names_rejected(name):
    with pytest.raises(ValueError):
        Target(name='unsafe', engine='sqlite', database=name)
    with pytest.raises(ValueError):
        configuration({'JEV_COLLECTION_DATABASE': name})


def test_selected_sqlite_database_preview_initialization_and_write(tmp_path):
    core = KingdeeStore(tmp_path / 'sqlite.db')
    try:
        resources = Resources(core)
        resources.save_resource(0, 'targets', 'selected', {'name': 'Project', 'engine': 'sqlite', 'database': 'ProjectData'})
        preview = resources.ddl_preview(tmp_path, 'selected')
        assert preview['database'] == 'ProjectData'
        assert not (tmp_path / 'ProjectData.db').exists()
        sink = resources.target_store(tmp_path, 'selected')
        assert sink.path == tmp_path / 'ProjectData.db'
        assert sink.initialize()['ready']
        schema = TableSchema(table='BusinessRows', columns=[{'name': 'Id', 'source_field': 'id', 'type': 'integer'}])
        generic = resources.record_store(tmp_path, 'selected', schema)
        assert generic.preview()['database'] == 'ProjectData'
        generic.initialize()
        generic.write_rows('task', [{'id': 42}], ['id'])
        with closing(generic.connect()) as db:
            assert db.execute('SELECT Id FROM BusinessRows').fetchone()[0] == 42
            assert db.execute("SELECT name FROM sqlite_master WHERE name='DingDingAttendanceRecordTable'").fetchone()
        assert not (tmp_path / 'JEV_SC.db').exists()
        assert not (tmp_path / 'jev.env').exists()
    finally:
        core.close()


def test_old_target_without_database_keeps_default_on_edit(tmp_path):
    core = KingdeeStore(tmp_path / 'sqlite.db')
    try:
        resources = Resources(core)
        resources.save_resource(0, 'targets', 'old', {'name': 'Old', 'engine': 'mysql', 'host': '127.0.0.1', 'username': 'reader', 'password': 'synthetic'})
        state = resources.read()
        del state['targets']['old']['database']
        from jev_workspace.collection.repository import KEY
        core.put_setting(KEY, state)
        saved = resources.save_resource(1, 'targets', 'old', {'name': 'Renamed', 'engine': 'mysql', 'host': '127.0.0.1', 'username': 'reader'})
        assert saved['item']['database'] == 'JEV_SC'
        with pytest.raises(ValueError, match='身份'):
            resources.save_resource(2, 'targets', 'old', {'name': 'Changed', 'engine': 'mysql', 'database': 'Other', 'host': '127.0.0.1', 'username': 'reader'})
    finally:
        core.close()


@pytest.mark.parametrize('engine', ['mssql', 'mysql'])
@pytest.mark.parametrize('generic', [False, True])
def test_external_ddl_uses_selected_database_and_shared_connector(tmp_path, monkeypatch, engine, generic):
    calls = []
    class Cursor:
        def execute(self, sql, parameters=()):
            calls.append((sql, parameters))
        def fetchone(self):
            return (None,) if engine == "mssql" else None
        def close(self):
            pass
    class Connection:
        def cursor(self):
            return Cursor()
        def close(self):
            pass
    def connect(saved, **kwargs):
        calls.append(('connect', saved.copy()))
        return Connection()
    monkeypatch.setattr('jev_workspace.collection_store.connect_external', connect)
    saved = {'JEV_COLLECTION_ENGINE': engine, 'JEV_COLLECTION_DATABASE': 'ProjectData'}
    if generic:
        sink = RecordStore(tmp_path, saved, TableSchema(table='RowsCopy', columns=[{'name': 'Id', 'source_field': 'id', 'type': 'integer'}]))
        sink._ensure_database()
    else:
        sink = CollectionStore(tmp_path, saved)
        monkeypatch.setattr(sink, 'table_columns', lambda db: {'exists': True})
        monkeypatch.setattr(sink, 'verify_schema', lambda db: None)
        monkeypatch.setattr(sink, 'status', lambda: {'ready': True})
        sink.initialize()
    assert any(parameters == ('ProjectData',) for _, parameters in calls)
    expected = '[ProjectData]' if engine == 'mssql' else '`ProjectData`'
    assert any(sql.startswith('CREATE DATABASE ' + expected) for sql, _ in calls)
    assert sink.config['JEV_STORAGE_DATABASE'] == 'ProjectData'



def test_database_feature_capabilities_are_detected_from_saved_profiles():
    import json

    from jev_workspace.releases.data_compatibility import collection_capabilities
    state={'schema':1,'targets':{'t':{'engine':'sqlite','database':'Other'}},'databases':{'s':{'engine':'sqlite'}}}
    required=collection_capabilities(json.dumps(state))
    assert {'collection_sqlite_source_v1','collection_target_database_v1'} <= required
    assert 'collection_target_database_v1' not in collection_capabilities(json.dumps({'schema':1,'targets':{'t':{'engine':'sqlite'}}}))
