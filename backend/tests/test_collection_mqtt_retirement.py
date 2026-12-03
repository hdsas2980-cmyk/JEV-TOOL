"""Removed protocol gates and explicit, atomic metadata retirement."""
from copy import deepcopy
import importlib.util
import json
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import TypeAdapter, ValidationError

from jev_workspace.collection.catalog import catalog
from jev_workspace.collection.contracts import Source, Execution
from jev_workspace.collection.checkpoints import EditorCheckpoint
from jev_workspace.collection.mqtt_retirement import (
    MqttRetirement, KEY, RUNS_KEY, SESSIONS_KEY, PRINCIPALS_KEY, PROGRESS_KEY, PREFIX,
)
from jev_workspace.collection.repository import CollectionConflict
from jev_workspace.collection.activity import activity, CollectionBusy
from jev_workspace.collection.service import CollectionService
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.releases.data_compatibility import collection_capabilities


def fixture_state(store):
    ding = {'name': 'retain', 'source': {'kind': 'dingtalk.attendance', 'application_ref': 'app'},
            'sink': {'connection_ref': 'target', 'table': 'DingDingAttendanceRecordTable'}}
    old = {'name': 'retire', 'source': {'kind': 'mqtt.subscription', 'broker_ref': 'broker'},
           'execution': {'lifecycle': 'continuous', 'invocation': 'explicit_start', 'interval_seconds': 60},
           'sink': {'connection_ref': 'target', 'table': 'Events'}}
    state = {'schema': 1, 'revision': 3, 'tasks': {
        'keep': {'id': 'keep', 'draft': ding, 'releases': [], 'schedule_enabled': False},
        'old': {'id': 'old', 'draft': old, 'releases': [{'version': 1, 'definition': old}], 'schedule_enabled': True}},
        'targets': {'target': {'engine': 'sqlite'}},
        'brokers': {'broker': {'protected_secret': 'SYNTHETIC-SECRET'}},
        'checkpoints': {'old-editor': {'editor': {'kind': 'mqtt.subscription'}},
                        'keep-editor': {'editor': {'kind': 'dingtalk.attendance', 'values': {'name': 'draft'}}}}}
    store.put_setting(KEY, state)
    store.put_setting(RUNS_KEY, [{'id': 'r-old', 'task_id': 'old', 'status': 'completed'},
                               {'id': 'r-keep', 'task_id': 'keep', 'status': 'completed'}])
    store.put_setting(SESSIONS_KEY, {'old': {'id': 'retired-session'}})
    store.put_setting(PROGRESS_KEY, {'keep': {'revision': 2}, 'old': {'revision': 1}})
    store.put_setting(PRINCIPALS_KEY, {'schema': 1, 'revision': 1, 'accounts': {
        'operator': {'version': 5, 'grants': [{'permission': 'read', 'kind': 'brokers', 'ids': ['*']},
                                             {'permission': 'read', 'kind': 'tasks', 'ids': ['old', 'keep']}]},
        'other': {'version': 7, 'grants': [{'permission': 'read', 'kind': 'tasks', 'ids': ['keep']}]}}})
    return state


@pytest.fixture
def store(tmp_path):
    value = KingdeeStore(tmp_path / 'sqlite.db')
    yield value
    value.close()


def test_protocol_not_in_catalog_contract_or_imports():
    assert {v['id'] for v in catalog()} == {'dingtalk.attendance', 'database.reader'}
    for name in ('mqtt', 'mqtt_preview', 'broker'):
        assert importlib.util.find_spec('jev_workspace.collection.' + name) is None
    with pytest.raises(ValidationError):
        TypeAdapter(Source).validate_python({'kind': 'mqtt.subscription', 'broker_ref': 'b'})
    with pytest.raises(ValidationError):
        EditorCheckpoint(kind='mqtt.subscription', values={})
    with pytest.raises(ValidationError):
        Execution(lifecycle='continuous', invocation='explicit_start')


@pytest.mark.parametrize('method,path', [('post','/preview/mqtt-json'), ('post','/preview/mqtt'),
    ('put','/brokers/b'), ('post','/brokers/b/test')])
def test_retired_routes_absent(admin, method, path):
    assert getattr(admin, method)('/v1/collection' + path, json={}).status_code in {404, 405}
    from jev_workspace.collection.api import router
    assert not any('/brokers' in r.path or '/preview/mqtt' in r.path for r in router.routes)


def test_preview_redacted_no_side_effect_and_atomic_apply_preserves_other_data(store, tmp_path):
    before = fixture_state(store)
    target = tmp_path / 'JEV_SC.db'
    target.write_bytes(b'target-data-must-not-be-touched')
    retirement = MqttRetirement(store)
    original = retirement.snapshot()
    preview = retirement.preview()
    assert 'SYNTHETIC-SECRET' not in json.dumps(preview)
    assert original == retirement.snapshot()
    with pytest.raises(ValueError): retirement.apply(preview['fingerprint'], confirm=False, actor='admin')
    result = retirement.apply(preview['fingerprint'], confirm=True, actor='admin')
    state = store.setting(KEY)
    assert state['tasks'] == {'keep': before['tasks']['keep']}
    assert state['targets'] == before['targets'] and 'brokers' not in state
    assert set(state['checkpoints']) == {'keep-editor'}
    assert store.setting(SESSIONS_KEY) is None
    assert store.setting(PROGRESS_KEY) == {'keep': {'revision': 2}}
    assert [r['id'] for r in store.setting(RUNS_KEY)] == ['r-keep']
    principals = store.setting(PRINCIPALS_KEY)
    assert principals['accounts']['operator']['version'] == 6
    assert principals['accounts']['operator']['grants'] == [{'permission': 'read', 'kind': 'tasks', 'ids': ['keep']}]
    assert principals['accounts']['other'] == original[PRINCIPALS_KEY]['accounts']['other']
    assert store.setting(PREFIX + result['archive_id'])['settings'] == original
    assert target.read_bytes() == b'target-data-must-not-be-touched'
    assert not retirement.preview()['has_retired_data']
    assert 'collection_mqtt_retirement_v1' in collection_capabilities(json.dumps(state))
    with pytest.raises(ValueError): retirement.apply(retirement.preview()['fingerprint'], confirm=True, actor='admin')


