from copy import deepcopy
import json

import pytest
from pydantic import ValidationError

from jev_workspace.collection.activity import activity, CollectionBusy
from jev_workspace.collection.checkpoints import EditorCheckpoint
from jev_workspace.collection.repository import CollectionConflict, CollectionRepository
from jev_workspace.collection.resources import Resources
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.releases.data_compatibility import collection_capabilities


def editor(**changes):
    return {'kind': 'dingtalk.attendance', 'values': {'name': 'Incomplete'}, **changes}


def definition():
    return {'name': 'Complete', 'source': {'kind': 'dingtalk.attendance', 'application_ref': 'app'},
            'sink': {'connection_ref': 'sink', 'table': 'DingDingAttendanceRecordTable'}}


@pytest.fixture
def repo(tmp_path):
    store = KingdeeStore(tmp_path/'sqlite.db')
    yield Resources(store)
    store.close()


@pytest.mark.parametrize('kind', ['dingtalk.attendance','database.reader'])
def test_source_only_checkpoint_not_task_and_survives_reopen(repo, kind):
    item = repo.save_checkpoint(0, editor(kind=kind))['item']
    assert item['status'] == 'incomplete'
    assert CollectionRepository(repo.store).read()['checkpoints'][item['id']] == item
    assert repo.read()['tasks'] == {}
    with pytest.raises(ValueError):
        repo.publish(1, item['id'])
    assert repo.read()['revision'] == 1


@pytest.mark.parametrize('values', [{'password':'secret'}, {'app_secret':'secret'}, {'sql':'SELECT 1'},
    {'access_token':'secret'}, {'topics':'wrong-source'}, {'application_ref':'bad/path'}, {'name':True},
    {'name':'x'*101}, {'user_ids':'x'*16385}])
def test_editor_rejects_secret_foreign_and_unbounded_fields(repo, values):
    with pytest.raises(ValueError):
        repo.save_checkpoint(0, editor(values=values))
    assert repo.read()['revision'] == 0


def test_malformed_nested_and_excess_bytes_rejected():
    with pytest.raises(ValidationError):
        EditorCheckpoint(**editor(kind='database.reader', columns=[{'password':'secret'}]))
    with pytest.raises(ValidationError):
        EditorCheckpoint(**editor(kind='database.reader', values={k:'汉'*16000 for k in ['table','columns','key_fields']}))
    with pytest.raises(ValidationError):
        EditorCheckpoint(**editor(task_id='task'))
    with pytest.raises(ValidationError):
        EditorCheckpoint(**editor(columns=[{}]))


def test_cas_update_delete_and_maintenance(repo):
    item=repo.save_checkpoint(0, editor())['item']
    before=repo.read()
    with pytest.raises(CollectionConflict):
        repo.save_checkpoint(0,editor(),item['id'])
    with pytest.raises(CollectionBusy), activity.maintenance():
        repo.delete_checkpoint(1,item['id'])
    assert repo.read()==before
    saved=repo.save_checkpoint(1,editor(values={'name':'updated'}),item['id'])
    assert saved['item']['revision']==2
    repo.delete_checkpoint(2,item['id'])
    assert repo.read()['checkpoints']=={}
    with pytest.raises(CollectionConflict):
        repo.save_checkpoint(3,editor(),item['id'])


def test_strict_atomic_promotion_and_no_release(repo):
    item=repo.save_checkpoint(0,editor())['item']
    with pytest.raises(ValidationError):
        repo.save(1, {'name':'no target'}, checkpoint_id=item['id'])
    assert item['id'] in repo.read()['checkpoints']
    result=repo.save(1,definition(),checkpoint_id=item['id'])
    assert result['revision']==2 and result['item']['releases']==[]
    assert result['item']['draft_revision']==1 and repo.read()['checkpoints']=={}
    with pytest.raises(CollectionConflict):
        repo.save(2,definition(),checkpoint_id=item['id'])
    assert len(repo.read()['tasks'])==1


def test_existing_task_checkpoint_never_changes_release_or_draft(repo):
    task=repo.save(0,definition())['item']
    e=editor(task_id=task['id'],base_draft_revision=1)
    cp=repo.save_checkpoint(1,e)['item']
    assert repo.read()['tasks'][task['id']]==task
    with pytest.raises(ValueError,match='不匹配'):
        repo.save(2,definition(),checkpoint_id=cp['id'])
    result=repo.save(2,definition(),task['id'],checkpoint_id=cp['id'])
    assert result['item']['draft_revision']==2
    assert result['item']['releases']==[]


@pytest.mark.parametrize('change',['save','archive'])
def test_stale_base_refuses_overwrite_preserves_checkpoint(repo, change):
    task=repo.save(0,definition())['item']
    cp=repo.save_checkpoint(1,editor(task_id=task['id'],base_draft_revision=1))['item']
    if change=='save': repo.save(2,definition(),task['id'])
    else: repo.archive(2,task['id'])
    before=deepcopy(repo.read())
    with pytest.raises(CollectionConflict,match='仍保留'):
        repo.save(3,definition(),task['id'],checkpoint_id=cp['id'])
    assert repo.read()==before


