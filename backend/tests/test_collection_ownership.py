"""Handover uses isolated real SQLite backups and synthetic platform data only."""
from datetime import date
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from test_collection_legacy import legacy as legacy  # noqa: PLC0414 - pytest fixture registration
from test_collection_legacy import run

from jev_workspace import module_settings
from jev_workspace.collection.activity import CollectionBusy, activity
from jev_workspace.collection.ownership import (
    LegacyHandover,
    legacy_transferred,
    require_legacy_owner,
)
from jev_workspace.collection.repository import KEY, CollectionConflict
from jev_workspace.core.attendance.storage import AttendanceStore
from legacy_attendance_fixture import AttendanceService
from jev_workspace.settings_api import MODULE_SPECS, SettingsUpdate


@pytest.fixture
def handover(legacy):
    result = run(legacy)
    legacy.publish(result['revision'], result['item']['task_id'])
    source = Mock()
    service = AttendanceService(AttendanceStore(':memory:'), source=source,
                               ownership_check=lambda: require_legacy_owner(legacy.store))
    try:
        yield LegacyHandover(legacy.store, legacy.root, service)
    finally:
        service.close()


def transfer(handover, preview=None):
    preview = preview or handover.preview_handover()
    return handover.transfer(preview['expected_revision'], preview['fingerprint'], True)


def test_transfer_stops_old_plan_leaves_new_disabled_and_preserves_history(handover):
    handover.legacy.start_scheduler(people_interval_seconds=600, records_interval_seconds=600)
    before_env = (handover.root/'jev.env').read_bytes()
    before_module = handover.store.setting(module_settings.RECORD)
    before_rows = (handover.root/'JEV_SC.db').read_bytes()
    preview = handover.preview_handover()
    assert preview['can_transfer'] and preview['legacy_schedule_running']
    assert 'SECRET_TEST_ONLY' not in str(preview)
    result = transfer(handover, preview)
    assert result['item']['legacy_stop_confirmed'] and result['item']['ownership_transferred']
    assert not result['item']['new_schedule_enabled']
    assert not handover.legacy.scheduler_status()['running']
    assert all(not t['schedule_enabled'] for t in handover.read()['tasks'].values())
    assert before_env == (handover.root/'jev.env').read_bytes()
    assert before_module == handover.store.setting(module_settings.RECORD)
    assert before_rows == (handover.root/'JEV_SC.db').read_bytes()
    assert handover.preview_handover()['ownership_transferred']
    assert not handover.preview_handover()['can_transfer']
    with pytest.raises(CollectionConflict, match='已接管'):
        transfer(handover)
    handover.legacy.source.fetch_people.assert_not_called()


@pytest.mark.parametrize('method', ['start_people_sync','sync_people_now','start_records_sync','sync_records_now','start_scheduler'])
def test_all_legacy_write_entrypoints_reject_after_handover(handover, method):
    transfer(handover)
    args = {'work_date_from':date(2026,12,1), 'work_date_to':date(2026,12,1)} if 'records' in method else {}
    with pytest.raises(CollectionBusy, match='接管'):
        getattr(handover.legacy,method)(**args)
    assert handover.legacy.store.stats()['jobs'] == 0
    assert handover.legacy.store.stats()['people'] == 0


def test_restart_and_saved_legacy_flags_cannot_reactivate_old_scheduler(handover, monkeypatch):
    transfer(handover)
    monkeypatch.setenv('JEV_ATTENDANCE_SCHEDULER_ENABLED','true')
    monkeypatch.setenv('JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP','true')
    assert not handover.legacy.start_scheduler_from_environment()
    assert not handover.legacy.scheduler_status()['running']
    view = module_settings.module_view(handover.store)
    flags = [i for i in view['items'] if i['key'] in ('JEV_ATTENDANCE_SCHEDULER_ENABLED','JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP')]
    assert flags == []
    with pytest.raises(HTTPException) as error:
        module_settings.save_modules(handover.store, SettingsUpdate(expected_revision=view['revision'],values={'JEV_ATTENDANCE_SCHEDULER_ENABLED':'true'}),config_file=handover.root/'jev.env')
    assert error.value.status_code == 422


def test_backup_failure_leaves_original_owner_and_schedule(handover, monkeypatch):
    handover.legacy.start_scheduler()
    monkeypatch.setattr(handover,'_backup',Mock(side_effect=OSError('SECRET_TEST_ONLY')))
    with pytest.raises(ValueError,match='备份失败') as error:
        transfer(handover)
    assert 'SECRET_TEST_ONLY' not in str(error.value)
    assert not legacy_transferred(handover.store)
    assert handover.legacy.scheduler_status()['running']


