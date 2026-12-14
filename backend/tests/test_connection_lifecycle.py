"""Connection CRUD is explicit, reference-aware, versioned and non-business-writing."""
from copy import deepcopy

import pytest

from jev_workspace import connection_management as connections


@pytest.fixture(params=['source', 'target'])
def saved(admin, request):
    kind=request.param
    config=({'id':'crud-source','name':'Source','server':'db.invalid','port':1433,'database':'OldDB','username':'reader'} if kind=='source' else
            {'id':'crud-target','name':'Target','system':'kingdee','base_url':'http://target.invalid/K3Cloud','account_id':'account-a','username':'user'})
    path='/v1/integration/'+('sources' if kind=='source' else 'targets')+'/'+config['id']
    response=admin.put(path,json={'config':config,'password':'Synthetic-only!'})
    assert response.status_code==200,response.text
    return kind,path,response.json()


def edit(saved):
    kind,_path,value=saved
    changed=deepcopy(value)
    changed.update({'server':'new.invalid','port':1544,'database':'NewDB'} if kind=='source' else
                   {'base_url':'http://new.invalid/K3Cloud','account_id':'account-b'})
    return {'config':changed,'password':'NewSynthetic-only!','expected_revision':value['connection_revision'],'confirm_rebind':True}


def test_identity_update_requires_revision_password_and_confirmation(admin,saved):
    _,path,value=saved;payload=edit(saved)
    for changes,status in [({'confirm_rebind':False},409),({'expected_revision':None},409),({'password':''},422)]:
        response=admin.put(path,json=payload|changes);assert response.status_code==status,response.text
        assert admin.get(path).json()==value
    response=admin.put(path,json=payload);assert response.status_code==200,response.text
    assert response.json()['connection_revision']!=value['connection_revision']
    assert 'password_encrypted' not in response.text
    assert admin.put(path,json=payload).status_code==409


def test_delete_unused_is_archived_and_stale_version_rejected(admin,saved):
    _kind,path,value=saved
    assert admin.get(path+'/usage').json()['can_delete'] is True
    assert admin.delete(path,params={'expected_revision':'0'*64}).status_code==409
    response=admin.delete(path,params={'expected_revision':value['connection_revision']})
    assert response.status_code==200,response.text
    assert response.json()['history_preserved'] and response.json()['target_written'] is False
    assert admin.get(path).status_code==404
    archived=admin.app.state.kingdee_service.store.settings('integration-deleted-connection:')
    assert len(archived)==1 and archived[0]['config']['id']==value['id']
    assert admin.delete(path,params={'expected_revision':value['connection_revision']}).status_code==404


def test_both_published_and_draft_references_block_deletion(admin,saved):
    kind,path,value=saved;store=admin.app.state.kingdee_service.store
    key='source_id' if kind=='source' else 'target_profile_id'
    for part in ('published','draft'):
        item={'id':'refs','name':'Referenced task','enabled':False,'version':1}
        if part=='published':item[key]=value['id']
        else:item['_release']={'published':False,'draft':{key:value['id']}}
        store.put_setting('integration-config:refs',item)
        usage=admin.get(path+'/usage').json()
        assert usage['references'][0]['name']=='Referenced task'
        assert not usage['can_delete'] and usage['can_rebind']
        response=admin.delete(path,params={'expected_revision':value['connection_revision']})
        assert response.status_code==409 and 'Referenced task' in response.text


def test_active_tasks_block_rebind_disabled_tasks_remain_unchanged(admin,saved):
    kind,path,value=saved;store=admin.app.state.kingdee_service.store
    task={'id':'active','name':'Enabled task','enabled':True,'version':9,'source_id':value['id'] if kind=='source' else 'other','target_profile_id':value['id'] if kind=='target' else 'other'}
    store.put_setting('integration-config:active',task)
    assert admin.put(path,json=edit(saved)).status_code==409
    task['enabled']=False;store.put_setting('integration-config:active',task)
    response=admin.put(path,json=edit(saved));assert response.status_code==200,response.text
    assert store.setting('integration-config:active')==task


def test_metadata_edit_keeps_binding_and_rejects_lost_update(admin,saved):
    _,path,value=saved
    response=admin.put(path,json={'config':value|{'name':'Renamed'},'expected_revision':value['connection_revision']})
    assert response.status_code==200 and response.json()['password_saved']
    assert admin.put(path,json={'config':value,'expected_revision':value['connection_revision']}).status_code==409


def test_delete_requires_admin_and_csrf(admin,client,saved):
    _,path,value=saved;query={'expected_revision':value['connection_revision']}
    assert admin.delete(path,params=query,headers={'X-JEV-CSRF':''}).status_code==403
    admin.post('/v1/workspace/logout')
    assert client.delete(path,params=query).status_code==401


@pytest.mark.parametrize("status", ["failed", "unknown", "sending"])
def test_old_target_command_does_not_lock_connection_after_task_deleted(monkeypatch, status):
    from test_delivery_trigger_regression import configured_service
    service,_target=configured_service(monkeypatch)
    try:
        result=service.trigger_task('task-po',selector={'record_id':'-7'})
        command=result['command_id'];service.store.update(command,status=status)
        service.store.put_setting('integration-target:target',{'id':'target','base_url':'http://test.invalid/K3Cloud','account_id':'acct'})
        service.store.delete_setting('integration-config:task-po')
        usage=connections.usage(service,'target','target')
        assert usage['can_delete'] and usage['can_rebind']
        assert connections.delete(service,'target','target',usage['connection_revision'])['deleted']
        assert service.store.get(command)['status']==status
    finally:service.close()


def test_source_connection_saves_nx_token_sync_configuration_without_returning_token(admin):
    config = {'id':'nx-sync-source','name':'NX','server':'db.invalid','port':1433,'database':'NX','username':'writer',
              'nx_token_sync':{'enabled':True,'schema':'dbo','table':'JU_VER','token_field':'access_token','expires_field':'expires_in',
                               'key_field':'FId','key_value':'1','refresh_interval_hours':12}}
    response=admin.put('/v1/integration/sources/nx-sync-source',json={'config':config,'password':'Synthetic-only!'})
    assert response.status_code==200,response.text
    assert response.json()['nx_token_sync']==config['nx_token_sync']
    status=admin.get('/v1/integration/sources/nx-sync-source/nx-token-sync')
    assert status.status_code==200 and status.json()['enabled'] is True
    assert 'access_token' not in status.text and 'Synthetic-only!' not in response.text


def test_source_connection_rejects_nx_sync_without_unique_row(admin):
    config = {'id':'nx-sync-invalid','name':'NX','server':'db.invalid','port':1433,'database':'NX','username':'writer',
              'nx_token_sync':{'enabled':True,'table':'JU_VER','token_field':'access_token','refresh_interval_hours':12}}
    response=admin.put('/v1/integration/sources/nx-sync-invalid',json={'config':config,'password':'Synthetic-only!'})
    assert response.status_code==400 and '唯一定位' in response.text
