"""Frozen product boundary: collect into JEV only, never deliver or export attendance."""
import inspect
from datetime import date
from pathlib import Path

import pytest

from jev_workspace.core.services.attendance import AttendanceService
from jev_workspace.settings_api import MODULE_SPECS

RETIRED=['JEV_NX_ATTENDANCE_BASE_URL','JEV_NX_ATTENDANCE_IMPORT_PATH','JEV_NX_ATTENDANCE_API_TOKEN','JEV_NX_ATTENDANCE_AUTH_HEADER','JEV_NX_ATTENDANCE_TIMEOUT_SECONDS']


@pytest.mark.parametrize('path',['people','records','sync-jobs/old','health'])
def test_retired_external_routes_not_available_even_to_admin(admin,path):
    assert admin.get('/v1/nx/attendance/'+path).status_code==404


@pytest.mark.parametrize('key',RETIRED)
def test_retired_parameters_not_shown_or_accepted(admin,key):
    view=admin.get('/v1/workspace/settings').json()
    assert all(item['key']!=key for item in view['items'])
    assert admin.put('/v1/workspace/settings',json={'expected_revision':view['revision'],'values':{key:'unused'}}).status_code==422


def test_old_values_cannot_reactivate_delivery(tmp_path,monkeypatch):
    from jev_workspace.config import Settings
    from jev_workspace.core.kingdee.storage import KingdeeStore
    from jev_workspace.module_settings import RECORD, activate_modules, migrate_modules
    path=tmp_path/'jev.env';path.write_text('JEV_NX_ATTENDANCE_BASE_URL=http://retired.invalid\n',encoding='utf-8')
    monkeypatch.setenv('JEV_NX_ATTENDANCE_BASE_URL','http://retired.invalid')
    store=KingdeeStore(tmp_path/'sqlite.db')
    try:
        migrate_modules(store,path)
        old=store.setting(RECORD);old['values']['JEV_NX_ATTENDANCE_BASE_URL']='http://old.invalid'
        store.put_setting(RECORD,old)
        _,values=activate_modules(store,Settings(root=tmp_path))
        assert not any(key.startswith('JEV_NX_ATTENDANCE_') for key in values)
        import os
        assert 'JEV_NX_ATTENDANCE_BASE_URL' not in os.environ
        assert store.setting(RECORD)==old  # no destructive rewrite of legacy database
    finally:store.close()


def test_collection_only_caches_even_with_retired_environment(monkeypatch):
    monkeypatch.setenv('JEV_NX_ATTENDANCE_BASE_URL','http://must-not-call.invalid')
    class Source:
        def fetch_people(self):return [{'ding_userid':'u1','name':'Synthetic','active':True}]
        def fetch_attendance(self,*args):return [{'ding_userid':'u1','source_record_id':'record-1','work_date':'2026-11-30'}]
    service=AttendanceService.in_memory(source=Source())
    try:
        assert service.sync_people_now()['status']=='completed'
        result=service.sync_records_now(work_date_from=date(2026,11,30),work_date_to=date(2026,11,30))
        assert result['status']=='completed'
        assert result['result']['cached']==1 and not any(k.startswith('nx_') for k in result['result'])
        assert service.store.stats()['records']==1
        assert 'nx_sink' not in inspect.signature(AttendanceService).parameters
    finally:service.close()


def test_internal_collection_keeps_admin_and_csrf(client,admin):
    assert admin.post('/v1/attendance/sync/people',headers={'X-JEV-CSRF':''}).status_code==403
    admin.post('/v1/workspace/logout')
    assert client.get('/v1/attendance/collection-status').status_code==401
    assert client.post('/v1/attendance/sync/people').status_code==401


def test_scope_allowlist_has_only_collector_ocr_gateway_settings():
    assert not any(k.startswith('JEV_NX_') for k in MODULE_SPECS)
    assert all(k.startswith(('JEV_ATTENDANCE_','JEV_DINGTALK_','JEV_OCR_','JEV_GATEWAY_')) for k in MODULE_SPECS)
    root=Path(__file__).resolve().parents[1]/'src/jev_workspace/core'
    assert not (root/'api/attendance.py').exists()
    assert not (root/'integrations/nx/attendance.py').exists()
    readme=(Path(__file__).resolve().parents[1]/'README.md').read_text(encoding='utf-8')
    assert '可能按既有配置向NX投递' not in readme and 'nx_delivery' not in readme
    assert '/v1/nx/attendance/' not in readme


def test_logs_read_core_jobs_not_record_cache(admin):
    service=admin.app.state.attendance_service
    assert service.store._job_connection is not service.store._connection
    service.store.create_job('split-db-log','people',{})
    service.store.update_job('split-db-log',status='completed',result_json={'collected':0,'cached':0})
    response=admin.get('/v1/attendance/logs')
    assert response.status_code==200,response.text
    assert any(row.get('job_id')=='split-db-log' and row['status']=='completed' for row in response.json()['items'])


@pytest.mark.parametrize('engine',['sqlite','mssql','mysql'])
def test_attendance_log_query_uses_shared_dialect(engine):
    from jev_workspace.core.attendance.storage_dml import AttendanceDmlPlan
    query=AttendanceDmlPlan(engine).recent_jobs(17)
    assert query.params==(17,)
    assert 'ORDER BY' in query.sql and 'attendance_sync_jobs' in query.sql
    assert ('FETCH NEXT' if engine=='mssql' else 'LIMIT') in query.sql
