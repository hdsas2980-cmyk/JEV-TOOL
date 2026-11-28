"""Verify a full EXE in separate roots; never stop or modify 8766/8879.
Keeps the ready scenario on a dedicated port for visual review; fault scenarios stop.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import time
import httpx
from runtime_layout import runtime_executable

BASE=Path(__file__).resolve().parents[1]
OUT=BASE/'artifacts/gateway-g3-20261125'


def fingerprint(path):
    with closing(sqlite3.connect(path)) as db:
        result={}
        for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
            rows=db.execute('SELECT * FROM "'+table.replace('"','""')+'"').fetchall()
            result[table]={'count':len(rows),'sha256':hashlib.sha256('\n'.join(sorted(json.dumps(row,ensure_ascii=False,default=str) for row in rows)).encode()).hexdigest()}
        return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle',type=Path,required=True)
    parser.add_argument('--port',type=int,default=8884)
    parser.add_argument('--run-id',default='verified',choices=['verified','retry'])
    args=parser.parse_args();bundle=args.bundle.resolve()
    if args.port in {8766,8879}:raise ValueError('Protected running port')
    OUT.mkdir(parents=True,exist_ok=True)
    report={'bundle':str(bundle),'checks':[],'runtime':{},'snapshots':{}}
    production=json.loads((OUT/'production-before.json').read_text(encoding='utf-8'))
    for name in ['sqlite.db','attendance.sqlite3']:
        report['snapshots'][name]={'same_as_production_before':fingerprint(bundle/name)==production['databases'][name]}
        assert report['snapshots'][name]['same_as_production_before']
    marker=json.loads((bundle/'DELIVERY-STATE.json').read_text(encoding='utf-8-sig'))
    assert marker['gateway_included'] and marker['gateway_enabled'] and not marker['gateway_allow_writes']
    assert not (bundle/'gateway').exists(), 'This source deployment has no gateway; refuse fixture contamination'
    env_text=(bundle/'jev.env').read_text(encoding='utf-8-sig')
    assert 'JEV_DEV_AUTO_LOGIN=false' in env_text and 'JEV_DEPLOYMENT_PROFILE=production' in env_text
    report['checks'].append('Full bundle is production-auth, gateway-enabled, writes-disabled, no sample database')
    for scenario in ['ready','disabled','corrupt','production-auth']:
        port=args.port if scenario=='ready' else args.port+1
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1',port))==0:raise RuntimeError(f'Port {port} occupied; not touching it')
        root=OUT/('exe-'+scenario+'-'+args.run_id)
        if root.exists():raise FileExistsError(root)
        root.mkdir()
        password=secrets.token_urlsafe(32)
        profile='production' if scenario=='production-auth' else 'development'
        settings=['JEV_CONFIG_VERSION=1',f'JEV_DEPLOYMENT_PROFILE={profile}','JEV_HOST=127.0.0.1',f'JEV_PORT={port}',
            'JEV_COOKIE_SECURE=false',f'JEV_DEV_AUTO_LOGIN={str(profile=="development").lower()}',
            f'JEV_ADMIN_PASSWORD={password}',f'JEV_API_KEY={secrets.token_urlsafe(32)}',
            'JEV_OCR_WARMUP=false','JEV_ATTENDANCE_SCHEDULER_ENABLED=false','JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP=false',
            f'JEV_GATEWAY_ENABLED={str(scenario!="disabled").lower()}','JEV_GATEWAY_ALLOW_WRITES=false',
            f'JEV_FRONTEND_DIR={bundle/"frontend"}']
        (root/'jev.env').write_text('\n'.join(settings)+'\n',encoding='utf-8')
        if scenario=='ready':
            for name in ['sqlite.db','attendance.sqlite3']:
                with closing(sqlite3.connect(bundle/name)) as src,closing(sqlite3.connect(root/name)) as dst:src.backup(dst)
        if scenario=='corrupt':
            (root/'gateway').mkdir();(root/'gateway/gateway.sqlite3').write_bytes(b'intentional isolated corrupted metadata')
        env={k:v for k,v in os.environ.items() if not k.startswith(('JEV_','DINGTALK_','NX_'))}
        log=open(root/'process-output.txt','wb')
        proc=subprocess.Popen([str(runtime_executable(bundle)),'--root',str(root),'--host','127.0.0.1','--port',str(port)],env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        report['runtime'][scenario]={'root':str(root),'port':port,'pid':proc.pid,'retained':scenario=='ready'}
        try:
            with httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=20,trust_env=False) as client:
                for _ in range(90):
                    if proc.poll() is not None:raise RuntimeError('EXE exited; inspect isolated process log')
                    try:
                        r=client.get('/v1/workspace/session')
                        if r.status_code==200:break
                    except httpx.TransportError:pass
                    time.sleep(1)
                else:raise RuntimeError('EXE startup timeout')
                if scenario=='production-auth':
                    assert client.get('/v1/gateway/workspace').status_code==401
                    r=client.post('/v1/workspace/login',json={'password':password});r.raise_for_status()
                client.headers['X-JEV-CSRF']=r.json()['csrf_token']
                assert client.get('/v1/workspace/status').json()['ready']
                assert client.get('/v1/integration/tasks').status_code==200
                assert client.get('/').status_code==200
                report['checks'].append(scenario+': core ready, integration tasks, frontend available')
                if scenario in {'disabled','corrupt'}:
                    assert client.get('/v1/gateway/workspace').status_code==503
                    assert client.get('/v1/workspace/status').json()['ready']
                    report['checks'].append(scenario+': gateway unavailable is local; core remains ready')
                    continue
                data=client.get('/v1/gateway/workspace').json();assert not data['sources'] and not data['endpoints']
                assert client.get('/v1/gateway/status').json()['ready']
                if scenario=='production-auth':
                    assert not data['capabilities']['sqlite'] and not data['capabilities']['writes']
                    report['checks'].append('Production-auth: unauthorized401/login200, gateway ready, sandbox unavailable')
                    continue
                audit=json.loads((bundle/'RUNTIME-CONTENTS.json').read_text(encoding='utf-8'))
                for paths in audit['gateway']['lazy_chunks'].values():
                    for path in paths:
                        response=client.get('/'+path.replace('\\','/').removeprefix('frontend/'));assert response.status_code==200 and 'text/html' not in response.headers['content-type']
                report['checks'].append('All three gateway lazy JavaScript chunks served from actual bundle')
                sandbox=root/'gateway/sandbox';sandbox.mkdir()
                with closing(sqlite3.connect(sandbox/'g3.db')) as db:
                    db.executescript("CREATE TABLE sample_items(id INTEGER PRIMARY KEY,name TEXT,active INTEGER); INSERT INTO sample_items VALUES(1,'隔离 · 默认值验证',1),(2,'隔离 · 停用项目',0);")
                r=client.post('/v1/gateway/config/sources',json={'name':'G3完整EXE隔离库','driver':'sqlite','database':'g3.db'});r.raise_for_status();source=r.json()
                payload={'name':'G3参数默认值验收','path':'g3/defaults','source_id':source['id'],'group_id':'default','sql':'SELECT id,name FROM sample_items WHERE active=:active','parameters':[{'name':'active','type':'integer','default':0}],'private':True}
                r=client.post('/v1/gateway/config/endpoints',json=payload);r.raise_for_status();endpoint=r.json()
                r=client.post(f'/v1/gateway/endpoints/{endpoint["id"]}/state',json={'enabled':True,'version':endpoint['version']});r.raise_for_status()
                r=client.post('/v1/gateway/config/apps',json={'name':'G3临时脚本授权','groups':['default']});r.raise_for_status();app=r.json()
                try:
                    assert client.get('/g/g3/defaults').status_code==401
                    auth={'Authorization':'Bearer '+app['credential']}
                    for _ in range(24):
                        r=client.get('/g/g3/defaults',headers=auth);r.raise_for_status();assert r.json()['rows'][0]['id']==2
                    assert client.get('/g/g3/defaults',params={'active':'0 OR 1=1'},headers=auth).status_code==422
                    report['checks'].append('EXE runtime SQL: missing defaults0, private401, authorized200, injection422')
                finally:
                    client.delete(f'/v1/gateway/config/apps/{app["id"]}',params={'version':app['version']}).raise_for_status()
                logs=client.get('/v1/gateway/logs',params={'page':2,'size':20}).json()
                assert logs['total']==26 and len(logs['items'])==6 and logs['summary']['success']==24
                report['checks'].append('EXE logs total26, page2 six rows, real success24 aggregation')
                export=client.get('/v1/gateway/export').json()
                imported=json.loads(json.dumps(export));imported['endpoints'][0].update(path='g3/mapped-import',name='G3映射导入验收',source_id='foreign-source',group_id='foreign-group')
                (OUT/'ui-import.json').write_text(json.dumps(imported,ensure_ascii=False,indent=2),encoding='utf-8')
                mapped={'payload':imported,'source_map':{'foreign-source':source['id']},'group_map':{'foreign-group':'default'}}
                preview=client.post('/v1/gateway/import/preview',json=mapped).json();assert preview['valid']
                assert len(client.get('/v1/gateway/workspace').json()['endpoints'])==1
                report['checks'].append('EXE import mapping preview validates without writes; commit reserved for UI regression')
                (OUT/'ui-fixture.json').write_text(json.dumps({'source':source,'endpoint':endpoint},ensure_ascii=False,indent=2),encoding='utf-8')
        except BaseException:
            proc.terminate();proc.wait(timeout=20);raise
        finally:
            if scenario!='ready' and proc.poll() is None:proc.terminate();proc.wait(timeout=20)
            log.close()
            (OUT/'exe-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'bundle':str(bundle),'checks':len(report['checks']),'review_url':f'http://127.0.0.1:{args.port}/#gateway'},ensure_ascii=False))

if __name__=='__main__':main()
