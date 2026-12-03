"""Real migrated native cores: align old local copies without bypassing rollback gates."""
import json
import os
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

from jev_workspace import data_management as dm
from jev_workspace.collection import storage_retirement as local
from jev_workspace.collection import storage_retirement_alignment as alignment
from jev_workspace.collection import storage_retirement_dialect as native
from jev_workspace.collection import storage_retirement_external as retirement
from jev_workspace.collection.repository import KEY
from jev_workspace.core.attendance.storage import AttendanceStore
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.storage_external import connect_external
from jev_workspace.storage_portability import inspect_source
from jev_workspace.storage_schema import CURRENT_CREATE_ORDER


@pytest.fixture(params=['mssql','mysql'])
def migrated(tmp_path,request):
    path=os.getenv('COLLECTION_TEST_TARGET_CONFIG')
    if not path:pytest.skip('Explicit isolated native database credentials required')
    engine=request.param
    saved={k.replace('JEV_COLLECTION_','JEV_STORAGE_'):v for k,v in json.loads(Path(path).read_text('utf-8'))[engine].items()}
    database='JEVAlign'+uuid4().hex
    saved.update(JEV_STORAGE_TARGET=engine,JEV_STORAGE_ENGINE='sqlite',JEV_STORAGE_DATABASE=database)
    if engine=='mysql':saved['JEV_STORAGE_BACKUP_TOOL']='D:/mysql/MySQLServer8.0/mysql-8.0.44-winx64/bin/mysqldump.exe'
    server=saved|{'JEV_STORAGE_DATABASE':'master' if engine=='mssql' else 'information_schema'};created=False
    try:
        with closing(connect_external(server,autocommit=True)) as db:native.execute(db,'CREATE DATABASE '+native.q(database,engine)+(' CHARACTER SET utf8mb4' if engine=='mysql' else ''))
        created=True
        with closing(AttendanceStore(tmp_path/'attendance.sqlite3')) as old:
            old.upsert_people([{'ding_userid':'old-user','name':'private-name'}]);old.upsert_records([{'ding_userid':'old-user','source_record_id':'record'}])
        dm.migrate(tmp_path,held_service_guard=True)
        with closing(KingdeeStore(tmp_path/'sqlite.db')) as core:
            core.put_setting('preserved-before',{'n':1})
            core.put_setting(KEY,{'schema':1,'revision':1,'attendance_retirement_contract':1,
                'tasks':{'imported':{'releases':[{'version':1,'definition':{'source':{'kind':'dingtalk.attendance'}}}]}},
                'legacy_import':{'task_id':'imported','ownership_transferred':True,'handover':{'task_id':'imported','version':1,'backup':{'verified':True,'id':'fixture-prior'}}}})
        (tmp_path/'jev.env').write_text('\n'.join(k+'='+json.dumps(v,ensure_ascii=False) for k,v in saved.items())+'\n',encoding='utf-8')
        before=dm._sqlite_table_snapshot(tmp_path)
        dm.migrate_to_external(tmp_path,held_service_guard=True)
        saved['JEV_STORAGE_ENGINE']=engine
        with closing(connect_external(saved,autocommit=True)) as db:native.put(db,engine,'external-new-business',{'n':2})
        result=retirement.apply(tmp_path,retirement.preview(tmp_path)['fingerprint'],confirm=True)
        yield tmp_path,engine,saved,result['id'],before
    finally:
        (tmp_path/'jev.env').unlink(missing_ok=True)
        if created:
            with closing(connect_external(server,autocommit=True)) as db:
                if engine=='mssql':native.execute(db,'ALTER DATABASE '+native.q(database,engine)+' SET SINGLE_USER WITH ROLLBACK IMMEDIATE')
                native.execute(db,'DROP DATABASE '+native.q(database,engine))


def align(root,identifier):
    p=alignment.preview(root,identifier)
    assert p['before_tables']==14 and p['after_tables']==11
    assert 'private-name' not in json.dumps(p)
    return alignment.apply(root,identifier,p['fingerprint'],confirm=True)


def read_migration(root):return json.loads((root/alignment.MIGRATION).read_text('utf-8'))


