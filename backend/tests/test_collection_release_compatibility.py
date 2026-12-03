"""Version rollback checks never touch a real profile or process."""
import json
import sqlite3
from unittest.mock import MagicMock

import pytest
from test_release_store import bundle

from jev_workspace.releases.controller import ReleaseController
from jev_workspace.releases.data_compatibility import required_capabilities
from jev_workspace.releases.store import ReleaseError, ReleaseStore, atomic_json, digest

ALL = ["collection_source_metadata_v1", "collection_mqtt_retirement_v1",
       "database_collection_polling_v1", "collection_legacy_handover_v1", "collection_task_retirement_v1"]


def core(root, state):
    with sqlite3.connect(root / 'sqlite.db') as db:
        db.execute('CREATE TABLE kingdee_settings(name TEXT PRIMARY KEY,value_json TEXT)')
        db.execute('INSERT INTO kingdee_settings VALUES(?,?)',
                   ('collection-workspace-v1', json.dumps(state)))


def test_collection_release_registration_and_verification(tmp_path):
    b = bundle(tmp_path)
    meta = json.loads((b / 'BUILD-IDENTITY.json').read_text())
    meta['capabilities'] = ALL
    atomic_json(b / 'BUILD-IDENTITY.json', meta)
    atomic_json(b / 'SHA256SUMS.json', [
        {'path': p.relative_to(b).as_posix(), 'bytes': p.stat().st_size, 'sha256': digest(p)}
        for p in b.rglob('*') if p.is_file() and p.name != 'SHA256SUMS.json'])
    store = ReleaseStore(tmp_path / 'store')
    store.register(b, 'r1')
    assert store.verify('r1')['verified']
    assert store.manifest('r1')['capabilities'] == ALL


@pytest.mark.parametrize('kind,cap', [
    ('mqtt.subscription', 'collection_mqtt_retirement_v1'),
    ('database.reader', 'database_collection_polling_v1'),
    ('dingtalk.attendance', 'dingtalk_collection_store_v1')])
@pytest.mark.parametrize('published', [False, True])
def test_unified_core_blocks_old_code_even_for_archived_releases(tmp_path, monkeypatch, kind, cap, published):
    definition = {'source': {'kind': kind}}
    task = {'draft': {'source': {'kind': 'dingtalk.attendance'}} if published else definition,
            'archived': True, 'releases': [{'definition': definition}] if published else []}
    core(tmp_path, {'schema': 1, 'tasks': {'t': task}})
    controller = ReleaseController(tmp_path / 'store')
    monkeypatch.setattr(controller, 'data', lambda _: tmp_path)
    before = (tmp_path / 'sqlite.db').read_bytes()
    with pytest.raises(ReleaseError, match=cap):
        controller.validate_data_compatibility({}, {})
    controller.validate_data_compatibility({}, {'capabilities': ALL + ['dingtalk_collection_store_v1']})
    assert before == (tmp_path / 'sqlite.db').read_bytes()


def test_transferred_ownership_protected_without_tasks(tmp_path):
    core(tmp_path, {'schema': 1, 'tasks': {}, 'legacy_import': {'ownership_transferred': True}})
    assert required_capabilities(tmp_path, {}) == {ALL[0], ALL[3]}


@pytest.mark.parametrize('state', [None, [], {'schema': 99}, {'schema': 1, 'tasks': []},
                                  {'schema': 1, 'tasks': {'x': {}}}])
def test_unknown_metadata_fails_closed(tmp_path, state):
    core(tmp_path, state)
    with pytest.raises(ReleaseError, match='拒绝'):
        required_capabilities(tmp_path, {})


def test_unified_gateway_also_checked(tmp_path):
    with sqlite3.connect(tmp_path / 'sqlite.db') as db:
        db.execute('CREATE TABLE gateway_objects(kind TEXT,payload TEXT)')
        db.execute('INSERT INTO gateway_objects VALUES(?,?)', ('endpoints', '{"request_format":"form"}'))
    assert required_capabilities(tmp_path, {}) == {'form_requests'}


