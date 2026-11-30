"""Collection completes only after the designated durable sink commits."""
from datetime import date
from pathlib import Path
import json
import time
import pytest
from fastapi import HTTPException

from jev_workspace.collection_store import CollectionStore, CollectionError, COLUMNS, create_sql
from jev_workspace.collection_management import dispatch, namespace
from jev_workspace.core.attendance.storage import AttendanceStore
from jev_workspace.core.services.attendance import AttendanceService
from jev_workspace.settings_api import configuration_view, SettingsUpdate, save_configuration
from jev_workspace.runtime import service_guard

class Source:
    def fetch_people(self):return [{"ding_userid":"u1","active":True}]
    def fetch_attendance(self,*args):
        return [{"ding_userid":"u1","source_record_id":"101","work_date":"2026-11-30","check_time":1796000000000,
                 "payload":{"id":101,"recordId":1001,"userId":"u1","workDate":1795968000000,"userCheckTime":1796000000000,"checkType":"OnDuty"}}]

def make_service(tmp_path):
    store=AttendanceStore(tmp_path/"cache.db",job_path=tmp_path/"sqlite.db")
    sink=CollectionStore(tmp_path,{})
    sink.initialize()
    return AttendanceService(store,source=Source(),record_sink=sink)

def test_manual_collection_writes_independent_table_and_jobs(tmp_path):
    service=make_service(tmp_path)
    try:
        assert service.sync_people_now()["status"]=="completed"
        for _ in range(2):
            job=service.sync_records_now(work_date_from=date(2026,11,30),work_date_to=date(2026,11,30))
            assert job["status"]=="completed" and job["result"]["stored"]==1
        assert service.record_sink.status()["rows"]==1
        assert service.store.stats()["records"]==1
        assert service.store._connection is not service.store._job_connection
    finally:service.close()

def test_scheduled_collection_uses_same_durable_sink(tmp_path):
    service=make_service(tmp_path)
    try:
        service.sync_people_now()
        service.start_scheduler(run_on_startup=True,people_interval_seconds=86400,records_interval_seconds=3600)
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            job=service.store.latest_job("records")
            if job and job["status"]=="completed":break
            time.sleep(.05)
        assert job and job["status"]=="completed"
        assert service.record_sink.status()["rows"]==1
    finally:service.close()

def test_sink_failure_never_reports_collection_completed_or_falls_back(tmp_path,monkeypatch):
    service=make_service(tmp_path)
    try:
        service.sync_people_now()
        def fail(*args):raise CollectionError("采集目标写入失败，本批事务已回滚。")
        monkeypatch.setattr(service.record_sink,"write_records",fail)
        job=service.sync_records_now(work_date_from=date(2026,11,30),work_date_to=date(2026,11,30))
        assert job["status"]=="failed" and job["error_code"]=="CollectionError"
        assert service.store.stats()["records"]==0
    finally:service.close()

def test_cache_migration_is_idempotent_and_source_remains(tmp_path):
    service=make_service(tmp_path)
    try:
        service.store.upsert_records(Source().fetch_attendance())
        for _ in range(2):
            report=service.record_sink.migrate_cache(service.store,"dingtalk:synthetic")
            assert report["migrated"]==1 and report["source_retained"] and report["rows"]==1
        assert service.store.stats()["records"]==1
    finally:service.close()

def test_integer_and_string_source_ids_have_same_record_key(tmp_path):
    sink=CollectionStore(tmp_path,{})
    raw=Source().fetch_attendance()[0]["payload"]
    sink.write_records([{"payload":raw},{"payload":raw|{"id":"101"}}],"test")
    assert sink.status()["rows"]==1

def test_initialization_requires_confirmation_and_stopped_service(tmp_path):
    path=tmp_path/"jev.env";path.write_text("JEV_CONFIG_VERSION=2\n")
    request={"expected_revision":configuration_view(path,desktop=True)["revision"],"values":{"JEV_COLLECTION_ENGINE":"sqlite"}}
    with pytest.raises(CollectionError):dispatch(tmp_path,"collection-initialize",request)
    guard=service_guard(tmp_path);assert guard.acquire()
    try:
        with pytest.raises(CollectionError):dispatch(tmp_path,"collection-initialize",request|{"confirm":True})
    finally:guard.release()
    assert not (tmp_path/"JEV_SC.db").exists()
    assert dispatch(tmp_path,"collection-test",request)["connected"]
    assert not (tmp_path/"JEV_SC.db").exists()
    assert dispatch(tmp_path,"collection-initialize",request|{"confirm":True})["ready"]
    assert path.read_text()=="JEV_CONFIG_VERSION=2\n"

