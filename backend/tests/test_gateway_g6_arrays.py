"""G6-2 flat arrays: local fixtures only; no external business database."""
import json
from datetime import date
from decimal import Decimal
import pytest
from pydantic import ValidationError
from jev_workspace.gateway.arrays import validate_array, decode_array_values
from jev_workspace.gateway.sql import GatewayError, compile_sql, parameter_values
from jev_workspace.gateway.models import Parameter, EndpointInput
from jev_workspace.gateway import database
from jev_workspace.gateway.storage import GatewayStore
from jev_workspace.releases.controller import ReleaseController
from jev_workspace.releases.store import ReleaseError, atomic_json, digest
from test_gateway import gateway, source, endpoint, online
from test_gateway_g6 import fake_sqlserver
from test_release_store import catalog, bundle


def fields(item):
    return {k:v for k,v in item.items() if k in EndpointInput.model_fields}


@pytest.mark.parametrize('kind,value,expected',[
 ('string',['','  中文  ','a,b','quote\'s'],['','  中文  ','a,b','quote\'s']),
 ('integer',[0,-1,'9223372036854775807','-9223372036854775808'],[0,-1,2**63-1,-2**63]),
 ('number',['12345678901234567890.123456789012345678','1e-38',2.5],[Decimal('12345678901234567890.123456789012345678'),Decimal('1e-38'),Decimal('2.5')]),
 ('date',['0001-01-01','2024-02-29','9999-12-31'],[date(1,1,1),date(2024,2,29),date(9999,12,31)])])
def test_four_types_preserve_defaults_and_bind_typed_values(kind,value,expected):
    p=Parameter(name='items',type='array_'+kind,default=value)
    assert p.default==value
    assert parameter_values([p.model_dump()],{},('items',))['items']==expected
    assert Parameter.model_validate_json(p.model_dump_json()).default==value


@pytest.mark.parametrize('value',[None,[],{},'[]','1,2',[None],[True],[[]],[{}],list(range(101))])
def test_bad_array_container_or_element(value):
    with pytest.raises(GatewayError) as e:validate_array('items','array_integer',value)
    assert e.value.status==422


@pytest.mark.parametrize('kind,value',[
 ('integer',[9007199254740992]),('integer',['9223372036854775808']),('integer',['-9223372036854775809']),('integer',[1.0]),('integer',['1.5']),('integer',[' 1']),('integer',['１２']),
 ('number',['NaN']),('number',['Infinity']),('number',['1e39']),('number',['1e-39']),('number',['1'*39]),('number',[' 1']),('number',[float('inf')]),
 ('date',['2023-02-29']),('date',['0000-01-01']),('date',['2024-2-29']),('date',['2024-02-29T00:00:00']),
 ('string',[3]),('string',['x'*4001]),('string',['\ud800'])])
def test_bad_typed_item_has_position_but_no_value(kind,value):
    with pytest.raises(GatewayError,match='items.*第1项'):validate_array('items','array_'+kind,value)


def test_per_array_bytes_and_total_elements_budget():
    with pytest.raises(GatewayError,match='64,000'):validate_array('s','array_string',['中'*3000]*8)
    definitions=[{'name':f'a{i}','type':'array_integer'} for i in range(6)]
    values={p['name']:list(range(100)) for p in definitions}
    with pytest.raises(GatewayError,match='500'):parameter_values(definitions,values,tuple(values))
    values['a5']=[1]
    with pytest.raises(GatewayError,match='500'):parameter_values(definitions,values,tuple(values))
    del values['a5']
    assert sum(map(len,parameter_values(definitions[:5],values,tuple(values)).values()))==500


def test_optional_default_missing_null_and_scalar_contract():
    with pytest.raises(ValidationError):Parameter(name='ids',type='array_integer',required=False)
    p=Parameter(name='ids',type='array_integer',required=False,default=[1])
    assert parameter_values([p.model_dump()],{},('ids',))=={'ids':[1]}
    with pytest.raises(GatewayError):parameter_values([p.model_dump()],{'ids':None},('ids',))
    assert parameter_values([{'name':'s','type':'string'}],{'s':'[1,2]'},('s',))=={'s':'[1,2]'}
    for value in [[],[None],'[1]']:
        with pytest.raises(ValidationError):Parameter(name='ids',type='array_integer',default=value)


