"""Native isolated legacy retirement, interruption and selective restore evidence."""
import json
import os
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

from jev_workspace import data_management as dm
from jev_workspace.collection import storage_retirement_dialect as native
from jev_workspace.collection import storage_retirement_external as retirement
from jev_workspace.collection.repository import KEY
from jev_workspace.core.attendance.storage import AttendanceStore
from jev_workspace.storage_external import connect_external, create_target_schema
from jev_workspace.storage_portability import CURRENT_PROFILE, CURRENT_PROFILE_KEY


@pytest.fixture(params=['mssql','mysql'])
def external(tmp_path, request):
    config = os.getenv('COLLECTION_TEST_TARGET_CONFIG')
    if not config: pytest.skip('Explicit isolated native database credentials required')
    engine = request.param
    supplied = json.loads(Path(config).read_text('utf-8'))[engine]
    saved = {k.replace('JEV_COLLECTION_', 'JEV_STORAGE_'):v for k,v in supplied.items()}
    database = 'JEVRetire' + uuid4().hex
    saved.update(JEV_STORAGE_ENGINE=engine,JEV_STORAGE_TARGET=engine,JEV_STORAGE_DATABASE=database)
    if engine=='mysql': saved['JEV_STORAGE_BACKUP_TOOL']='D:/mysql/MySQLServer8.0/mysql-8.0.44-winx64/bin/mysqldump.exe'
    server = saved | {'JEV_STORAGE_DATABASE': 'master' if engine=='mssql' else 'information_schema'}
    created = False
    try:
        with closing(connect_external(server, autocommit=True)) as db:
            native.execute(db, 'CREATE DATABASE ' + native.q(database,engine) + (' CHARACTER SET utf8mb4' if engine=='mysql' else ''))
        created = True
        dm.migrate(tmp_path, held_service_guard=True)
        (tmp_path/'jev.env').write_text('\n'.join(k+'='+json.dumps(v,ensure_ascii=False) for k,v in saved.items())+'\n',encoding='utf-8')
        with closing(connect_external(saved, autocommit=True)) as db: create_target_schema(db,engine,include_legacy=True)
        with closing(AttendanceStore(tmp_path/'cache.db',engine=engine,external_config=saved)) as old:
            old.upsert_people([{'ding_userid':'private-user','name':'private-person'}])
            old.upsert_records([{'ding_userid':'private-user','source_record_id':'private-record'}])
        with closing(connect_external(saved, autocommit=True)) as db:
            native.put(db,engine,KEY,{'schema':1,'revision':1,'attendance_retirement_contract':1,
                'tasks':{'imported':{'releases':[{'version':1,'definition':{'source':{'kind':'dingtalk.attendance'}}}]}},
                'legacy_import':{'task_id':'imported','ownership_transferred':True,
                    'handover':{'task_id':'imported','version':1,'backup':{'verified':True,'id':'fixture-prior'}}}})
            native.put(db,engine,'unchanged-business',{'value':'before'})
        yield tmp_path,engine,saved
    finally:
        (tmp_path/'jev.env').unlink(missing_ok=True)
        if created:
            with closing(connect_external(server,autocommit=True)) as db:
                if engine=='mssql': native.execute(db,'ALTER DATABASE '+native.q(database,engine)+' SET SINGLE_USER WITH ROLLBACK IMMEDIATE')
                native.execute(db,'DROP DATABASE '+native.q(database,engine))


def current(saved, engine):
    with closing(connect_external(saved,autocommit=True)) as db:
        return {name:{k:v for k,v in native.content(db,engine,name).items() if k!='values'}
                for name in native.TABLES if name in native.objects(db,engine)}