def test_configuration_save_verifies_schema_and_does_not_silently_initialize(tmp_path):
    path=tmp_path/"jev.env";path.write_text("JEV_CONFIG_VERSION=2\n")
    request=SettingsUpdate(expected_revision=configuration_view(path,desktop=True)["revision"],values={"JEV_COLLECTION_ENGINE":"sqlite"})
    before=path.read_bytes()
    with pytest.raises(CollectionError):save_configuration(path,request,desktop=True)
    assert path.read_bytes()==before
    CollectionStore(tmp_path,{}).initialize()
    save_configuration(path,request,desktop=True)
    assert 'JEV_COLLECTION_ENGINE="sqlite"' in path.read_text()

def test_stale_or_unrelated_collection_parameters_are_rejected(tmp_path):
    path=tmp_path/"jev.env";path.write_text("JEV_CONFIG_VERSION=2\n")
    revision=configuration_view(path,desktop=True)["revision"]
    with pytest.raises(CollectionError):dispatch(tmp_path,"collection-test",{"expected_revision":revision,"values":{"JEV_HOST":"127.0.0.1"}})
    with pytest.raises(HTTPException):dispatch(tmp_path,"collection-test",{"expected_revision":"0"*64,"values":{}})

@pytest.mark.parametrize("engine",["mssql","mysql","sqlite"])
def test_default_contract_and_schema_are_explicit(engine,tmp_path):
    sink=CollectionStore(tmp_path,{"JEV_COLLECTION_ENGINE":engine})
    assert "JEV_SC" in sink.target and "DingDingAttendanceRecordTable" in sink.target
    if engine=="mysql":assert ".dbo." not in sink.target
    if engine=="mssql":assert sink.target=="JEV_SC.dbo.DingDingAttendanceRecordTable"
    ddl=create_sql(engine)
    for name in COLUMNS:assert name in ddl
    assert "PRIMARY KEY" in ddl

def test_durable_sqlite_collection_is_backed_up_even_without_cache(tmp_path):
    from jev_workspace import data_management as data
    data.migrate(tmp_path)
    CollectionStore(tmp_path,{}).initialize()
    result=data.backup(tmp_path,include_cache=False)
    assert data.verify_backup(tmp_path,result["id"])["verified"]
    manifest=json.loads((Path(result["path"])/"manifest.json").read_text(encoding="utf-8"))
    names={row["path"] for row in manifest["files"]}
    assert "JEV_SC.db" in names and "cache.db" not in names

def test_gui_menus_and_secret_handling_contract():
    root=Path(__file__).parents[2]
    xaml=(root/"launcher/Jev.Launcher/MainWindow.xaml").read_text(encoding="utf-8")
    assert all(('Content="'+label+'"') in xaml for label in ("服务状态", "系统设置", "数据管理", "采集存储"))
    assert 'Content="账户与部署"' not in xaml and 'Content="接口参数"' not in xaml
    code=(root/"launcher/Jev.Launcher/MainWindow.AccountCollection.cs").read_text(encoding="utf-8")
    for text in ["auth-reset","collection-test","collection-initialize","collection-status","collection-migrate","HasPendingAccount","NewPasswordEditor"]:assert text in code
    client=(root/"launcher/Jev.Launcher/LauncherClient.cs").read_text(encoding="utf-8")
    assert "CreateNoWindow=true" in client and "RedirectStandardInput=payload!=null" in client

@pytest.mark.parametrize('field,value',[('ENGINE','mysql'),('HOST','new-host'),('PORT','14334'),('USERNAME','new-user')])
def test_collection_rebind_does_not_reuse_password(tmp_path,field,value):
    from jev_workspace.settings_api import validate_configuration
    path=tmp_path/'jev.env'
    path.write_text('JEV_COLLECTION_ENGINE=mssql\nJEV_COLLECTION_HOST=old\nJEV_COLLECTION_PORT=14333\nJEV_COLLECTION_USERNAME=reader\nJEV_COLLECTION_PASSWORD=existing-secret\n')
    request=SettingsUpdate(expected_revision=configuration_view(path,desktop=True)['revision'],values={'JEV_COLLECTION_'+field:value,'JEV_COLLECTION_PASSWORD':''})
    with pytest.raises(HTTPException) as caught:validate_configuration(path,request,desktop=True)
    assert caught.value.status_code==422
    request.values['JEV_COLLECTION_PASSWORD']='fresh-password'
    assert validate_configuration(path,request,desktop=True)[3]['JEV_COLLECTION_PASSWORD']=='fresh-password'


