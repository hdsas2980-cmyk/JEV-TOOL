"""All gateway tests use an isolated real SQLite database, never business sources."""
import asyncio
import json
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jev_workspace.app import create_app
from jev_workspace.config import Settings
from jev_workspace.gateway.host import GatewayHost
from jev_workspace.gateway.sql import GatewayError, compile_endpoint_sql, compile_sql
from conftest import PASSWORD


@pytest.fixture
def gateway(tmp_path):
    sandbox = tmp_path / 'gateway' / 'sandbox'
    sandbox.mkdir(parents=True)
    with sqlite3.connect(sandbox / 'acceptance.db') as db:
        db.executescript("CREATE TABLE warehouses(id INTEGER PRIMARY KEY,name TEXT,active INTEGER); INSERT INTO warehouses VALUES(1,'验收仓库',1),(2,'停用仓库',0);")
    settings = Settings(root=tmp_path, host='127.0.0.1', deployment_profile='development', gateway_enabled=True, gateway_allow_writes=True)
    app = create_app(settings)
    with TestClient(app) as client:
        login = client.post('/v1/workspace/login', json={"username": "admin", 'password': PASSWORD})
        client.headers['X-JEV-CSRF'] = login.json()['csrf_token']
        client.headers['Authorization'] = 'Bearer '+login.json()['access_token']
        yield client


def source(client, **changes):
    response = client.post('/v1/gateway/config/sources', json={'name': '隔离验证库', 'driver': 'sqlite', 'database': 'acceptance.db', 'allow_writes': True} | changes)
    assert response.status_code == 200, response.text
    return response.json()


def endpoint(client, **changes):
    s = source(client)
    payload = {'name': '仓库查询', 'path': 'acceptance/warehouses', 'source_id': s['id'], 'sql': 'SELECT id,name FROM warehouses WHERE active=:active ORDER BY id',
        'parameters': [{'name': 'active', 'type': 'integer'}]}
    response = client.post('/v1/gateway/config/endpoints', json=payload | changes)
    assert response.status_code == 200, response.text
    return response.json()


def online(client, item):
    response = client.post(f'/v1/gateway/endpoints/{item["id"]}/state', json={'enabled': True, 'version': item['version']})
    assert response.status_code == 200, response.text
    return response.json()


def credential(client, groups=None):
    response = client.post('/v1/gateway/config/apps', json={'password':PASSWORD+'1', 'name': '隔离调用方', 'groups': ['default'] if groups is None else groups})
    assert response.status_code == 200, response.text
    item=response.json()
    token=client.post('/v1/auth/login',json={'username':item['username'],'password':PASSWORD+'1'}).json()['access_token']
    return item|{'credential':token}


def test_actual_query_authorization_and_logging(gateway):
    item = endpoint(gateway)
    assert gateway.get('/g/acceptance/warehouses', params={'active': 1}).status_code == 404
    item = online(gateway, item)
    assert gateway.get('/g/acceptance/warehouses', params={'active': 1},headers={'Authorization':''}).status_code == 401
    app = credential(gateway)
    auth = {'Authorization': 'Bearer ' + app['credential']}
    result = gateway.get('/g/acceptance/warehouses', params={'active': 1}, headers=auth)
    assert result.status_code == 200, result.text
    assert result.json()['rows'] == [{'id': 1, 'name': '验收仓库'}]
    assert gateway.get('/g/acceptance/warehouses', params={'active': "1 OR 1=1"}, headers=auth).status_code == 422
    assert gateway.get('/g/acceptance/warehouses?active=1&active=0', headers=auth).status_code == 422
    assert gateway.get('/g/acceptance/warehouses', params={'active': 1,'sql': 'DROP TABLE warehouses'}, headers=auth).status_code == 422
    logs = gateway.get('/v1/gateway/logs').json()['items']
    assert any(x['status'] == 200 and x['row_count'] == 1 for x in logs)
    assert app['credential'] not in json.dumps(logs)
    assert 'SELECT' not in json.dumps(logs)
    assert 'credential' not in gateway.get('/v1/gateway/workspace').text