def test_native_retire_selective_restore_preserves_new_business(external):
    root,engine,saved=external
    before=current(saved,engine)
    local_before=dm._sqlite_table_snapshot(root)
    preview=retirement.preview(root)
    assert 'private-person' not in json.dumps(preview) and 'private-record' not in json.dumps(preview)
    result=retirement.apply(root,preview['fingerprint'],confirm=True)
    assert result['tables_retired']==3 and not result['local_migration_copy_changed']
    assert current(saved,engine)=={}
    retirement.assert_ready(saved)
    with closing(connect_external(saved,autocommit=True)) as db:
        assert native.setting(db,engine,CURRENT_PROFILE_KEY)==CURRENT_PROFILE
        native.put(db,engine,'new-business',{'sequence':99})
    assert retirement.preview_restore(root,result['id'])['current_business_overwritten'] is False
    assert retirement.restore(root,result['id'],confirm=True)['restored']
    assert current(saved,engine)==before
    with closing(connect_external(saved,autocommit=True)) as db:
        assert native.setting(db,engine,'new-business')=={'sequence':99}
        assert native.setting(db,engine,'unchanged-business')=={'value':'before'}
        assert native.setting(db,engine,CURRENT_PROFILE_KEY) is None
    retirement.assert_ready(saved)
    assert dm._sqlite_table_snapshot(root)==local_before
    with pytest.raises(ValueError):retirement.restore(root,result['id'],confirm=True)


@pytest.mark.parametrize('point',['prepared','after-drop'])
def test_interrupted_drop_blocks_startup_and_explicit_resume_preserves_archive(external,monkeypatch,point):
    root,engine,saved=external; before=current(saved,engine)
    preview=retirement.preview(root)
    def fail(stage,table=None):
        if stage==point:raise RuntimeError('injected interruption')
    monkeypatch.setattr(retirement,'_hook',fail)
    with pytest.raises(ValueError):retirement.apply(root,preview['fingerprint'],confirm=True)
    with pytest.raises(ValueError,match='尚未闭合'):retirement.assert_ready(saved)
    state=retirement.preview(root);identifier=state['pending']['id']
    assert state['pending']['phase']=='retiring'
    if point=='after-drop':assert len(current(saved,engine))==(3 if engine=='mssql' else 2)
    with pytest.raises(ValueError):retirement.apply(root,preview['fingerprint'],confirm=True)
    monkeypatch.setattr(retirement,'_hook',lambda *args:None)
    assert retirement.resume(root,identifier,confirm=True)['tables_retired']==3
    assert retirement.restore(root,identifier,confirm=True)['restored']
    assert current(saved,engine)==before


@pytest.mark.parametrize('point',['after-stage-create','after-stage-fill','after-rename'])
def test_restore_interruptions_resume_without_overwriting_business(external,monkeypatch,point):
    root,engine,saved=external; before=current(saved,engine)
    result=retirement.apply(root,retirement.preview(root)['fingerprint'],confirm=True)
    with closing(connect_external(saved,autocommit=True)) as db:native.put(db,engine,'new-business',{'n':42})
    def fail(stage,table=None):
        if stage==point:raise RuntimeError('injected restore interruption')
    monkeypatch.setattr(retirement,'_hook',fail)
    with pytest.raises(ValueError):retirement.restore(root,result['id'],confirm=True)
    with pytest.raises(ValueError,match='尚未闭合'):retirement.assert_ready(saved)
    assert retirement.preview(root)['pending']['phase']=='restoring'
    monkeypatch.setattr(retirement,'_hook',lambda *args:None)
    assert retirement.resume(root,result['id'],confirm=True)['restored']
    assert current(saved,engine)==before
    with closing(connect_external(saved,autocommit=True)) as db:assert native.setting(db,engine,'new-business')=={'n':42}


def test_rollback_of_interrupted_retirement_keeps_survivors(external,monkeypatch):
    root,engine,saved=external;before=current(saved,engine)
    def fail(stage,table=None):
        if stage=='after-drop':raise RuntimeError('drop interruption')
    monkeypatch.setattr(retirement,'_hook',fail)
    with pytest.raises(ValueError):retirement.apply(root,retirement.preview(root)['fingerprint'],confirm=True)
    identifier=retirement.preview(root)['pending']['id']
    monkeypatch.setattr(retirement,'_hook',lambda *args:None)
    assert retirement.restore(root,identifier,confirm=True)['restored']
    assert current(saved,engine)==before

