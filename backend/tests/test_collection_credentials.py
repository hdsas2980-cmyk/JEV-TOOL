"""Synthetic credentials only; rotation never contacts a source or target."""
from copy import deepcopy
import json
from threading import Event, Thread
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from jev_workspace.collection.activity import activity, CollectionBusy
from jev_workspace.collection.credentials import Rotation, POLICY, commit_rotation
from jev_workspace.collection.repository import CollectionConflict
from jev_workspace.collection.resources import Resources
from jev_workspace.collection.service import CollectionService, RUNS_KEY
from jev_workspace.core.kingdee.source_reader import protect_secret
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.releases.data_compatibility import collection_capabilities

OLD='Synthetic-Old-Aa1!'
NEW='Synthetic-New-Bb2!'


def body(revision=1,resource_revision=1,**patch):
    return Rotation.model_validate({'expected_revision':revision,'resource_revision':resource_revision,
        'secret':NEW,'secret_confirmation':NEW,'reason':'expired','confirm':True,**patch})


@pytest.fixture
def domain(tmp_path):
    store=KingdeeStore(tmp_path/'sqlite.db');service=CollectionService(store,tmp_path)
    yield service,service.resources
    service.close();store.close()


def seed(resources,kind='applications',identifier='app'):
    definitions={
        'applications':{'name':'app','app_key':'key','app_secret':OLD},
        'databases':{'name':'source','engine':'mssql','host':'127.0.0.1','database':'Synthetic','username':'reader','password':OLD},
        'targets':{'name':'external','engine':'mssql','host':'127.0.0.1','username':'writer','password':OLD},
        'brokers':{'name':'broker','host':'127.0.0.1','port':1883,'tls':False,'username':'collector','password':OLD}}
    resources.save_resource(resources.read()['revision'],kind,identifier,definitions[kind])
    return definitions[kind]


def task(resources):
    resources.save_resource(1,'targets','local',{'name':'local','engine':'sqlite'})
    return resources.save(2,{'name':'Synthetic task','source':{'kind':'dingtalk.attendance','application_ref':'app'},
         'execution':{'lifecycle':'finite','invocation':'schedule','interval_seconds':3600},
         'sink':{'connection_ref':'local','table':'DingDingAttendanceRecordTable'}})['item']['id']


@pytest.mark.parametrize('kind',['applications','targets','databases'])
def test_rotation_changes_only_secret_revisions_audit_no_network(domain,kind):
    service,repo=domain;seed(repo,kind)
    before=deepcopy(repo.read());result=service.rotate_credential(kind,'app',body(),'admin')
    after=repo.read();old=before[kind]['app'];new=after[kind]['app']
    assert {k:v for k,v in old.items() if k not in {'protected_secret','revision'}}=={k:v for k,v in new.items() if k not in {'protected_secret','revision','credential_revision'}}
    assert new['revision']==2 and new['credential_revision']==2
    assert protect_secret(new['protected_secret'],decrypt=True)==NEW
    assert result['item']['network_verified'] is False and not result['item']['tasks_resumed']
    assert OLD not in json.dumps(after) and NEW not in json.dumps(after)
    assert 'protected_secret' not in json.dumps(result) and NEW not in repr(body())
    view=service.credential_preview(kind,'app');assert view['history_count']==1
    assert view['history'][0]['actor']=='admin' and view['history'][0]['reason']=='expired'
    assert NEW not in json.dumps(view) and OLD not in json.dumps(view)
    assert service.runs()==[]
    assert after['credential_contract']==1
    assert 'collection_credential_rotation_v1' in collection_capabilities(json.dumps(after))
    assert Resources(repo.store).read()==after


def test_published_snapshot_watermark_session_and_schedules_unchanged(domain):
    service,repo=domain;seed(repo);identifier=task(repo);repo.publish(3,identifier)
    repo.store.put_setting('collection-database-progress-v1',{'sentinel':'unchanged'})
    repo.store.put_setting('collection-mqtt-sessions-v1',{'sentinel':'unchanged'})
    before=deepcopy(repo.read()['tasks'])
    service.rotate_credential('applications','app',body(4),'operator')
    assert repo.read()['tasks']==before
    assert repo.store.setting('collection-database-progress-v1')=={'sentinel':'unchanged'}
    assert repo.store.setting('collection-mqtt-sessions-v1')=={'sentinel':'unchanged'}
    assert not repo.read()['tasks'][identifier].get('schedule_enabled')
    with pytest.raises(ValueError,match='已发布'):
        repo.save_resource(5,'applications','app',{'name':'changed','app_key':'key','app_secret':'other'})


@pytest.mark.parametrize('change',['schedule','active','legacy','closed','import'])
def test_guards_refuse_with_no_mutation(domain,change):
    service,repo=domain;seed(repo);identifier=task(repo)
    if change=='schedule':repo._change(3,lambda s:s['tasks'][identifier].update(schedule_enabled=True))
    if change=='active':service._jobs['synthetic']={'task_id':identifier}
    if change=='legacy':service.legacy=SimpleNamespace(scheduler_status=lambda:{'running':True})
    if change=='closed':service._closed=True
    if change=='import':repo._change(3,lambda s:s.update(legacy_import={'task_id':identifier,'ownership_transferred':False}))
    before=deepcopy(repo.read())
    try:
        with pytest.raises(CollectionConflict):service.rotate_credential('applications','app',body(before['revision']),'admin')
        assert repo.read()==before
    finally:
        service._jobs.clear();service._closed=False;service.legacy=None


