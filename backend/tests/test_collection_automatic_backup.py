"""Real temporary core/targets/configuration snapshots and safe automatic plans."""
import base64
import json
from contextlib import closing
from datetime import UTC, datetime, timedelta
from threading import Event, Thread

import pytest
from pydantic import ValidationError

from jev_workspace import data_management as dm
from jev_workspace.collection.activity import CollectionBusy, activity
from jev_workspace.collection.backup_pairs import PAIR_FILE, create_pair, verify_pair
from jev_workspace.collection.backup_scheduler import (
    RUNS_KEY,
    BackupDefinition,
    CollectionBackups,
)
from jev_workspace.collection.repository import CollectionConflict
from jev_workspace.collection.resources import Resources
from jev_workspace.core.kingdee.source_reader import protect_secret
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.db_drivers import sqlite_connect
from jev_workspace.security import IdentityStore, Session

ADMIN = Session('', 0, 'admin', 'admin')


@pytest.fixture
def paired(tmp_path):
    (tmp_path / 'jev.env').write_text('JEV_ADMIN_PASSWORD="SyntheticAa1!"\nJEV_STORAGE_ENGINE="sqlite"\nJEV_HOST="127.0.0.1"\n', encoding='utf-8')
    IdentityStore(tmp_path).initialize()
    with closing(KingdeeStore(tmp_path / 'sqlite.db')) as store:
        resources = Resources(store)
        for n in ('a', 'b', 'other'):
            resources.save_resource(resources.read()['revision'], 'targets', n,
                                    {'name': n, 'engine': 'sqlite', 'database': 'Facts_' + n})
            sink = resources.target_store(tmp_path, n)
            sink.initialize()
            sink.write_records([{'ding_userid': 'synthetic', 'payload': {'id': 1, 'userId': 'synthetic'}}], 'fixture')
        service = CollectionBackups(store, tmp_path)
        service.save(resources.read()['revision'], {'target_ids': ['a', 'b'], 'interval_hours': 2}, ADMIN)
        try:
            yield service, resources, tmp_path
        finally:
            service.close()


def wait(service):
    job = service._job
    assert job is not None
    job.join(timeout=15)
    assert not job.is_alive()
    return service.read(ADMIN)['runs'][0]


def test_real_pair_restores_selected_databases_identity_and_config_not_other_targets(paired, tmp_path):
    service, resources, root = paired
    state = resources.read()
    original_env = (root / 'jev.env').read_bytes()
    original_identity = (root / '.auth/identity.json').read_bytes()
    result = create_pair(service.store, root, state['revision'], state['backup_policy'], reason='test-pair')
    assert result['verified'] and result['identity_included'] and result['core_included']
    assert not result['other_modules_quiesced'] and not result['external_writers_quiesced'] and not result['automatic_restore']
    assert [(c['role'], c['database']) for c in result['components']] == [('core', 'sqlite.db'), ('target', 'Facts_a'), ('target', 'Facts_b')]
    root_backup = root / 'backups' / result['id']
    manifest = json.loads((root_backup / PAIR_FILE).read_text())
    envelope = (root_backup / manifest['configuration_file']).read_text()
    assert 'Synthetic' not in envelope and 'signing_key' not in envelope
    payload = json.loads(protect_secret(envelope, decrypt=True))
    assert base64.b64decode(payload['jev.env']) == original_env
    assert base64.b64decode(payload['.auth/identity.json']) == original_identity
    restore = tmp_path / 'isolated-restored'
    restore.mkdir()
    for component in result['components']:
        name = 'sqlite.db' if component['role'] == 'core' else component['database'] + '.db'
        dm.snapshot(root / 'backups' / component['id'] / name, restore / name)
    (restore / 'jev.env').write_bytes(base64.b64decode(payload['jev.env']))
    (restore / '.auth').mkdir()
    (restore / '.auth/identity.json').write_bytes(base64.b64decode(payload['.auth/identity.json']))
    assert IdentityStore(restore).read() == IdentityStore(root).read()
    with closing(KingdeeStore(restore / 'sqlite.db')) as core:
        assert Resources(core).read() == state
    for name in ('Facts_a', 'Facts_b'):
        with closing(sqlite_connect(restore / (name + '.db'))) as db:
            assert db.execute('SELECT COUNT(*) FROM DingDingAttendanceRecordTable').fetchone()[0] == 1
    assert not (restore / 'Facts_other.db').exists()
    assert resources.target_store(root, 'other').status()['rows'] == 1