@pytest.mark.parametrize('kind,resource,field', [
    ('dingtalk.attendance','applications','application_ref'),
    ('database.reader','databases','source_ref'),('dingtalk.attendance','targets','connection_ref'),
    ('database.reader','targets','target_ref')])
def test_resource_references_include_checkpoints_only_when_not_published(repo,kind,resource,field):
    cp=repo.save_checkpoint(0,editor(kind=kind,values={field:'ref'}))['item']
    assert repo.references(repo.read(),resource,'ref')==['checkpoint:'+cp['id']]
    assert not repo.references(repo.read(),resource,'ref',published_only=True)
    with pytest.raises(ValueError,match='引用'):
        repo.delete_resource(1,resource,'ref')


def test_checkpoint_capability_blocks_old_candidates():
    state={'schema':1,'tasks':{},'checkpoints':{'c':{'editor':editor()}}}
    assert 'collection_editor_checkpoint_v1' in collection_capabilities(json.dumps(state))
    state['checkpoints']['c']['editor']['values']['password']='secret'
    with pytest.raises(ValueError):collection_capabilities(json.dumps(state))


def test_checkpoint_api_auth_csrf_cas_conversion(admin):
    body={'expected_revision':0,'editor':editor()}
    result=admin.post('/v1/collection/checkpoints',json=body)
    assert result.status_code==201,result.text
    cp=result.json()['item']
    listed=admin.get('/v1/collection/tasks').json()
    assert listed['items']==[] and listed['checkpoints']==[cp]
    assert admin.get('/v1/collection/runs').json()['items']==[]
    assert admin.post('/v1/collection/tasks/publish?identifier=' + cp['id'],json={'expected_revision':1}).status_code==422
    assert admin.put('/v1/collection/checkpoints/item?identifier='+cp['id'],json=body).status_code==409
    result=admin.post('/v1/collection/tasks',json={'expected_revision':1,'definition':definition(),'checkpoint_id':cp['id']})
    assert result.status_code==201,result.text
    assert admin.get('/v1/collection/tasks').json()['checkpoints']==[]
    del admin.headers['X-JEV-CSRF']
    assert admin.post('/v1/collection/checkpoints',json={'expected_revision':2,'editor':editor()}).status_code==403


def test_checkpoint_anonymous_denied(client):
    assert client.post('/v1/collection/checkpoints',json={'expected_revision':0,'editor':editor()}).status_code==401
    assert client.post('/v1/collection/source-contract',json={'expected_revision':0,'source':definition()['source']}).status_code==401


def test_source_contract_validation_no_network_or_storage(admin):
    source=definition()['source']
    assert admin.post('/v1/collection/source-contract',json={'expected_revision':0,'source':source,'confirm':True}).status_code==422
    assert admin.put('/v1/collection/applications/item?identifier=app',json={'expected_revision':0,'definition':{'name':'app','app_key':'key','app_secret':'synthetic'}}).status_code==200
    before=admin.get('/v1/collection/tasks').json()
    result=admin.post('/v1/collection/source-contract',json={'expected_revision':1,'source':source,'confirm':True})
    assert result.status_code==200,result.text
    assert result.json()['validated'] and not result.json()['network_used'] and not result.json()['persisted']
    assert result.json()['basis']=='fixed_protocol' and result.json()['source_confirmation']
    assert admin.get('/v1/collection/tasks').json()==before
    assert admin.post('/v1/collection/source-contract',json={'expected_revision':0,'source':source,'confirm':True}).status_code==409
    assert admin.post('/v1/collection/source-contract',json={'expected_revision':1,'source':source|{'people_scope':'selected'}}).status_code==422

def test_checkpoint_limit_and_immutable_source_identity(repo):
    first=repo.save_checkpoint(0,editor())['item']
    with pytest.raises(ValueError,match='身份'):
        repo.save_checkpoint(1,editor(kind='database.reader'),first['id'])
    state=repo.read()
    state['checkpoints']={str(i):deepcopy(first) for i in range(200)}
    repo.store.put_setting('collection-workspace-v1',state)
    with pytest.raises(ValueError,match='上限200'):
        repo.save_checkpoint(1,editor())
    assert repo.read()['revision']==1


def test_missing_or_changed_checkpoint_cannot_consume_other_task(repo):
    cp=repo.save_checkpoint(0,editor(kind='database.reader'))['item']
    with pytest.raises(ValueError,match='不匹配'):
        repo.save(1,definition(),checkpoint_id=cp['id'])
    assert repo.read()['tasks']=={} and cp['id'] in repo.read()['checkpoints']