def test_stale_revision_identity_and_pending_jobs_reject_before_backup(handover,monkeypatch):
    preview = handover.preview_handover()
    backup = Mock()
    monkeypatch.setattr(handover,'_backup',backup)
    with pytest.raises(ValueError,match='明确确认'):
        handover.transfer(preview['expected_revision'],preview['fingerprint'],False)
    with activity.work('legacy'),pytest.raises(CollectionBusy):
        transfer(handover,preview)
    with activity.work('collection'),pytest.raises(CollectionBusy):
        transfer(handover,preview)
    (handover.root/'jev.env').write_text('JEV_COLLECTION_ENGINE=sqlite\n#changed\n',encoding='utf-8')
    with pytest.raises(CollectionConflict,match='配置或身份'):
        transfer(handover,preview)
    backup.assert_not_called()


def test_final_cas_conflict_does_not_stop_original_scheduler(handover,monkeypatch):
    original = handover._backup
    def changed(snapshot):
        result=original(snapshot)
        state=handover.read();state['revision']+=1
        handover.store.put_setting(KEY,state)
        return result
    monkeypatch.setattr(handover,'_backup',changed)
    handover.legacy.start_scheduler()
    with pytest.raises(CollectionConflict):
        transfer(handover)
    assert handover.legacy.scheduler_status()['running']
    assert not legacy_transferred(handover.store)


def test_unpublished_modified_binding_and_enabled_plan_reject(handover):
    state=handover.read();task=state['tasks'][state['legacy_import']['task_id']]
    original=list(task['releases']);task['releases']=[]
    handover.store.put_setting(KEY,state)
    assert not handover.preview_handover()['can_transfer']
    task['releases']=original;task['schedule_enabled']=True
    handover.store.put_setting(KEY,state)
    assert not handover.preview_handover()['can_transfer']
    task['schedule_enabled']=False
    state['applications'][task['draft']['source']['application_ref']]['app_key']='DIFFERENT_APP'
    handover.store.put_setting(KEY,state)
    assert '不一致' in handover.preview_handover()['blockers'][0]


def test_admin_api_and_old_history_after_transfer(admin):
    app=admin.app
    store=app.state.kingdee_service.store
    values={key:spec['default'] for key,spec in MODULE_SPECS.items()}
    values.update(JEV_DINGTALK_APP_KEY='synthetic-app',JEV_DINGTALK_APP_SECRET='SECRET_TEST_ONLY')
    store.put_setting(module_settings.RECORD,{'format':1,'values':module_settings._encode(values)})
    p=admin.get('/v1/collection/legacy/preview').json()
    result=admin.post('/v1/collection/legacy/import',json={'expected_revision':p['expected_revision'],'fingerprint':p['fingerprint'],'confirm':True})
    assert result.status_code==200,result.text
    task=result.json()['item']['task_id']
    from jev_workspace.collection.resources import Resources
    resources = Resources(store)
    target_id = next(iter(resources.read()['targets']))
    resources.target_store(app.state.settings.root, target_id).initialize()
    assert admin.post(f'/v1/collection/tasks/publish?identifier={task}',json={'expected_revision':result.json()['revision']}).status_code==200
    p=admin.get('/v1/collection/legacy/handover').json()
    assert p['can_transfer'],p
    body={'expected_revision':p['expected_revision'],'fingerprint':p['fingerprint'],'confirm':True}
    anonymous=TestClient(app)
    try:
        assert anonymous.get('/v1/collection/legacy/handover').status_code==401
        assert anonymous.post('/v1/collection/legacy/handover',json=body).status_code==401
    finally:
        anonymous.close()
    csrf=admin.headers.pop('X-JEV-CSRF')
    assert admin.post('/v1/collection/legacy/handover',json=body).status_code==403
    admin.headers['X-JEV-CSRF']=csrf
    result=admin.post('/v1/collection/legacy/handover',json=body)
    assert result.status_code==200,result.text
    assert result.json()['item']['legacy_stop_confirmed']
    assert admin.get('/v1/attendance/collection-status').status_code == 404
    assert admin.get('/v1/attendance/people').status_code == 404
    assert admin.post('/v1/attendance/sync/people').status_code == 404
    assert admin.post('/v1/collection/legacy/handover',json=body).status_code==409
    scheduled=admin.post(f'/v1/collection/tasks/schedule?identifier={task}',json={'expected_revision':result.json()['revision'],'version':1,'enabled':True})
    assert scheduled.status_code==200,scheduled.text
    assert admin.post(f'/v1/collection/tasks/schedule?identifier={task}',json={'expected_revision':scheduled.json()['revision'],'version':1,'enabled':False}).status_code==200

