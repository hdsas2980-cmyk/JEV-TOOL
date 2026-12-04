"""Receipt maintenance never resets the durable public idempotency record."""
from copy import deepcopy

import pytest
from fastapi import HTTPException
from test_collection_public_runs import ADMIN, REQUEST, prepare
from test_collection_service import setup  # noqa: F401 - actual isolated store fixture

from jev_workspace.collection import receipt_management as maintenance
from jev_workspace.collection.public_runs import PREFIX
from jev_workspace.collection.repository import CollectionConflict
from jev_workspace.collection.service import CollectionService
from jev_workspace.security import Session


def receipt(store, n, status='completed'):
    run_id=f'{n:032x}'
    value={'schema_version':1,'actor':{'username':'admin','role':'admin'},'task_id':'task', 'version':1,
           'run':{'id':run_id,'task_id':'task','version':1,'status':status,'result':{'collected':1,'stored':1}}}
    store.put_setting(PREFIX+run_id,value)
    return run_id,value


def test_bounded_pagination_and_exact_lookup_never_reads_entire_settings(admin, monkeypatch):
    service=admin.app.state.collection_service
    for n in range(1,54):receipt(service.store,n)
    service.store.put_setting('unrelated',{'password':'DO_NOT_RETURN'})
    monkeypatch.setattr(service.store,'settings',lambda *a:pytest.fail('Unbounded history scan'))
    first=maintenance.page(service,ADMIN)
    assert len(first['items'])==50 and first['next_after']==f'{50:032x}'
    second=maintenance.page(service,ADMIN,after=first['next_after'])
    assert len(second['items'])==3 and second['next_after'] is None
    assert len({r['run']['id'] for r in first['items']+second['items']})==53
    assert 'DO_NOT_RETURN' not in str(first)
    assert maintenance.page(service,ADMIN,run_id=f'{13:032x}')['items'][0]['run']['id']==f'{13:032x}'
    with pytest.raises(ValueError):maintenance.page(service,ADMIN,after=f'{1:032x}',run_id=f'{1:032x}')
    with pytest.raises(HTTPException) as missing:maintenance.detail(service,ADMIN,'f'*32)
    assert missing.value.status_code==404


def test_archive_replay_and_result_survive_restart_and_no_history_is_deleted(setup):  # noqa: F811 - fixture binding
    service,_,task,root=prepare(setup)
    first=service.start_public(task,1,REQUEST,actor=ADMIN);service._pool.shutdown(wait=True)
    run_id=first['run']['id'];before=maintenance.detail(service,ADMIN,run_id)
    original_public=service.public_run(run_id,actor=ADMIN)
    assert before['can_archive']
    result=maintenance.archive(service,ADMIN,run_id,before['fingerprint'],confirm=True,note='  已核对结果  ')
    assert not result['history_deleted'] and not result['new_dispatch_started']
    assert result['archive']['note']=='已核对结果' and result['run']==before['run']
    assert result['archive']['actor']=='admin' and not result['can_archive']
    service.close();reopened=CollectionService(service.store,root)
    try:
        replay=reopened.start_public(task,1,REQUEST,actor=ADMIN)
        assert replay['replayed'] and replay['run']==original_public
        assert maintenance.detail(reopened,ADMIN,run_id)['archive']==result['archive']
        assert not reopened._jobs
    finally:reopened.close()


def test_stale_active_and_unreviewed_interrupted_receipts_cannot_archive(admin):
    service=admin.app.state.collection_service
    run_id,value=receipt(service.store,1,'reserved')
    before=maintenance.detail(service,ADMIN,run_id)
    assert before['target_review_required'] and before['run']['status']=='interrupted'
    with pytest.raises(ValueError,match='核对目标'):maintenance.archive(service,ADMIN,run_id,before['fingerprint'],confirm=True,note='review')
    service._jobs[run_id]={'task_id':'task'}
    try:
        with pytest.raises(CollectionConflict):maintenance.archive(service,ADMIN,run_id,before['fingerprint'],confirm=True,note='review',target_reviewed=True)
    finally:service._jobs.pop(run_id)
    changed=deepcopy(value);changed['run']['message']='updated';service.store.put_setting(PREFIX+run_id,changed)
    with pytest.raises(CollectionConflict,match='变化'):maintenance.archive(service,ADMIN,run_id,before['fingerprint'],confirm=True,note='review',target_reviewed=True)
    before=maintenance.detail(service,ADMIN,run_id)
    result=maintenance.archive(service,ADMIN,run_id,before['fingerprint'],confirm=True,note='目标已核对',target_reviewed=True)
    assert result['run']['status']=='interrupted' and result['archive']['target_reviewed']
    assert service.store.setting(PREFIX+run_id)['run']['status']=='reserved'  # never falsify a terminal outcome
    with pytest.raises(CollectionConflict):maintenance.archive(service,ADMIN,run_id,result['fingerprint'],confirm=True,note='again',target_reviewed=True)


