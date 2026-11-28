"""G6 actual EXE isolation/auth regression; no production data, no SQL writes, native stop."""
import argparse,json,os,secrets,socket,subprocess,time
from pathlib import Path
import httpx
from runtime_layout import runtime_executable
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/gateway-g6-1-20261126'

def main():
 global OUT
 p=argparse.ArgumentParser();p.add_argument('--release',required=True);p.add_argument('--output',type=Path,default=OUT);args=p.parse_args()
 import re
 assert re.fullmatch(r'release-[0-9-]+',args.release)
 OUT=args.output.resolve();assert OUT.is_relative_to(ROOT/'artifacts');OUT.mkdir(parents=True,exist_ok=True)
 release=ROOT/'backend/release-store/releases'/args.release
 manifest=json.loads((release/'manifest.json').read_text(encoding='utf-8'));exe=runtime_executable(release/'payload')
 report=[]
 for scenario in ['disabled','corrupt','production-auth']:
  with socket.socket() as probe:assert probe.connect_ex(('127.0.0.1',8885))!=0,'Port occupied; nothing stopped'
  data=OUT/('isolated-'+scenario);assert not data.exists(),'Never overwrite previous run';data.mkdir()
  password=secrets.token_urlsafe(32);development=scenario!='production-auth'
  values={'JEV_HOST':'127.0.0.1','JEV_PORT':'8885','JEV_DEPLOYMENT_PROFILE':'development' if development else 'production','JEV_DEV_AUTO_LOGIN':str(development).lower(),'JEV_GATEWAY_ENABLED':str(scenario!='disabled').lower(),'JEV_GATEWAY_ALLOW_WRITES':'false','JEV_OCR_WARMUP':'false','JEV_ATTENDANCE_SCHEDULER_ENABLED':'false','JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP':'false','JEV_ADMIN_PASSWORD':password,'JEV_API_KEY':secrets.token_urlsafe(32)}
  (data/'jev.env').write_text('\n'.join(k+'='+v for k,v in values.items())+'\n',encoding='utf-8')
  if scenario=='corrupt':(data/'gateway').mkdir();(data/'gateway/gateway.sqlite3').write_bytes(b'isolated invalid gateway metadata')
  env={k:v for k,v in os.environ.items() if not k.startswith(('JEV_','NX_','DINGTALK_','PYTHONPATH','PYTHONHOME'))}
  with (data/'process-output.txt').open('wb') as log:
   proc=subprocess.Popen([str(exe),'--root',str(data),'--host','127.0.0.1','--port','8885','--frontend',str(release/'payload/frontend'),'--release-id',args.release,'--release-content-hash',manifest['content_hash']],env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
   try:
    with httpx.Client(base_url='http://127.0.0.1:8885',trust_env=False,timeout=10) as client:
     for _ in range(60):
      assert proc.poll() is None,'Isolated EXE exited'
      try:
       r=client.get('/v1/workspace/session')
       if r.status_code==200:break
      except httpx.TransportError:pass
      time.sleep(.25)
     else:raise AssertionError('Startup timeout')
     if not development:
      assert client.get('/v1/gateway/workspace').status_code==401
      r=client.post('/v1/workspace/login',json={'password':password});r.raise_for_status()
     client.headers['X-JEV-CSRF']=r.json()['csrf_token']
     assert client.get('/v1/workspace/status').json()['ready']
     assert client.get('/v1/integration/tasks').status_code==200
     gateway=client.get('/v1/gateway/workspace');assert gateway.status_code==(200 if not development else 503),gateway.text
     if not development:assert not gateway.json()['capabilities']['writes'] and not gateway.json()['capabilities']['sqlite']
     assert client.get('/v1/workspace/status').json()['ready']
     report.append({'scenario':scenario,'pid':proc.pid,'gateway_status':gateway.status_code,'core_ready_before_and_after':True,'integration_200':True})
   finally:
    stopped=subprocess.run([str(exe),'--root',str(data),'--control','stop','--control-json'],env=env,capture_output=True,text=True,encoding='utf-8',timeout=60,creationflags=subprocess.CREATE_NO_WINDOW)
    proc.wait(timeout=40)
    assert stopped.returncode==0,stopped.stdout
    assert proc.poll() is not None
    if report and report[-1]['scenario']==scenario:report[-1]['native_stop_verified']=True
  with socket.socket() as probe:assert probe.connect_ex(('127.0.0.1',8885))!=0,'Temporary port leaked'
 (OUT/'actual-exe-isolation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps({'passed':len(report),'temporary_port_stopped':True}))
if __name__=='__main__':main()