def test_pair_activity_revision_identity_and_core_drift_fail_closed(paired):
    service, resources, root = paired
    state = resources.read()
    with activity.work(), pytest.raises(CollectionBusy):
        create_pair(service.store, root, state['revision'], state['backup_policy'], reason='test')
    with pytest.raises(CollectionConflict):
        create_pair(service.store, root, state['revision'] - 1, state['backup_policy'], reason='test')
    raw = (root / 'jev.env').read_bytes()
    (root / 'jev.env').write_text('JEV_STORAGE_ENGINE="mysql"')
    with pytest.raises(ValueError, match='不一致'):
        create_pair(service.store, root, state['revision'], state['backup_policy'], reason='test')
    (root / 'jev.env').write_bytes(raw)
    identity = (root / '.auth/identity.json').read_bytes()
    (root / '.auth/identity.json').unlink()
    with pytest.raises(ValueError, match='身份未初始化'):
        create_pair(service.store, root, state['revision'], state['backup_policy'], reason='test')
    (root / '.auth/identity.json').write_bytes(identity)
    assert not (root / 'backups').exists()


def test_pair_partial_component_failure_preserves_files_but_never_reports_success(paired):
    service, resources, root = paired
    (root / 'Facts_b.db').unlink()
    service.start(resources.read()['revision'], True, ADMIN)
    run = wait(service)
    assert run['status'] == 'failed' and 'result' not in run
    assert 'Synthetic' not in str(run)
    assert not (root / 'Facts_b.db').exists()
    backups = dm.backup_history(root)
    assert len(backups) == 2  # core and first target remain, no complete pair manifest
    assert all(not (root / 'backups' / b['id'] / PAIR_FILE).exists() for b in backups)


def test_pair_verification_detects_component_and_envelope_tampering(paired):
    service, resources, root = paired
    service.start(resources.read()['revision'], True, ADMIN)
    run = wait(service)
    assert run['status'] == 'completed', run
    result = run['result']; folder = root / 'backups' / result['id']
    manifest = json.loads((folder / PAIR_FILE).read_text())
    original = (folder / PAIR_FILE).read_bytes()
    manifest['components'][1]['database'] = 'Wrong'
    (folder / PAIR_FILE).write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='整组'): verify_pair(root, result['id'])
    (folder / PAIR_FILE).write_bytes(original)
    target_manifest = root / 'backups' / result['components'][1]['id'] / 'manifest.json'
    target_manifest.write_text(target_manifest.read_text() + ' ')
    with pytest.raises(ValueError, match='整组'): verify_pair(root, result['id'])
    for invalid in ('../x', '', None, 'a' * 32):
        with pytest.raises(ValueError): verify_pair(root, invalid)


def test_policy_save_never_enables_or_starts_and_pin_bindings_and_rollback(paired, monkeypatch):
    from jev_workspace.releases.data_compatibility import collection_capabilities
    service, resources, root = paired
    current = service.read(ADMIN)
    assert not current['policy']['enabled'] and not current['runs'] and not (root / 'backups').exists()
    monkeypatch.setattr(service, '_ensure_scheduler', lambda: None)
    service.enable(current['revision'], True, True, ADMIN)
    assert service.read(ADMIN)['policy']['enabled'] and not (root / 'backups').exists()
    service.save(resources.read()['revision'], {'target_ids': ['a'], 'interval_hours': None, 'daily_at': '02:15'}, ADMIN)
    current = service.read(ADMIN)
    assert not current['policy']['enabled'] and current['next_due'] is None
    assert 'collection_target_backup_v1' in collection_capabilities(json.dumps(resources.read()))
    with pytest.raises(ValueError):
        collection_capabilities(json.dumps(resources.read() | {'target_backup_contract': True}))
    with pytest.raises(ValueError, match='备份计划引用'):
        resources.delete_resource(resources.read()['revision'], 'targets', 'a')
    resources.save_resource(resources.read()['revision'], 'targets', 'a', {'name': 'new location', 'database': 'NewFacts', 'engine': 'sqlite'})
    assert '变化' in service.read(ADMIN)['binding_error']
    with pytest.raises(CollectionConflict, match='变化'):service.enable(resources.read()['revision'], True, True, ADMIN)
    with pytest.raises(CollectionConflict, match='变化'):service.start(resources.read()['revision'], True, ADMIN)
    service.save(resources.read()['revision'], {'target_ids': []}, ADMIN)
    resources.delete_resource(resources.read()['revision'], 'targets', 'a')


