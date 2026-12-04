"""Database source management authentication and safe progress operations."""
from copy import deepcopy

import pytest
from test_collection_database_job import Reader, definition

from jev_workspace.collection.catalog import CATALOG
from jev_workspace.collection.resources import Resources


def test_database_management_requires_login_and_csrf(client,admin):
    from fastapi.testclient import TestClient
    anonymous=TestClient(admin.app)
    try:
        for method,url,body in [('GET','/v1/collection/databases/tables?identifier=source',None),('GET','/v1/collection/tasks/progress?identifier=missing',None),('POST','/v1/collection/tasks/progress/reset?identifier=missing',{'expected_revision':0,'progress_revision':0,'confirm':True})]:
            response=anonymous.request(method,url,json=body)
            assert response.status_code==401
    finally:
        anonymous.close()
    token=admin.headers.pop('X-JEV-CSRF')
    try:
        assert admin.post('/v1/collection/tasks/progress/reset?identifier=x',json={'expected_revision':0,'progress_revision':0,'confirm':True}).status_code==403
    finally:
        admin.headers['X-JEV-CSRF']=token


@pytest.fixture
def db_task(admin,monkeypatch):
    monkeypatch.setitem(next(item for item in CATALOG if item["id"] == "database.reader"),'can_publish',True)
    monkeypatch.setattr(Resources,'database_reader',lambda *_, **kw:Reader())
    # Exercise repository, publication, storage and progress, not network in this unit fixture.
    service=admin.app.state.collection_service
    original=service._preflight
    def preflight(d,identifier='preflight', *, state=None):
        if d.source.kind!='database.reader':
            return original(d,identifier,state=state)
        sink=service.resources.record_store(service.root,d.sink.connection_ref,d.sink.table_schema)
        sink.ready()
        return Reader(),sink
    monkeypatch.setattr(service,'_preflight',preflight)
    r=admin.put('/v1/collection/databases/item?identifier=source',json={'expected_revision':0,'definition':{'name':'source','engine':'mssql','host':'127.0.0.1','database':'Test','username':'reader','password':'SYNTHETIC_ONLY'}})
    assert r.status_code==200 and 'SYNTHETIC_ONLY' not in r.text
    assert admin.put('/v1/collection/targets/item?identifier=target',json={'expected_revision':1,'definition':{'name':'local','engine':'sqlite'}}).status_code==200
    d=definition().model_dump(mode='json');d['execution']={'lifecycle':'finite','invocation':'schedule','interval_seconds':600}
    r=admin.post('/v1/collection/tasks',json={'expected_revision':2,'definition':d})
    assert r.status_code==201,r.text
    identifier=r.json()['item']['id']
    service.resources.record_store(service.root,'target',d['sink']['table_schema']).initialize()
    assert admin.post(f'/v1/collection/tasks/publish?identifier={identifier}',json={'expected_revision':3}).status_code==200
    return admin,service,identifier,d


def test_reset_rejects_enabled_schedule_and_running_task(db_task):
    admin,service,identifier,_=db_task
    service.set_schedule(4,identifier,1,True)
    body={'expected_revision':5,'progress_revision':0,'confirm':True}
    response=admin.post(f'/v1/collection/tasks/progress/reset?identifier={identifier}',json=body)
    assert response.status_code==409 and '计划' in response.text
    service.set_schedule(5,identifier,1,False)
    service._jobs['synthetic']={'task_id':identifier}
    try:
        response=admin.post(f'/v1/collection/tasks/progress/reset?identifier={identifier}',json=body | {'expected_revision':6})
        assert response.status_code==409
    finally:
        service._jobs.pop('synthetic')


def test_published_database_rebinding_requires_new_task_and_reference_survives_draft(db_task):
    admin,service,identifier,d=db_task
    changed=deepcopy(d);changed['source']['batch_size']=3
    r=admin.put(f'/v1/collection/tasks/item?identifier={identifier}',json={'expected_revision':4,'definition':changed})
    assert r.status_code==200
    r=admin.post(f'/v1/collection/tasks/publish?identifier={identifier}',json={'expected_revision':5})
    assert r.status_code==422 and '复制' in r.text
    assert len(service.resources.read()['tasks'][identifier]['releases'])==1
    r=admin.request('DELETE','/v1/collection/resources/item?kind=databases&identifier=source',json={'expected_revision':5})
    assert r.status_code==422 and '引用' in r.text
