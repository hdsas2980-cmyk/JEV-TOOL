"""Source Runtime + built frontend; explicit synthetic DingTalk transport only."""
import argparse
import json
import os
import threading
import time
from pathlib import Path

import httpx
import uvicorn


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--port', type=int, default=18941)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    data = args.output / 'data'
    data.mkdir()
    for key in list(os.environ):
        if key.startswith(('JEV_', 'DINGTALK_', 'NX_')):
            del os.environ[key]
    password = 'SyntheticPreviewOnly!123'
    os.environ.update(JEV_ADMIN_PASSWORD=password, JEV_OCR_WARMUP='false', JEV_ATTENDANCE_SCHEDULER_ENABLED='false', JEV_BACKUP_ENABLED='false')
    from jev_workspace.app import create_app
    from jev_workspace.collection import dingtalk_preview
    from jev_workspace.config import Settings
    calls = []
    def transport(method, path, payload, timeout):
        calls.append({'method': method, 'path': path})
        if path == '/gettoken':
            return {'access_token': 'synthetic-token', 'expires_in': 7200}
        if payload['userIdList'] == ['slow']:
            time.sleep(4)
        if payload['userIdList'] == ['failure']:
            raise RuntimeError('synthetic private error not for user output')
        return {'recordresult': [{'id': 123, 'userId': payload['userIdList'][0], 'workDate': 1795996800000, 'userCheckTime':1796025600000,'checkType':'OnDuty'}], 'hasMore': True}
    dingtalk_preview.PreviewTransport = lambda: transport
    app = create_app(Settings(root=data, frontend_dir=Path.cwd()/'frontend/dist'))
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1',port=args.port,log_level='warning'))
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        with httpx.Client(base_url=f'http://127.0.0.1:{args.port}') as client:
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
            response=client.put('/v1/collection/applications/synthetic',json={'expected_revision':0,'definition':{'name':'Synthetic UI application','app_key':'synthetic','app_secret':'not-live'}})
            response.raise_for_status()
            print('READY: source Runtime with synthetic-only transport',flush=True)
            deadline=time.monotonic()+600
            while time.monotonic()<deadline and not (args.output/'ui-done').exists():
                time.sleep(.2)
            report={'synthetic_only':True,'calls':calls,'tasks':client.get('/v1/collection/tasks').json()['items'],'runs':client.get('/v1/collection/runs').json()['items'],'resources_revision':client.get('/v1/collection/resources').json()['revision']}
            (args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    finally:
        server.should_exit=True
        thread.join(timeout=30)
        if thread.is_alive():
            raise RuntimeError('Source Runtime did not stop')


if __name__=='__main__':
    main()