def test_native_dependency_and_fingerprint_drift_never_start_deletion(external):
    root,engine,saved=external
    original=retirement.preview(root)
    with closing(connect_external(saved,autocommit=True)) as db:
        native.execute(db,f'CREATE INDEX unexpected_index ON {native.q("attendance_people",engine)}(name)')
        with pytest.raises(ValueError,match='漂移'):retirement.preview(root)
        native.execute(db,f'DROP INDEX unexpected_index ON {native.q("attendance_people",engine)}')
        native.execute(db,f'CREATE VIEW unexpected_view AS SELECT ding_userid FROM {native.q("attendance_people",engine)}')
        with pytest.raises(ValueError):retirement.preview(root)
        native.execute(db,'DROP VIEW unexpected_view')
        native.execute(db,'CREATE PROCEDURE unexpected_procedure AS SELECT 1' if engine=='mssql' else 'CREATE PROCEDURE unexpected_procedure() SELECT 1')
        with pytest.raises(ValueError):retirement.preview(root)
        native.execute(db,'DROP PROCEDURE unexpected_procedure')
        if engine=='mssql' and int(str(native.rows(db, "SELECT CONVERT(varchar(40),SERVERPROPERTY('ProductVersion'))")[0][0]).split('.')[0]) >= 13:
            native.execute(db, f"ALTER TABLE {native.q('attendance_people',engine)} ALTER COLUMN name ADD MASKED WITH (FUNCTION='default()')")
            with pytest.raises(ValueError,match='掩码'):retirement.preview(root)
            native.execute(db, f'ALTER TABLE {native.q("attendance_people",engine)} ALTER COLUMN name DROP MASKED')
        native.execute(db,'CREATE TABLE unrelated_business(id int)')
        with pytest.raises(ValueError,match='未知业务表'):retirement.preview(root)
        native.execute(db,'DROP TABLE unrelated_business')
        native.execute(db,f"UPDATE {native.q('attendance_people',engine)} SET name='changed-by-other-session'")
    with pytest.raises(ValueError,match='变化'):retirement.apply(root,original['fingerprint'],confirm=True)
    assert len(current(saved,engine))==3
    assert not list((root/'backups').glob(retirement.PREFIX+'*'))


def test_corrupt_archive_and_wrong_confirmation_cannot_restore(external):
    root,engine,saved=external
    with pytest.raises(ValueError,match='确认'):retirement.apply(root,'ignored',confirm='true')
    result=retirement.apply(root,retirement.preview(root)['fingerprint'],confirm=True)
    file=root/'backups'/(retirement.PREFIX+result['id'])/'legacy-records.db'
    file.write_bytes(file.read_bytes()+b'injected-corruption')
    with pytest.raises(ValueError,match='hash'):retirement.restore(root,result['id'],confirm=True)
    assert current(saved,engine)=={}
    retirement.assert_ready(saved)


def test_native_backup_failure_cannot_create_pending_or_drop(external,monkeypatch):
    root,engine,saved=external;before=current(saved,engine)
    def failure(*args,**kwargs):raise OSError('synthetic private driver failure')
    monkeypatch.setattr(dm,'_external_backup',failure)
    with pytest.raises(ValueError) as error:retirement.apply(root,retirement.preview(root)['fingerprint'],confirm=True)
    assert 'synthetic private' not in str(error.value)
    assert current(saved,engine)==before
    retirement.assert_ready(saved)


def test_empty_identity_highwater_survives_restore_and_next_insert(external):
    root,engine,saved=external
    with closing(connect_external(saved,autocommit=True)) as db:
        if engine=='mssql':native.execute(db,"DBCC CHECKIDENT ('JEV_AttendanceRecords', RESEED, 500) WITH NO_INFOMSGS")
        else:native.execute(db,f'ALTER TABLE {native.q("attendance_records",engine)} AUTO_INCREMENT=501')
        native.execute(db,f'DELETE FROM {native.q("attendance_records",engine)}')
    before=current(saved,engine)
    assert before['attendance_records']['highwater']==500
    result=retirement.apply(root,retirement.preview(root)['fingerprint'],confirm=True)
    retirement.restore(root,result['id'],confirm=True)
    assert current(saved,engine)==before
    with closing(AttendanceStore(root/'cache.db',engine=engine,external_config=saved)) as old:
        old.upsert_records([{'ding_userid':'user','source_record_id':'after-restore'}])
    with closing(connect_external(saved,autocommit=True)) as db:
        assert native.rows(db,f'SELECT MAX(id) FROM {native.q("attendance_records",engine)}')[0][0]>500


