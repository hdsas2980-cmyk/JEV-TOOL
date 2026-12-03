"""Isolated packaged-runtime retirement smoke; never copies production data or calls DingTalk."""
import argparse
import hashlib
import json
import os
import secrets
import subprocess
import time
from pathlib import Path

import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--port', type=int, default=18942)
    parser.add_argument('--hold-seconds', type=int, default=0)
    parser.add_argument('--check-preview', action='store_true')
    parser.add_argument('--check-source-previews', action='store_true')
    parser.add_argument('--check-checkpoints', action='store_true')
    parser.add_argument('--check-credentials', action='store_true')
    args = parser.parse_args()
    candidate, output = args.candidate.resolve(strict=True), args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    data = output / 'data'
    data.mkdir()
    (data / 'jev.env').write_text('\n'.join([
        'JEV_CONFIG_VERSION=2', 'JEV_DEPLOYMENT_PROFILE=development',
        'JEV_HOST=127.0.0.1', f'JEV_PORT={args.port}', 'JEV_COOKIE_SECURE=false',
        'JEV_OCR_WARMUP=false', 'JEV_ATTENDANCE_SCHEDULER_ENABLED=false',
        'JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP=false', 'JEV_BACKUP_ENABLED=false',
        'JEV_COLLECTION_ENGINE=sqlite', 'JEV_STORAGE_ENGINE=sqlite', '',
    ]), encoding='utf-8')
    exe = candidate / 'Runtime/jev-runtime.exe'
    env = {k:v for k,v in os.environ.items() if not k.startswith(('JEV_', 'DINGTALK_', 'NX_'))}
    env.update(PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    password = 'SmokeAa1!' + secrets.token_urlsafe(18)
    checks = []
    report = {'candidate': str(candidate), 'scope': 'Packaged Runtime with new isolated SQLite and synthetic configuration; no live DingTalk call', 'checks': checks, 'passed': False}
    def control(action, payload=None):
        result = subprocess.run([str(exe), '--root', str(data), '--desktop-control', action],
            input=json.dumps(payload) if payload is not None else None,
            capture_output=True, text=True, encoding='utf-8', env=env, timeout=45,
            creationflags=subprocess.CREATE_NO_WINDOW)
        result.check_returncode()
        value = json.loads(result.stdout)
        assert value['ok'], action
        return value['result']
    settings = control('settings')
    control('auth-reset', {'username':'admin','password':password,'confirmation':password,'revision':settings['account']['revision']})
    checks.append('packaged local identity setup')
    process = None
    stream = (output / 'runtime.log').open('w', encoding='utf-8')
    client = httpx.Client(base_url=f'http://127.0.0.1:{args.port}', timeout=20, trust_env=False)
    def start():
        nonlocal process
        process = subprocess.Popen([str(exe),'--root',str(data),'--frontend',str(candidate/'frontend')],
            env=env, stdout=stream, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        for _ in range(120):
            assert process.poll() is None, 'Runtime exited; inspect runtime.log'
            try:
                if client.get('/v1/collection/tasks').status_code == 401:
                    return
            except httpx.TransportError:
                pass
            time.sleep(.5)
        raise AssertionError('Runtime not ready')
    def login():
        response = client.post('/v1/auth/login', json={'username':'admin','password':password})
        assert response.status_code == 200, response.status_code
        client.cookies.clear()
        client.headers['Authorization'] = 'Bearer ' + response.json()['access_token']
    def call(method, path, payload=None, status=200):
        response = client.request(method, '/v1/collection' + path, json=payload)
        assert response.status_code == status, (path, response.status_code, response.text[:300])
        return response.json()
    def stop():
        nonlocal process
        if process is None or process.poll() is not None:
            return
        result = subprocess.run([str(exe),'--root',str(data),'--control','stop','--control-json'],
            env=env, capture_output=True, text=True, encoding='utf-8', timeout=75,
            creationflags=subprocess.CREATE_NO_WINDOW)
        result.check_returncode()
        assert json.loads(result.stdout)['status'] == 'stopped'
        process.wait(timeout=30)
        checks.append('verified owned Runtime graceful stop')
        process = None
    try:
        start()
        assert client.get('/v1/collection/tasks').status_code == 401
        if args.check_preview:
            assert client.post('/v1/collection/preview/dingtalk', json={}).status_code == 401
        login()
        checks.append('anonymous rejected; username password JWT accepted')
        if args.check_preview:
            before = call('GET', '/resources')
            revision = before['revision']
            body = {'expected_revision':revision,'application_ref':'missing','user_id':'synthetic','work_date':'2026-11-30','confirm':False}
            assert '确认' in call('POST','/preview/dingtalk',body,422)['detail']
            assert '凭据' in call('POST','/preview/dingtalk',body | {'confirm':True},422)['detail']
            call('POST','/preview/dingtalk',body | {'confirm':True,'user_id':'a,b'},422)
            call('POST','/preview/dingtalk',body | {'confirm':True,'expected_revision':revision+1},409)
            assert call('GET','/resources') == before
            assert call('GET','/tasks')['items'] == []
            assert call('GET','/runs')['items'] == []
            checks.append('packaged preview route auth, confirmation, validation, CAS and missing credential guards; no source credentials configured, no network dispatch')
        if args.check_source_previews:
            revision = call('GET','/resources')['revision']
            sources = {
                'mqtt': {'kind':'mqtt.subscription','broker_ref':'missing','topics':['synthetic/events'],'qos':1},
                'database': {'kind':'database.reader','connection_ref':'missing','namespace':'dbo','table':'Facts','columns':['id'],'key_fields':['id'],'schema_fingerprint':'a'*64},
            }
            for kind, source in sources.items():
                body = {'expected_revision':revision,'source':source,'confirm':False}
                call('POST','/preview/'+kind,body,422)
                call('POST','/preview/'+kind,body | {'confirm':True},422)
                call('POST','/preview/'+kind,body | {'confirm':True,'expected_revision':revision+1},409)
                with httpx.Client(base_url=str(client.base_url),trust_env=False) as anonymous:
                    assert anonymous.post('/v1/collection/preview/'+kind,json=body).status_code==401
            assert call('GET','/tasks')['items']==[] and call('GET','/runs')['items']==[]
            assert call('GET','/resources')['revision']==revision
            checks.append('packaged MQTT/database preview routes: auth, confirmation, absent-source and CAS; no source or target opened')
        assert client.get('/').status_code == 200
        call('PUT','/applications/synthetic',{'expected_revision':0,'definition':{'name':'Isolated non-live app','app_key':'synthetic-not-live','app_secret':'not-a-real-secret'}})
        call('PUT','/targets/local',{'expected_revision':1,'definition':{'name':'Isolated SQLite','engine':'sqlite'}})
        before_preview = hashlib.sha256((data/'JEV_SC.db').read_bytes()).hexdigest()
        call('GET','/targets/local/ddl')
        assert hashlib.sha256((data/'JEV_SC.db').read_bytes()).hexdigest() == before_preview, 'Preview changed collection database'
        call('POST','/targets/local/initialize',{'expected_revision':2,'confirm':True})
        checks.append('target DDL preview read-only; explicit SQLite initialization')
        definition={'name':'Runtime retirement acceptance','source':{'kind':'dingtalk.attendance','application_ref':'synthetic'},'sink':{'connection_ref':'local','table':'DingDingAttendanceRecordTable'}}
        result=call('POST','/tasks',{'expected_revision':2,'definition':definition},201)
        identifier=result['item']['id']
        task='/tasks/'+identifier
        call('POST',task+'/publish',{'expected_revision':3})
        assert call('GET','/runs')['items'] == []
        call('POST',task+'/archive',{'expected_revision':4,'confirm':False},422)
        call('POST',task+'/archive',{'expected_revision':4,'confirm':True})
        assert call('GET','/tasks')['items'] == []
        archived=call('GET','/tasks?archived=true')['items']
        assert len(archived)==1 and len(archived[0]['releases'])==1
        call('POST',task+'/run',{'version':1},422)
        call('PUT',task,{'expected_revision':5,'definition':definition},422)
        call('DELETE','/resources/applications/synthetic',{'expected_revision':5},422)
        checks.append('save publish archive separation; readonly archive and history resource protection')
        stop()
        client.headers.pop('Authorization',None)
        start()
        login()
        assert call('GET','/tasks')['items']==[]
        assert len(call('GET','/tasks?archived=true')['items'])==1
        assert call('GET','/runs')['items']==[]
        checks.append('packaged process restart retains archive; no automatic collection')
        if args.check_checkpoints:
            revision=call('GET','/tasks')['revision']
            with httpx.Client(base_url=str(client.base_url),trust_env=False) as anonymous:
                assert anonymous.post('/v1/collection/checkpoints',json={'expected_revision':revision,'editor':{'kind':'mqtt.subscription','values':{}}}).status_code==401
            body={'expected_revision':revision,'editor':{'kind':'dingtalk.attendance','values':{'name':'Unfinished only'}}}
            cp=call('POST','/checkpoints',body,201)['item']
            assert call('GET','/tasks')['items']==[] and len(call('GET','/tasks')['checkpoints'])==1
            call('POST','/tasks/'+cp['id']+'/publish',{'expected_revision':revision+1},422)
            call('PUT','/checkpoints/'+cp['id'],body,409)
            pre_restart_receipt=call('POST','/source-contract',{'expected_revision':revision+1,'source':definition['source'],'confirm':True})['source_confirmation']
            stop()
            client.headers.pop('Authorization',None)
            start()
            login()
            assert call('GET','/tasks')['checkpoints']==[cp]
            call('POST','/tasks',{'expected_revision':revision+1,'definition':definition,'source_confirmation':pre_restart_receipt},409)
            invalid_definition=json.loads(json.dumps(definition))
            invalid_definition['source']['adapter_version']=2
            call('POST','/tasks',{'expected_revision':revision+1,'definition':invalid_definition},422)
            validated=call('POST','/source-contract',{'expected_revision':revision+1,'source':definition['source'],'confirm':True})
            assert validated['validated'] and not validated['network_used'] and not validated['persisted']
            assert validated['basis']=='fixed_protocol' and validated['adapter']['version']==1
            call('POST','/tasks',{'expected_revision':revision+1,'definition':definition,'source_confirmation':'forged'},409)
            converted=call('POST','/tasks',{'expected_revision':revision+1,'definition':definition,'checkpoint_id':cp['id'],'source_confirmation':validated['source_confirmation']},201)['item']
            assert converted['releases']==[] and call('GET','/tasks')['checkpoints']==[]
            assert converted['draft']['source']['adapter_version']==1
            call('POST','/tasks',{'expected_revision':revision+2,'definition':definition,'source_confirmation':validated['source_confirmation']},409)
            assert call('GET','/runs')['items']==[]
            call('POST','/tasks/'+converted['id']+'/archive',{'expected_revision':revision+2,'confirm':True})
            checks.append('packaged incomplete checkpoints: auth, CAS, no publish/run, restart recovery, fixed-protocol evidence, restart/forged/stale receipt rejection, unknown adapter rejection and atomic strict conversion')
        if args.check_credentials:
            revision=call('GET','/resources')['revision']
            task_state=call('GET','/tasks?archived=true')
            view=call('GET','/resources/applications/synthetic/credentials')
            secret='PackagedSyntheticRotatedAa1!'
            body={'expected_revision':revision,'resource_revision':view['resource_revision'],'secret':secret,'secret_confirmation':secret,'reason':'scheduled','confirm':True}
            with httpx.Client(base_url=str(client.base_url),trust_env=False) as anonymous:
                assert anonymous.get('/v1/collection/credential-audit').status_code==401
                assert anonymous.post('/v1/collection/resources/applications/synthetic/credentials/rotate',json=body).status_code==401
            call('POST','/resources/applications/synthetic/credentials/rotate',body | {'confirm':False},422)
            result=call('POST','/resources/applications/synthetic/credentials/rotate',body)
            assert result['item']['network_verified'] is False and not result['item']['tasks_resumed']
            assert secret not in json.dumps(result) and 'protected_secret' not in json.dumps(result)
            assert call('GET','/tasks?archived=true')['items']==task_state['items']
            call('POST','/resources/applications/synthetic/credentials/rotate',body,409)
            call('POST','/resources/applications/synthetic/credentials/rotate',body | {'expected_revision':revision+1,'resource_revision':view['resource_revision']+1},409)
            audit=call('GET','/credential-audit?kind=applications')
            assert audit['history_count']==1 and audit['history'][0]['actor']=='admin'
            assert call('GET','/runs')['items']==[]
            stop()
            client.headers.pop('Authorization',None)
            start()
            login()
            assert call('GET','/credential-audit?kind=applications')==audit
            assert call('GET','/resources/applications/synthetic/credentials')['credential_revision']==2
            checks.append('packaged secret-only rotation: auth, confirmation, CAS, same-secret refusal, audit persistence across restart, no task/release/run side effects')
        report['api_passed'] = True
        (output/'progress.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        if args.hold_seconds:
            # Local-only, short-lived test credential; removed on completion.
            ready=output/'ui-ready.json'
            ready.write_text(json.dumps({'url':str(client.base_url),'username':'admin','password':password}),encoding='utf-8')
            try:
                deadline=time.monotonic()+args.hold_seconds
                while time.monotonic()<deadline and not (output/'ui-done').exists():
                    time.sleep(1)
            finally:
                ready.unlink(missing_ok=True)
    finally:
        try:
            stop()
            report['stopped']=process is None or process.poll() is not None
            report['passed']=bool(report.get('api_passed')) and report['stopped']
        finally:
            client.close()
            stream.close()
            (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'passed':True,'checks':len(checks),'output':str(output)},ensure_ascii=False))


if __name__=='__main__':
    main()
