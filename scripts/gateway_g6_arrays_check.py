"""G6-2 EXE acceptance: one new QA profile, SQLite only, explicit native stop."""
import argparse, hashlib, json, os, socket, subprocess, sys, time
from pathlib import Path
import httpx
import gateway_g6_check as base
from runtime_layout import runtime_executable
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/gateway-g6-2-20261126'
STORE=ROOT/'backend/release-store'
NAME='gateway-g6-arrays';PORT=8888;BASELINE='release-20261126-075758'
PROFILE=STORE/'profiles'/NAME;DATA=PROFILE/'data'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(name,value):(OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
def fields(item):return {k:v for k,v in item.items() if k not in {'id','created_at','updated_at','enabled','source_version','version'}}
def main():
    p=argparse.ArgumentParser();p.add_argument('phase',choices=['prepare','start','runtime','stop','guards']);p.add_argument('--release',required=True);args=p.parse_args()
    assert args.release.startswith('release-') and (STORE/'releases'/args.release/'manifest.json').is_file()
    if args.phase in {'prepare','start','stop'}:
        base.BASELINE=BASELINE
        sys.argv=[sys.argv[0],args.phase,'--release',args.release,'--profile',NAME,'--port',str(PORT),'--output',str(OUT)]
        return base.main()
    exe=runtime_executable(STORE/'releases'/args.release/'payload');checks=[]
    def control(action,expect=True,**kw):
        proc=subprocess.run([str(exe),'--release-store',str(STORE),'--release-control',json.dumps({'action':action,**kw})],capture_output=True,text=True,encoding='utf-8',timeout=100,creationflags=subprocess.CREATE_NO_WINDOW)
        value=json.loads(proc.stdout);assert value['ok']==expect,(action,value)
        checks.append({'action':action,'ok':value['ok'],'detail':value.get('error','verified')})
        return value.get('result',value)
    assert not base.listening(8766)
    if args.phase=='runtime':
        assert control('status',profile=NAME)['status']=='running'
        with httpx.Client(base_url=f'http://127.0.0.1:{PORT}',timeout=20,trust_env=False) as c:
            session=c.get('/v1/workspace/session');session.raise_for_status();c.headers['X-JEV-CSRF']=session.json()['csrf_token']
            assert c.get('/v1/workspace/status').json()['ready'] and c.get('/v1/integration/tasks').status_code==200
            work=c.get('/v1/gateway/workspace').json();assert work['capabilities']['array_parameters'] and not work['capabilities']['writes'] and not work['endpoints']
            def post(path,payload):
                r=c.post('/v1/gateway'+path,json=payload);assert r.status_code==200,r.text;return r.json()
            src=post('/config/sources',{'name':'G6-2 数组 · 隔离验收库','driver':'sqlite','database':'g6-acceptance.db'})
            assert post('/sources/'+src['id']+'/test',{})['connected']
            app=post('/config/apps',{'name':'数组验收调用方','groups':['default']});auth={'Authorization':'Bearer '+app['credential']}
            params=[{'name':'ids','type':'array_integer','default':[1,2],'description':'仓库编号；大整数用字符串'},
                    {'name':'names','type':'array_string','default':['华东仓库','华南仓库'],'description':'仓库名称列表'},
                    {'name':'prices','type':'array_number','default':['1.25','12345678901234567890.123456789012345678'],'description':'精确小数使用字符串'},
                    {'name':'days','type':'array_date','default':['2024-02-29','2024-03-01'],'description':'严格 YYYY-MM-DD'}]
            params=[dict(required=True,**p) for p in params]
            sql="SELECT id, name, day FROM warehouses\nWHERE id IN (:ids) AND name IN (:names)\n  AND '1.25' IN (:prices) AND day IN (:days) ORDER BY id;\nSELECT COUNT(*) AS warehouse_count FROM warehouses WHERE id IN (:ids)"
            values={p['name']:p['default'] for p in params}
            items=[];results=[]
            for key,method,fmt in [('get','GET','json'),('json','POST','json'),('form','POST','form')]:
                item=post('/config/endpoints',{'name':f'四类数组 · {key.upper()}','path':'g6/arrays/'+key,'source_id':src['id'],'method':method,'request_format':fmt,'sql':sql,'parameters':params,'multiple_queries':True,'max_rows':10,'private':True})
                items.append(item);post('/endpoints/'+item['id']+'/state',{'enabled':True,'version':item['version']})
                def call(v,headers=auth):
                    if method=='GET':return c.get('/g/'+item['path'],params={k:json.dumps(x,ensure_ascii=False) for k,x in v.items()},headers=headers)
                    if fmt=='form':return c.post('/g/'+item['path'],content=httpx.QueryParams({k:json.dumps(x,ensure_ascii=False) for k,x in v.items()}).__str__(),headers=headers|{'Content-Type':'application/x-www-form-urlencoded'})
                    return c.post('/g/'+item['path'],json=v,headers=headers)
                assert call(values,{}).status_code==401
                result=call(values);assert result.status_code==200,result.text
                assert [x['row_count'] for x in result.json()['result_sets']]==[2,1]
                assert call({}).json()['row_count']==3
                assert call(values|{'ids':['9223372036854775807',1]}).json()['result_sets'][0]['row_count']==1
                for field,bad in [('ids',[]),('ids',None),('ids',[None]),('ids',[[1]]),('ids',['9223372036854775808']),('days',['2023-02-29']),('prices',['1e39']),('names',[True])]:
                    r=call(values|{field:bad});assert r.status_code==422,r.text
                injected=call(values|{'names':["'); DROP TABLE warehouses;--"]})
                assert injected.status_code==200 and injected.json()['result_sets'][0]['row_count']==0
                assert call(values).json()['result_sets'][0]['row_count']==2
                if method=='GET':dup=c.get('/g/'+item['path']+'?ids=[1]&ids=[2]',headers=auth)
                elif fmt=='form':dup=c.post('/g/'+item['path'],content='ids=%5B1%5D&ids=%5B2%5D',headers=auth|{'Content-Type':'application/x-www-form-urlencoded'})
                else:dup=c.post('/g/'+item['path'],content='{"ids":[1],"ids":[2]}',headers=auth|{'Content-Type':'application/json'})
                assert dup.status_code==422
                results.append({'format':key,'result':result.json(),'four_types':True,'defaults':True,'invalid_cases':8,'duplicate_rejected':True,'sql_injection_stays_data':True,'bigint_string':True})
            config=fields(items[0]);preview=post('/sql/execute',{'endpoint':config,'values':values});assert preview['row_count']==3
            invalid=c.post('/v1/gateway/sql/execute',json={'endpoint':config,'values':values|{'ids':'[1,2]'}});assert invalid.status_code==422
            budget=config|{'parameters':[params[0]],'sql':'SELECT 1 WHERE '+' OR '.join(['1 IN (:ids)']*10),'multiple_queries':False}
            r=c.post('/v1/gateway/sql/execute',json={'endpoint':budget,'values':{'ids':list(range(100))}});assert r.status_code==422 and '900' in r.text
            exported=c.get('/v1/gateway/export').json();row=next(x for x in exported['endpoints'] if x['path']==config['path']);assert row['parameters']==params
            payload={'format':'jev-gateway-v1','endpoints':[row|{'path':'g6/arrays/imported','name':'导入保留四类数组'}]}
            mapped={'payload':payload,'source_map':{src['id']:src['id']},'group_map':{'default':'default'}}
            pre=post('/import/preview',mapped);assert pre['valid'];post('/import/commit',mapped|{'preview_token':pre['preview_token']})
            imported=next(x for x in c.get('/v1/gateway/workspace').json()['endpoints'] if x['path']=='g6/arrays/imported');assert not imported['enabled'] and imported['parameters']==params
            # Leave the primary editor fixture offline with versioned edit/reload evidence.
            edited=c.put('/v1/gateway/config/endpoints/'+items[0]['id'],json=config|{'version':2,'description':'G6-2 四类数组：解析 → 默认值 → 调试 → 保存 → HTTP → 导入/文档'});assert edited.status_code==200 and not edited.json()['enabled']
            logs=c.get('/v1/gateway/logs?scope=http&size=100').json();assert logs['total']>=45
            assert 'SELECT' not in json.dumps(logs) and app['credential'] not in json.dumps(logs)
            ui=post('/config/endpoints',config|{'name':'表单数组 · UI回归','path':'g6/arrays/ui','method':'POST','request_format':'form','private':False,'description':'仅隔离本机UI验收；不得部署生产'})
            post('/endpoints/'+ui['id']+'/state',{'enabled':True,'version':ui['version']})
            save('runtime-results.json',{'http':results,'preview':preview,'shared_binding_budget_422':True,'mapped_import_offline':True,'edit_offline':True,'core_and_integration_available':True,'audit_total':logs['total']})
            save('ui-fixtures.json',{'primary_id':items[0]['id'],'parameters':params,'sql':sql,'values':values,'source_id':src['id']})
            checks.append({'http_formats':3,'array_types_per_format':4,'mapped_import_offline':True,'errors_and_recovery':True})
    else:
        status=control('status',profile=NAME);assert status['status']=='stopped';p=status['profile'];rev=p['revision'];before=sha(PROFILE/'profile.json')
        for action in ['rollback','select']:
            kw={'profile':NAME,'revision':rev}
            if action=='select':kw['release_id']=BASELINE
            refusal=control(action,False,**kw);assert 'array_parameters' in refusal['error'];assert sha(PROFILE/'profile.json')==before
        control('start',False,profile=NAME,revision=rev-1)
        with socket.socket() as occupied:
            occupied.bind(('127.0.0.1',PORT));occupied.listen()
            refusal=control('start',False,profile=NAME,revision=rev);assert '端口' in refusal['error']
        env=DATA/'jev.env';original=env.read_bytes()
        try:
            env.write_bytes(original+b'\n# isolated G6-2 drift probe\n');refusal=control('start',False,profile=NAME,revision=rev);assert '漂移' in refusal['error']
        finally:env.write_bytes(original)
        extra=exe.parent/'unexpected-g6-array-probe.txt';assert not extra.exists()
        try:
            extra.write_text('new unshared test file',encoding='utf-8');control('start',False,profile=NAME,revision=rev)
        finally:extra.unlink(missing_ok=True)
        control('verify',release_id=args.release)
        expected=json.loads((OUT/'qa-preservation-before.json').read_text())
        assert sha(env)==expected['env_sha256'] and sha(DATA/'gateway/sandbox/g6-acceptance.db')==expected['sandbox_sha256']
        assert sha(PROFILE/'profile.json')==before and not base.listening(PORT) and not base.listening(8766)
        checks.append({'array_downgrade_guard':True,'unchanged_profile':True,'sandbox_and_env_preserved':True,'stopped':True})
    save('actual-exe-'+args.phase+'.json',{'phase':args.phase,'release':args.release,'profile':NAME,'port':PORT,'checks':checks,'at':time.strftime('%Y-%m-%dT%H:%M:%S%z')})
    print(json.dumps({'phase':args.phase,'checks':len(checks),'passed':True}))
if __name__=='__main__':main()