@pytest.mark.parametrize('driver,mark',[('sqlite','?'),('sqlserver','%s')])
def test_compiler_expands_tokens_not_literals_comments_and_references(driver,mark):
    sql="SELECT ':ids ? 50%' AS literal WHERE :n IN (/* :ignored */ :ids) OR :n NOT IN (:ids); SELECT 2 AS v WHERE 2 IN (:ids)"
    plan=compile_sql(sql,driver,multiple_queries=True,array_lengths={'ids':2})
    assert plan.names==('n','ids')
    assert plan.statement_names==(('n','ids','ids','n','ids','ids'),('ids','ids'))
    assert ':ids ? 50' in plan.statements[0] and ':ignored' not in plan.statements[0]
    assert f'IN (  {mark}, {mark})' in plan.statements[0]


@pytest.mark.parametrize('sql',['SELECT :ids AS v','SELECT 1 WHERE 1=:ids','SELECT 1 WHERE 1 IN (:ids,2)','SELECT 1 WHERE 1 IN (2,:ids)','SELECT 1 WHERE 1 IN ((:ids))','SELECT length(:ids)'])
def test_compiler_refuses_non_list_position(sql):
    with pytest.raises(GatewayError,match='唯一列表项'):compile_sql(sql,array_lengths={'ids':1})


def test_shared_binding_budget_counts_duplicate_arrays_and_scalars():
    sql='SELECT 1 WHERE '+' OR '.join(['1 IN (:ids)']*9)
    assert len(compile_sql(sql,array_lengths={'ids':100}).statement_names[0])==900
    with pytest.raises(GatewayError,match='900'):compile_sql(sql+' OR :n=1',array_lengths={'ids':100})
    with pytest.raises(GatewayError,match='900'):compile_sql(sql+';SELECT 2 WHERE 2 IN (:ids)',multiple_queries=True,array_lengths={'ids':100})


@pytest.mark.parametrize('method,fmt',[('GET','json'),('POST','json'),('POST','form')])
def test_http_array_default_encoding_and_rejections(gateway,method,fmt):
    item=endpoint(gateway,sql='SELECT id,name FROM warehouses WHERE id IN (:ids) ORDER BY id',method=method,request_format=fmt,parameters=[{'name':'ids','type':'array_integer','default':[1]}],private=False)
    online(gateway,item)
    def call(value=None,missing=False):
        values={} if missing else {'ids':value}
        if method=='GET':return gateway.get('/g/acceptance/warehouses',params=values)
        if fmt=='form':return gateway.post('/g/acceptance/warehouses',data=values,headers={'Content-Type':'application/x-www-form-urlencoded'})
        return gateway.post('/g/acceptance/warehouses',json=values)
    raw=[1,2] if method=='POST' and fmt=='json' else '[1,2]'
    assert call(raw).json()['row_count']==2
    assert call(missing=True).json()['rows'][0]['id']==1
    for bad in ([[],None,[None],[[1]],'[1,2]'] if method=='POST' and fmt=='json' else ['[]','null','[null]','[[1]]','1,2','']):
        response=call(bad);assert response.status_code==422,response.text
    if method=='GET':duplicate=gateway.get('/g/acceptance/warehouses?ids=1&ids=2')
    elif fmt=='form':duplicate=gateway.post('/g/acceptance/warehouses',content='ids=1&ids=2',headers={'Content-Type':'application/x-www-form-urlencoded'})
    else:duplicate=gateway.post('/g/acceptance/warehouses',content='{"ids":[1],"ids":[2]}',headers={'Content-Type':'application/json'})
    assert duplicate.status_code==422
    assert gateway.get('/v1/gateway/workspace').json()['capabilities']['array_parameters']
    assert all('ids' not in row for row in gateway.get('/v1/gateway/logs?scope=http').json()['items'])


def test_all_array_types_sqlite_preview_multisets_and_repeated_use(gateway):
    ps=[{'name':'ids','type':'array_integer'},{'name':'names','type':'array_string'},{'name':'nums','type':'array_number'},{'name':'days','type':'array_date'}]
    sql="SELECT id FROM warehouses WHERE id IN (:ids) AND name IN (:names) AND '1.25' IN (:nums) AND '2024-02-29' IN (:days); SELECT id FROM warehouses WHERE id NOT IN (:ids) OR id IN (:ids) ORDER BY id"
    item=endpoint(gateway,sql=sql,parameters=ps,multiple_queries=True,private=False)
    values={'ids':[1],'names':['验收仓库'],'nums':['1.25'],'days':['2024-02-29']}
    result=gateway.post('/v1/gateway/sql/execute',json={'endpoint':fields(item),'values':values})
    assert result.status_code==200,result.text
    assert [x['row_count'] for x in result.json()['result_sets']]==[1,2]