def test_stale_preview_or_active_work_never_partially_retires(store):
    fixture_state(store)
    service = MqttRetirement(store)
    preview = service.preview()
    store.put_setting(RUNS_KEY, [])
    before = service.snapshot()
    with pytest.raises(CollectionConflict): service.apply(preview['fingerprint'], confirm=True, actor='admin')
    assert service.snapshot() == before
    with activity.work():
        with pytest.raises(CollectionBusy): service.apply(service.preview()['fingerprint'], confirm=True, actor='admin')
    assert service.snapshot() == before


def test_atomic_archive_collision_and_late_cas_roll_back(store, monkeypatch):
    fixture_state(store)
    service = MqttRetirement(store)
    before = service.snapshot()
    store.put_setting(PREFIX + 'collision', {'existing': True})
    monkeypatch.setattr('jev_workspace.collection.mqtt_retirement.uuid4', lambda: type('ID', (), {'hex': 'collision'})())
    with pytest.raises(Exception): service.apply(service.preview()['fingerprint'], confirm=True, actor='admin')
    assert service.snapshot() == before
    assert store.setting(PREFIX + 'collision') == {'existing': True}
    with pytest.raises(ValueError):
        store.compare_and_archive_settings(before | {SESSIONS_KEY: None}, before, PREFIX + 'late', {})
    assert store.setting(PREFIX + 'late') is None and service.snapshot() == before


def test_old_schedule_is_not_started_or_ticked(store, tmp_path, monkeypatch):
    state = fixture_state(store)
    def forbidden(*a, **k): raise AssertionError('retired scheduler was started')
    monkeypatch.setattr(CollectionService, '_ensure_scheduler', forbidden)
    service = CollectionService(store, tmp_path)
    try:
        service._due['old'] = datetime.now(UTC) - timedelta(seconds=120)
        monkeypatch.setattr(service, 'start', forbidden)
        service.tick()
        assert 'old' not in service._due
        assert store.setting(KEY) == state  # no silent migration at startup
    finally:
        service.close()


def test_admin_retirement_requires_csrf_and_confirmation(admin):
    fixture_state(admin.app.state.kingdee_service.store)
    preview = admin.get('/v1/collection/maintenance/retired-mqtt')
    assert preview.status_code == 200
    body = {'fingerprint': preview.json()['fingerprint'], 'confirm': True}
    token = admin.headers.pop('X-JEV-CSRF')
    assert admin.post('/v1/collection/maintenance/retired-mqtt', json=body).status_code == 403
    admin.headers['X-JEV-CSRF'] = token
    result = admin.post('/v1/collection/maintenance/retired-mqtt', json=body)
    assert result.status_code == 200, result.text
    assert result.json()['removed_task_count'] == 1

@pytest.mark.parametrize('settings', [
    {SESSIONS_KEY: {}},
    {KEY: {'schema': 1, 'revision': 0, 'tasks': {}, 'brokers': {}}},
    {KEY: {'schema': 1, 'revision': 0, 'tasks': {}, 'credential_contract': 1,
           'credential_audit': [{'kind': 'brokers', 'id': 'old'}]}},
    {KEY: {'schema': 1, 'revision': 0, 'tasks': {}, 'resource_archive': {'brokers:old': {'name': 'old'}}}},
])
def test_orphan_retired_metadata_is_visible_and_removable(store, settings):
    for key, value in settings.items(): store.put_setting(key, value)
    service = MqttRetirement(store)
    preview = service.preview()
    assert preview['has_retired_data']
    result = service.apply(preview['fingerprint'], confirm=True, actor='admin')
    assert result['removed_task_count'] == 0
    assert not service.preview()['has_retired_data']


def test_retired_tasks_hidden_with_explicit_admin_cleanup_notice(admin):
    fixture_state(admin.app.state.kingdee_service.store)
    result = admin.get('/v1/collection/tasks')
    assert result.status_code == 200, result.text
    assert result.json()['retirement_pending']
    assert [v['id'] for v in result.json()['items']] == ['keep']
    assert len(result.json()['checkpoints']) == 1


def test_mixed_retired_history_cannot_restart_through_supported_latest_release(store, tmp_path, monkeypatch):
    state = fixture_state(store)
    old = state["tasks"]["old"]
    old["draft"] = deepcopy(state["tasks"]["keep"]["draft"])
    old["releases"].append({"version":2,"definition":old["draft"]})
    store.put_setting(KEY,state)
    def forbidden(*args, **kwargs): raise AssertionError("retired history must not start scheduling or source I/O")
    monkeypatch.setattr(CollectionService,"_ensure_scheduler",forbidden)
    service=CollectionService(store,tmp_path)
    try:
        monkeypatch.setattr(service,"_preflight",forbidden)
        with pytest.raises(CollectionConflict,match="退役"): service.start("old",2)
        with pytest.raises(CollectionConflict,match="退役"): service.publish(3,"old")
        with pytest.raises(CollectionConflict,match="退役"): service.set_schedule(3,"old",2,True)
        assert store.setting(KEY)==state
    finally: service.close()