def test_admin_separate_from_machine_credentials(gateway):
    app = credential(gateway)
    gateway.cookies.clear()
    assert gateway.get('/v1/gateway/workspace', headers={'Authorization': 'Bearer '+app['credential']}).status_code == 403


def test_group_permissions_rotation_and_revocation(gateway):
    online(gateway, endpoint(gateway))
    app = credential(gateway, [])
    auth = {'Authorization': 'Bearer '+app['credential']}
    assert gateway.get('/g/acceptance/warehouses?active=1', headers=auth).status_code == 403
    updated = gateway.put('/v1/gateway/config/apps/'+app['id'], json={'name': app['name'], 'groups': ['default'], 'version': app['version']}).json()
    assert gateway.get('/g/acceptance/warehouses?active=1', headers=auth).status_code == 200
    rotated = gateway.post('/v1/gateway/apps/'+app['id']+'/rotate', json={'version':updated['version'],'password':'NewGatewayPassword1!','confirmation':'NewGatewayPassword1!'}).json()
    assert gateway.get('/g/acceptance/warehouses?active=1', headers=auth).status_code == 401
    new_token=gateway.post('/v1/auth/login',json={'username':rotated['username'],'password':'NewGatewayPassword1!'}).json()['access_token']
    auth = {'Authorization':'Bearer '+new_token}
    assert gateway.get('/g/acceptance/warehouses?active=1', headers=auth).status_code == 200
    gateway.put('/v1/gateway/config/apps/'+app['id'], json={'name': app['name'], 'groups': ['default'], 'enabled': False,'version':rotated['version']})
    assert gateway.get('/g/acceptance/warehouses?active=1', headers=auth).status_code == 401


def test_preview_does_not_publish_and_edit_takes_offline(gateway):
    item = endpoint(gateway)
    fields = {k:v for k,v in item.items() if k not in {'id','updated_at','enabled','source_version'}}
    preview = gateway.post('/v1/gateway/sql/execute', json={'endpoint': fields, 'values': {'active': 1}})
    assert preview.status_code == 200, preview.text
    assert gateway.get('/g/acceptance/warehouses?active=1').status_code == 404
    item = online(gateway, item)
    fields['version'] = item['version']
    response = gateway.put('/v1/gateway/config/endpoints/'+item['id'], json=fields)
    assert response.status_code == 200 and not response.json()['enabled']
    assert gateway.put('/v1/gateway/config/endpoints/'+item['id'], json=fields).status_code == 409
    assert gateway.get('/g/acceptance/warehouses?active=1').status_code == 404


def test_source_catalog_connection_and_references(gateway):
    item = endpoint(gateway)
    sid = item['source_id']
    assert gateway.post('/v1/gateway/sources/'+sid+'/test').json()['connected']
    assert gateway.get('/v1/gateway/sources/'+sid+'/catalog').json()['items'][0]['name'] == 'warehouses'
    assert gateway.get('/v1/gateway/sources/'+sid+'/catalog?table=warehouses').json()['items'][0]['name'] == 'id'
    assert gateway.delete('/v1/gateway/config/sources/'+sid+'?version=1').status_code == 409
    assert gateway.post('/v1/gateway/config/sources',json={'name':'escape','driver':'sqlite','database':'../sqlite.db'}).status_code == 400


def test_write_transaction_confirmation_and_rollback(gateway):
    item = endpoint(gateway, mode='command', method='POST', sql='UPDATE warehouses SET active=:active WHERE id=2; UPDATE warehouses SET active=:active WHERE id=1;', max_rows=1)
    fields = {k:v for k,v in item.items() if k not in {'id','updated_at','enabled','source_version'}}
    assert gateway.post('/v1/gateway/sql/execute', json={'endpoint':fields,'values':{'active':1}}).status_code == 409
    response = gateway.post('/v1/gateway/sql/execute', json={'endpoint':fields,'values':{'active':1},'confirm_write':True})
    assert response.status_code == 409
    dbfile = gateway.app.state.settings.root / 'gateway/sandbox/acceptance.db'
    with sqlite3.connect(dbfile) as db:
        assert db.execute('SELECT active FROM warehouses WHERE id=2').fetchone()[0] == 0
    fields['max_rows'] = 10
    response = gateway.post('/v1/gateway/sql/execute', json={'endpoint':fields,'values':{'active':1},'confirm_write':True})
    assert response.json()['affected_rows'] == 2
    with sqlite3.connect(dbfile) as db:
        assert db.execute('SELECT active FROM warehouses WHERE id=2').fetchone()[0] == 1