def test_schedule_waits_next_slot_no_catchup_busy_skips_and_shutdown_joins(paired, monkeypatch):
    service, resources, _root = paired
    monkeypatch.setattr(service, '_ensure_scheduler', lambda: None)
    service.enable(resources.read()['revision'], True, True, ADMIN)
    now = datetime(2026, 12, 3, tzinfo=UTC)
    service._revision = None;service._due = None
    service.tick(now);service.tick(now + timedelta(hours=1))
    assert not service.read(ADMIN)['runs']
    with activity.work():
        service.tick(now + timedelta(hours=2))
        run = wait(service)
        assert run['status'] == 'skipped'
    service.tick(now + timedelta(hours=2, minutes=1))
    assert len(service.read(ADMIN)['runs']) == 1
    entered, release = Event(), Event()
    def slow(*args, **kwargs):
        entered.set();assert release.wait(10);return {'id':'test', 'verified':True}
    monkeypatch.setattr('jev_workspace.collection.backup_scheduler.create_pair', slow)
    service.tick(now + timedelta(days=2))
    assert entered.wait(5)
    with pytest.raises(CollectionConflict, match='执行中'):service.start(resources.read()['revision'], True, ADMIN)
    closer=Thread(target=service.close);closer.start()
    assert service._stop.wait(5) and closer.is_alive()
    release.set();closer.join(timeout=10);assert not closer.is_alive()
    assert service.store.setting(RUNS_KEY)[-1]['status'] == 'completed'
    assert len(service.store.setting(RUNS_KEY)) == 2
    with pytest.raises(CollectionConflict, match='停止'):service.start(resources.read()['revision'], True, ADMIN)


def test_schedule_daily_timezone_restart_interruption_and_no_startup_backup(paired, monkeypatch):
    service, resources, root = paired
    monkeypatch.setattr(CollectionBackups, '_ensure_scheduler', lambda self: None)
    service.save(resources.read()['revision'], {'target_ids':['a'], 'interval_hours':None, 'daily_at':'02:00'}, ADMIN)
    service.enable(resources.read()['revision'], True, True, ADMIN)
    service.store.put_setting(RUNS_KEY, [{'id':'previous', 'status':'running'}])
    service.close()
    reopened = CollectionBackups(service.store, root)
    try:
        now = datetime(2026, 12, 3, 1, tzinfo=UTC)
        reopened.tick(now)
        assert reopened.read(ADMIN)['next_due'] == '2026-12-03T18:00:00+00:00'
        assert reopened.read(ADMIN)['runs'][0]['status'] == 'interrupted'
        assert not (root / 'backups').exists()
    finally:reopened.close()


@pytest.mark.parametrize('definition', [
    {'target_ids':['a','a']}, {'target_ids':['../x']}, {'interval_hours':True}, {'interval_hours':0},
    {'daily_at':'02:00'}, {'daily_at':'24:00','interval_hours':None}, {'interval_hours':None}, {'unexpected':True},
])
def test_policy_contract_rejects_ambiguous_or_unbounded_definitions(definition):
    with pytest.raises(ValidationError):BackupDefinition.model_validate(definition)


def test_api_admin_csrf_revision_confirmation_and_no_gateway_dependency(admin):
    url = '/v1/collection/backup-plan'
    csrf = admin.headers.pop('X-JEV-CSRF')
    assert admin.put(url, json={'expected_revision':0, 'definition':{'target_ids':[]}}).status_code == 403
    admin.headers['X-JEV-CSRF'] = csrf
    assert admin.get('/v1/gateway/status').json()['enabled'] is False
    response = admin.put(url, json={'expected_revision':0, 'definition':{'target_ids':[]}})
    assert response.status_code == 200, response.text
    assert not response.json()['item']['enabled']
    assert admin.put(url, json={'expected_revision':0, 'definition':{}}).status_code == 409
    assert admin.post(url+'/enable', json={'expected_revision':1,'enabled':True}).status_code == 422
    assert admin.post(url+'/run', json={'expected_revision':1}).status_code == 422
    assert admin.post(url+'/run', json={'expected_revision':1,'confirm':True}).status_code == 422
    assert admin.get(url).json()['runs'] == []
    actor = Session('',0,'collection:x','collection')
    with pytest.raises(Exception) as denied:admin.app.state.collection_service.backups.read(actor)
    assert denied.value.status_code == 403


