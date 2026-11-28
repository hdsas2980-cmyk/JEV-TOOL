"""Isolated GUI acceptance fixture; never operates on an existing installation."""
import argparse
import hashlib
import json
import os
import secrets
import socket
import subprocess
from pathlib import Path
from runtime_layout import runtime_executable

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/launcher-data-20261126'
DATA=OUT/'installed-final'


def control(action,payload=None):
    env={k:v for k,v in os.environ.items() if not k.startswith(('JEV_','NX_','DINGTALK_','PYTHON'))}
    p=subprocess.run([str(runtime_executable(DATA)),'--root',str(DATA),'--desktop-control',action],input=json.dumps(payload) if payload is not None else None,
                     env=env,capture_output=True,text=True,encoding='utf-8',timeout=360,creationflags=subprocess.CREATE_NO_WINDOW)
    value=json.loads(p.stdout)
    assert value['ok'],value.get('error')
    assert p.returncode==0
    return value['result']


def prepare(release):
    import sys
    sys.path.insert(0,str(ROOT/'backend/src'))
    from jev_workspace.core.attendance.storage import AttendanceStore
    from jev_workspace.core.kingdee.storage import KingdeeStore
    from jev_workspace.gateway.storage import GatewayStore
    assert not DATA.exists(),'Never overwrite acceptance fixture'
    for port in (8892,8893):
        with socket.socket() as s:assert s.connect_ex(('127.0.0.1',port))!=0
    store=ROOT/'backend/release-store/releases'/release
    bundle=ROOT/'backend/dist'/release/'jev-workspace'
    m=json.loads((store/'manifest.json').read_text('utf-8'));DATA.mkdir()
    for x in m['files']:
        source=store/'payload'/x['path'];target=DATA/x['path'];target.parent.mkdir(exist_ok=True,parents=True);os.link(source,target)
    (DATA/'BUILD-IDENTITY.json').write_bytes((bundle/'BUILD-IDENTITY.json').read_bytes())
    values={'JEV_HOST':'127.0.0.1','JEV_PORT':'8892','JEV_DEPLOYMENT_PROFILE':'development','JEV_DEV_AUTO_LOGIN':'true',
            'JEV_ADMIN_PASSWORD':secrets.token_urlsafe(24),'JEV_API_KEY':secrets.token_urlsafe(32),'JEV_GATEWAY_ENABLED':'true',
            'JEV_GATEWAY_ALLOW_WRITES':'false','JEV_OCR_WARMUP':'false','JEV_COOKIE_SECURE':'false','JEV_ATTENDANCE_SCHEDULER_ENABLED':'false',
            'JEV_BACKUP_ENABLED':'true','JEV_BACKUP_INTERVAL_HOURS':'1','JEV_BACKUP_INCLUDE_CACHE':'true'}
    (DATA/'jev.env').write_text('\n'.join(k+'='+v for k,v in values.items())+'\n',encoding='utf-8')
    core=KingdeeStore(DATA/'sqlite.db');core.put_setting('storage-acceptance',{'unchanged':True});core.close()
    att=AttendanceStore(DATA/'attendance.sqlite3');att.upsert_people([{'ding_userid':'acceptance-person','name':'存储验收'}]);att.upsert_records([{'ding_userid':'acceptance-person','source_record_id':'record-001'}]);att.mark_records_nx(['record-001'],status='imported');att.create_job('acceptance-job','records',{});att.close()
    GatewayStore(DATA/'gateway/gateway.sqlite3').save('groups',{'name':'存储验收'})
    files={n:hashlib.sha256((DATA/n).read_bytes()).hexdigest() for n in ['attendance.sqlite3','gateway/gateway.sqlite3']}
    (OUT/'fixture-original-hashes.json').write_text(json.dumps(files),encoding='utf-8')
    assert control('data-status')['layout']=='legacy'
    print('Ready:',DATA)


def check():
    import sqlite3
    status=control('data-status');assert status['layout']=='unified' and status['engine']=='sqlite'
    with sqlite3.connect(DATA/'sqlite.db') as db:
        assert db.execute("SELECT value_json FROM kingdee_settings WHERE name='storage-acceptance'").fetchone()[0]=='{"unchanged":true}'
        assert db.execute('SELECT count(*) FROM attendance_sync_jobs').fetchone()[0]==1
        assert db.execute('SELECT count(*) FROM gateway_objects').fetchone()[0]==2
    with sqlite3.connect(DATA/'cache.db') as db:
        assert db.execute('SELECT nx_status FROM attendance_records').fetchone()[0]=='imported'
        assert db.execute('SELECT count(*) FROM attendance_people').fetchone()[0]==1
    for n,h in json.loads((OUT/'fixture-original-hashes.json').read_text('utf-8')).items():
        assert hashlib.sha256((DATA/n).read_bytes()).hexdigest()==h
    config=control('settings');assert len(config['items'])==28
    serialized=json.dumps(config)
    for key in ['JEV_ADMIN_PASSWORD','JEV_API_KEY']:
        value=control('reveal-secret',{'key':key,'expected_revision':config['revision']})
        assert value['available'] and value['value'] not in serialized
    backups=[control('data-verify',{'id':row['id']}) for row in status['backups']]
    report={'data_root':str(DATA),'release_id':json.loads((DATA/'BUILD-IDENTITY.json').read_text('utf-8'))['release_id'],'layout':status['layout'],'actual_engine':status['engine'],'external_switch_available':status['external_switch_available'],
            'same_source_secret_masking':True,'explicit_local_reveal':True,'original_legacy_files_unchanged':True,
            'imports_and_task_state_preserved':True,'backups_verified':len(backups),'drivers':status['drivers']}
    (OUT/'package-acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(report)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['prepare','check','stop']);p.add_argument('--release');a=p.parse_args()
    if a.action=='prepare':prepare(a.release)
    elif a.action=='check':check()
    else:print(control('stop')['status'])
