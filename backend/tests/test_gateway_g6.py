"""G6-1: isolated multi-query contracts; never opens a real business source."""
import json
import sqlite3
import sys
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from jev_workspace.gateway import database
from jev_workspace.gateway.models import EndpointInput, ParseInput
from jev_workspace.gateway.sql import GatewayError, compile_sql
from jev_workspace.gateway.storage import GatewayStore
from jev_workspace.releases.controller import ReleaseController
from jev_workspace.releases.store import ReleaseError, atomic_json, digest
from test_gateway import gateway, source, endpoint, online  # noqa: F401
from test_release_store import catalog, bundle  # noqa: F401


def fields(item):
    return {k:v for k,v in item.items() if k in EndpointInput.model_fields}


@pytest.mark.parametrize('count', [1, 2, 8])
def test_opt_in_parse_boundaries(count):
    sql=';'.join(f'SELECT :id AS x{i}' for i in range(count))+';'
    plan=compile_sql(sql, multiple_queries=True)
    assert len(plan.statements)==count and plan.names==('id',)
    assert plan.statement_names==(('id',),)*count
    if count>1:
        with pytest.raises(GatewayError, match='高级配置'):compile_sql(sql)


@pytest.mark.parametrize('sql', ['', 'SELECT 1;'*9, 'SELECT 1; UPDATE warehouses SET active=1', 'SELECT 1; CREATE TABLE bad(x int)', 'SELECT 1; EXEC something'])
def test_multiple_query_subset_stays_closed(sql):
    with pytest.raises(GatewayError):compile_sql(sql, multiple_queries=True)


def test_semicolons_in_literals_and_comments_are_not_statements():
    p=compile_sql("SELECT ';:x' AS label, :real AS value; /* ; :ignored */ SELECT :real AS again -- ;\n", multiple_queries=True)
    assert len(p.statements)==2 and p.names==('real',)


@pytest.mark.parametrize('model', [EndpointInput, ParseInput])
def test_command_cannot_enable_multiple_query_contract(model):
    args={'sql':'UPDATE warehouses SET active=1','mode':'command','multiple_queries':True}
    if model is EndpointInput:args.update(name='test',path='test',source_id='test',method='POST')
    with pytest.raises(ValidationError):model(**args)
    with pytest.raises(GatewayError):compile_sql(args['sql'], mode='command', multiple_queries=True)


def test_multi_http_preview_logging_and_parameter_order(gateway):
    item=endpoint(gateway, multiple_queries=True, private=False, sql='SELECT :active AS a, :active AS b; SELECT name FROM warehouses WHERE active=:active ORDER BY id')
    assert item['multiple_queries'] is True
    online(gateway,item)
    result=gateway.get('/g/acceptance/warehouses?active=1')
    assert result.status_code==200,result.text
    data=result.json()
    assert set(data)=={'result_sets','row_count','truncated','committed','trace_id','duration_ms'}
    assert data['result_sets'][0]=={'index':1,'columns':['a','b'],'rows':[{'a':1,'b':1}],'row_count':1,'truncated':False}
    assert data['result_sets'][1]['rows']==[{'name':'验收仓库'}]
    assert data['row_count']==2 and not data['committed']
    preview=gateway.post('/v1/gateway/sql/execute',json={'endpoint':fields(item),'values':{'active':0}})
    assert preview.json()['result_sets'][1]['rows']==[{'name':'停用仓库'}]
    assert gateway.get('/g/acceptance/warehouses').status_code==422
    assert gateway.get('/g/acceptance/warehouses?active=1&other=2').status_code==422
    logs=gateway.get('/v1/gateway/logs?scope=http').json()['items']
    assert any(x['trace_id']==data['trace_id'] and x['row_count']==2 for x in logs)
    assert 'SELECT' not in json.dumps(logs)


@pytest.mark.parametrize('multiple', [False, True])
def test_one_statement_shape_is_explicit_not_inferred(gateway,multiple):
    item=endpoint(gateway,sql='SELECT 1 AS value',parameters=[],multiple_queries=multiple,private=False)
    online(gateway,item)
    data=gateway.get('/g/acceptance/warehouses').json()
    expected={'result_sets'} if multiple else {'columns','rows'}
    assert set(data)==expected|{'row_count','truncated','committed','trace_id','duration_ms'}
    assert data['row_count']==1


@pytest.mark.parametrize('limit,counts,truncation',[(1,[0,1,0,0],[False,True,True,False]),(2,[0,2,0,0],[False,False,True,False]),(3,[0,2,1,0],[False,False,False,False])])
def test_total_rows_empty_sets_and_truncation(gateway,limit,counts,truncation):
    item=endpoint(gateway,sql='SELECT name FROM warehouses WHERE 1=0; SELECT id FROM warehouses ORDER BY id; SELECT 3 AS z; SELECT 4 AS empty WHERE 1=0',parameters=[],multiple_queries=True,max_rows=limit,private=False)
    online(gateway,item)
    data=gateway.get('/g/acceptance/warehouses').json()
    assert [r['row_count'] for r in data['result_sets']]==counts
    assert [r['truncated'] for r in data['result_sets']]==truncation
    assert data['row_count']==sum(counts)<=limit and data['truncated']==any(truncation)
    assert data['result_sets'][0]['columns']==['name']


