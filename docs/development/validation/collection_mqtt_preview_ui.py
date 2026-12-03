"""Local source Runtime and real disposable Broker, synthetic payloads only."""
import argparse
import json
import os
import socket
import subprocess
import threading
import time
from contextlib import closing
from pathlib import Path

import httpx
import paho.mqtt.client as mqtt
import uvicorn


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--broker', type=Path, required=True)
    parser.add_argument('--credential-ui',action='store_true')
    parser.add_argument('--timeout-seconds', type=int, default=600)
    args = parser.parse_args()
    if not 60 <= args.timeout_seconds <= 1800:
        parser.error('timeout must be 60..1800 seconds')
    args.output.mkdir(parents=True, exist_ok=False)
    data = args.output/'data'
    data.mkdir()
    for key in list(os.environ):
        if key.startswith(('JEV_', 'DINGTALK_', 'NX_')):
            del os.environ[key]
    password = 'SyntheticPreviewOnly!123'
    os.environ.update(JEV_ADMIN_PASSWORD=password, JEV_OCR_WARMUP='false', JEV_ATTENDANCE_SCHEDULER_ENABLED='false', JEV_BACKUP_ENABLED='false')
    with closing(socket.socket()) as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    conf = args.output/'mosquitto.conf'
    conf.write_text(f'listener {port} 127.0.0.1\nallow_anonymous true\npersistence false\n',encoding='utf-8')
    broker_log = (args.output/'broker.log').open('wb')
    broker = subprocess.Popen([str(args.broker.resolve()),'-c',str(conf.resolve())],stdout=broker_log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
    server = None
    thread = None
    publisher = None
    try:
        for _ in range(60):
            assert broker.poll() is None
            try:
                with socket.create_connection(('127.0.0.1',port),timeout=.1):
                    break
            except OSError:
                time.sleep(.1)
        publisher = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='ui-synthetic-publisher')
        publisher.connect('127.0.0.1',port)
        publisher.loop_start()
        from jev_workspace.app import create_app
        from jev_workspace.config import Settings
        from jev_workspace.collection.resources import Resources
        from jev_workspace.collection.database_source import DatabaseReadError
        class SyntheticReader:
            def describe(self, namespace, table):
                return {'namespace':'dbo','table':'Facts','fingerprint':'a'*64,'unique_keys':[['id']], 'columns':[{'name':'id','type':'bigint','nullable':False,'length':None},{'name':'label','type':'varchar','nullable':False,'length':80}]}
            def tables(self):
                return {'items':[{'namespace':'dbo','table':'Facts','kind':'BASE TABLE'}], 'truncated':False}
            def validate(self, spec):
                return self.describe(spec.namespace,spec.table)
            def read_page(self,spec):
                mode_path=args.output/'database-mode'
                mode=mode_path.read_text('utf-8').strip() if mode_path.exists() else 'rows'
                if mode=='failure':
                    raise DatabaseReadError('合成来源故障：未连接真实数据库。')
                if mode=='slow':
                    time.sleep(3)
                return [] if mode=='empty' else [{'id':1,'label':'synthetic-private-label'}]
        # Only this isolated process replaces database transport; MQTT is real local.
        Resources.database_reader=lambda *a, **k:SyntheticReader()
        app = create_app(Settings(root=data,frontend_dir=Path.cwd()/'frontend/dist'))
        server = uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=18941,log_level='warning'))
        thread = threading.Thread(target=server.run)
        thread.start()
        with httpx.Client(base_url='http://127.0.0.1:18941') as client:
            for _ in range(80):
                try:
                    response=client.post('/v1/auth/login',json={'username':'admin','password':password})
                    if response.status_code==200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(.25)
            response.raise_for_status()
            client.cookies.clear()
            client.headers['Authorization']='Bearer '+response.json()['access_token']
            response=client.put('/v1/collection/brokers/local',json={'expected_revision':0,'definition':{'name':'Local preview lab','host':'127.0.0.1','port':port,'tls':False}})
            response.raise_for_status()
            response=client.put('/v1/collection/databases/synthetic',json={'expected_revision':1,'definition':{'name':'Synthetic DB UI only','engine':'mssql','host':'127.0.0.1','port':1,'database':'Synthetic','username':'not-live','password':'not-live'}})
            response.raise_for_status()
            if args.credential_ui:
                for kind,identifier,definition,revision in [
                    ('applications','synthetic-app',{'name':'Synthetic credential app','app_key':'synthetic-not-live','app_secret':'SyntheticOriginalAa1!'},2),
                    ('targets','local-target',{'name':'Isolated collection SQLite','engine':'sqlite'},3)]:
                    response=client.put('/v1/collection/'+kind+'/'+identifier,json={'expected_revision':revision,'definition':definition});response.raise_for_status()
                response=client.post('/v1/collection/targets/local-target/initialize',json={'expected_revision':4,'confirm':True});response.raise_for_status()
                definition={'name':'Credential UI fixture - never run','source':{'kind':'dingtalk.attendance','application_ref':'synthetic-app'},'execution':{'lifecycle':'finite','invocation':'schedule','interval_seconds':604800},'sink':{'connection_ref':'local-target','table':'DingDingAttendanceRecordTable'}}
                response=client.post('/v1/collection/tasks',json={'expected_revision':4,'definition':definition});response.raise_for_status();task_id=response.json()['item']['id']
                response=client.post('/v1/collection/tasks/'+task_id+'/publish',json={'expected_revision':5});response.raise_for_status()
                # Explicit synthetic interrupted record to verify operator acknowledgement UI;
                # not an actual failed DingTalk call and never retried by this fixture.
                from jev_workspace.collection.service import RUNS_KEY
                from datetime import UTC,datetime
                app.state.kingdee_service.store.put_setting(RUNS_KEY,[{'id':'synthetic-interrupted-run','task_id':task_id,'version':1,'trigger':'synthetic-fixture','status':'interrupted','created_at':datetime.now(UTC).isoformat(),'message':'Synthetic record for acknowledgement UI only; no network dispatch'}])
            print('READY: source Runtime, real isolated MQTT Broker, synthetic messages',flush=True)
            deadline=time.monotonic()+args.timeout_seconds
            while time.monotonic()<deadline and not (args.output/'ui-done').exists():
                mode=(args.output/'sample-mode').read_text('utf-8').strip() if (args.output/'sample-mode').exists() else 'none'
                if mode in ('json','binary'):
                    payload=b'\xff\x00' if mode=='binary' else b'{"eventId":"synthetic-private-id","temperature":23.5}'
                    publisher.publish('jev-preview/events',payload,qos=1)
                time.sleep(.2)
            report={'synthetic_payloads_only':True,'real_local_broker':True,'database_transport':'synthetic-only','tasks':client.get('/v1/collection/tasks').json()['items'],'checkpoints':client.get('/v1/collection/tasks').json().get('checkpoints',[]),'runs':client.get('/v1/collection/runs').json()['items'],'resources_revision':client.get('/v1/collection/resources').json()['revision'],'broker_pid':broker.pid,'credential_ui':args.credential_ui,'credential_audit':app.state.collection_service.resources.read().get('credential_audit',[])}
            (args.output/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    finally:
        if server:
            server.should_exit=True
        if thread:
            thread.join(30)
            assert not thread.is_alive()
        if publisher:
            publisher.disconnect()
            publisher.loop_stop()
        if broker.poll() is None:
            broker.terminate()
        broker.wait(10)
        broker_log.close()
        (args.output/'shutdown.json').write_text(json.dumps({'runtime_thread_stopped':thread is None or not thread.is_alive(),'broker_stopped':broker.poll() is not None,'broker_pid':broker.pid}),encoding='utf-8')


if __name__=='__main__':
    main()