@pytest.mark.parametrize('status',['queued','running','cancelling'])
def test_durable_active_record_refuses_even_without_worker(domain,status):
    service,repo=domain;seed(repo);identifier=task(repo)
    repo.store.put_setting(RUNS_KEY,[{'id':'run','task_id':identifier,'status':status}])
    with pytest.raises(CollectionConflict):service.rotate_credential('applications','app',body(3),'admin')
    assert repo.read()['revision']==3


def test_interrupted_runs_need_explicit_exact_ack_not_retry_or_reset(domain):
    service,repo=domain;seed(repo);identifier=task(repo)
    runs=[{'id':'interrupted-run','task_id':identifier,'status':'interrupted'}]
    repo.store.put_setting(RUNS_KEY,runs)
    for ids in [[],['wrong']]:
        with pytest.raises(CollectionConflict,match='核对'):service.rotate_credential('applications','app',body(3,acknowledged_run_ids=ids),'admin')
    service.rotate_credential('applications','app',body(3,acknowledged_run_ids=['interrupted-run']),'admin')
    assert repo.store.setting(RUNS_KEY)==runs
    assert repo.read()['credential_audit'][0]['acknowledged_run_ids']==['interrupted-run']
    assert not service._jobs


@pytest.mark.parametrize('patch',[
    {'secret':'','secret_confirmation':''},{'secret':'  ','secret_confirmation':'  '},
    {'secret':'x\n','secret_confirmation':'x\n'},{'secret':'x','secret_confirmation':'y'},
    {'secret':'x'*2049,'secret_confirmation':'x'*2049},{'confirm':'true'},
    {'reason':'put a password in audit'},{'host':'evil'},{'username':'new'},
    {'acknowledged_run_ids':['same','same']}])
def test_input_rejects_identity_and_secret_leakage_fields(patch):
    with pytest.raises(ValidationError):body(**patch)


def test_spaces_preserved_same_secret_rejected(domain):
    service,repo=domain;seed(repo)
    value=' a synthetic password '
    service.rotate_credential('applications','app',body(secret=value,secret_confirmation=value),'admin')
    assert protect_secret(repo.read()['applications']['app']['protected_secret'],decrypt=True)==value
    before=repo.read()
    with pytest.raises(CollectionConflict,match='相同'):
        service.rotate_credential('applications','app',body(2,2,secret=value,secret_confirmation=value),'admin')
    assert repo.read()==before


def test_confirmation_cas_encrypt_fail_and_storage_cas_are_atomic(domain,monkeypatch):
    service,repo=domain;seed(repo);before=repo.read()
    with pytest.raises(ValueError,match='确认'):service.rotate_credential('applications','app',body(confirm=False),'admin')
    with pytest.raises(CollectionConflict):service.rotate_credential('applications','app',body(0),'admin')
    with pytest.raises(CollectionConflict):service.rotate_credential('applications','app',body(resource_revision=9),'admin')
    import jev_workspace.collection.credentials as module
    original=module.protect_secret
    monkeypatch.setattr(module,'protect_secret',lambda *a,**k:(_ for _ in ()).throw(RuntimeError(NEW)))
    with pytest.raises(ValueError,match='保护不可用') as exc:service.rotate_credential('applications','app',body(),'admin')
    assert NEW not in str(exc.value) and repo.read()==before
    monkeypatch.setattr(module,'protect_secret',original)
    monkeypatch.setattr(repo.store,'compare_and_put_setting',lambda *a:(_ for _ in ()).throw(ValueError('CAS')))
    with pytest.raises(CollectionConflict):service.rotate_credential('applications','app',body(),'admin')
    assert repo.read()==before


def test_maintenance_excludes_workers_and_parallel_start(domain):
    service,repo=domain;seed(repo)
    for owner in [None,'legacy','collection']:
        release=activity.reserve(owner)
        try:
            with pytest.raises(CollectionBusy):service.rotate_credential('applications','app',body(),'admin')
        finally:release()
    with pytest.raises(CollectionBusy):commit_rotation(repo,'applications','app',body(),'admin',[])
    entered=Event();release=Event();errors=[]
    def maintenance():
        with activity.maintenance():entered.set();release.wait(5)
    thread=Thread(target=maintenance);thread.start();assert entered.wait(2)
    try:
        with pytest.raises(CollectionBusy):service.start('unknown',1)
        with pytest.raises(CollectionBusy):repo.save_resource(1,'targets','local',{'name':'local','engine':'sqlite'})
    finally:release.set();thread.join(5)
    assert not thread.is_alive() and not errors


