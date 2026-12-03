"""Packaged collection authorization acceptance using only isolated synthetic metadata.

Does not copy business databases or invoke any source adapter. Stops only the exact
Runtime launched here through its own root-scoped control endpoint.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import time

import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--candidate', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--port', type=int, default=18942)
    parser.add_argument('--hold-seconds', type=int, default=0)
    parser.add_argument('--tls-config', type=Path)
    parser.add_argument('--audit-archive', action='store_true')
    parser.add_argument('--transport-errors', action='store_true')
    args = parser.parse_args()
    candidate = args.candidate.resolve(strict=True)
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    data = out / 'data'
    data.mkdir()
    (data/'jev.env').write_text('\n'.join([
        'JEV_CONFIG_VERSION=2', 'JEV_DEPLOYMENT_PROFILE=development',
        'JEV_HOST=127.0.0.1', f'JEV_PORT={args.port}', 'JEV_COOKIE_SECURE=false',
        'JEV_OCR_WARMUP=false', 'JEV_ATTENDANCE_SCHEDULER_ENABLED=false',
        'JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP=false', 'JEV_BACKUP_ENABLED=false',
        'JEV_COLLECTION_ENGINE=sqlite', 'JEV_STORAGE_ENGINE=sqlite', '',
    ]), encoding='utf-8')
    exe = candidate/'Runtime/jev-runtime.exe'
    env = {k:v for k,v in os.environ.items() if not k.startswith(('JEV_', 'DINGTALK_', 'NX_'))}
    env.update(PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    password = 'SyntheticAa1!' + secrets.token_urlsafe(18)
    checks = []
    report = {'candidate':str(candidate), 'scope':'packaged Runtime, isolated synthetic accounts and drafts; no source or target business IO', 'checks':checks, 'passed':False}
    process = None
    stream = (out/'runtime.log').open('w', encoding='utf-8')
    admin = httpx.Client(base_url=f'http://127.0.0.1:{args.port}',timeout=25,trust_env=False)
    reader = httpx.Client(base_url=str(admin.base_url),timeout=25,trust_env=False)

    def control(action, payload=None):
        result = subprocess.run([str(exe),'--root',str(data),'--desktop-control',action],
            input=json.dumps(payload) if payload is not None else None, capture_output=True,
            text=True,encoding='utf-8',env=env,timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
        result.check_returncode()
        value=json.loads(result.stdout)
        assert value['ok'],action
        return value['result']

    def stop():
        nonlocal process
        if process is None:
            return
        assert process.poll() is None, 'Owned Runtime exited unexpectedly'
        result=subprocess.run([str(exe),'--root',str(data),'--control','stop','--control-json'],
            env=env,capture_output=True,text=True,encoding='utf-8',timeout=75,creationflags=subprocess.CREATE_NO_WINDOW)
        result.check_returncode()
        assert json.loads(result.stdout)['status']=='stopped'
        process.wait(timeout=30)
        assert process.returncode==0
        checks.append('owned Runtime graceful stop confirmed')
        process=None

    def start():
        nonlocal process
        process=subprocess.Popen([str(exe),'--root',str(data),'--frontend',str(candidate/'frontend')],
            env=env,stdout=stream,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        report.setdefault('owned_pids',[]).append(process.pid)
        for _ in range(120):
            assert process.poll() is None,'Runtime exited; see runtime.log'
            try:
                if admin.get('/v1/workspace/status').status_code==200:
                    return
            except httpx.TransportError:
                pass
            time.sleep(.5)
        raise AssertionError('Runtime startup timeout')

    def login(client, username):
        client.headers.pop('Authorization',None)
        client.cookies.clear()
        response=client.post('/v1/auth/login',json={'username':username,'password':password})
        assert response.status_code==200,response.status_code
        return response.json()

    def call(method,path,body=None,status=200):
        response=admin.request(method,'/v1/collection'+path,json=body)
        assert response.status_code==status,(path,response.status_code,response.text[:200])
        return response.json()

    try:
        settings=control('settings')
        control('auth-reset',{'username':'admin','password':password,'confirmation':password,'revision':settings['account']['revision']})
        start()
        assert reader.get('/v1/collection/tasks').status_code==401
        token=login(admin,'admin');admin.cookies.clear();admin.headers['Authorization']='Bearer '+token['access_token']
        tasks = {}
        for suffix in ('visible','private'):
            for kind,definition in [('applications',{'name':suffix,'app_key':'synthetic','app_secret':'SyntheticNeverCall'}),('targets',{'name':suffix,'engine':'sqlite'})]:
                rev=call('GET','/resources')['revision']
                call('PUT','/'+kind+'/'+suffix,{'expected_revision':rev,'definition':definition})
            rev=call('GET','/resources')['revision']
            created=call('POST','/tasks',{'expected_revision':rev,'definition':{'name':suffix,'source':{'kind':'dingtalk.attendance','application_ref':suffix},'sink':{'connection_ref':suffix,'table':'DingDingAttendanceRecordTable'}}},201)
            tasks[suffix]=created['item']['id']
        rights=[{'permission':'read','kind':k,'ids':[i]} for k,i in [('tasks',tasks['visible']),('applications','visible'),('targets','visible')]]
        rev=call('GET','/principals')['revision']
        call('POST','/principals',{'expected_revision':rev,'id':'smoke','definition':{'name':'Synthetic','enabled':True,'password':password,'password_confirmation':password,'grants':rights}},201)
        identity=login(reader,'collection:smoke')
        assert identity['role']=='collection'
        assert reader.get('/v1/workspace/session').json()['username']=='collection:smoke'
        assert [i['id'] for i in reader.get('/v1/collection/tasks').json()['items']]==[tasks['visible']]
        resources=reader.get('/v1/collection/resources').json()
        assert [i['id'] for i in resources['applications']]==['visible']
        assert [i['id'] for i in resources['targets']]==['visible']
        for path in ('/v1/workspace/settings','/v1/integration/tasks','/v1/ocr/status','/v1/collection/principals'):
            assert reader.get(path).status_code==403,path
        assert reader.post('/v1/collection/tasks/'+tasks['visible']+'/publish',json={}).status_code==403
        assert reader.post('/v1/workspace/logout').status_code==403
        assert reader.post('/v1/workspace/logout',headers={'X-JEV-CSRF':identity['csrf_token']}).status_code==200
        checks.append('cookie identity, object filtering, module separation, denied writes and CSRF logout')
        identity=login(reader,'collection:smoke')
        stop();start()
        # A new JWT is used: restart survival of a token is not an acceptance requirement.
        identity=login(reader,'collection:smoke')
        assert len(reader.get('/v1/collection/tasks').json()['items'])==1
        token=login(admin,'admin');admin.cookies.clear();admin.headers['Authorization']='Bearer '+token['access_token']
        checks.append('identity grants and resource restrictions survive Runtime restart')
        rev=call('GET','/principals')['revision']
        call('PUT','/principals/smoke',{'expected_revision':rev,'definition':{'name':'Synthetic','enabled':False,'grants':rights}})
        assert reader.get('/v1/collection/tasks').status_code==401
        assert not reader.get('/v1/workspace/session').json()['authenticated']
        assert reader.post('/v1/auth/login',json={'username':'collection:smoke','password':password}).status_code==401
        checks.append('administrator disable revokes active browser JWT and denies new login')
        rev=call('GET','/principals')['revision']
        call('POST','/principals/smoke/archive',{'expected_revision':rev,'confirm':True})
        account=call('GET','/principals')['items'][0]
        assert account['archived'] and account['grants']==[]
        assert len(call('GET','/tasks')['items'])==2
        assert not call('GET','/runs')['items']
        page=admin.get('/');assert page.status_code==200 and '<script' in page.text
        for asset in (candidate/'frontend/assets').glob('*'):
            if asset.suffix in {'.js','.css'}:
                response=admin.get('/assets/'+asset.name)
                assert response.status_code==200 and response.content==asset.read_bytes(),asset.name
        checks.append('archive retains drafts, zero acquisition runs, packaged frontend assets served byte-exact')
        if args.tls_config:
            # Explicit test instance config, never read production credentials.
            saved=json.loads(args.tls_config.read_text(encoding='utf-8'))['mssql']
            if saved['JEV_COLLECTION_HOST'] not in ('127.0.0.1','::1'):
                raise AssertionError('Packaged TLS smoke is restricted to explicit loopback test instance')
            common={'name':'Packaged TLS test','engine':'mssql','host':saved['JEV_COLLECTION_HOST'],
                    'port':int(saved['JEV_COLLECTION_PORT']),'username':saved['JEV_COLLECTION_USERNAME'],
                    'password':saved['JEV_COLLECTION_PASSWORD'],'tls_ca':saved['JEV_COLLECTION_TLS_CA'],
                    'tls_mode':'verify','tls_server_name':saved['JEV_COLLECTION_TLS_SERVER_NAME']}
            wrong_ca=json.loads(args.tls_config.read_text(encoding='utf-8'))['mysql']['JEV_COLLECTION_TLS_CA']
            for kind in ('databases','targets'):
                profile=common|({'database':'master'} if kind=='databases' else {})
                for suffix,overrides,expected in [
                    ('verified',{},200),
                    ('wrong-ca',{'tls_ca':wrong_ca},422),
                    ('wrong-name',{'tls_server_name':'untrusted.example.invalid'},422),
                    ('missing-ca',{'tls_ca':''},422),
                    ('local',{'tls_mode':'local-encrypted','tls_ca':'','tls_server_name':''},200),
                ]:
                    identifier='tls-'+suffix
                    revision=call('GET','/resources')['revision']
                    call('PUT','/'+kind+'/'+identifier,{'expected_revision':revision,'definition':profile|overrides})
                    response=call('POST','/'+kind+'/'+identifier+'/test',status=expected)
                    if expected==200:assert response['connected']
                    assert common['password'] not in json.dumps(response)
            checks.append('packaged source and target SELECT-only TLS: matching certificate succeeds; missing/wrong CA and wrong identity reject; explicit loopback exception succeeds')
            revision=call('GET','/resources')['revision']
            call('PUT','/databases/tls-remote-invalid',{'expected_revision':revision,'definition':common|{'database':'master','host':'192.168.50.25','tls_mode':'local-encrypted','tls_ca':'','tls_server_name':''}},422)
            assert call('GET','/resources')['revision']==revision
            stop();start()
            token=login(admin,'admin');admin.cookies.clear();admin.headers['Authorization']='Bearer '+token['access_token']
            assert call('POST','/databases/tls-verified/test')['connected']
            assert call('GET','/runs')['items']==[]
            checks.append('packaged TLS configuration survives restart without auto-acquisition or remote exception bypass')
        if args.audit_archive:
            rev=call('GET','/principals')['revision']
            call('POST','/principals',{'expected_revision':rev,'id':'audit-reader','definition':{'name':'Audit reader','enabled':True,'password':password,'password_confirmation':password,'grants':rights}},201)
            revoked=login(reader,'collection:audit-reader')['access_token']
            for number in range(52):
                rev=call('GET','/principals')['revision']
                call('PUT','/principals/audit-reader',{'expected_revision':rev,'definition':{'name':'Audit reader '+str(number),'enabled':True,'grants':rights}})
            active=login(reader,'collection:audit-reader')['access_token']
            before=call('GET','/principals')
            preview=call('GET','/principal-audit/preview')
            body={'expected_revision':preview['revision'],'fingerprint':preview['fingerprint'],'confirm':True}
            call('POST','/principal-audit/archive',body|{'confirm':False},422)
            assert call('GET','/principals')==before
            result=call('POST','/principal-audit/archive',body)
            after=call('GET','/principals')
            assert after['items']==before['items'] and after['audit_count']==1
            assert after['archived_audit_count']==before['audit_count']
            assert reader.get('/v1/collection/tasks',headers={'Authorization':'Bearer '+active}).status_code==200
            assert reader.get('/v1/collection/tasks',headers={'Authorization':'Bearer '+revoked}).status_code==401
            assert reader.get('/v1/collection/principal-audit',headers={'Authorization':'Bearer '+active}).status_code==403
            first=call('GET','/principal-audit?archive_id='+result['archive_id'])
            tail=call('GET','/principal-audit?archive_id='+result['archive_id']+'&offset=50')
            assert first['integrity_verified'] and len(first['items'])==50 and tail['items']
            assert len(first['items'])+len(tail['items'])==before['audit_count']
            call('POST','/principal-audit/archive',body,409)
            checks.append('packaged explicit audit archive preserves accounts, active/revoked JWT semantics, all paginated history; stale preview and non-admin denied')
            stop();start()
            token=login(admin,'admin');admin.cookies.clear();admin.headers['Authorization']='Bearer '+token['access_token']
            assert call('GET','/principal-audit?archive_id='+result['archive_id'])==first
            assert not call('GET','/principal-audit/preview')['can_archive']
            after=call('GET','/principals')
            call('PUT','/principals/audit-reader',{'expected_revision':after['revision'],'definition':{'name':'Audit recovery after restart','enabled':True,'grants':rights}})
            assert call('GET','/principals')['audit_count']==2 and call('GET','/runs')['items']==[]
            checks.append('packaged archived history and account maintenance survive restart; no empty archive cycle or source acquisition')
        if args.transport_errors:
            import sqlite3
            from datetime import UTC, datetime
            from PyInstaller.archive.readers import CArchiveReader
            # RUNTIME-CONTENTS lists required audited modules, not the entire PYZ.
            pyz=CArchiveReader(str(exe)).open_embedded_archive('PYZ.pyz')
            assert 'jev_workspace.collection.dingtalk_transport' in pyz.toc
            stop()
            # Offline synthetic diagnostic fixtures only; never report these as
            # collected records or actual calls to the DingTalk platform.
            now=datetime.now(UTC).isoformat()
            rows=[{'id':'synthetic-transport-'+kind,'task_id':tasks['visible'],'version':1,
                   'status':'failed','started_at':now,'finished_at':now,'error_code':'dingtalk_'+kind,
                   'message':message,'provider_error':{'code':None,'subcode':None}}
                  for kind,message in [
                      ('redirect','钉钉采集请求收到重定向，已拒绝跳转；请核对网络与平台端点，不会转发凭据。'),
                      ('response_limit','钉钉单次响应超过采集上限（2 MiB）；未写入不完整窗口，请缩小采集范围并核对接口契约。')]]
            assert (data/'sqlite.db').is_file()
            with sqlite3.connect(data/'sqlite.db') as db:
                previous=db.execute('SELECT value_json FROM kingdee_settings WHERE name=?',('collection-runs-v1',)).fetchone()
                assert previous is None or json.loads(previous[0])==[]
                db.execute('INSERT INTO kingdee_settings(name,value_json) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value_json=excluded.value_json',('collection-runs-v1',json.dumps(rows,ensure_ascii=False)))
            start()
            token=login(admin,'admin');admin.cookies.clear();admin.headers['Authorization']='Bearer '+token['access_token']
            actual=call('GET','/runs')['items']
            assert {r['error_code'] for r in actual}=={'dingtalk_redirect','dingtalk_response_limit'}
            assert all(r['status']=='failed' for r in actual)
            report['synthetic_diagnostic_fixtures']=True
            checks.append('new transport module included; offline synthetic failure messages rendered by packaged API (not platform execution)')
        report['api_passed']=True
        if args.hold_seconds:
            ready=out/'ui-ready.json'
            ready.write_text(json.dumps({'url':str(admin.base_url),'username':'admin','password':password}),encoding='utf-8')
            try:
                deadline=time.monotonic()+args.hold_seconds
                while time.monotonic()<deadline and not (out/'ui-done').exists():
                    assert process.poll() is None,'Runtime exited during browser check'
                    time.sleep(.25)
                report['ui_finished']=bool((out/'ui-done').exists())
            finally:
                ready.unlink(missing_ok=True)
    finally:
        try:
            stop()
            report['stopped']=process is None
            report['passed']=bool(report.get('api_passed')) and report['stopped']
        finally:
            admin.close();reader.close();stream.close()
            (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'passed':report['passed'],'checks':len(checks),'output':str(out)},ensure_ascii=False))


if __name__=='__main__':
    main()