@pytest.mark.parametrize('engine', ['mssql', 'mysql'])
def test_external_core_is_authoritative_readonly_and_never_falls_back(tmp_path, monkeypatch, engine):
    from jev_workspace.releases import data_compatibility as module
    (tmp_path / 'sqlite.db').write_bytes(b'stale invalid adjacent db')
    db, cursor = MagicMock(), MagicMock()
    db.cursor.return_value = cursor
    # Distinct setting lookups: workspace exists, principals have not been created.
    cursor.fetchone.side_effect = [(json.dumps({'schema': 1, 'legacy_import': {'ownership_transferred': True}}),), None, None]
    cursor.__iter__.return_value = iter([])
    connect = MagicMock(return_value=db)
    monkeypatch.setattr(module, 'connect_external', connect)
    assert required_capabilities(tmp_path, {'JEV_STORAGE_ENGINE': engine}) == {ALL[0], ALL[3]}
    assert connect.call_args.args[0]['JEV_STORAGE_TARGET'] == engine
    assert all(c.args[0].startswith('SELECT ') for c in cursor.execute.call_args_list)
    db.commit.assert_not_called()
    db.close.assert_called_once()
    connect.side_effect = RuntimeError('sensitive credentials')
    with pytest.raises(ReleaseError, match='未使用备用库') as error:
        required_capabilities(tmp_path, {'JEV_STORAGE_ENGINE': engine})
    assert 'sensitive' not in str(error.value)

@pytest.mark.parametrize('engine', ['mssql', 'mysql'])
def test_real_external_core_compatibility_selects_only(tmp_path, monkeypatch, engine):
    import os
    from contextlib import closing
    from pathlib import Path
    from uuid import uuid4

    from jev_workspace.collection.record_store import quoted
    from jev_workspace.storage_external import connect_external

    config_path = os.getenv('COLLECTION_TEST_TARGET_CONFIG')
    if not config_path:
        pytest.skip('Explicit isolated external config required')
    config = json.loads(Path(config_path).read_text('utf-8'))[engine]
    saved = {'JEV_STORAGE_ENGINE': engine, 'JEV_STORAGE_TARGET': engine,
             'JEV_STORAGE_DATABASE': 'master' if engine == 'mssql' else 'information_schema'}
    saved.update({'JEV_STORAGE_' + key: config.get('JEV_COLLECTION_' + key, '')
                  for key in ('HOST', 'PORT', 'USERNAME', 'PASSWORD', 'TLS_CA')})
    database = 'JEVCollectionCompatTest' + uuid4().hex
    created = False
    try:
        with closing(connect_external(saved, autocommit=True)) as db, closing(db.cursor()) as cur:
            cur.execute('CREATE DATABASE ' + quoted(database, engine))
            created = True
        target = saved | {'JEV_STORAGE_DATABASE': database}
        state = json.dumps({'schema': 1, 'tasks': {}, 'legacy_import': {'ownership_transferred': True}})
        with closing(connect_external(target)) as db, closing(db.cursor()) as cur:
            text_type = 'NVARCHAR(MAX)' if engine == 'mssql' else 'LONGTEXT'
            cur.execute('CREATE TABLE kingdee_settings(name VARCHAR(80) PRIMARY KEY,value_json ' + text_type + ')')
            cur.execute('CREATE TABLE gateway_objects(kind VARCHAR(80),payload ' + text_type + ')')
            cur.execute('INSERT INTO kingdee_settings VALUES(%s,%s)', ('collection-workspace-v1', state))
            db.commit()
        (tmp_path / 'sqlite.db').write_bytes(b'deliberately stale local file')
        assert required_capabilities(tmp_path, target) == {ALL[0], ALL[3]}
        with closing(connect_external(target)) as db, closing(db.cursor()) as cur:
            cur.execute('SELECT value_json FROM kingdee_settings')
            assert list(cur.fetchall()) == [(state,)]
    finally:
        if created:
            with closing(connect_external(saved, autocommit=True)) as db, closing(db.cursor()) as cur:
                cur.execute('DROP DATABASE ' + quoted(database, engine))
                cur.execute(('SELECT name FROM sys.databases WHERE name=%s' if engine == 'mssql'
                             else 'SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s'), (database,))
                assert cur.fetchone() is None

def test_incomplete_editor_state_requires_capability_for_managed_rollback(tmp_path):
    core(tmp_path, {'schema':1,'tasks':{},'checkpoints':{'c':{'editor':{'kind':'mqtt.subscription','values':{'name':'Half done'}}}}})
    controller=ReleaseController(tmp_path/'store')
    controller.data=lambda _:tmp_path
    before=(tmp_path/'sqlite.db').read_bytes()
    with pytest.raises(ReleaseError,match='collection_editor_checkpoint_v1'):
        controller.validate_data_compatibility({}, {'capabilities':ALL})
    controller.validate_data_compatibility({}, {'capabilities':ALL+['collection_editor_checkpoint_v1']})
    assert before==(tmp_path/'sqlite.db').read_bytes()