def test_aligned_reverse_preserves_external_new_business_without_legacy_resurrection(migrated):
    root,engine,saved,identifier,before=migrated
    with pytest.raises(ValueError,match='范围已变化'):dm.rollback_from_external(root,held_service_guard=True)
    assert align(root,identifier)['aligned']
    assert inspect_source(root,'unified')['profile']=='current-11'
    assert set(read_migration(root)['tables'])==set(CURRENT_CREATE_ORDER)
    with closing(connect_external(saved,autocommit=True)) as db:
        native.put(db,engine,'external-after-alignment',{'n':3})
        assert native.setting(db,engine,'external-new-business')=={'n':2}
    result=dm.rollback_from_external(root,held_service_guard=True)
    assert result['tables']==11 and result['mode']=='reverse-migration'
    with closing(KingdeeStore(root/'sqlite.db')) as core:
        assert core.setting('external-after-alignment')=={'n':3}
        assert core.setting('external-new-business')=={'n':2}
        assert core.setting('preserved-before')=={'n':1}
    dm.migrate(root,held_service_guard=True)
    assert inspect_source(root,'unified')['profile']=='current-11'
    with local.database_session(root) as (_,db,aliases):
        assert not any(f['tables'] for f in local._inspect(root,db,aliases)['files'].values())
    for key in set(CURRENT_CREATE_ORDER)-{'kingdee_settings'}:
        assert dm._sqlite_table_snapshot(root)[key]==before[key]


def test_explicit_undo_then_external_restore_and_reverse_preserves_both_histories(migrated):
    root,engine,saved,identifier,before=migrated
    raw=(root/alignment.MIGRATION).read_bytes()
    align(root,identifier)
    with pytest.raises(ValueError,match='先在副本对齐'):retirement.preview_restore(root,identifier)
    assert alignment.preview_undo(root,identifier)['after_tables']==14
    assert alignment.undo(root,identifier,confirm=True)['undone']
    assert (root/alignment.MIGRATION).read_bytes()==raw
    assert inspect_source(root,'unified')['profile']=='legacy-14'
    assert retirement.restore(root,identifier,confirm=True)['restored']
    with closing(connect_external(saved,autocommit=True)) as db:assert native.setting(db,engine,'external-new-business')=={'n':2}
    result=dm.rollback_from_external(root,held_service_guard=True)
    assert result['tables']==14
    final=dm._sqlite_table_snapshot(root)
    for table in local.TABLES:assert final[table]==before[table]
    with closing(KingdeeStore(root/'sqlite.db')) as core:assert core.setting('external-new-business')=={'n':2}


@pytest.mark.parametrize('point',['after-intent','before-local-commit','after-local-commit','after-manifest-replace'])
def test_alignment_interruptions_are_visible_block_start_and_resume_exact_stage(migrated,monkeypatch,point):
    root,_engine,saved,identifier,_=migrated
    p=alignment.preview(root,identifier)
    def fail(stage):
        if stage==point:raise RuntimeError('synthetic interruption')
    monkeypatch.setattr(alignment,'_hook',fail)
    with pytest.raises(ValueError):alignment.apply(root,identifier,p['fingerprint'],confirm=True)
    with pytest.raises(ValueError,match='尚未闭合'):retirement.assert_ready(saved)
    with pytest.raises(ValueError):dm.rollback_from_external(root,held_service_guard=True)
    assert retirement.preview(root)['pending']['phase']=='aligning'
    if point=='after-local-commit':
        with pytest.raises(ValueError,match='尚未对齐'):alignment.assert_local_ready(root)
    if point in {'after-intent','before-local-commit'}:assert inspect_source(root,'unified')['profile']=='legacy-14'
    monkeypatch.setattr(alignment,'_hook',lambda *args:None)
    assert retirement.resume(root,identifier,confirm=True)['aligned']
    alignment.assert_local_ready(root);retirement.assert_ready(saved)
    assert dm.rollback_from_external(root,held_service_guard=True)['tables']==11