def test_import_export_is_atomic_and_secret_free(gateway):
    item = endpoint(gateway)
    export = gateway.get('/v1/gateway/export').json()
    assert 'password' not in json.dumps(export) and 'credential' not in json.dumps(export)
    assert gateway.post('/v1/gateway/import',json=export).status_code == 409
    export['endpoints'][0]['path'] = 'acceptance/imported'
    assert gateway.post('/v1/gateway/import',json=export).json()['imported'] == 1
    assert gateway.get('/g/acceptance/imported?active=1').status_code == 404
    export['endpoints'][0]['path'] = 'acceptance/batch1'
    export['endpoints'].append(export['endpoints'][0] | {'path':'acceptance/batch2','source_id':'missing'})
    assert gateway.post('/v1/gateway/import',json=export).status_code == 404
    assert not any(x['path']=='acceptance/batch1' for x in gateway.get('/v1/gateway/workspace').json()['endpoints'])


@pytest.mark.parametrize('sql', ['DELETE FROM warehouses','SELECT * INTO x FROM warehouses','SELECT 1; SELECT 2','PRAGMA database_list','SELECT load_extension(:x)','EXEC proc','SELECT * FROM OPENROWSET(x)','SELECT :x; DROP TABLE warehouses'])
def test_query_rejects_unsafe_sql(sql):
    with pytest.raises(GatewayError):
        compile_sql(sql)


def test_sql_parameters_ignore_literals_comments_and_repeated_binding():
    plan = compile_sql("SELECT ':not_param' AS label, :id AS a, :id AS b -- :comment\n")
    assert plan.names == ('id',)
    assert plan.statement_names == (('id','id'),)
    assert plan.statements[0].count('?') == 2


def test_module_off_and_corrupt_database_do_not_break_core(client, tmp_path):
    assert client.get('/v1/workspace/status').json()['ready']
    assert client.get('/g/anything').status_code == 503
    root = tmp_path/'broken'
    (root/'gateway').mkdir(parents=True)
    (root/'gateway/gateway.sqlite3').write_text('not a database')
    (root/'jev.env').write_text('JEV_ADMIN_PASSWORD='+PASSWORD+'\n',encoding='utf-8')
    app = create_app(Settings(root=root,gateway_enabled=True))
    with TestClient(app) as c:
        login = c.post('/v1/workspace/login',json={"username": "admin", 'password':PASSWORD})
        c.headers['X-JEV-CSRF']=login.json()['csrf_token']
        assert c.get('/v1/gateway/workspace').status_code == 503
        assert c.get('/v1/workspace/status').json()['ready']
        assert c.get('/v1/integration/tasks').status_code == 200


def test_failed_gateway_import_does_not_break_core(tmp_path, monkeypatch):
    import jev_workspace.gateway.api as gateway_api
    def fail(*args):
        raise RuntimeError('isolated module failure')
    monkeypatch.setattr(gateway_api,'install',fail)
    with TestClient(create_app(Settings(root=tmp_path))) as c:
        assert c.get('/g/foo').status_code == 503
        assert c.get('/v1/workspace/status').json()['ready']