@pytest.mark.parametrize('later', ['SELECT nope FROM missing_table','SELECT 2 AS same, 3 AS same'])
def test_later_failure_not_partial_success_even_when_rows_exhausted(gateway,later):
    item=endpoint(gateway,sql='SELECT 1 AS x; '+later,parameters=[],multiple_queries=True,max_rows=1,private=False)
    online(gateway,item)
    result=gateway.get('/g/acceptance/warehouses')
    assert result.status_code>=400
    assert 'result_sets' not in result.json() and 'rows' not in result.json()
    logs=gateway.get('/v1/gateway/logs?scope=http').json()['items']
    assert logs[0]['row_count']==0 and logs[0]['status']==result.status_code


def test_result_bytes_shared_across_sets(gateway):
    item=endpoint(gateway,sql='SELECT hex(zeroblob(550000)) AS payload; SELECT hex(zeroblob(550000)) AS payload',parameters=[],multiple_queries=True,private=False)
    online(gateway,item)
    response=gateway.get('/g/acceptance/warehouses')
    assert response.status_code==413 and response.json()['code']=='result_limit'
    assert 'result_sets' not in response.json()


def test_metadata_counts_against_bytes_even_without_rows(gateway,monkeypatch):
    monkeypatch.setattr(database,'RESULT_MAX_BYTES',800)
    alias='c'*200
    item=endpoint(gateway,sql=f'SELECT 1 AS "{alias}" WHERE 1=0; SELECT 2 AS "{alias}" WHERE 1=0',parameters=[],multiple_queries=True,private=False)
    online(gateway,item)
    assert gateway.get('/g/acceptance/warehouses').status_code==413


def test_sqlite_total_deadline_interrupts_without_partial_data(gateway,monkeypatch):
    monkeypatch.setattr(database,'QUERY_TIMEOUT_SECONDS',.02)
    item=endpoint(gateway,sql='SELECT 1 AS first; WITH RECURSIVE counter(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM counter WHERE n<100000000) SELECT SUM(n) AS total FROM counter',parameters=[],multiple_queries=True,private=False)
    online(gateway,item)
    response=gateway.get('/g/acceptance/warehouses')
    assert response.status_code==504,response.text
    assert response.json()['code']=='gateway_timeout' and 'result_sets' not in response.json()


def fake_sqlserver(monkeypatch, *, advance=0, connect_delay=0, fetch_delay=0):
    from jev_workspace.core.kingdee import source_reader
    clock=[0.0];calls=[];clean=[]
    monkeypatch.setattr(database,'time',SimpleNamespace(monotonic=lambda:clock[0]))
    monkeypatch.setattr(source_reader,'protect_secret',lambda *a,**kw:'test-only')
    class Cursor:
        description=[('value',)]
        def __init__(self):self.fetched=False
        def execute(self,sql,args):calls.append((sql,args));clock[0]+=advance
        def fetchone(self):
            clock[0]+=fetch_delay
            if self.fetched:return None
            self.fetched=True;return {'value':len(calls)}
        def close(self):clean.append('cursor')
    class DB:
        def cursor(self):return Cursor()
        def rollback(self):clean.append('rollback')
        def close(self):clean.append('close')
    def connect(**kwargs):
        assert kwargs['timeout']==10 and kwargs['login_timeout']==5 and kwargs['read_only']
        clock[0]+=connect_delay;return DB()
    monkeypatch.setitem(sys.modules,'pymssql',SimpleNamespace(connect=connect))
    return calls,clean


@pytest.mark.parametrize('advance,connect_delay,fetch_delay,executed',[(6,0,0,2),(0,11,0,0),(0,0,6,1)])
def test_sqlserver_deadline_not_reset_and_no_later_statement(tmp_path,monkeypatch,advance,connect_delay,fetch_delay,executed):
    calls,clean=fake_sqlserver(monkeypatch,advance=advance,connect_delay=connect_delay,fetch_delay=fetch_delay)
    src={'driver':'sqlserver','host':'not-a-real-host','port':1433,'username':'test','password_encrypted':'test','database':'test'}
    cfg={'sql':'SELECT :x AS value; SELECT :x AS value; SELECT :x AS value','mode':'query','multiple_queries':True,'parameters':[{'name':'x','type':'integer'}]}
    with pytest.raises(GatewayError) as failure:database.DatabaseRunner(tmp_path).execute(src,cfg,{'x':7})
    assert failure.value.status==504 and len(calls)==executed
    assert all(args==(7,) and '%s' in sql for sql,args in calls)
    assert clean[-2:]==['rollback','close']


