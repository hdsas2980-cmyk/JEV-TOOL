"""G5 actual-EXE verification. Only the explicit isolated gateway-qa profile is used."""
import argparse, hashlib, json, os, socket, sqlite3, subprocess, time
from pathlib import Path
import httpx
from runtime_layout import runtime_executable
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/gateway-g5-launcher-20261125'
STORE=ROOT/'backend/release-store'
PROFILE=STORE/'profiles/gateway-qa'
DATA=PROFILE/'data'

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(name,value):(OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
def main():
    parser=argparse.ArgumentParser();parser.add_argument('phase',choices=['prepare','runtime','guards']);parser.add_argument('--release',required=True);args=parser.parse_args()
    exe=runtime_executable(STORE/'releases'/args.release/'payload')
    checks=[]
    def control(action,expect=True,**extra):
        request={'action':action,**extra}
        run=subprocess.run([str(exe),'--release-store',str(STORE),'--release-control',json.dumps(request)],capture_output=True,text=True,encoding='utf-8',timeout=100,creationflags=subprocess.CREATE_NO_WINDOW)
        result=json.loads(run.stdout)
        assert result['ok']==expect,(action,result)
        checks.append({'action':action,'ok':result['ok'],'detail':result.get('error','verified')})
        return result.get('result',result)
    status=control('status',profile='gateway-qa');profile=status['profile'];revision=profile['revision']
    assert profile['test_only'] and profile['port']==8884 and profile['host']=='127.0.0.1'
    assert not socket_open(8766),'Formal port must remain stopped'
    if args.phase=='prepare':
        assert status['status']=='stopped'
        sandbox=DATA/'gateway/sandbox';sandbox.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(sandbox/'g5-acceptance.db') as db:
            db.execute('CREATE TABLE IF NOT EXISTS acceptance(id INTEGER PRIMARY KEY,name TEXT,day TEXT)')
            if not db.execute('SELECT COUNT(*) FROM acceptance').fetchone()[0]:db.execute("INSERT INTO acceptance VALUES(1,'隔离验收仓库','2024-02-29')")
        with sqlite3.connect(DATA/'g5-preservation.sqlite3') as db:
            db.execute('CREATE TABLE IF NOT EXISTS evidence(value TEXT)')
            if not db.execute('SELECT COUNT(*) FROM evidence').fetchone()[0]:db.execute("INSERT INTO evidence VALUES('preserve across code switches')")
        checks.append({'preservation_sha256':sha(DATA/'g5-preservation.sqlite3'),'env_sha256':sha(DATA/'jev.env')})
    elif args.phase=='runtime':
        assert status['status']=='running' and profile['release_id']==args.release
        with httpx.Client(base_url='http://127.0.0.1:8884',timeout=20,trust_env=False) as client:
            session=client.get('/v1/workspace/session');session.raise_for_status();client.headers['X-JEV-CSRF']=session.json()['csrf_token']
            assert client.get('/v1/workspace/status').json()['ready']
            assert client.get('/v1/integration/tasks').status_code==200
            assert client.get('/').status_code==200
            data=client.get('/v1/gateway/workspace').json();assert not data['capabilities']['writes']
            assert not data['endpoints'],'Use a fresh fixture, never overwrite existing interfaces'
            def post(path,payload):
                response=client.post('/v1/gateway'+path,json=payload);assert response.status_code==200,response.text;return response.json()
            src=post('/config/sources',{'name':'G5 隔离验收数据','driver':'sqlite','database':'g5-acceptance.db','allow_writes':False})
            post('/sources/'+src['id']+'/test',{})
            app=post('/config/apps',{'name':'G5 隔离调用应用','groups':['default']})
            auth={'Authorization':'Bearer '+app['credential'],'X-Forwarded-For':'203.0.113.9'}
            dates=post('/config/endpoints',{'name':'日期查询 · G5验收','path':'g5/dates','source_id':src['id'],'sql':'SELECT id,name,day FROM acceptance WHERE day=:day','parameters':[{'name':'day','type':'date','default':'2024-02-29','description':'日期，YYYY-MM-DD'}]})
            form=post('/config/endpoints',{'name':'表单回显 · G5验收','path':'g5/form','method':'POST','request_format':'form','source_id':src['id'],'sql':'SELECT :text AS text, :count AS count, :flag AS flag, :day AS day','parameters':[{'name':'text','type':'string'},{'name':'count','type':'integer'},{'name':'flag','type':'boolean'},{'name':'day','type':'date','default':'2024-02-29'}]})
            for item in (dates,form):post('/endpoints/'+item['id']+'/state',{'enabled':True,'version':item['version']})
            base=client.get('/v1/gateway/logs',params={'scope':'http'}).json()['total']
            r=client.get('/g/g5/dates',headers=auth);assert r.status_code==200 and r.json()['rows'][0]['day']=='2024-02-29';assert r.headers['X-JEV-Trace']==r.json()['trace_id']
            r=client.get('/g/g5/dates',params={'day':'2023-02-29'},headers=auth);assert r.status_code==422
            r=client.post('/g/g5/form',data={'text':'中文 + % &=','count':'0','flag':'false'},headers=auth)
            assert r.status_code==200,r.text
            assert r.json()['rows']==[{'text':'中文 + % &=','count':0,'flag':0,'day':'2024-02-29'}]
            for content,code,headers in [('text=a&text=b',422,{'Content-Type':'application/x-www-form-urlencoded'}),('text=%GG',422,{'Content-Type':'application/x-www-form-urlencoded'}),('{}',415,{'Content-Type':'application/json'}),('x'*512001,413,{'Content-Type':'application/x-www-form-urlencoded'})]:
                r=client.post('/g/g5/form',content=content,headers=auth|headers);assert r.status_code==code,(r.status_code,r.text)
            assert client.get('/g/g5/dates').status_code==401
            logs=client.get('/v1/gateway/logs',params={'scope':'http','size':100}).json()
            assert logs['total']-base==8
            assert all(x['client_ip']=='127.0.0.1' for x in logs['items'])
            assert len({x['trace_id'] for x in logs['items']})==len(logs['items'])
            assert logs['rankings']['apps'][0]['key']==app['id']
            assert logs['rankings']['ips'][0]['key']=='127.0.0.1' and logs['rankings']['ips'][0]['total']==8
            assert logs['audit']['failed']==logs['audit']['dropped']==0
            assert app['credential'] not in json.dumps(logs)
            checks.append({'runtime_pid':status['pid'],'release':profile['release_id'],'date_native_sqlite':True,'form_utf8_roundtrip':True,'http_records':logs['total']-base,'spoofed_forward_header_ignored':True,'rankings':logs['rankings'],'audit':logs['audit']})
    else:
        assert status['status']=='stopped'
        before=sha(PROFILE/'profile.json');env=(DATA/'jev.env').read_bytes()
        control('start',False,profile='gateway-qa',revision=revision-1)
        control('set-port',False,profile='gateway-qa',revision=revision,port=8766)
        with socket.socket() as blocker:
            blocker.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1);blocker.bind(('127.0.0.1',8884));blocker.listen(1)
            result=control('start',False,profile='gateway-qa',revision=revision)
            assert socket_open(8884),'Unrelated listener must survive'
        try:
            (DATA/'jev.env').write_bytes(env+b'\n# deliberate isolated config drift\n')
            control('start',False,profile='gateway-qa',revision=revision)
        finally:(DATA/'jev.env').write_bytes(env)
        extra=exe.parent/'g5-unexpected-file.txt';assert not extra.exists()
        try:
            extra.write_text('temporary file-set drift probe')
            control('start',False,profile='gateway-qa',revision=revision)
        finally:extra.unlink(missing_ok=True)
        control('select',False,profile='gateway-qa',revision=revision,release_id='release-20261125-163754')
        assert sha(PROFILE/'profile.json')==before,'Refusals must not alter selection'
        control('verify',release_id=args.release)
        final=control('status',profile='gateway-qa');assert final['status']=='stopped'
        assert not socket_open(8884) and not socket_open(8766)
        checks.append({'profile_unchanged':True,'config_restored':sha(DATA/'jev.env')==hashlib.sha256(env).hexdigest(),'all_test_ports_stopped':True})
    save('actual-exe-'+args.phase+'.json',{'phase':args.phase,'release':args.release,'checks':checks,'completed_at':time.strftime('%Y-%m-%dT%H:%M:%S%z')})
    print(json.dumps({'phase':args.phase,'checks':len(checks),'passed':True}))

def socket_open(port):
    with socket.socket() as sock:return sock.connect_ex(('127.0.0.1',port))==0
if __name__=='__main__':main()