def test_executor_timeout_retains_actual_worker_quota(tmp_path):
    async def exercise():
        host = GatewayHost(Settings(root=tmp_path,gateway_enabled=True))
        try:
            host.service = lambda: None
            async def blocked():
                with pytest.raises(GatewayError) as error:
                    await host.run(lambda _: time.sleep(.25), timeout=.01)
                assert error.value.status == 504
            await asyncio.gather(*(blocked() for _ in range(4)))
            with pytest.raises(GatewayError) as busy:
                await host.run(lambda _: None)
            assert busy.value.status == 429
            await asyncio.sleep(.3)
            assert await host.run(lambda _: 'available') == 'available'
        finally:
            host.close()
    asyncio.run(exercise())


def test_large_body_and_private_messages(gateway):
    assert gateway.post('/v1/gateway/sql/parse',content='x'*512001,headers={'Content-Type':'application/json'}).status_code == 413
    assert gateway.post('/v1/gateway/config/apps',json={'name':'x','password':'short'}).status_code == 422
    assert 'short' not in gateway.post('/v1/gateway/config/apps',json={'name':'x','password':'short'}).text

def test_case_expression_and_fail_closed_comments():
    plan = compile_sql("SELECT CASE WHEN :active=1 THEN 'yes' ELSE 'no' END AS result")
    assert plan.names == ('active',)
    for text in ["SELECT 1 /* unfinished", "SELECT /* nested /* comment */ */ 1", "SELECT 'unterminated"]:
        with pytest.raises(GatewayError):
            compile_sql(text)


def test_sqlserver_percent_and_repeated_bindings():
    plan = compile_sql("SELECT ':literal', ':ignored%' WHERE :x LIKE '%a%' AND :x=:y -- :not_parameter", 'sqlserver')
    assert plan.names == ('x', 'y')
    assert plan.statement_names == (('x', 'x', 'y'),)
    assert "'%%a%%'" in plan.statements[0]
    assert plan.statements[0].count('%s') == 3


def test_source_edit_atomically_unpublishes_dependent_apis(gateway):
    item = online(gateway, endpoint(gateway))
    workspace = gateway.get('/v1/gateway/workspace').json()
    s = workspace['sources'][0]
    payload = {k:v for k,v in s.items() if k not in {'id','updated_at','password_saved'}}
    payload['description'] = 'changed'
    assert gateway.put('/v1/gateway/config/sources/'+s['id'],json=payload).status_code == 200
    updated = gateway.get('/v1/gateway/workspace').json()['endpoints'][0]
    assert not updated['enabled'] and updated['version'] == item['version']+1
    assert gateway.get('/g/'+item['path']).status_code == 404


def test_result_size_limit_and_truncation(gateway):
    item = endpoint(gateway,sql='SELECT id,name FROM warehouses ORDER BY id',parameters=[],max_rows=1)
    from jev_workspace.gateway.models import EndpointInput
    body = {'endpoint':{k:v for k,v in item.items() if k in EndpointInput.model_fields}}
    response = gateway.post('/v1/gateway/sql/execute',json=body)
    assert response.status_code == 200 and response.json()['truncated']
    body['endpoint']['sql'] = "SELECT hex(zeroblob(1100000)) AS oversized"
    assert gateway.post('/v1/gateway/sql/execute',json=body).status_code == 413


def test_sqlserver_connection_contract_binding_and_cleanup(tmp_path,monkeypatch):
    import sys, types
    from decimal import Decimal
    from jev_workspace.gateway.database import DatabaseRunner
    from jev_workspace.core.kingdee import source_reader
    monkeypatch.setattr(source_reader,'protect_secret',lambda value,decrypt=False:'decrypted-test-only')
    calls={}
    class Cursor:
        description=[('amount',),('big',),('nil',)]
        def __init__(self): self.rows=iter([{'amount':Decimal('123.4500'),'big':9007199254740993,'nil':None},None])
        def execute(self,text,values):calls['sql']=text;calls['args']=values
        def fetchone(self):return next(self.rows)
    class DB:
        def cursor(self):return Cursor()
        def rollback(self):calls['rollback']=True;raise RuntimeError('cleanup failure')
        def close(self):calls['closed']=True
    def connect(**kwargs):calls['connect']=kwargs;return DB()
    monkeypatch.setitem(sys.modules,'pymssql',types.SimpleNamespace(connect=connect))
    runner=DatabaseRunner(tmp_path)
    source={'driver':'sqlserver','host':'test-db','port':1433,'username':'readonly','password_encrypted':'protected','database':'test'}
    result=runner.execute(source,{'sql':'SELECT amount,big,nil FROM data WHERE id=:id','mode':'query','parameters':[{'name':'id','type':'integer'}]}, {'id':'7'})
    assert calls['args']==(7,) and '%s' in calls['sql']
    assert calls['connect']['timeout']==10 and calls['connect']['read_only']
    assert calls['rollback'] and calls['closed']
    assert result['rows']==[{'amount':'123.4500','big':'9007199254740993','nil':None}]


