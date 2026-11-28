"""Isolated package acceptance only. Never read or modify production settings."""
import argparse,hashlib,json,os,secrets,socket,subprocess
from pathlib import Path
import httpx
from runtime_layout import runtime_executable
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/launcher-settings-20261126'
DATA=OUT/'installed-test'

def control(action,payload=None):
    env={k:v for k,v in os.environ.items() if not k.startswith(('JEV_','NX_','DINGTALK_','PYTHON'))}
    p=subprocess.run([str(runtime_executable(DATA)),'--root',str(DATA),'--desktop-control',action],input=json.dumps(payload) if payload else None,env=env,capture_output=True,text=True,encoding='utf-8',timeout=100,creationflags=subprocess.CREATE_NO_WINDOW)
    value=json.loads(p.stdout)
    assert value['ok'],value
    assert p.returncode==0
    return value['result']

def prepare(release):
    assert not DATA.exists(),'Do not overwrite prior acceptance'
    for port in [8890,8891]:
        with socket.socket() as s:assert s.connect_ex(('127.0.0.1',port))!=0
    bundle=ROOT/'backend/dist'/release/'jev-workspace';store=ROOT/'backend/release-store/releases'/release
    m=json.loads((store/'manifest.json').read_text(encoding='utf-8'));DATA.mkdir()
    for item in m['files']:
        source=store/'payload'/item['path'];target=DATA/item['path'];target.parent.mkdir(parents=True,exist_ok=True);os.link(source,target)
    (DATA/'BUILD-IDENTITY.json').write_bytes((bundle/'BUILD-IDENTITY.json').read_bytes())
    # Fresh empty business stores and isolated random credentials, no inherited business connections.
    values={'JEV_HOST':'127.0.0.1','JEV_PORT':'8890','JEV_DEPLOYMENT_PROFILE':'development','JEV_DEV_AUTO_LOGIN':'true','JEV_GATEWAY_ENABLED':'true','JEV_GATEWAY_ALLOW_WRITES':'false','JEV_OCR_WARMUP':'false','JEV_COOKIE_SECURE':'false','JEV_ADMIN_SESSION_SECONDS':'28800','JEV_TOKEN_TTL_SECONDS':'600','JEV_ATTENDANCE_SCHEDULER_ENABLED':'false','JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP':'false','JEV_ATTENDANCE_PEOPLE_INTERVAL_SECONDS':'86400','JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS':'3600','JEV_ATTENDANCE_RECORD_LOOKBACK_DAYS':'2','JEV_API_KEY':secrets.token_urlsafe(36)}
    (DATA/'jev.env').write_text('\n'.join(k+'='+v for k,v in values.items())+'\n',encoding='utf-8')
    assert control('status')['status']=='stopped'
    print('Isolated install ready:',DATA)

def verify(port,update=False):
    before=control('settings')
    with httpx.Client(base_url=f'http://127.0.0.1:{port}',trust_env=False,timeout=15) as c:
        session=c.get('/v1/workspace/session');session.raise_for_status();c.headers['X-JEV-CSRF']=session.json()['csrf_token']
        web=c.get('/v1/workspace/settings').json()
        assert web['revision']==before['revision'] and web['groups']==before['groups']
        assert len(web['items'])==16
        for a,b in zip(web['items'],before['items']):
            assert {k:v for k,v in a.items() if k!='effective_value'}=={k:v for k,v in b.items() if k!='effective_value'}
        report={'port':port,'same_schema':True,'same_revision':True,'same_saved_values':True,'items':len(web['items']),'active_port':next(x for x in web['items'] if x['key']=='JEV_PORT')['effective_value']}
        if update:
            r=c.put('/v1/workspace/settings',json={'expected_revision':web['revision'],'values':{'JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS':'3660'}});r.raise_for_status()
            desktop=control('settings');assert desktop['revision']==r.json()['revision']
            assert next(x for x in desktop['items'] if x['key']=='JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS')['value']=='3660'
            stale=c.put('/v1/workspace/settings',json={'expected_revision':web['revision'],'values':{'JEV_PORT':'8892'}});assert stale.status_code==409
            report.update(web_save_desktop_read=True,stale_revision_rejected=True)
        assert c.get('/v1/integration/tasks').status_code==200
    (OUT/f'http-equality-{port}.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(report)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['prepare','verify','stop']);p.add_argument('--release');p.add_argument('--port',type=int,default=8890);p.add_argument('--update',action='store_true');a=p.parse_args()
    if a.action=='prepare':prepare(a.release)
    elif a.action=='verify':verify(a.port,a.update)
    else:print(control('stop'))