@pytest.mark.parametrize('defect',['short','nullable','narrow_payload'])
@pytest.mark.parametrize('engine',['mssql','mysql'])
def test_existing_external_schema_must_not_truncate_records(tmp_path,monkeypatch,engine,defect):
    from jev_workspace.collection_store import NUMBER_FIELDS
    sink=CollectionStore(tmp_path,{'JEV_COLLECTION_ENGINE':engine})
    fields={}
    for name in COLUMNS:
        fields[name]={'type':'bigint' if name in NUMBER_FIELDS else 'nvarchar' if engine=='mssql' else 'longtext' if name=='payloadJson' else 'varchar',
                      'primary':name=='recordKey','nullable':name not in {'recordKey','sourceNamespace','userId','collectedAt','updatedAt','payloadJson'},
                      'length':-1 if engine=='mssql' and name=='payloadJson' else 4294967295 if name=='payloadJson' else 255}
    monkeypatch.setattr(sink,'table_columns',lambda db:fields)
    sink.verify_schema(None)
    if defect=='short':fields['userId']['length']=10
    elif defect=='nullable':fields['userId']['nullable']=True
    else:fields['payloadJson'].update(type='nvarchar' if engine=='mssql' else 'varchar',length=100)
    with pytest.raises(CollectionError):sink.verify_schema(None)


def test_collection_backup_failure_never_reports_full_success(tmp_path,monkeypatch):
    from jev_workspace import data_management as data
    (tmp_path/'jev.env').write_text('JEV_COLLECTION_ENGINE=mssql\n')
    core={'id':'core-saved','path':str(tmp_path/'backups/core-saved')}
    monkeypatch.setattr(data,'_backup',lambda *args,**kwargs:core)
    def fail(*args,**kwargs):raise RuntimeError('driver secret must not leak')
    monkeypatch.setattr(data,'_external_backup',fail)
    with pytest.raises(data.DataError,match='核心库备份已保存') as caught:data.backup(tmp_path)
    assert 'driver secret' not in str(caught.value)


def test_external_collection_backup_is_reported_separately(tmp_path,monkeypatch):
    from jev_workspace import data_management as data
    (tmp_path/'jev.env').write_text('JEV_COLLECTION_ENGINE=mysql\nJEV_COLLECTION_HOST=server\n')
    monkeypatch.setattr(data,'_backup',lambda *args,**kwargs:{'id':'core'})
    calls=[]
    def native(root,config,reason):calls.append((config,reason));return {'id':'collection'}
    monkeypatch.setattr(data,'_external_backup',native)
    result=data.backup(tmp_path)
    assert result['id']=='core' and result['collection_backup']['id']=='collection'
    assert calls[0][0]['JEV_STORAGE_DATABASE']=='JEV_SC' and calls[0][0]['JEV_STORAGE_ENGINE']=='mysql'


def test_stop_waits_for_inflight_collection_before_closing_storage(tmp_path):
    from threading import Event, Thread
    service=make_service(tmp_path);entered=Event();release=Event();closed=Event()
    def collect():entered.set();release.wait(5);service.sync_records_now(work_date_from=date(2026,11,30),work_date_to=date(2026,11,30))
    service.sync_people_now()
    service._executor.submit(collect)
    assert entered.wait(1)
    thread=Thread(target=lambda:(service.close(),closed.set()));thread.start()
    try:
        assert not closed.wait(.1)
    finally:
        release.set();thread.join(5)
    assert closed.is_set() and service.record_sink.status()['rows']==1


def test_old_program_cannot_open_jwt_or_collection_data(tmp_path,monkeypatch):
    from jev_workspace.releases.controller import ReleaseController
    from jev_workspace.releases.store import ReleaseError
    controller=ReleaseController(tmp_path/'versions');root=tmp_path/'data';root.mkdir()
    monkeypatch.setattr(controller,'data',lambda profile:root)
    (root/'.auth').mkdir();(root/'.auth/identity.json').write_text('{}')
    with pytest.raises(ReleaseError,match='JWT'):controller.validate_data_compatibility({}, {})
    (root/'JEV_SC.db').touch()
    with pytest.raises(ReleaseError,match='采集'):controller.validate_data_compatibility({}, {'capabilities':['username_password_jwt_v1']})
    controller.validate_data_compatibility({}, {'capabilities':['username_password_jwt_v1','dingtalk_collection_store_v1']})

def test_password_visibility_does_not_erase_the_reset_input():
    code=(Path(__file__).parents[2]/'launcher/Jev.Launcher/MainWindow.AccountCollection.cs').read_text(encoding='utf-8')
    assert 'box.Password=visible.Text;visible.Visibility=Visibility.Collapsed;visible.Clear();' in code
    assert 'pair.Visible.Visibility=Visibility.Collapsed;pair.Visible.Clear();' in code
    assert 'visible.Clear();visible.Visibility=Visibility.Collapsed;' not in code


def test_immediate_jobs_are_ordered_by_creation_not_random_uuid(tmp_path):
    from datetime import datetime
    store=AttendanceStore(tmp_path/'cache.db',job_path=tmp_path/'sqlite.db')
    try:
        first=store.create_job('zz-older','records',{})
        second=store.create_job('aa-newer','records',{})
        assert datetime.fromisoformat(second['created_at']) > datetime.fromisoformat(first['created_at'])
        assert store.latest_job('records')['job_id']=='aa-newer'
        assert [row['job_id'] for row in store.recent_jobs()]==['aa-newer','zz-older']
    finally:store.close()