def test_saturated_gateway_keeps_core_routes_available(gateway):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    host=gateway.app.state.gateway_host
    service=host.service()
    original=service.bootstrap
    release=threading.Event()
    entered=threading.Barrier(5)
    def slow():entered.wait(timeout=5);release.wait(timeout=5);return original()
    service.bootstrap=slow
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending=[pool.submit(gateway.get,'/v1/gateway/workspace') for _ in range(4)]
        entered.wait(timeout=5)
        try:
            started=time.monotonic()
            assert gateway.get('/v1/gateway/workspace').status_code==429
            assert gateway.get('/v1/workspace/status').json()['ready']
            assert gateway.get('/v1/integration/tasks').status_code==200
            assert time.monotonic()-started<2
        finally:release.set();service.bootstrap=original
        assert all(task.result().status_code==200 for task in pending)


def test_late_worker_exception_is_consumed(tmp_path):
    async def exercise():
        host=GatewayHost(Settings(root=tmp_path,gateway_enabled=True))
        host.service=lambda:None
        errors=[]
        loop=asyncio.get_running_loop();loop.set_exception_handler(lambda loop,ctx:errors.append(ctx))
        def fail(_):time.sleep(.06);raise RuntimeError('late driver error')
        try:
            with pytest.raises(GatewayError):await host.run(fail,timeout=.01)
            await asyncio.sleep(.12)
            assert not errors
            assert await host.run(lambda _:'recovered')=='recovered'
        finally:host.close()
    asyncio.run(exercise())


def test_audit_failure_after_commit_never_encourages_retry(gateway,monkeypatch):
    from jev_workspace.gateway.models import EndpointInput
    item=endpoint(gateway,sql='UPDATE warehouses SET name=:name WHERE id=1',mode='command',method='POST',parameters=[{'name':'name'}])
    service=gateway.app.state.gateway_host.service()
    def fail(*args):raise OSError('audit volume unavailable')
    monkeypatch.setattr(service.store,'log',fail)
    response=gateway.post('/v1/gateway/sql/execute',json={'endpoint':{k:v for k,v in item.items() if k in EndpointInput.model_fields},'values':{'name':'已提交验收'},'confirm_write':True})
    assert response.status_code==503 and '核查结果' in response.text
    with sqlite3.connect(service.settings.root/'gateway'/'sandbox'/'acceptance.db') as db:
        assert db.execute('SELECT name FROM warehouses WHERE id=1').fetchone()[0]=='已提交验收'

def test_source_password_preserves_intentional_whitespace():
    from jev_workspace.gateway.models import SourceInput
    model=SourceInput(name='test',database='test',password='  test-only password  ')
    assert model.password=='  test-only password  '


def test_sql_error_is_sanitized_and_does_not_break_core(gateway):
    item=online(gateway,endpoint(gateway,sql='SELECT unavailable_secret_column FROM missing_table',parameters=[],private=False))
    response=gateway.get('/g/'+item['path'])
    assert response.status_code==502 and 'unavailable_secret_column' not in response.text
    assert gateway.get('/v1/workspace/status').json()['ready']
    assert gateway.get('/v1/integration/tasks').status_code==200
    assert gateway.get('/v1/gateway/logs').json()['items'][0]['code']=='database_error'