def test_audited_credentials_cannot_be_overwritten_or_id_reused(domain):
    service,repo=domain;original=seed(repo);service.rotate_credential('applications','app',body(),'admin')
    with pytest.raises(ValueError,match='独立轮换'):repo.save_resource(2,'applications','app',original)
    repo.save_resource(2,'applications','app',{'name':'renamed','app_key':'key'})
    assert repo.read()['applications']['app']['credential_revision']==2
    repo.delete_resource(3,'applications','app')
    with pytest.raises(ValueError,match='审计'):repo.save_resource(4,'applications','app',original)
    assert len(repo.read()['credential_audit'])==1


@pytest.mark.parametrize('kind,definition',[('targets',{'name':'local','engine':'sqlite'})])
def test_no_password_resources_cannot_rotate(domain,kind,definition):
    service,repo=domain;repo.save_resource(0,kind,'r',definition)
    assert not service.credential_preview(kind,'r')['can_rotate']
    with pytest.raises(CollectionConflict):service.rotate_credential(kind,'r',body(),'admin')


def test_history_pagination_and_retention_are_explicit(domain):
    service,repo=domain;seed(repo)
    def change(state):
        state['credential_contract']=1
        state['credential_audit']=[{'kind':'applications','resource_id':'app','id':str(i)} for i in range(120)]
    repo._change(1,change)
    page=service.credential_preview('applications','app');assert len(page['history'])==50 and page['history'][0]['id']=='119'
    assert page['next_offset']==50
    last=service.credential_preview('applications','app',history_offset=100)
    assert len(last['history'])==20 and last['next_offset'] is None


def test_api_jwt_csrf_revision_and_secrets_never_echo(admin):
    response=admin.put('/v1/collection/applications/item?identifier=app',json={'expected_revision':0,'definition':{'name':'app','app_key':'key','app_secret':OLD}})
    assert response.status_code==200
    url='/v1/collection/resources/credentials?kind=applications&identifier=app'
    assert admin.get(url).json()['can_rotate']
    payload={'expected_revision':1,'resource_revision':1,'secret':NEW,'secret_confirmation':NEW,'reason':'operator','confirm':True}
    response=admin.post(url.replace('/credentials?', '/credentials/rotate?'),json=payload)
    assert response.status_code==200,response.text
    assert NEW not in response.text and OLD not in response.text and 'protected_secret' not in response.text
    assert response.json()['item']['event']['actor']=='admin'
    response=admin.post(url.replace('/credentials?', '/credentials/rotate?'),json=payload|{'host':NEW})
    assert response.status_code==422 and NEW not in response.text
    assert admin.post(url.replace('/credentials?', '/credentials/rotate?'),json=payload).status_code==409
    del admin.headers['X-JEV-CSRF']
    assert admin.post(url.replace('/credentials?', '/credentials/rotate?'),json=payload).status_code==403
    assert admin.get(url+'&history_offset=-1').status_code==422


def test_api_anonymous_rejected(client):
    url='/v1/collection/resources/credentials?kind=applications&identifier=app'
    assert client.get(url).status_code==401
    assert client.post(url.replace('/credentials?', '/credentials/rotate?'),json={}).status_code==401

def test_deleted_resource_audit_remains_accessible_and_cannot_reuse_id(admin):
    url='/v1/collection/resources/credentials?kind=databases&identifier=source'
    profile={'name':'reader','engine':'mssql','host':'127.0.0.1','database':'Synthetic','username':'reader','password':OLD}
    assert admin.put('/v1/collection/databases/item?identifier=source',json={'expected_revision':0,'definition':profile}).status_code==200
    payload={'expected_revision':1,'resource_revision':1,'secret':NEW,'secret_confirmation':NEW,'reason':'revoked','confirm':True}
    assert admin.post(url.replace('/credentials?', '/credentials/rotate?'),json=payload).status_code==200
    assert admin.request('DELETE','/v1/collection/resources/item?kind=databases&identifier=source',json={'expected_revision':2}).status_code==200
    result=admin.get('/v1/collection/credential-audit?kind=databases').json()
    assert result['history_count']==1 and result['history'][0]['resource_id']=='source'
    assert result['history'][0]['reason']=='revoked'
    assert NEW not in json.dumps(result) and OLD not in json.dumps(result)
    assert admin.get(url).status_code==422
    assert admin.put('/v1/collection/databases/item?identifier=source',json={'expected_revision':3,'definition':profile}).status_code==422
    assert admin.get('/v1/collection/credential-audit?offset=-1').status_code==422
    assert admin.get('/v1/collection/credential-audit?kind=unsupported').status_code==422


def test_audit_retention_limit_does_not_silently_drop_old_events(domain):
    service,repo=domain;seed(repo)
    repo._change(1,lambda s:s.update(credential_contract=1,credential_audit=[{'kind':'applications','resource_id':'app','id':str(i)} for i in range(10000)]))
    before=repo.read()
    with pytest.raises(CollectionConflict,match='归档'):service.rotate_credential('applications','app',body(2),'admin')
    assert repo.read()==before


def test_global_audit_is_admin_only(client):
    assert client.get('/v1/collection/credential-audit').status_code==401