def test_credential_rotation_requires_capability_for_managed_rollback(tmp_path):
    core(tmp_path,{'schema':1,'tasks':{},'credential_contract':1,'credential_audit':[]})
    controller=ReleaseController(tmp_path/'store');controller.data=lambda _:tmp_path
    before=(tmp_path/'sqlite.db').read_bytes()
    with pytest.raises(ReleaseError,match='collection_credential_rotation_v1'):
        controller.validate_data_compatibility({}, {'capabilities':ALL+['collection_editor_checkpoint_v1']})
    controller.validate_data_compatibility({}, {'capabilities':ALL+['collection_credential_rotation_v1']})
    assert before==(tmp_path/'sqlite.db').read_bytes()


@pytest.mark.parametrize('engine', ['mssql', 'mysql'])
def test_external_principals_require_authorization_capability_without_local_fallback(tmp_path, monkeypatch, engine):
    from jev_workspace.releases import data_compatibility as module
    db, cursor = MagicMock(), MagicMock(); db.cursor.return_value = cursor
    principal = json.dumps({'schema': 1, 'revision': 1, 'accounts': {}, 'audit': []})
    cursor.fetchone.side_effect = [None, (principal,), None]
    cursor.__iter__.return_value = iter([])
    monkeypatch.setattr(module, 'connect_external', MagicMock(return_value=db))
    assert required_capabilities(tmp_path, {'JEV_STORAGE_ENGINE': engine}) == {'collection_object_authorization_v1'}
    assert all(call.args[0].startswith('SELECT ') for call in cursor.execute.call_args_list)
    db.commit.assert_not_called()

def test_verified_mssql_policy_requires_capability_before_managed_rollback(tmp_path):
    core(tmp_path,{'schema':1,'tasks':{},'tls_contract':1})
    controller=ReleaseController(tmp_path/'store');controller.data=lambda _:tmp_path
    before=(tmp_path/'sqlite.db').read_bytes()
    with pytest.raises(ReleaseError,match='collection_verified_mssql_tls_v1'):
        controller.validate_data_compatibility({}, {'capabilities':ALL})
    controller.validate_data_compatibility({}, {'capabilities':ALL+['collection_verified_mssql_tls_v1']})
    assert before==(tmp_path/'sqlite.db').read_bytes()


def test_archived_principal_history_blocks_incompatible_managed_rollback(tmp_path):
    from jev_workspace.collection.principals import KEY
    from jev_workspace.core.kingdee.storage import KingdeeStore
    from contextlib import closing
    with closing(KingdeeStore(tmp_path/'sqlite.db')) as store:
        store.put_setting(KEY,{'schema':1,'revision':2,'accounts':{},'audit':[],
                               'audit_archive_contract':1,'archive_head':'a'*32})
    controller=ReleaseController(tmp_path/'store');controller.data=lambda _:tmp_path
    before=(tmp_path/'sqlite.db').read_bytes()
    supported=ALL+['collection_object_authorization_v1']
    with pytest.raises(ReleaseError,match='collection_principal_audit_archive_v1'):
        controller.validate_data_compatibility({}, {'capabilities':supported})
    controller.validate_data_compatibility({}, {'capabilities':supported+['collection_principal_audit_archive_v1']})
    assert (tmp_path/'sqlite.db').read_bytes()==before


def test_public_receipt_marker_requires_new_runtime_without_mutating_core(tmp_path, monkeypatch):
    core(tmp_path, {"schema":1,"tasks":{},"public_invocation_contract":1})
    controller=ReleaseController(tmp_path/"store")
    monkeypatch.setattr(controller,"data",lambda _:tmp_path)
    before=(tmp_path/"sqlite.db").read_bytes()
    with pytest.raises(ReleaseError,match="collection_public_invocation_v1"):
        controller.validate_data_compatibility({}, {"capabilities":ALL})
    controller.validate_data_compatibility({}, {"capabilities":ALL+["collection_public_invocation_v1"]})
    assert (tmp_path/"sqlite.db").read_bytes()==before
