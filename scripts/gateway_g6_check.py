"""G6-1 actual candidate acceptance. Explicit new local QA profile; no real DB."""
import argparse, hashlib, json, os, socket, sqlite3, subprocess, time
from pathlib import Path
import httpx
from runtime_layout import runtime_executable
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/gateway-g6-1-20261126'
STORE=ROOT/'backend/release-store'
NAME='gateway-g6-qa'
PORT=8886
PROFILE=STORE/'profiles'/NAME
DATA=PROFILE/'data'
BASELINE='release-20261125-171947'

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(name,value):(OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
def listening(port):
    with socket.socket() as s:return s.connect_ex(('127.0.0.1',port))==0

def main():
    global OUT, NAME, PORT, PROFILE, DATA
    parser=argparse.ArgumentParser();parser.add_argument('phase',choices=['prepare','start','runtime','stop','guards']);parser.add_argument('--release',required=True)
    parser.add_argument('--profile', default=NAME);parser.add_argument('--port',type=int,default=PORT);parser.add_argument('--output',type=Path,default=OUT)
    args=parser.parse_args()
    import re
    assert re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}',args.profile) and '..' not in args.profile
    assert 1024<=args.port<=65535 and args.port!=8766
    assert re.fullmatch(r'release-[0-9-]+',args.release)
    NAME=args.profile;PORT=args.port;OUT=args.output.resolve();PROFILE=STORE/'profiles'/NAME;DATA=PROFILE/'data'
    assert OUT.is_relative_to(ROOT/'artifacts'), 'Evidence output must stay in project artifacts'
    OUT.mkdir(parents=True,exist_ok=True)
    exe=runtime_executable(STORE/'releases'/args.release/'payload')
    checks=[]
    def control(action,expect=True,**kw):
        proc=subprocess.run([str(exe),'--release-store',str(STORE),'--release-control',json.dumps({'action':action,**kw})],capture_output=True,text=True,encoding='utf-8',timeout=100,creationflags=subprocess.CREATE_NO_WINDOW)
        value=json.loads(proc.stdout);assert value['ok']==expect,(action,value)
        checks.append({'action':action,'ok':value['ok'],'detail':value.get('error','verified')})
        return value.get('result',value)
    assert not listening(8766),'Formal service must stay stopped'
    if args.phase=='prepare':
        assert not PROFILE.exists(),'Never replace an existing profile or fixtures'
        assert not listening(PORT),'Temporary port already occupied'
        control('verify',release_id=args.release)
        control('create-profile',profile=NAME,release_id=BASELINE,port=PORT,test_only=True)
        # Empty/new data is compatible with both versions; switching is code-only.
        p=control('status',profile=NAME)['profile'];env_before=sha(DATA/'jev.env')
        p=control('select',profile=NAME,release_id=args.release,revision=p['revision'])
        p=control('status',profile=NAME)['profile']
        control('rollback',profile=NAME,revision=p['revision'])
        p=control('status',profile=NAME)['profile'];assert p['release_id']==BASELINE
        control('select',profile=NAME,release_id=args.release,revision=p['revision'])
        assert sha(DATA/'jev.env')==env_before
        sandbox=DATA/'gateway/sandbox';sandbox.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(sandbox/'g6-acceptance.db') as db:
            db.executescript("CREATE TABLE warehouses(id INTEGER PRIMARY KEY,name TEXT,day TEXT); INSERT INTO warehouses VALUES(1,'华东仓库','2024-02-29'),(2,'华南仓库','2024-03-01');")
        save('qa-preservation-before.json',{'env_sha256':env_before,'sandbox_sha256':sha(sandbox/'g6-acceptance.db')})
        checks.append({'compatible_rollback_before_new_configs':True,'env_preserved':True})
    elif args.phase in {'start','stop'}:
        status=control('status',profile=NAME);p=status['profile']
        assert p['port']==PORT and p['test_only'] and p['release_id']==args.release
        control(args.phase,profile=NAME,revision=p['revision'])
        status=control('status',profile=NAME)
        assert status['status']==('running' if args.phase=='start' else 'stopped'),status
    elif args.phase=='runtime':
        status=control('status',profile=NAME);assert status['status']=='running' and status['profile']['release_id']==args.release
        with httpx.Client(base_url=f'http://127.0.0.1:{PORT}',timeout=20,trust_env=False) as client:
            session=client.get('/v1/workspace/session');session.raise_for_status();client.headers['X-JEV-CSRF']=session.json()['csrf_token']
            assert client.get('/v1/workspace/status').json()['ready']
            assert client.get('/v1/integration/tasks').status_code==200
            work=client.get('/v1/gateway/workspace').json();assert work['capabilities']['multiple_queries'] and not work['capabilities']['writes']
            assert not work['endpoints'],'Runtime fixture must start empty'
            def post(path,payload):
                r=client.post('/v1/gateway'+path,json=payload);assert r.status_code==200,r.text;return r.json()
            src=post('/config/sources',{'name':'G6 独立只读验收库','driver':'sqlite','database':'g6-acceptance.db'})
            assert post('/sources/'+src['id']+'/test',{})['connected']
            app=post('/config/apps',{'name':'G6 验收调用方','groups':['default']});auth={'Authorization':'Bearer '+app['credential']}
            base={'source_id':src['id'],'parameters':[{'name':'min_id','type':'integer','default':1}],'max_rows':3}
            multi=post('/config/endpoints',base|{'name':'仓库明细与汇总 · 多结果集','path':'g6/warehouses','multiple_queries':True,'sql':'SELECT id, name, day FROM warehouses WHERE id >= :min_id ORDER BY id;\nSELECT COUNT(*) AS warehouse_count FROM warehouses WHERE id >= :min_id;\nSELECT id, name FROM warehouses WHERE id < 0'})
            single=post('/config/endpoints',base|{'name':'单查询兼容 · G6','path':'g6/single','sql':'SELECT id, name FROM warehouses WHERE id >= :min_id ORDER BY id'})
            failed=post('/config/endpoints',base|{'name':'后段失败 · 隔离验收','path':'g6/failure','multiple_queries':True,'sql':'SELECT :min_id AS first_result; SELECT bad FROM missing_table'})
            for item in [multi,single,failed]:post('/endpoints/'+item['id']+'/state',{'enabled':True,'version':item['version']})
            assert client.get('/g/g6/warehouses').status_code==401
            r=client.get('/g/g6/warehouses',headers=auth);assert r.status_code==200,r.text
            data=r.json();assert data['row_count']==3 and len(data['result_sets'])==3 and data['result_sets'][1]['rows']==[{'warehouse_count':2}]
            assert data['result_sets'][2]['rows']==[] and not data['truncated']
            checks.append({'multi_http':True,'trace_id':data['trace_id'],'total_rows':3,'result_sets':3})
            old=client.get('/g/g6/single',headers=auth).json();assert set(old)=={'columns','rows','row_count','truncated','committed','trace_id','duration_ms'}
            assert client.get('/g/g6/warehouses?min_id=bad',headers=auth).status_code==422
            r=client.get('/g/g6/failure',headers=auth);assert r.status_code==502 and 'result_sets' not in r.json()
            checks.append({'single_shape_unchanged':True,'invalid_parameter_422':True,'later_failure_no_partial_502':True})
            export=client.get('/v1/gateway/export').json();config=next(x for x in export['endpoints'] if x['path']=='g6/warehouses');assert config['multiple_queries']
            truncated=post('/sql/execute',{'endpoint':config|{'max_rows':1},'values':{}})
            assert truncated['row_count']==1 and [x['truncated'] for x in truncated['result_sets']]==[True,True,False]
            eight=post('/sql/execute',{'endpoint':config|{'sql':';'.join(f'SELECT {i} AS value' for i in range(1,9)),'parameters':[],'max_rows':8},'values':{}})
            assert len(eight['result_sets'])==8 and eight['row_count']==8
            r=client.post('/v1/gateway/sql/execute',json={'endpoint':config|{'sql':'SELECT hex(zeroblob(550000)) AS data; SELECT hex(zeroblob(550000)) AS data','parameters':[]},'values':{}})
            assert r.status_code==413 and 'result_sets' not in r.json()
            checks.append({'shared_rows':True,'eight_sets':True,'shared_bytes_413':True})
            exported={'format':'jev-gateway-v1','endpoints':[config|{'path':'g6/imported','name':'导入保留多查询 · G6'}]}
            mapping={'payload':exported,'source_map':{src['id']:src['id']},'group_map':{'default':'default'}}
            preview=post('/import/preview',mapping);assert preview['valid']
            post('/import/commit',mapping|{'preview_token':preview['preview_token']})
            imported=next(x for x in client.get('/v1/gateway/workspace').json()['endpoints'] if x['path']=='g6/imported')
            assert imported['multiple_queries'] and not imported['enabled']
            logs=client.get('/v1/gateway/logs?scope=http').json();assert logs['total']==5
            assert any(x['status']==502 and x['row_count']==0 for x in logs['items'])
            assert 'SELECT' not in json.dumps(logs) and app['credential'] not in json.dumps(logs)
            checks.append({'mapped_import_offline':True,'http_audit_total':logs['total'],'failure_logged_zero_rows':True,'core_and_integration_available':True})
            save('runtime-results.json',{'multi':data,'truncated':truncated,'eight':eight,'http_logs':logs})
    else:
        status=control('status',profile=NAME);assert status['status']=='stopped'
        p=status['profile'];revision=p['revision'];before=sha(PROFILE/'profile.json')
        for action in (['rollback','select'] if p.get('previous_release_id')==BASELINE else ['select']):
            kw={'profile':NAME,'revision':revision}
            if action=='select':kw['release_id']=BASELINE
            refusal=control(action,False,**kw);assert 'multiple_queries' in refusal['error'],refusal
            assert sha(PROFILE/'profile.json')==before
        control('start',False,profile=NAME,revision=revision-1)
        with socket.socket() as occupied:
            occupied.bind(('127.0.0.1',PORT));occupied.listen()
            refusal=control('start',False,profile=NAME,revision=revision);assert '端口' in refusal['error']
            assert occupied.getsockname()[1]==PORT
        env=DATA/'jev.env';original=env.read_bytes()
        try:
            env.write_bytes(original+b'\n# deliberate QA drift\n')
            refusal=control('start',False,profile=NAME,revision=revision);assert '漂移' in refusal['error']
        finally:env.write_bytes(original)
        extra=exe.parent/'unexpected-g6-file.txt'
        assert not extra.exists()
        try:
            extra.write_text('isolated manifest rejection probe',encoding='utf-8')
            refusal=control('start',False,profile=NAME,revision=revision)
        finally:extra.unlink(missing_ok=True)
        assert sha(PROFILE/'profile.json')==before
        control('verify',release_id=args.release)
        expected=json.loads((OUT/'qa-preservation-before.json').read_text())
        assert sha(DATA/'jev.env')==expected['env_sha256']
        assert sha(DATA/'gateway/sandbox/g6-acceptance.db')==expected['sandbox_sha256']
        assert not listening(PORT) and not listening(8766)
        checks.append({'selection_unchanged':True,'sandbox_and_env_unchanged':True,'temporary_port_stopped':True})
    save('actual-exe-'+args.phase+'.json',{'phase':args.phase,'release':args.release,'profile':NAME,'port':PORT,'checks':checks,'at':time.strftime('%Y-%m-%dT%H:%M:%S%z')})
    print(json.dumps({'phase':args.phase,'checks':len(checks),'passed':True}))
if __name__=='__main__':main()