@pytest.mark.parametrize('confirm,note',[(False,'review'),(True,''),(True,'   '),(True,'x'*201)])
def test_archive_requires_explicit_confirmation_and_bounded_note(admin,confirm,note):
    service=admin.app.state.collection_service;run_id,_=receipt(service.store,1)
    before=maintenance.detail(service,ADMIN,run_id)
    with pytest.raises(ValueError):maintenance.archive(service,ADMIN,run_id,before['fingerprint'],confirm=confirm,note=note)
    assert service.store.setting(PREFIX+run_id).get('archive') is None


def test_api_login_csrf_and_admin_only_maintenance(client,admin):
    from fastapi.testclient import TestClient

    from jev_workspace.collection.principals import Principals
    service=admin.app.state.collection_service;run_id,_=receipt(service.store,1)
    url='/v1/collection/public-receipts/item?run_id='+run_id
    anonymous=TestClient(admin.app)
    try:assert anonymous.get(url).status_code==401
    finally:anonymous.close()
    found=admin.get(url);assert found.status_code==200
    body={'fingerprint':found.json()['fingerprint'],'confirm':True,'note':'checked'}
    csrf=admin.headers.pop('X-JEV-CSRF')
    try:assert admin.post(url.replace('/item?', '/archive?'),json=body).status_code==403
    finally:admin.headers['X-JEV-CSRF']=csrf
    principals=Principals(service.store)
    principals.save(0,'operator',{'name':'operator','enabled':True,'password':'TestAa123!','password_confirmation':'TestAa123!','grants':[]},ADMIN,create=True)
    admin.app.state.auth.collection_accounts=lambda:principals
    token,_=admin.app.state.auth.login('collection:operator','TestAa123!','operator')
    headers={'Authorization':'Bearer '+token}
    for path in ['/v1/collection/public-receipts',url]:assert admin.get(path,headers=headers).status_code==403
    assert admin.post(url.replace('/item?', '/archive?'),headers=headers,json=body).status_code==403
    assert admin.post(url.replace('/item?', '/archive?'),json=body).status_code==200
    assert admin.get('/v1/collection/public-receipts?run_id='+run_id).json()['items'][0]['archive']['note']=='checked'


def test_helper_role_boundary_and_compare_and_swap_race(admin,monkeypatch):
    service=admin.app.state.collection_service;run_id,_=receipt(service.store,1)
    for actor in [None,Session('',0,'collection:operator','collection'),Session('',0,'gateway:app','gateway')]:
        with pytest.raises(HTTPException):maintenance.page(service,actor)
        with pytest.raises(HTTPException):maintenance.detail(service,actor,run_id)
        with pytest.raises(HTTPException):maintenance.archive(service,actor,run_id,'0'*64,confirm=True,note='checked')
    before=maintenance.detail(service,ADMIN,run_id)
    def concurrent(*a):raise ValueError('changed')
    monkeypatch.setattr(service.store,'compare_and_put_setting',concurrent)
    with pytest.raises(CollectionConflict,match='未提交'):maintenance.archive(service,ADMIN,run_id,before['fingerprint'],confirm=True,note='checked')
    assert not service.store.setting(PREFIX+run_id).get('archive')


def test_corrupted_receipt_is_not_partially_returned_or_archived(admin):
    service=admin.app.state.collection_service
    service.store.put_setting(PREFIX+'0'*32,{'run':None})
    assert admin.get('/v1/collection/public-receipts').status_code==422
    assert admin.get('/v1/collection/public-receipts/item?run_id='+'0'*32).status_code==422


def test_settings_page_validates_boundaries_and_gateway_shutdown_does_not_block_management(admin):
    service=admin.app.state.collection_service
    for args in [('', '', 51), (PREFIX, 'foreign', 51), (PREFIX, '', 0), (PREFIX, '', True), (PREFIX, '', 201)]:
        with pytest.raises(ValueError):service.store.settings_page(args[0],after=args[1],limit=args[2])
    receipt(service.store,1)
    assert admin.get('/v1/gateway/status').json()['enabled'] is False
    assert admin.get('/v1/collection/public-receipts').status_code==200