def test_sqlserver_each_statement_parameters_and_date_bindings(tmp_path,monkeypatch):
    from datetime import date
    calls,clean=fake_sqlserver(monkeypatch)
    src={'driver':'sqlserver','host':'not-a-real-host','port':1433,'username':'test','password_encrypted':'test','database':'test'}
    cfg={'sql':'SELECT :a AS value; SELECT :b AS value; SELECT :b AS value, :a AS other','mode':'query','multiple_queries':True,'parameters':[{'name':'a','type':'date'},{'name':'b','type':'integer'}]}
    result=database.DatabaseRunner(tmp_path).execute(src,cfg,{'a':'2024-02-29','b':2})
    assert [x[1] for x in calls]==[(date(2024,2,29),),(2,),(2,date(2024,2,29))]
    assert result['row_count']==3 and len(result['result_sets'])==3 and clean.count('cursor')==3


def test_parse_export_mapped_import_and_offline_edit(gateway):
    sql='SELECT :active AS a; SELECT :second AS b'
    parsed=gateway.post('/v1/gateway/sql/parse',json={'sql':sql,'multiple_queries':True})
    assert parsed.status_code==200 and parsed.json()['names']==['active','second']
    assert gateway.post('/v1/gateway/sql/parse',json={'sql':sql}).status_code==400
    item=endpoint(gateway,multiple_queries=True,sql=sql,parameters=[{'name':'active','type':'integer'},{'name':'second','type':'string'}])
    online(gateway,item)
    export=gateway.get('/v1/gateway/export').json()
    assert export['endpoints'][0]['multiple_queries'] is True
    export['endpoints'][0]['path']='g6/imported'
    payload={'payload':export,'source_map':{item['source_id']:item['source_id']},'group_map':{'default':'default'}}
    preview=gateway.post('/v1/gateway/import/preview',json=payload)
    assert preview.status_code==200 and preview.json()['valid']
    imported=gateway.post('/v1/gateway/import/commit',json=payload|{'preview_token':preview.json()['preview_token']})
    assert imported.status_code==200,imported.text
    row=next(x for x in gateway.get('/v1/gateway/workspace').json()['endpoints'] if x['path']=='g6/imported')
    assert row['multiple_queries'] and not row['enabled']
    bad=fields(row)|{'multiple_queries':False}
    assert gateway.put('/v1/gateway/config/endpoints/'+row['id'],json=bad).status_code==400
    assert next(x for x in gateway.get('/v1/gateway/workspace').json()['endpoints'] if x['id']==row['id'])['version']==row['version']


@pytest.mark.parametrize('enabled',[False,True])
def test_multi_query_semantic_guard_protects_saved_configs(catalog,tmp_path,monkeypatch,enabled):
    c=ReleaseController(catalog[0].root)
    b=bundle(tmp_path,'g6')
    meta=json.loads((b/'BUILD-IDENTITY.json').read_text());meta['capabilities']=['multiple_queries']
    atomic_json(b/'BUILD-IDENTITY.json',meta)
    atomic_json(b/'SHA256SUMS.json',[{'path':p.relative_to(b).as_posix(),'bytes':p.stat().st_size,'sha256':digest(p)} for p in b.rglob('*') if p.is_file() and p.name!='SHA256SUMS.json'])
    c.store.register(b,'g6')
    p=c.create_profile('multi','g6',18884)
    store=GatewayStore(c.data(p)/'gateway/gateway.sqlite3')
    store.save('endpoints',{'path':'g6','multiple_queries':True,'enabled':enabled,'parameters':[]})
    c.validate_data_compatibility(p,c.store.manifest('g6'))
    monkeypatch.setattr(c,'require_stopped',lambda p:None)
    before=(c.profile_dir('multi')/'profile.json').read_bytes()
    with pytest.raises(ReleaseError,match='multiple_queries'):c.select('multi','r1',1)
    assert before==(c.profile_dir('multi')/'profile.json').read_bytes()
    p.update(release_id='r1',content_hash=c.store.manifest('r1')['content_hash']);c.save(p)
    with pytest.raises(ReleaseError,match='multiple_queries'):c.start('multi',1)


def test_default_single_query_does_not_require_new_capability(catalog):
    c=ReleaseController(catalog[0].root);p=c.create_profile('single','r1',18884)
    GatewayStore(c.data(p)/'gateway/gateway.sqlite3').save('endpoints',{'path':'single','multiple_queries':False,'parameters':[]})
    c.validate_data_compatibility(p,c.store.manifest('r1'))


def test_eight_sets_roundtrip_and_ninth_rejected(gateway):
    sql=';'.join(f'SELECT {i} AS value' for i in range(1,9))
    item=endpoint(gateway,sql=sql,parameters=[],multiple_queries=True,private=False)
    online(gateway,item)
    data=gateway.get('/g/acceptance/warehouses').json()
    assert [s['index'] for s in data['result_sets']]==list(range(1,9))
    assert [s['rows'][0]['value'] for s in data['result_sets']]==list(range(1,9))
    assert data['row_count']==8
    assert gateway.post('/v1/gateway/sql/parse',json={'sql':sql+';SELECT 9','multiple_queries':True}).status_code==400
