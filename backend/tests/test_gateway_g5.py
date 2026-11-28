"""G5 isolated contracts; SQLServer assertions use a fake adapter, never a live DB."""
import asyncio
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
from test_gateway import gateway, endpoint, online, credential
from jev_workspace.gateway.models import Parameter
from jev_workspace.gateway.sql import GatewayError, parameter_values
from jev_workspace.gateway.storage import GatewayStore
from jev_workspace.gateway.host import GatewayHost


@pytest.mark.parametrize('value', ['2024-02-29','2000-02-29','0001-01-01','9999-12-31'])
def test_typed_date_valid(value):
    p = Parameter(name='d',type='date',default=value)
    assert parameter_values([p.model_dump()],{},('d',)) == {'d':date.fromisoformat(value)}


@pytest.mark.parametrize('value', ['2023-02-29','1900-02-29','0000-01-01','2026-13-01','2026-11-31','2026-1-01',
    '20261125','2026-11-25T00:00:00Z',' 2026-11-25','２０２６-11-25',20261125,True,''])
def test_date_invalid_not_stringified(value):
    with pytest.raises(GatewayError):
        parameter_values([{'name':'d','type':'date'}],{'d':value},('d',))
    with pytest.raises(ValidationError):
        Parameter(name='d',type='date',default=value)


def test_date_null_differs_from_missing():
    spec = {'name':'d','type':'date','required':False,'default':'2026-11-25'}
    assert parameter_values([spec],{},('d',))['d']==date(2026,11,25)
    assert parameter_values([spec],{'d':None},('d',))['d'] is None
    with pytest.raises(GatewayError):
        parameter_values([dict(spec,required=True)],{'d':None},('d',))


def test_actual_sqlite_date_http_and_default(gateway):
    online(gateway,endpoint(gateway,private=False,sql='SELECT :d AS day',parameters=[{'name':'d','type':'date','default':'2024-02-29'}]))
    for params, expected in [({},'2024-02-29'),({'d':'2026-11-25'},'2026-11-25')]:
        r=gateway.get('/g/acceptance/warehouses',params=params)
        assert r.status_code==200,r.text
        assert r.json()['rows']==[{'day':expected}]
        assert r.headers['X-JEV-Trace']==r.json()['trace_id']
    assert gateway.get('/g/acceptance/warehouses?d=2023-02-29').status_code==422


def test_sqlserver_adapter_receives_native_date(gateway,monkeypatch):
    runner=gateway.app.state.gateway_host.service().runner
    cursor=Mock(); cursor.description=[('day',)]; cursor.fetchone.side_effect=[{'day':date(2024,2,29)},None]
    db=Mock(); db.cursor.return_value=cursor
    @contextmanager
    def connect(*args):
        yield db
    monkeypatch.setattr(runner,'connect',connect)
    result=runner.execute({'driver':'sqlserver'},{'sql':'SELECT :d AS day','mode':'query','parameters':[{'name':'d','type':'date'}]}, {'d':'2024-02-29'})
    cursor.execute.assert_called_once_with('SELECT %s AS day',(date(2024,2,29),))
    assert result['rows']==[{'day':'2024-02-29'}]


def form_endpoint(gateway,**changes):
    return online(gateway,endpoint(gateway,method='POST',request_format='form',private=False,sql='SELECT :s AS s, :n AS n, :b AS b, :d AS d',parameters=[
        {'name':'s','type':'string'}, {'name':'n','type':'integer'}, {'name':'b','type':'boolean'}, {'name':'d','type':'date','default':'2024-02-29'}],**changes))


def test_form_roundtrip_encoding_zero_false_blank_defaults(gateway):
    form_endpoint(gateway)
    for text in ['中文 + % &=','']:
        r=gateway.post('/g/acceptance/warehouses',data={'s':text,'n':'0','b':'false'})
        assert r.status_code==200,r.text
        assert r.json()['rows']==[{'s':text,'n':0,'b':0,'d':'2024-02-29'}]
    assert gateway.post('/g/acceptance/warehouses',json={'s':'a','n':0,'b':False}).status_code==415
    assert gateway.post('/g/acceptance/warehouses?extra=1',data={'s':'a','n':0,'b':False}).status_code==422


@pytest.mark.parametrize('body,status', [
    (b's=a&s=b&n=0&b=false',422),(b's=%GG&n=0&b=false',422),(b's=%FF&n=0&b=false',422),
    (b'=value',422),(b's',422),(b's=ok&n=0&b=false&d=',422),
    ('&'.join('v'+str(i)+'=x' for i in range(51)).encode(),422), (b's='+b'x'*512001,413)],ids=['duplicate','bad-percent','bad-utf8','empty-key','missing-equals','empty-date','too-many','body-limit'])