def test_typed_sqlserver_arguments_mock_only(tmp_path,monkeypatch):
    calls,clean=fake_sqlserver(monkeypatch)
    cfg={'sql':"SELECT 1 WHERE 1 IN (:ids) AND 'a' IN (:s); SELECT 2 WHERE 2 IN (:nums) AND '2024-02-29' IN (:days)",'mode':'query','multiple_queries':True,'parameters':[{'name':n,'type':t} for n,t in [('ids','array_integer'),('s','array_string'),('nums','array_number'),('days','array_date')]]}
    src={'driver':'sqlserver','host':'fake','port':1433,'username':'test','password_encrypted':'test','database':'test'}
    database.DatabaseRunner(tmp_path).execute(src,cfg,{'ids':['9223372036854775807',1],'s':['a','b'],'nums':['1.1234567890123456789'],'days':['2024-02-29']})
    assert calls[0][1]==(2**63-1,1,'a','b')
    assert calls[1][1]==(Decimal('1.1234567890123456789'),date(2024,2,29))
    assert clean[-2:]==['rollback','close']


def test_all_validation_before_connection(tmp_path,monkeypatch):
    runner=database.DatabaseRunner(tmp_path)
    monkeypatch.setattr(runner,'connect',lambda *a:pytest.fail('must not connect'))
    cfg={'sql':'SELECT 1 WHERE '+' OR '.join(['1 IN (:ids)']*10),'mode':'query','parameters':[{'name':'ids','type':'array_integer'}]}
    with pytest.raises(GatewayError,match='900'):runner.execute({'driver':'sqlite'},cfg,{'ids':list(range(100))})
    with pytest.raises(GatewayError):runner.execute({'driver':'sqlite'},cfg,{'ids':[]})


def test_arrays_controlled_write_rollback_and_success(gateway):
    item=endpoint(gateway,sql='UPDATE warehouses SET active=:active WHERE id IN (:ids)',mode='command',method='POST',private=False,max_rows=1,parameters=[{'name':'active','type':'integer'},{'name':'ids','type':'array_integer'}])
    online(gateway,item)
    assert gateway.post('/g/acceptance/warehouses',json={'active':0,'ids':[1,2]}).status_code==409
    check=fields(item)|{'sql':'SELECT active FROM warehouses WHERE id IN (:ids)','mode':'query','parameters':[{'name':'ids','type':'array_integer'}]}
    result=gateway.post('/v1/gateway/sql/execute',json={'endpoint':check,'values':{'ids':[1]}}).json()
    assert result['rows']==[{'active':1}]
    assert gateway.post('/g/acceptance/warehouses',json={'active':0,'ids':[1]}).json()['affected_rows']==1


def test_parse_export_mapped_import_offline_and_invalid_import_atomic(gateway):
    item=endpoint(gateway,sql='SELECT id FROM warehouses WHERE id IN (:ids)',parameters=[{'name':'ids','type':'array_integer','default':['9223372036854775807',1]}])
    assert gateway.post('/v1/gateway/sql/parse',json={'sql':item['sql']}).json()['names']==['ids']
    online(gateway,item)
    export=gateway.get('/v1/gateway/export').json();export['endpoints'][0]['path']='arrays/imported'
    mapped={'payload':export,'source_map':{item['source_id']:item['source_id']},'group_map':{'default':'default'}}
    preview=gateway.post('/v1/gateway/import/preview',json=mapped)
    assert preview.json()['valid']
    assert gateway.post('/v1/gateway/import/commit',json=mapped|{'preview_token':preview.json()['preview_token']}).status_code==200
    rows=gateway.get('/v1/gateway/workspace').json()['endpoints']
    imported=next(x for x in rows if x['path']=='arrays/imported')
    assert not imported['enabled'] and imported['parameters']==item['parameters']
    edited=gateway.put('/v1/gateway/config/endpoints/'+item['id'],json=fields(item)|{'version':2,'description':'offline'})
    assert edited.status_code==200 and not edited.json()['enabled']
    bad=export['endpoints'][0]|{'path':'arrays/bad','sql':'SELECT :ids'}
    good=export['endpoints'][0]|{'path':'arrays/good'}
    assert gateway.post('/v1/gateway/import',json={'format':'jev-gateway-v1','endpoints':[good,bad]}).status_code==422
    assert len(gateway.get('/v1/gateway/workspace').json()['endpoints'])==2