def test_database_write_locks_survive_first_drop(external,monkeypatch):
    from pymssql import OperationalError as SqlError
    from pymysql import OperationalError as MyError
    root,engine,saved=external;blocked=[]
    def competing_writer(stage,table=None):
        if stage!='after-drop' or table!='attendance_sync_jobs':return
        with closing(connect_external(saved,autocommit=True)) as other:
            native.execute(other,'SET LOCK_TIMEOUT 100' if engine=='mssql' else 'SET SESSION innodb_lock_wait_timeout=1')
            if engine=='mysql':native.execute(other,'SET SESSION lock_wait_timeout=1')
            with pytest.raises(SqlError if engine=='mssql' else MyError) as error:
                native.execute(other,f"UPDATE {native.q('attendance_people',engine)} SET name='must-not-write'")
            assert error.value.args[0] == (1222 if engine=='mssql' else 1205)
            blocked.append(True)
    monkeypatch.setattr(retirement,'_hook',competing_writer)
    result=retirement.apply(root,retirement.preview(root)['fingerprint'],confirm=True)
    assert blocked==[True]
    retirement.restore(root,result['id'],confirm=True)
    with closing(connect_external(saved,autocommit=True)) as db:
        assert native.rows(db,f'SELECT name FROM {native.q("attendance_people",engine)}')[0][0]=='private-person'


def test_pending_state_blocks_real_runtime_and_rollback_but_desktop_can_recover(external,monkeypatch):
    from fastapi.testclient import TestClient

    from jev_workspace.app import create_app
    from jev_workspace.config import Settings
    from jev_workspace.desktop_control import dispatch
    root,_engine,_saved=external
    def fail(stage,table=None):
        if stage=='prepared':raise RuntimeError('interrupted')
    monkeypatch.setattr(retirement,'_hook',fail)
    with pytest.raises(ValueError):retirement.apply(root,retirement.preview(root)['fingerprint'],confirm=True)
    with pytest.raises(ValueError,match='尚未闭合'):dm.rollback_from_external(root,held_service_guard=True)
    with pytest.raises(ValueError,match='尚未闭合'), TestClient(create_app(Settings(root=root))):pass
    state=dispatch(root,'data-legacy-preview')
    assert not state.get('blocked') and state['pending']['phase']=='retiring'
    monkeypatch.setattr(retirement,'_hook',lambda *args:None)
    assert dispatch(root,'data-legacy-resume',{'id':state['pending']['id'],'confirm':True})['tables_retired']==3
    assert dispatch(root,'data-legacy-restore',{'id':state['pending']['id'],'confirm':True})['restored']


def test_protected_namespace_and_unknown_markers_fail_closed(external):
    root,engine,saved=external
    for value in ['5.7.44','8.0.12','9.0.1','unknown','10.11.0-MariaDB']:
        assert not native.mysql_locked_rename_version(value)
    for value in ['8.0.13','8.0.44','8.4.0']:
        assert native.mysql_locked_rename_version(value)
    with closing(connect_external(saved,autocommit=True)) as db:
        with pytest.raises(ValueError,match='受保护'):
            retirement._protect_targets(db,engine,saved|{'JEV_STORAGE_DATABASE':'jEv_sC'})
        for malformed in [False, {}, {'schema':True,'id':'a'*32,'phase':'retiring'}, {'schema':1,'id':'a'*32,'phase':'unknown'}]:
            native.put(db,engine,retirement.PENDING,malformed)
            with pytest.raises(ValueError):retirement.assert_ready(saved)
            with pytest.raises(ValueError):retirement.preview(root)
        native.put(db,engine,retirement.PENDING,None)
        native.put(db,engine,CURRENT_PROFILE_KEY,{'schema':1,'profile':'unexpected'})
        with pytest.raises(ValueError,match='标记异常'):retirement.assert_ready(saved)
        native.put(db,engine,CURRENT_PROFILE_KEY,None)
    assert len(current(saved,engine))==3


def test_maintenance_failure_messages_are_actionable_and_redacted(external):
    from jev_workspace.desktop_control import dispatch
    root,engine,saved=external
    state=dispatch(root,'data-legacy-preview')
    with closing(connect_external(saved,autocommit=True)) as db:
        native.execute(db,f"UPDATE {native.q('attendance_people',engine)} SET name='private-new-name'")
    result=dispatch(root,'data-legacy-retire',{'fingerprint':state['fingerprint'],'confirm':True})
    assert result['blocked'] and '重新预览' in result['message']
    assert 'private-new-name' not in result['message']
    assert len(current(saved,engine))==3
