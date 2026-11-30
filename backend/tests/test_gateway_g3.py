"""G3 contracts: real isolated HTTP/SQLite; no external business connection."""
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError
from jev_workspace.gateway.models import Parameter
from jev_workspace.gateway.storage import GatewayStore
from test_gateway import gateway, source, endpoint, online  # noqa: F401


@pytest.mark.parametrize(('kind','value'), [('integer',0),('number',0.25),('boolean',False),('string',''),('string','  ')])
def test_default_persists_and_missing_http_uses_it(gateway,kind,value):
    item=endpoint(gateway, sql='SELECT :value AS value', private=False, parameters=[{'name':'value','type':kind,'default':value}])
    assert item['parameters'][0]['default']==value
    online(gateway,item)
    result=gateway.get('/g/acceptance/warehouses')
    assert result.status_code==200,result.text
    actual=result.json()['rows'][0]['value']
    assert actual==(str(value) if kind=='number' else value)
    saved=gateway.get('/v1/gateway/workspace').json()['endpoints'][0]
    assert saved['parameters'][0]['default']==value


@pytest.mark.parametrize(('kind','value'), [('integer',False),('integer',1.5),('integer','2'),('integer',2**63),('integer',2**53),('number',True),('number',float('inf')),('string',4),('boolean','false'),('boolean',0)])
def test_default_type_and_range_strict(kind,value):
    with pytest.raises(ValidationError):Parameter(name='x',type=kind,default=value)


def test_explicit_null_does_not_trigger_default(gateway):
    item=endpoint(gateway,method='POST',sql='SELECT :value AS value',private=False,parameters=[{'name':'value','type':'integer','default':0}])
    online(gateway,item)
    assert gateway.post('/g/acceptance/warehouses',json={}).json()['rows']==[{'value':0}]
    assert gateway.post('/g/acceptance/warehouses',json={'value':None}).status_code==422


def import_body(gateway):
    src=source(gateway)
    return {'payload':{'format':'jev-gateway-v1','endpoints':[{'name':'跨环境导入','path':'import/one','source_id':'foreign-source','group_id':'foreign-group','sql':'SELECT :active AS active','parameters':[{'name':'active','type':'integer','default':0}]}]},'source_map':{'foreign-source':src['id']},'group_map':{'foreign-group':'default'}}


def test_preflight_no_write_commit_offline(gateway):
    body=import_body(gateway)
    before=gateway.get('/v1/gateway/workspace').json()['endpoints']
    preview=gateway.post('/v1/gateway/import/preview',json=body).json()
    assert preview['valid']
    assert gateway.get('/v1/gateway/workspace').json()['endpoints']==before
    assert gateway.post('/v1/gateway/import/commit',json=body).status_code==409
    result=gateway.post('/v1/gateway/import/commit',json=body|{'preview_token':preview['preview_token']})
    assert result.status_code==200,result.text
    assert result.json()['imported']==1
    stored=gateway.get('/v1/gateway/workspace').json()['endpoints'][0]
    assert not stored['enabled'] and stored['source_id']==body['source_map']['foreign-source']
    assert gateway.get('/g/import/one').status_code==404
    assert gateway.post('/v1/gateway/import/commit',json=body|{'preview_token':preview['preview_token']}).status_code==409


def test_mapping_errors_and_atomic_conflicts(gateway):
    body=import_body(gateway)
    assert gateway.post('/v1/gateway/import/preview',json=body|{'source_map':{}}).status_code==422
    body['payload']['endpoints'].append(body['payload']['endpoints'][0]|{'name':'重复'})
    preview=gateway.post('/v1/gateway/import/preview',json=body).json()
    assert not preview['valid'] and preview['items'][1]['errors']
    assert gateway.post('/v1/gateway/import/commit',json=body|{'preview_token':preview['preview_token']}).status_code==409
    assert not gateway.get('/v1/gateway/workspace').json()['endpoints']


def test_mapping_stale_source_and_unknown_source(gateway):
    body=import_body(gateway)
    preview=gateway.post('/v1/gateway/import/preview',json=body).json()
    src=gateway.get('/v1/gateway/workspace').json()['sources'][0]
    assert gateway.put('/v1/gateway/config/sources/'+src['id'],json={'name':'已改名','driver':'sqlite','database':'acceptance.db','version':src['version']}).status_code==200
    assert gateway.post('/v1/gateway/import/commit',json=body|{'preview_token':preview['preview_token']}).status_code==409
    body['source_map']['foreign-source']='not-current'
    assert not gateway.post('/v1/gateway/import/preview',json=body).json()['valid']


def test_import_rejects_secrets_and_requires_admin_csrf(gateway):
    body=import_body(gateway)
    bad=json.loads(json.dumps(body));bad['payload']['password']='do-not-import'
    assert gateway.post('/v1/gateway/import/preview',json=bad).status_code==422
    gateway.headers.pop('Authorization')
    gateway.headers.pop('X-JEV-CSRF')
    assert gateway.post('/v1/gateway/import/preview',json=body).status_code==403
    gateway.cookies.clear()
    assert gateway.post('/v1/gateway/import/commit',json=body).status_code==401
    assert gateway.get('/v1/gateway/logs').status_code==401


