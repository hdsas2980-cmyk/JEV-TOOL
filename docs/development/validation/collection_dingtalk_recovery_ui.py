"""Generate synthetic adapter runs, then inspect them in an isolated packaged Web UI."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'backend/src'))
from jev_workspace.collection.resources import Resources
from jev_workspace.collection.service import CollectionService
from jev_workspace.core.integrations.dingtalk.basic import DingTalkBasicClient
from jev_workspace.core.kingdee.storage import KingdeeStore

PASSWORD = 'SyntheticRecoveryAa1!2026'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--candidate', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--frontend', type=Path)
    parser.add_argument('--port', type=int, default=18941)
    parser.add_argument('--timeout-seconds', type=int, default=1200)
    args = parser.parse_args()
    candidate, output = args.candidate.resolve(strict=True), args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    frontend = args.frontend.resolve(strict=True) if args.frontend else candidate/'frontend'
    data = output / 'data'
    data.mkdir()
    for key in list(os.environ):
        if key.startswith(('JEV_', 'DINGTALK_', 'NX_')):
            os.environ.pop(key)
    (data/'jev.env').write_text('\n'.join([
        'JEV_CONFIG_VERSION=2', 'JEV_DEPLOYMENT_PROFILE=development',
        'JEV_HOST=127.0.0.1', f'JEV_PORT={args.port}', 'JEV_COOKIE_SECURE=false',
        'JEV_OCR_WARMUP=false', 'JEV_ATTENDANCE_SCHEDULER_ENABLED=false',
        'JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP=false', 'JEV_BACKUP_ENABLED=false',
        'JEV_COLLECTION_ENGINE=sqlite', 'JEV_STORAGE_ENGINE=sqlite', '',
    ]), encoding='utf-8')
    store = KingdeeStore(data/'sqlite.db')
    resources = Resources(store)
    resources.save_resource(0, 'applications', 'synthetic', {'name':'隔离测试应用', 'app_key':'synthetic', 'app_secret':'SyntheticNeverDisplay'})
    resources.save_resource(1, 'targets', 'local', {'name':'隔离本地库', 'engine':'sqlite'})
    resources.target_store(data, 'local').initialize()
    service = CollectionService(store, data)
    scenarios = [
        ('权限不足', 'permission', {'errcode':88,'sub_code':60011,'errmsg':'SyntheticNeverDisplay 90018'}),
        ('限流重试耗尽', 'rate_limit', {'errcode':90018,'errmsg':'SyntheticNeverDisplay'}),
        ('格式不符合契约', 'protocol', {'recordresult':[{'userId':'u1','recordId':2},'bad']}),
        ('令牌刷新后完成', 'completed', None),
    ]
    try:
        for name, expected, reply in scenarios:
            count = [0]
            def transport(method, path, payload, timeout):
                if path == '/gettoken':
                    count[0] += 1
                    return {'access_token':f'synthetic-token-{count[0]}','expires_in':7200}
                if reply is not None:
                    return reply
                if count[0] == 1:
                    return {'errcode':42001}
                return {'recordresult':[{'recordId':1,'userId':'u1','userCheckTime':1796083200000}], 'hasMore':False}
            def make_client(*a, **k):
                return DingTalkBasicClient(app_key='synthetic',app_secret='SyntheticNeverDisplay',
                    transport=transport, cancel_event=k.get('cancel_event'), qps_interval_seconds=0,
                    backoff_base_seconds=0, backoff_max_seconds=0, max_retry=1)
            task = resources.save(resources.read()['revision'], {'name':name,
                'source':{'kind':'dingtalk.attendance','application_ref':'synthetic','people_scope':'selected','user_ids':['u1']},
                'sink':{'connection_ref':'local','table':'DingDingAttendanceRecordTable'}})['item']
            with patch.object(Resources, 'application_client', make_client):
                service.publish(resources.read()['revision'], task['id'])
                run = service.start(task['id'], 1)
                deadline = time.monotonic()+10
                while run['id'] in service._jobs and time.monotonic()<deadline:
                    time.sleep(.02)
                assert run['id'] not in service._jobs
            finished = service.runs()[0]
            assert finished['status'] == ('completed' if expected == 'completed' else 'failed')
            if expected != 'completed':
                assert finished['error_code'] == 'dingtalk_' + expected
        runs = service.runs()
        assert 'SyntheticNeverDisplay' not in str(runs)
        assert resources.target_store(data,'local').status()['rows'] == 1
        (output/'synthetic-adapter-runs.json').write_text(json.dumps(runs,ensure_ascii=False,indent=2),encoding='utf-8')
    finally:
        service.close()
        store.close()
    exe = candidate/'Runtime/jev-runtime.exe'
    env = dict(os.environ, PYTHONUTF8='1',PYTHONIOENCODING='utf-8')
    def control(action, payload=None):
        result = subprocess.run([str(exe),'--root',str(data),'--desktop-control',action],
            input=json.dumps(payload) if payload else None, capture_output=True,text=True,encoding='utf-8',
            env=env,timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
        result.check_returncode()
        value=json.loads(result.stdout)
        assert value['ok'],action
        return value['result']
    settings = control('settings')
    control('auth-reset',{'username':'admin','password':PASSWORD,'confirmation':PASSWORD,'revision':settings['account']['revision']})
    report={'candidate':str(candidate),'frontend':str(frontend),'scope':'Real adapter synthetic transport seeded runs; packaged rendering and normal shutdown only, not live DingTalk','api_verified':False,'stopped':False}
    with (output/'runtime.log').open('w',encoding='utf-8') as log:
        process = subprocess.Popen([str(exe),'--root',str(data),'--frontend',str(frontend)],
            env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            with httpx.Client(base_url=f'http://127.0.0.1:{args.port}',trust_env=False,timeout=15) as http:
                for _ in range(120):
                    assert process.poll() is None,'Runtime exited'
                    try:
                        if http.get('/v1/collection/runs').status_code == 401:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(.5)
                login = http.post('/v1/auth/login',json={'username':'admin','password':PASSWORD})
                login.raise_for_status()
                http.cookies.clear()
                http.headers['Authorization']='Bearer '+login.json()['access_token']
                response=http.get('/v1/collection/runs')
                response.raise_for_status()
                assert response.json()['items'] == runs
                report['api_verified']=True
            (output/'ready.json').write_text(json.dumps({'url':f'http://127.0.0.1:{args.port}/#collection/runs','pid':process.pid}),encoding='utf-8')
            deadline=time.monotonic()+args.timeout_seconds
            while not (output/'ui-done').exists() and time.monotonic()<deadline:
                assert process.poll() is None
                time.sleep(.5)
            report['ui_done']=(output/'ui-done').exists()
        finally:
            if process.poll() is None:
                result=subprocess.run([str(exe),'--root',str(data),'--control','stop','--control-json'],env=env,
                    capture_output=True,text=True,encoding='utf-8',timeout=75,creationflags=subprocess.CREATE_NO_WINDOW)
                result.check_returncode()
                assert json.loads(result.stdout)['status']=='stopped'
                process.wait(timeout=30)
                report['stopped']=True
            report['runtime_exit_code']=process.returncode
            (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    assert report['api_verified'] and report['ui_done'] and report['stopped'] and report['runtime_exit_code']==0
    print(json.dumps(report,ensure_ascii=False))


if __name__ == '__main__':
    main()
