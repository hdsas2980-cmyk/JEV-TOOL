"""Isolated source-runtime/built-Web visual check. Not a packaged acceptance."""
import argparse
import json
import os
from pathlib import Path
import sys
from threading import Thread
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'backend/src'))
import httpx
import uvicorn
from jev_workspace.app import create_app
from jev_workspace.config import Settings
from jev_workspace.collection.principals import Principals
from jev_workspace.security import Session

PASSWORD='SyntheticWebAa1!2026'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True,type=Path);parser.add_argument('--port',type=int,default=18941);parser.add_argument('--audit-capacity',action='store_true')
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False);data=out/'data';data.mkdir()
    for key in list(os.environ):
        if key.startswith(('JEV_','NX_','DINGTALK_')):os.environ.pop(key)
    os.environ.update(JEV_ADMIN_PASSWORD=PASSWORD,JEV_ATTENDANCE_SCHEDULER_ENABLED='false',JEV_BACKUP_ENABLED='false')
    app=create_app(Settings(root=data,host='127.0.0.1',port=args.port,deployment_profile='development',frontend_dir=ROOT/'frontend/dist'))
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=args.port,log_level='info'))
    app.state.request_shutdown=lambda:setattr(server,'should_exit',True)
    thread=Thread(target=server.run,name='jev-isolated-authorization-ui',daemon=True);thread.start()
    try:
        deadline=time.monotonic()+35
        while not server.started and thread.is_alive() and time.monotonic()<deadline:time.sleep(.1)
        assert server.started,'Isolated source runtime did not start'
        resources=app.state.collection_service.resources
        for suffix in ('visible','private'):
            resources.save_resource(resources.read()['revision'],'applications',suffix,{'name':'验收应用-'+suffix,'app_key':'synthetic-'+suffix,'app_secret':'SyntheticNeverCall'})
            resources.save_resource(resources.read()['revision'],'targets',suffix,{'name':'验收存储-'+suffix,'engine':'sqlite'})
            resources.save(resources.read()['revision'],{'name':'验收任务-'+suffix,'source':{'kind':'dingtalk.attendance','application_ref':suffix},'sink':{'connection_ref':suffix,'table':'DingDingAttendanceRecordTable'}},'task-'+suffix)
        authority=Principals(resources.store)
        rights=[{'permission':'read','kind':'tasks','ids':['task-visible']},{'permission':'read','kind':'applications','ids':['visible']},{'permission':'read','kind':'targets','ids':['visible']}]
        authority.save(0,'reader',{'name':'采集只读验收','enabled':True,'grants':rights,'password':PASSWORD,'password_confirmation':PASSWORD},Session('',0),create=True)
        if args.audit_capacity:
            from jev_workspace.collection.principals import KEY
            state=authority.read()
            state['audit']=[state['audit'][0]|{'revision':i} for i in range(1,10001)]
            state['revision']=10000
            resources.store.put_setting(KEY,state)
        with httpx.Client(base_url=f'http://127.0.0.1:{args.port}') as client:
            body=client.post('/v1/auth/login',json={'username':'collection:reader','password':PASSWORD}).json()
            assert body['role']=='collection'
            assert client.get('/v1/integration/tasks').status_code==403
            assert [r['id'] for r in client.get('/v1/collection/tasks').json()['items']]==['task-visible']
        (out/'ready.json').write_text(json.dumps({'pid':os.getpid(),'port':args.port,'data':str(data),'scope':'synthetic source runtime with built Web; no source acquisition'},ensure_ascii=False,indent=2),encoding='utf-8')
        print('READY',flush=True)
        deadline=time.monotonic()+1500
        while thread.is_alive() and time.monotonic()<deadline and not (out/'ui-done').exists():time.sleep(.25)
    finally:
        server.should_exit=True;thread.join(30)
        report={'pid':os.getpid(),'stopped':not thread.is_alive(),'ui_done':(out/'ui-done').exists(),'scope':'source runtime with synthetic-only metadata, not a candidate or production run'}
        (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        assert report['stopped'],'Owned runtime did not stop normally'

if __name__=='__main__':main()