@pytest.mark.parametrize('enabled',[False,True])
def test_array_capability_guard_including_offline(catalog,tmp_path,monkeypatch,enabled):
    c=ReleaseController(catalog[0].root);b=bundle(tmp_path,'arrays')
    meta=json.loads((b/'BUILD-IDENTITY.json').read_text());meta['capabilities']=['array_parameters']
    atomic_json(b/'BUILD-IDENTITY.json',meta)
    atomic_json(b/'SHA256SUMS.json',[{'path':p.relative_to(b).as_posix(),'bytes':p.stat().st_size,'sha256':digest(p)} for p in b.rglob('*') if p.is_file() and p.name!='SHA256SUMS.json'])
    c.store.register(b,'arrays');p=c.create_profile('arrays','arrays',18884)
    GatewayStore(c.data(p)/'gateway/gateway.sqlite3').save('endpoints',{'path':'arrays','enabled':enabled,'parameters':[{'name':'ids','type':'array_integer'}]})
    c.validate_data_compatibility(p,c.store.manifest('arrays'))
    monkeypatch.setattr(c,'require_stopped',lambda p:None)
    before=(c.profile_dir('arrays')/'profile.json').read_bytes()
    with pytest.raises(ReleaseError,match='array_parameters'):c.select('arrays','r1',1)
    assert (c.profile_dir('arrays')/'profile.json').read_bytes()==before
    p.update(release_id='r1',content_hash=c.store.manifest('r1')['content_hash']);c.save(p)
    with pytest.raises(ReleaseError,match='array_parameters'):c.start('arrays',1)

@pytest.mark.parametrize('method,fmt',[('GET','json'),('POST','json'),('POST','form')])
@pytest.mark.parametrize('kind,values,literal',[
 ('string',["'); DROP TABLE warehouses;--",'中文 + % &='],"'中文 + % &='"),
 ('integer',['9223372036854775807',1],'1'),
 ('number',['12345678901234567890.123456789012345678'],"'12345678901234567890.123456789012345678'"),
 ('date',['2024-02-29'],"'2024-02-29'")])
def test_all_four_types_http_values_stay_data(gateway,method,fmt,kind,values,literal):
    item=endpoint(gateway,sql=f'SELECT id FROM warehouses WHERE {literal} IN (:items) ORDER BY id',parameters=[{'name':'items','type':'array_'+kind}],method=method,request_format=fmt,private=False)
    online(gateway,item)
    if method=='GET':r=gateway.get('/g/acceptance/warehouses',params={'items':json.dumps(values,ensure_ascii=False)})
    elif fmt=='form':r=gateway.post('/g/acceptance/warehouses',data={'items':json.dumps(values,ensure_ascii=False)})
    else:r=gateway.post('/g/acceptance/warehouses',json={'items':values})
    assert r.status_code==200 and r.json()['row_count']==2,r.text


def test_encoded_array_limits_and_nested_json_do_not_become_server_errors(gateway,monkeypatch):
    import httpx._urlparse
    monkeypatch.setattr(httpx._urlparse,"MAX_URL_LENGTH",1_000_000)
    item=endpoint(gateway,sql='SELECT id FROM warehouses WHERE id IN (:ids)',parameters=[{'name':'ids','type':'array_integer'}],private=False)
    online(gateway,item)
    for value in ['['*1100+'0'+']'*1100,'['+' '*64001+']']:
        assert gateway.get('/g/acceptance/warehouses',params={'ids':value}).status_code==422
    assert gateway.get('/g/acceptance/warehouses?ids='+'1'*512001).status_code==413
    edited=gateway.put("/v1/gateway/config/endpoints/"+item["id"],json=fields(item)|{"method":"POST","version":2})
    online(gateway,edited.json())
    response=gateway.post('/g/acceptance/warehouses',content='{"ids":'+'['*1100+'0'+']'*1100+'}',headers={'Content-Type':'application/json'})
    assert response.status_code==422