@pytest.mark.parametrize('point',['after-local-commit','after-manifest-replace'])
def test_undo_interruptions_resume_and_do_not_restore_external_implicitly(migrated,monkeypatch,point):
    root,engine,saved,identifier,_=migrated;align(root,identifier)
    def fail(stage):
        if stage==point:raise RuntimeError('synthetic undo interruption')
    monkeypatch.setattr(alignment,'_hook',fail)
    with pytest.raises(ValueError):alignment.undo(root,identifier,confirm=True)
    assert retirement.preview(root)['pending']['phase']=='unaligning'
    with pytest.raises(ValueError):retirement.assert_ready(saved)
    monkeypatch.setattr(alignment,'_hook',lambda *args:None)
    assert retirement.resume(root,identifier,confirm=True)['undone']
    with closing(connect_external(saved,autocommit=True)) as db:assert not set(native.TABLES)&native.objects(db,engine)
    assert retirement.restore(root,identifier,confirm=True)['restored']
    assert dm.rollback_from_external(root,held_service_guard=True)['tables']==14


@pytest.mark.parametrize('kind',['manifest','local-business','physical-identity'])
def test_drift_rejects_before_backup_or_local_delete(migrated,kind):
    root,_engine,_saved,identifier,_=migrated;p=alignment.preview(root,identifier)
    if kind=='local-business':
        with closing(KingdeeStore(root/'sqlite.db')) as core:core.put_setting('unexpected-local',{'n':9})
    else:
        value=read_migration(root)
        if kind=='physical-identity':value.pop('database_identity')
        else:value['tables']['attendance_people']['digest']='0'*64
        (root/alignment.MIGRATION).write_text(json.dumps(value),encoding='utf-8')
    archives=set((root/'backups').iterdir())
    with pytest.raises(ValueError):alignment.apply(root,identifier,p['fingerprint'],confirm=True)
    assert inspect_source(root,'unified')['profile']=='legacy-14'
    assert set((root/'backups').iterdir())==archives


def test_resume_refuses_modified_manifest_and_preserves_pending_state(migrated,monkeypatch):
    root,_engine,saved,identifier,_=migrated;p=alignment.preview(root,identifier)
    def fail(stage):
        if stage=='after-local-commit':raise RuntimeError('interrupted')
    monkeypatch.setattr(alignment,'_hook',fail)
    with pytest.raises(ValueError):alignment.apply(root,identifier,p['fingerprint'],confirm=True)
    (root/alignment.MIGRATION).write_text('{"unrelated":true}',encoding='utf-8')
    monkeypatch.setattr(alignment,'_hook',lambda *args:None)
    with pytest.raises(ValueError,match='漂移'):retirement.resume(root,identifier,confirm=True)
    assert (root/alignment.MIGRATION).read_text('utf-8')=='{"unrelated":true}'
    with pytest.raises(ValueError):retirement.assert_ready(saved)


def test_confirmations_and_undo_never_overwrite_later_local_business(migrated):
    root,_engine,_saved,identifier,_=migrated
    with pytest.raises(ValueError,match='确认'):alignment.apply(root,identifier,'ignored',confirm='true')
    align(root,identifier)
    with pytest.raises(ValueError,match='确认'):alignment.undo(root,identifier,confirm='true')
    with closing(KingdeeStore(root/'sqlite.db')) as core:core.put_setting('local-after',{'n':9})
    with pytest.raises(ValueError,match='其他业务修改'):alignment.undo(root,identifier,confirm=True)
    with closing(KingdeeStore(root/'sqlite.db')) as core:assert core.setting('local-after')=={'n':9}


def test_real_desktop_cli_alignment_preview_confirm_undo(migrated):
    import subprocess
    import sys
    root, _engine, _saved, identifier, _before = migrated
    def call(action, payload):
        completed = subprocess.run([sys.executable, '-X', 'utf8', '-m', 'jev_workspace', '--root', str(root),
                                    '--desktop-control', action], input=json.dumps(payload),
                                   capture_output=True, text=True, encoding='utf-8', timeout=60, check=False)
        assert completed.returncode == 0, completed.stdout
        response = json.loads(completed.stdout)
        assert response['ok'], response
        return response['result']
    preview = call('data-legacy-align-preview', {'id': identifier})
    assert preview['before_tables'] == 14 and preview['after_tables'] == 11
    assert call('data-legacy-align', {'id': identifier, 'fingerprint': preview['fingerprint']})['blocked']
    assert call('data-legacy-align', {'id': identifier, 'fingerprint': preview['fingerprint'], 'confirm': True})['aligned']
    assert call('data-legacy-unalign-preview', {'id': identifier})['after_tables'] == 14
    assert call('data-legacy-unalign', {'id': identifier})['blocked']
    assert call('data-legacy-unalign', {'id': identifier, 'confirm': True})['undone']