def test_form_strict_errors_and_one_audit(gateway,body,status):
    form_endpoint(gateway)
    r=gateway.post('/g/acceptance/warehouses',content=body,headers={'Content-Type':'application/x-www-form-urlencoded'})
    assert r.status_code==status,r.text
    logs=gateway.get('/v1/gateway/logs',params={'scope':'http'}).json()
    assert logs['total']==1
    assert logs['items'][0]['trace_id']==r.headers['X-JEV-Trace']
    assert logs['items'][0]['status']==status


def test_content_type_contract_and_empty_form(gateway):
    online(gateway,endpoint(gateway,private=False,method='POST',sql='SELECT 1 AS value',parameters=[]))
    assert gateway.post('/g/acceptance/warehouses',content='',headers={'Content-Type':'application/x-www-form-urlencoded'}).status_code==415
    assert gateway.post('/g/acceptance/warehouses',content='{}',headers={'Content-Type':'application/json; charset=gbk'}).status_code==415
    assert gateway.post('/g/acceptance/warehouses',content='{}',headers=[('Content-Type','application/json'),('Content-Type','text/plain')]).status_code==422
    assert gateway.post('/g/acceptance/warehouses',content='{}',headers={'Content-Type':'multipart/form-data'}).status_code==415
    assert gateway.post('/g/acceptance/warehouses',content='{"x":1,"x":2}',headers={'Content-Type':'application/json'}).status_code==422
    item=gateway.get('/v1/gateway/workspace').json()['endpoints'][0]
    clean={k:v for k,v in item.items() if k not in {'id','updated_at','enabled','source_version'}}
    updated=gateway.put('/v1/gateway/config/endpoints/'+item['id'],json=clean|{'request_format':'form'})
    assert updated.status_code==200,updated.text
    online(gateway,updated.json())
    assert gateway.post('/g/acceptance/warehouses',content='',headers={'Content-Type':'application/x-www-form-urlencoded'}).status_code==200


def test_audit_peer_ip_auth_rejection_and_slot_saturation(gateway):
    online(gateway,endpoint(gateway))
    app=credential(gateway)
    auth={'Authorization':'Bearer '+app['credential'],'X-Forwarded-For':'203.0.113.2','Forwarded':'for=203.0.113.3'}
    # Custom test transport peer, no user-controlled header is trusted.
    peer=TestClient(gateway.app,client=('192.0.2.9',1234))
    try:
        r=peer.get('/g/acceptance/warehouses?active=1',headers=auth)
        assert r.status_code==200
        assert peer.get('/g/acceptance/warehouses?active=1').status_code==401
        host=gateway.app.state.gateway_host
        for _ in range(4): assert host._slots.acquire(False)
        try:
            rejected=peer.get('/g/acceptance/warehouses?active=1',headers=auth)
            assert rejected.status_code==429
        finally:
            for _ in range(4): host._slots.release()
        logs=host.service().store.query_logs(scope='http')
        assert logs['total']==3
        assert len({x['trace_id'] for x in logs['items']})==3
        assert {x['client_ip'] for x in logs['items']}=={'192.0.2.9'}
        assert logs['rankings']['ips'][0]['total']==3
        assert logs['rankings']['apps']==[{'key':app['id'],'total':1,'avg_duration_ms':logs['items'][-1]['duration_ms']}]
        assert app['credential'] not in json.dumps(logs)
    finally:
        peer.close()


def test_rankings_filters_ties_unknown_ip_and_empty(tmp_path):
    store=GatewayStore(tmp_path/'logs.db')
    for path,caller,duration,ip,scope,status in [('a','app-b',40,'192.0.2.1','http',200),('a','app-b',20,'192.0.2.1','http',200),('b','app-a',90,'192.0.2.2','http',422),('c','unverified',1,'','http',401),('debug','admin-preview',1000,'','preview',200)]:
        store.log(path,caller,status,duration,1,path+caller+str(duration),'ok',client_ip=ip,scope=scope)
    data=store.query_logs(scope='http')
    assert data['total']==4 and data['unknown_ip_records']==1
    assert [x['key'] for x in data['rankings']['apps']]==['app-b','app-a']
    assert [x['key'] for x in data['rankings']['apis']]==['a','b','c']
    assert [x['key'] for x in data['rankings']['duration']]==['b','a','c']
    assert data['rankings']['ips'][0]=={'key':'192.0.2.1','total':2,'avg_duration_ms':30.0}
    exact=store.query_logs(scope='http',status='success',caller='app-b',client_ip='192.0.2.1',query='a')
    assert exact['total']==2 and all(len(x)==1 for x in exact['rankings'].values())
    empty=store.query_logs(client_ip="' OR 1=1 --")
    assert empty['total']==0 and all(not x for x in empty['rankings'].values())