def test_structured_dynamic_where_is_optional_and_bound(gateway):
    item=endpoint(gateway,private=False,sql='SELECT id,name FROM warehouses /*JEV_WHERE*/ ORDER BY id',
        parameters=[{'name':'active','type':'integer','required':False}],
        conditions=[{'parameter':'active','field':'active','operator':'='}])
    online(gateway,item)
    assert gateway.get('/g/acceptance/warehouses').json()['row_count']==2
    result=gateway.get('/g/acceptance/warehouses',params={'active':1}).json()
    assert result['rows']==[{'id':1,'name':'验收仓库'}]
    bad={k:v for k,v in item.items() if k in __import__('jev_workspace.gateway.models',fromlist=['EndpointInput']).EndpointInput.model_fields}
    bad['conditions']=[{'parameter':'active','field':'active;DROP_TABLE','operator':'='}]
    assert gateway.post('/v1/gateway/sql/execute',json={'endpoint':bad,'values':{'active':1}}).status_code==422


def test_structured_result_transform_and_bounded_cache(gateway):
    item=endpoint(gateway,private=False,cache_ttl_seconds=30,
        result_fields=[{'source':'id','target':'warehouse_id'},{'source':'name','target':'label'}])
    online(gateway,item)
    first=gateway.get('/g/acceptance/warehouses',params={'active':1}).json()
    assert first['cache_hit'] is False
    assert first['columns']==['warehouse_id','label']
    assert first['rows']==[{'warehouse_id':1,'label':'验收仓库'}]
    with sqlite3.connect(gateway.app.state.settings.root/'gateway/sandbox/acceptance.db') as db:
        db.execute("UPDATE warehouses SET name='缓存后变化' WHERE id=1")
    second=gateway.get('/g/acceptance/warehouses',params={'active':1}).json()
    assert second['cache_hit'] is True and second['rows']==first['rows']
    cache=gateway.get('/v1/gateway/workspace').json()['capabilities']['response_cache']
    assert cache['entries']==1 and cache['max_entries']==256 and cache['max_bytes']==16_000_000


def test_bounded_failure_alert_and_acknowledgement(gateway):
    item=endpoint(gateway,private=False,sql='SELECT id FROM missing_table',parameters=[],failure_alert_threshold=2)
    online(gateway,item)
    assert gateway.get('/g/acceptance/warehouses').status_code==502
    assert gateway.get('/g/acceptance/warehouses').status_code==502
    workspace=gateway.get('/v1/gateway/workspace').json()
    alerts=workspace['alerts']
    assert len(alerts)==1 and alerts[0]['endpoint']=='acceptance/warehouses'
    assert alerts[0]['code']=='database_error' and alerts[0]['consecutive_failures']==2
    acknowledged=gateway.post('/v1/gateway/alerts/'+alerts[0]['id']+'/acknowledge',json={'version':alerts[0]['version']})
    assert acknowledged.status_code==200 and acknowledged.json()['acknowledged'] is True


def test_mysql_sql_compiler_uses_bound_parameters_and_backticks():
    plan=compile_endpoint_sql(
        'SELECT `id` FROM `warehouse` /*JEV_WHERE*/ AND 100 % 3 = 1',
        'mysql',
        conditions=[{'parameter':'ids','field':'warehouse.id','operator':'IN'}],
        active_names={'ids'},
        array_lengths={'ids':2},
    )
    assert plan.names==('ids',) and plan.statements[0].count('%s')==2
    assert '`warehouse`.`id` IN (%s, %s)' in plan.statements[0]
    assert '100 %% 3' in plan.statements[0]


def test_mysql_source_requires_tls_and_never_accepts_plugin_fields(gateway):
    base={'name':'mysql','driver':'mysql','host':'127.0.0.1','port':3306,'database':'isolated','username':'reader','password':'test-only'}
    assert gateway.post('/v1/gateway/config/sources',json=base).status_code==400
    assert gateway.post('/v1/gateway/config/endpoints',json={
        'name':'plugin','path':'plugin','source_id':'x','sql':'SELECT 1','transform_plugin':'python:evil'
    }).status_code==422