def test_log_store_full_retention_filters_and_aggregate(tmp_path):
    store=GatewayStore(tmp_path/'logs.db')
    with store.connection() as db:
        db.executemany('INSERT INTO gateway_logs(created_at,endpoint,caller,status,duration_ms,row_count,trace_id,code) VALUES(?,?,?,?,?,?,?,?)',[
            (f'2026-11-25T0{i%3}:00:00+00:00','match_under' if i==0 else 'path/item','caller-a' if i%2 else 'caller-b',200 if i%2 else 422,10,1,str(i),'ok') for i in range(250)])
        db.commit()
    all_logs=store.query_logs(page=2,size=20)
    assert all_logs['total']==250 and len(all_logs['items'])==20 and all_logs['pages']==13
    assert all_logs['summary']['success']==125 and all_logs['summary']['client']==125
    assert sum(x['total'] for x in all_logs['buckets'])==250
    assert store.query_logs(query='/g/match_under')['total']==1  # older than latest200
    assert store.query_logs(query='%')['total']==0
    assert store.query_logs(query="' OR 1=1 --")['total']==0
    assert store.query_logs(caller="' OR 1=1 --")['total']==0
    assert store.query_logs(status='success',caller='caller-a')['total']==125
    assert store.query_logs(start='2026-11-25T01:00:00+00:00',end='2026-11-25T01:00:00+00:00')['total']==83
    assert store.query_logs(page=999)['page']==13
    empty=store.query_logs(query='no-such')
    assert empty['summary']['avg_duration_ms'] is None and empty['buckets']==[] and empty['page']==1
    with store.connection() as db:
        assert {'gateway_logs_time','gateway_logs_status_time','gateway_logs_caller_time'}.issubset({r[1] for r in db.execute("PRAGMA index_list('gateway_logs')")})


def test_log_retention_remains_2000(tmp_path):
    store=GatewayStore(tmp_path/'logs.db')
    with store.connection() as db:
        db.executemany('INSERT INTO gateway_logs(created_at,endpoint,caller,status,duration_ms,row_count,trace_id,code) VALUES(?,?,?,?,?,?,?,?)',[('2026-11-25T00:00:00+00:00','path','admin-preview',200,1,1,str(i),'ok') for i in range(2010)]);db.commit()
    store.log('new','anonymous',200,0,0,'last','ok')
    assert store.query_logs()['retention']['count']==2000


@pytest.mark.parametrize('params',[{'page':0},{'size':101},{'status':'all'},{'start':'2026-11-25T10:00:00'},{'start':'2026-11-26T00:00:00Z','end':'2026-11-25T00:00:00Z'}])
def test_logs_reject_bad_query(gateway,params):
    assert gateway.get('/v1/gateway/logs',params=params).status_code==422


def test_logs_http_page_and_timezone(gateway):
    item=online(gateway,endpoint(gateway,private=False))
    for _ in range(24):assert gateway.get('/g/'+item['path'],params={'active':1}).status_code==200
    r=gateway.get('/v1/gateway/logs',params={'page':2,'start':'2026-11-25T00:00:00+08:00'}).json()
    assert r['timezone']=='UTC' and r['total']==24 and len(r['items'])==4
    assert r['summary']['success']==24


def snapshot_module():
    path=Path(__file__).parents[1]/'packaging/gateway_snapshot.py'
    spec=importlib.util.spec_from_file_location('gateway_snapshot',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def test_packaging_snapshot_preserves_gateway_and_never_sandbox(tmp_path):
    store=GatewayStore(tmp_path/'old/gateway.sqlite3')
    store.save('sources',{'name':'SQLServer','driver':'sqlserver','password_encrypted':'opaque'})
    store.save('apps',{'name':'app','secret_digest':'digest'})
    (tmp_path/'old/sandbox').mkdir();(tmp_path/'old/sandbox/fixture.db').touch()
    result=snapshot_module().snapshot_gateway(store.path,tmp_path/'new/gateway.sqlite3')
    new=GatewayStore(tmp_path/'new/gateway.sqlite3')
    assert result['preserved'] and new.list('sources')==store.list('sources') and new.list('apps')==store.list('apps')
    assert not (tmp_path/'new/sandbox').exists()
    with pytest.raises(FileExistsError):snapshot_module().snapshot_gateway(store.path,new.path)


def test_packaging_refuses_development_gateway_snapshot(tmp_path):
    store=GatewayStore(tmp_path/'old.db');store.save('sources',{'driver':'sqlite'})
    target=tmp_path/'new/gateway.sqlite3'
    with pytest.raises(ValueError,match='SQLite'):snapshot_module().snapshot_gateway(store.path,target)
    assert not target.exists()