def test_old_schema_migrates_and_old_writer_still_works(tmp_path):
    path=tmp_path/'logs.db'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE gateway_logs(id INTEGER PRIMARY KEY AUTOINCREMENT,created_at TEXT NOT NULL,endpoint TEXT NOT NULL,caller TEXT NOT NULL,status INTEGER NOT NULL,duration_ms INTEGER NOT NULL,row_count INTEGER NOT NULL,trace_id TEXT NOT NULL,code TEXT NOT NULL)')
        db.execute("INSERT INTO gateway_logs(created_at,endpoint,caller,status,duration_ms,row_count,trace_id,code) VALUES('2026-11-25T01:00:00+00:00','old','app',200,1,1,'old','ok')")
    store=GatewayStore(path)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO gateway_logs(created_at,endpoint,caller,status,duration_ms,row_count,trace_id,code) VALUES('2026-11-25T02:00:00+00:00','old2','app',200,1,1,'old2','ok')")
    data=store.query_logs(scope='legacy')
    assert data['total']==2 and data['unknown_ip_records']==2
    assert data['rankings']['ips']==[]
    assert GatewayStore(path).query_logs()['total']==2


def test_late_worker_never_relabels_http_timeout_as_success(tmp_path):
    store=GatewayStore(tmp_path/'logs.db')
    store.log_http(dict(endpoint='slow',caller='app',status=504,duration_ms=12000,trace_id='trace',code='gateway_timeout',client_ip='127.0.0.1',method='POST'))
    store.log('slow','app',200,14000,3,'trace','ok',scope='http',execution_status=200,execution_duration_ms=14000,merge_trace=True)
    row=store.query_logs()['items'][0]
    assert row['status']==504 and row['code']=='gateway_timeout' and row['duration_ms']==12000
    assert row['execution_status']==200 and row['execution_duration_ms']==14000 and row['row_count']==3
    assert store.query_logs()['total']==1


def test_audit_failure_and_bounded_queue_visible():
    host=GatewayHost(SimpleNamespace(gateway_enabled=True))
    host._service=SimpleNamespace(store=SimpleNamespace(log_http=Mock(side_effect=sqlite3.OperationalError('locked'))))
    try:
        asyncio.run(host.record_http({}))
        assert host.audit_metrics()=={'pending':0,'failed':1,'dropped':0,'delayed':0}
        for _ in range(64): assert host._audit_slots.acquire(False)
        asyncio.run(host.record_http({}))
        assert host.audit_metrics()['dropped']==1 and host.audit_metrics()['pending']==0
        for _ in range(64): host._audit_slots.release()
    finally:
        host.close()


def test_audit_delay_worker_eventually_drains():
    host=GatewayHost(SimpleNamespace(gateway_enabled=True)); release=threading.Event()
    host._service=SimpleNamespace(store=SimpleNamespace(log_http=lambda _:release.wait(3)))
    try:
        asyncio.run(host.record_http({}))
        assert host.audit_metrics()['delayed']==1 and host.audit_metrics()['pending']==1
    finally:
        release.set(); host._audit_executor.shutdown(wait=True); host.close()
    assert host.audit_metrics()['pending']==0


def test_http_timeout_correlates_real_late_execution(gateway,monkeypatch):
    import time
    online(gateway,endpoint(gateway,private=False))
    host=gateway.app.state.gateway_host; service=host.service()
    release=threading.Event(); finished=threading.Event(); original=service.runner.execute
    def slow(*args):
        release.wait(3)
        try: return original(*args)
        finally: finished.set()
    monkeypatch.setattr(service.runner,'execute',slow)
    original_run=host.run
    async def short(action,timeout=12):return await original_run(action,timeout=.02)
    monkeypatch.setattr(host,'run',short)
    try:
        response=gateway.get('/g/acceptance/warehouses?active=1')
        assert response.status_code==504,response.text
        trace=response.headers['X-JEV-Trace']
    finally:release.set()
    assert finished.wait(3)
    for _ in range(100):
        rows=service.store.query_logs(query=trace)['items']
        if rows and rows[0]['execution_status'] is not None:break
        time.sleep(.01)
    assert len(rows)==1 and rows[0]['status']==504 and rows[0]['execution_status']==200 and rows[0]['row_count']==1