def test_real_api_async_pair_completion_verify_and_reopen_status(admin):
    service = admin.app.state.collection_service
    resources = service.resources
    resources.save_resource(0, 'targets', 'local', {'name': 'local', 'engine': 'sqlite', 'database': 'JEV_SC'})
    resources.target_store(service.root, 'local').initialize()
    url = '/v1/collection/backup-plan'
    saved = admin.put(url, json={'expected_revision': 1, 'definition': {'target_ids': ['local']}})
    assert saved.status_code == 200, saved.text
    started = admin.post(url+'/run', json={'expected_revision': saved.json()['revision'], 'confirm': True})
    assert started.status_code == 202, started.text
    run = wait(service.backups)
    assert run['status'] == 'completed', run
    shown = admin.get(url).json()
    assert not shown['running'] and shown['runs'][0]['id'] == started.json()['id']
    verified = admin.post('/v1/collection/backup-pairs/verify?identifier=' + run['result']['id'])
    assert verified.status_code == 200 and verified.json()['verified']
    assert not shown['policy']['enabled']
    assert admin.get('/v1/collection/runs').json()['items'] == []


def test_corrupted_policy_is_inert_and_cannot_bypass_capability_gate(paired):
    from jev_workspace.collection.backup_scheduler import policy
    from jev_workspace.releases.data_compatibility import collection_capabilities
    service, resources, _ = paired
    bad = resources.read()
    bad['backup_policy']['target_bindings']['a'] = '../invalid'
    with pytest.raises(ValueError):policy(bad)
    with pytest.raises(ValueError):collection_capabilities(json.dumps(bad))
    service.store.put_setting('collection-workspace-v1', bad)
    other = CollectionBackups(service.store, service.root)
    try:
        assert other._thread is None and other._error
    finally:other.close()


def test_backup_api_rejects_anonymous_delegated_and_gateway_accounts(admin):
    from fastapi.testclient import TestClient

    from jev_workspace.collection.principals import Principals
    service = admin.app.state.collection_service
    anonymous = TestClient(admin.app)
    try:assert anonymous.get('/v1/collection/backup-plan').status_code == 401
    finally:anonymous.close()
    principals = Principals(service.store)
    principals.save(0,'backup-operator',{'name':'operator','enabled':True,'password':'SyntheticAa1!','password_confirmation':'SyntheticAa1!','grants':[]},ADMIN,create=True)
    admin.app.state.auth.collection_accounts = lambda: principals
    token,_ = admin.app.state.auth.login('collection:backup-operator','SyntheticAa1!','operator')
    headers = {'Authorization':'Bearer '+token}
    for method,path,body in [('GET','/backup-plan',None),('PUT','/backup-plan',{'expected_revision':0,'definition':{}}),
                             ('POST','/backup-plan/enable',{'expected_revision':0,'enabled':True,'confirm':True}),
                             ('POST','/backup-plan/run',{'expected_revision':0,'confirm':True}),
                             ('POST','/backup-pairs/verify?identifier=20261203T040000Z-1234abcd',None)]:
        assert admin.request(method,'/v1/collection'+path,headers=headers,json=body).status_code == 403
    assert admin.post('/v1/collection/backup-plan/run',json={'expected_revision':0,'confirm':True,'target_ids':['injected']}).status_code == 422


@pytest.mark.parametrize('fail_running', [True, False])
def test_result_storage_failure_blocks_retry_and_refresh_registers_without_rerun(paired, monkeypatch, fail_running):
    service, resources, _ = paired
    original = service._write_run
    outage = [True]
    executed = []
    def failing_write(run):
        if outage[0] and (run['status'] != 'queued' if fail_running else run['status'] not in {'queued', 'running'}):
            raise RuntimeError('secret driver diagnostic')
        original(run)
    monkeypatch.setattr(service, '_write_run', failing_write)
    monkeypatch.setattr('jev_workspace.collection.backup_scheduler.create_pair', lambda *a, **k: executed.append(1) or {'id': 'synthetic'})
    service.start(resources.read()['revision'], True, ADMIN)
    service._job.join(10)
    assert not service._job.is_alive()
    assert executed == ([] if fail_running else [1])
    assert service.read(ADMIN)['scheduler_error']
    with pytest.raises(CollectionConflict, match='禁止重复启动'):
        service.start(resources.read()['revision'], True, ADMIN)
    outage[0] = False
    value = service.read(ADMIN)
    assert not value['scheduler_error']
    assert value['runs'][0]['status'] == ('failed' if fail_running else 'completed')
    assert 'secret' not in json.dumps(value)
    assert executed == ([] if fail_running else [1])
