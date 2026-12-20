"""Storage, local-only secrets, and backup acceptance; never uses business servers."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi import HTTPException

from jev_workspace import data_management as dm
from jev_workspace.core.attendance.storage import AttendanceStore
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.desktop_control import dispatch
from jev_workspace.gateway.storage import GatewayStore
from jev_workspace.settings_api import (
    configuration_view,
    read_config,
)
from jev_workspace.storage_portability import inspect_source


@pytest.fixture
def installation(tmp_path):
    (tmp_path/'jev.env').write_text('JEV_HOST=127.0.0.1\nJEV_DEPLOYMENT_PROFILE=development\nJEV_DEV_AUTO_LOGIN=true\nJEV_ADMIN_PASSWORD=local-password-test-only\nJEV_API_KEY='+'x'*40+'\n',encoding='utf-8')
    store=KingdeeStore(tmp_path/'sqlite.db');store.put_setting('preserve',{'n':42});store.close()
    attendance=AttendanceStore(tmp_path/'attendance.sqlite3')
    attendance.upsert_people([{'ding_userid':'u1','name':'验收人员'}])
    attendance.upsert_records([{'ding_userid':'u1','source_record_id':'r1'}])
    attendance.mark_records_nx(['r1'],status='imported',response={'accepted':True})
    attendance.create_job('job1','records',{'limit':1});attendance.close()
    gateway=GatewayStore(tmp_path/'gateway/gateway.sqlite3')
    gateway.save('groups',{'name':'保持分组'})
    return tmp_path


def tables(path):
    with closing(dm.open_read(path)) as db:
        return {x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_migration_preserves_all_rows_and_durable_job_state(installation):
    root=installation
    originals={n:(root/n).read_bytes() for n in dm.LEGACY_TABLES}
    result=dm.migrate(root)
    assert result['copied_rows']['attendance_records']==1
    assert dm.unified(root) and not dm.legacy(root)
    assert dm.CACHE_TABLES <= tables(root/'cache.db')
    assert 'attendance_sync_jobs' not in tables(root/'cache.db')
    assert {'gateway_objects','gateway_logs','attendance_sync_jobs','kingdee_settings'} <= tables(root/'sqlite.db')
    assert not dm.CACHE_TABLES & tables(root/'sqlite.db')
    for name,raw in originals.items():assert (root/name).read_bytes()==raw
    store=AttendanceStore(root/'cache.db',job_path=root/'sqlite.db')
    assert store.stats()=={'people':1,'records':1,'jobs':1}
    assert store.list_records()[0][0]['nx_status']=='imported'
    assert store.get_job('job1')['status']=='queued'
    store.create_job('job2','records',{});store.update_job('job2',status='completed')
    assert store.latest_job('records')['job_id'] in {'job1','job2'}
    store.close()
    core=KingdeeStore(root/'sqlite.db');assert core.setting('preserve')=={'n':42};core.close()
    assert dm.verify_backup(root,result['backup']['id'])['verified']
    assert dm.migrate(root)['changed'] is False


def test_migration_upgrades_imported_legacy_schema_before_external_preflight(installation):
    with closing(sqlite3.connect(installation/'sqlite.db')) as db:
        db.execute('DROP INDEX idx_kingdee_outbox_task_created')
        for table in ('kingdee_outbox','integration_runs','integration_test_evidence'):
            db.execute(f'DROP INDEX {table}_sequence')
            db.execute(f'ALTER TABLE {table} DROP COLUMN sequence')
        db.execute('DROP TABLE integration_test_evidence')
        db.execute('ALTER TABLE kingdee_outbox DROP COLUMN performance_json')
        db.execute('ALTER TABLE kingdee_outbox DROP COLUMN source_record_id')
        db.execute('DROP TABLE _jev_sequence_counters')
    with closing(sqlite3.connect(installation/'gateway/gateway.sqlite3')) as db:
        db.execute('DROP INDEX gateway_objects_sequence')
        db.execute('ALTER TABLE gateway_objects DROP COLUMN sequence')
        db.execute('DROP TABLE _jev_sequence_counters')
    result=dm.migrate(installation)
    assert result['schema_upgraded'] is True
    assert inspect_source(installation,'unified')['contract_ok'] is True


def test_external_migration_refuses_source_contract_before_connecting(installation,monkeypatch):
    dm.migrate(installation)
    with closing(sqlite3.connect(installation/'sqlite.db')) as db:
        db.execute('DROP TABLE integration_test_evidence')
    config=dispatch(installation,'settings')
    dispatch(installation,'save-settings',{'expected_revision':config['revision'],'values':{
        'JEV_STORAGE_TARGET':'mssql','JEV_STORAGE_HOST':'127.0.0.1',
        'JEV_STORAGE_DATABASE':'isolated','JEV_STORAGE_USERNAME':'test'}})
    from jev_workspace import storage_external
    monkeypatch.setattr(storage_external,'connect_external',lambda saved:(_ for _ in ()).throw(AssertionError('must not connect')))
    with pytest.raises(dm.DataError,match='预检未通过'):
        dm.migrate_to_external(installation)


def test_existing_cache_conflict_never_overwrites(installation):
    root=installation
    cache=AttendanceStore(root/'cache.db');cache.upsert_people([{'ding_userid':'other'}]);cache.close()
    before=(root/'sqlite.db').read_bytes()
    with pytest.raises(ValueError,match='不同数据'):dm.migrate(root)
    assert (root/'sqlite.db').read_bytes()==before and not dm.unified(root)
    cached=AttendanceStore(root/'cache.db');assert 'other' in str(cached.list_people());cached.close()


def test_migration_blocks_when_service_guard_owned(installation):
    from jev_workspace.runtime import service_guard
    guard=service_guard(installation);assert guard.acquire()
    try:
        with pytest.raises(ValueError,match='停止'):dm.migrate(installation)
    finally:guard.release()
    assert not dm.unified(installation)


def test_unknown_legacy_tables_refuse_migration(installation):
    with sqlite3.connect(installation/'attendance.sqlite3') as db:db.execute('CREATE TABLE unknown_business(id INT)')
    with pytest.raises(ValueError,match='未知'):dm.migrate(installation)
    assert not dm.unified(installation)


def test_partial_cache_publish_is_recoverable(installation,monkeypatch):
    original=dm.os.replace
    def fail_core(source,target):
        if Path(source).name=='sqlite.db' and Path(source).parent.name.startswith('.jev-migration-'):
            raise OSError('simulated publish failure')
        return original(source,target)
    monkeypatch.setattr(dm.os,'replace',fail_core)
    with pytest.raises(OSError):dm.migrate(installation)
    assert not dm.unified(installation) and (installation/'cache.db').exists()
    monkeypatch.setattr(dm.os,'replace',original)
    assert dm.migrate(installation)['changed']


def test_online_wal_backup_and_corruption_detection(installation):
    with closing(sqlite3.connect(installation/'sqlite.db')) as db:
        db.execute('PRAGMA journal_mode=WAL');db.execute('CREATE TABLE backup_probe(value TEXT)');db.execute("INSERT INTO backup_probe VALUES('committed')");db.commit()
        result=dm.backup(installation)
    assert dm.verify_backup(installation,result['id'])['verified']
    copy=Path(result['path'])/'sqlite.db'
    with sqlite3.connect(copy) as db:assert db.execute('SELECT value FROM backup_probe').fetchone()[0]=='committed'
    with copy.open('ab') as f:f.write(b'tamper')
    with pytest.raises(ValueError,match='指纹'):dm.verify_backup(installation,result['id'])


def test_unified_backups_exclude_retained_legacy_files(installation):
    dm.migrate(installation);result=dm.backup(installation)
    manifest=json.loads((Path(result['path'])/'manifest.json').read_text('utf-8'))
    assert {x['path'] for x in manifest['files']}=={'sqlite.db','cache.db'}
    assert manifest['includes_env_credentials'] is False and manifest['contains_business_data'] is True
    assert manifest['consistency']=='per-database-online-snapshot'
    assert not (Path(result['path'])/'jev.env').exists()
    core=dm.backup(installation,False)
    assert dm.verify_backup(installation,core['id'])['files']==1


def test_automatic_backup_worker_success_and_failure_report(installation,monkeypatch):
    worker=dm.BackupScheduler(installation,True,1)
    assert worker.run_once()['status']=='success'
    original=dm.backup
    monkeypatch.setattr(dm,'backup',lambda *a,**k:(_ for _ in ()).throw(OSError('secret-error')))
    state=worker.run_once();assert state['status']=='failed' and 'secret-error' not in json.dumps(state)
    assert dm.backup_history(installation)
    monkeypatch.setattr(dm,'backup',original)


@pytest.mark.parametrize('identifier',['../','x','../jev.env','20261126T121212Z-12345678/..'])
def test_backup_id_cannot_escape(installation,identifier):
    with pytest.raises(ValueError):dm.verify_backup(installation,identifier)


def test_gui_sensitive_values_are_explicit_local_only(installation):
    config=dispatch(installation,'settings');serialized=json.dumps(config)
    assert 'local-password-test-only' not in serialized and 'x'*40 not in serialized
    local={x['key'] for x in config['items']}
    web={x['key'] for x in configuration_view(installation/'jev.env')['items']}
    assert {'JEV_DEPLOYMENT_PROFILE','JEV_JWT_TTL_SECONDS'} <= local-web
    assert not {'JEV_ADMIN_PASSWORD','JEV_DEV_AUTO_LOGIN','JEV_API_KEY'} & local
    assert config['account']['configured']
    for key in ['JEV_STORAGE_PASSWORD','JEV_ADMIN_PASSWORD','JEV_API_KEY','PRIVATE']:
        with pytest.raises(ValueError, match='不支持'): dispatch(installation,'reveal-secret',{'key':key,'expected_revision':config['revision']})


def test_gui_password_profile_validation_and_revision(installation):
    config=dispatch(installation,'settings')
    def save(values,revision=None):return dispatch(installation,'save-settings',{'expected_revision':revision or config['revision'],'values':values})
    before=(installation/'jev.env').read_bytes()
    for values in [{'JEV_ADMIN_PASSWORD':'short'},{'JEV_DEV_AUTO_LOGIN':'true'},{'JEV_DEPLOYMENT_PROFILE':'other'}]:
        with pytest.raises(HTTPException):save(values)
        assert (installation/'jev.env').read_bytes()==before
    new=save({'JEV_DEPLOYMENT_PROFILE':'production'})
    assert 'JEV_ADMIN_PASSWORD' not in read_config(installation/'jev.env')[1]
    with pytest.raises(HTTPException):save({'JEV_PORT':'8892'})
    assert new['restart_required']



def test_driver_connection_factories_shared_and_external_switch_gated(installation,monkeypatch):
    from jev_workspace import db_drivers as drivers
    from jev_workspace.core.kingdee.source_reader import mssql_connect as source_connect
    from jev_workspace.gateway.database import mssql_connect as gateway_connect
    assert source_connect is gateway_connect is drivers.mssql_connect
    config=dispatch(installation,'settings')
    dispatch(installation,'save-settings',{'expected_revision':config['revision'],'values':{'JEV_STORAGE_TARGET':'mysql','JEV_STORAGE_HOST':'127.0.0.1','JEV_STORAGE_DATABASE':'isolated','JEV_STORAGE_USERNAME':'test'}})
    status=dm.status(installation)
    assert status['engine']=='sqlite' and status['target']=='mysql' and not status['external_switch_available']
    calls=[]
    class Fake:
        def cursor(self):return self
        def execute(self,sql):calls.append(sql)
        def fetchone(self):return (1,)
        def close(self):pass
        def rollback(self):calls.append('rollback')
    monkeypatch.setattr(drivers,'mysql_connect',lambda **k:Fake())
    monkeypatch.setattr(drivers,'mysql_ssl_context',lambda saved:object())
    assert dispatch(installation,'data-test')['connected'] and calls==['SELECT 1','rollback']
    assert dm.status(installation)['engine']=='sqlite'
    usages={item['id']:item['usage'] for item in drivers.driver_status()}
    assert '待验收' not in usages['pymysql']
    assert '运行仓储' in usages['pymssql'] and '运行仓储' in usages['pymysql']


def test_runtime_sqlite_connections_use_shared_driver_factory():
    source_root = Path(__file__).parents[1] / 'src' / 'jev_workspace'
    offenders = []
    for path in source_root.rglob('*.py'):
        if path.name == 'db_drivers.py':
            continue
        if 'sqlite3.connect(' in path.read_text(encoding='utf-8'):
            offenders.append(path.relative_to(source_root).as_posix())
    assert offenders == []


def test_gui_icon_and_inline_secret_hide_contract():
    root=Path(__file__).resolve().parents[2]
    from PIL import Image
    image=Image.open(root/'launcher/Jev.Launcher/Assets/jev.ico')
    assert (16,16) in image.ico.sizes() and (256,256) in image.ico.sizes()
    source=(root/'launcher/Jev.Launcher/MainWindow.Data.cs').read_text('utf-8-sig')
    main=(root/'launcher/Jev.Launcher/MainWindow.xaml.cs').read_text('utf-8-sig')
    xaml=(root/'launcher/Jev.Launcher/MainWindow.xaml').read_text('utf-8-sig')
    assert 'TimeSpan.FromSeconds(30)' in source and 'HideAllSecrets()' in source and 'state.Visible.Clear()' in source
    assert 'Deactivated+=(_,_)=>HideAllSecrets()' in main
    assert 'StoragePasswordVisibleBox' in xaml and 'ToggleStoragePasswordClick' in xaml
    assert 'Clipboard.SetText' not in source
    assert '查看敏感参数' not in source and 'ShowDialog()' not in source and 'dialog.Deactivated' not in source


def test_gui_current_user_startup_contract():
    root=Path(__file__).resolve().parents[2]
    startup=(root/'launcher/Jev.Launcher/LauncherStartup.cs').read_text('utf-8-sig')
    app=(root/'launcher/Jev.Launcher/App.xaml.cs').read_text('utf-8-sig')
    main=(root/'launcher/Jev.Launcher/MainWindow.xaml.cs').read_text('utf-8-sig')
    xaml=(root/'launcher/Jev.Launcher/MainWindow.xaml').read_text('utf-8-sig')
    assert r'Software\Microsoft\Windows\CurrentVersion\Run' in startup
    assert '"JEV Launcher"' in startup and ' --startup' in startup
    assert 'if(!options.StartHidden)_show.Set()' in app
    assert 'if(_startHidden)HideToTray()' in main
    assert 'StartServiceAtLogin' in main and 'await RunAction("start")' in main
    assert '登录 Windows 后自动启动 JEV 服务' in xaml and '控制台驻留任务栏托盘' in xaml


def test_migration_preserves_autoincrement_highwater(installation):
    with sqlite3.connect(installation/'attendance.sqlite3') as db:
        db.execute("UPDATE sqlite_sequence SET seq=1000 WHERE name='attendance_records'")
    dm.migrate(installation)
    store=AttendanceStore(installation/'cache.db',job_path=installation/'sqlite.db')
    store.upsert_records([{'ding_userid':'u2','source_record_id':'r2'}]);store.close()
    with sqlite3.connect(installation/'cache.db') as db:
        assert db.execute("SELECT id FROM attendance_records WHERE record_key='r2'").fetchone()[0]==1001


def test_failed_backup_removes_only_own_staging(installation,monkeypatch):
    prior=dm.backup(installation)
    def broken(*args):raise OSError('simulated disk full')
    monkeypatch.setattr(dm,'snapshot',broken)
    with pytest.raises(OSError):dm.backup(installation)
    assert dm.verify_backup(installation,prior['id'])['verified']
    assert not list((installation/'backups').glob('.pending-*'))


def test_cli_imports_unified_core_and_cache(installation,tmp_path,monkeypatch):
    from jev_workspace.cli import main
    dm.migrate(installation);destination=tmp_path/'new-install'
    main(['--root',str(destination),'--import-database',str(installation/'sqlite.db'),
          '--import-cache-database',str(installation/'cache.db')])
    assert dm.unified(destination)
    assert inspect_source(destination, 'unified')['contract_ok'] is True
    assert not (destination/'attendance.sqlite3').exists()
    store=AttendanceStore(destination/'cache.db',job_path=destination/'sqlite.db')
    assert store.stats()=={'people':1,'records':1,'jobs':1};store.close()


def _external_snapshot_from_sqlite(root):
    local=dm._sqlite_table_snapshot(root)
    return {
        'tables':{
            table:{'rows':[tuple(row) for row in state['rows']],
                   'count':state['count'],'digest':state['digest']}
            for table,state in local.items()
        },
        'counters':{},
        'identities':{},
    }


def _arm_external_runtime(root,engine='mssql'):
    dm._write_internal_setting(root/'jev.env','JEV_STORAGE_TARGET',engine)
    dm._write_internal_setting(root/'jev.env','JEV_STORAGE_ENGINE',engine)
    dm._write_internal_setting(root/'jev.env','JEV_STORAGE_HOST','127.0.0.1')
    dm._write_internal_setting(root/'jev.env','JEV_STORAGE_DATABASE','isolated')
    dm._write_internal_setting(root/'jev.env','JEV_STORAGE_USERNAME','test')
    local=dm._sqlite_table_snapshot(root)
    manifest={
        'format':'jev-external-migration-v1','engine':engine,'database':'isolated',
        'database_identity':['fixture','isolated',7,'created',42],
        'tables':{table:{'rows':state['count'],'digest':state['digest'],'matches':True}
                  for table,state in local.items()},
    }
    (root/'.jev-external-migration.json').write_text(json.dumps(manifest),encoding='utf-8')


@pytest.mark.parametrize('changed_counter',[False,True])
def test_external_rollback_direct_only_when_both_copies_match(installation,monkeypatch,changed_counter):
    from jev_workspace.collection import storage_retirement_external
    monkeypatch.setattr(storage_retirement_external, 'assert_ready', lambda saved: None)
    from jev_workspace import storage_external
    monkeypatch.setattr(storage_external,'core_identity',lambda *a:['fixture','isolated',7,'created',42])
    dm.migrate(installation);_arm_external_runtime(installation)
    external=_external_snapshot_from_sqlite(installation)
    class Fake:
        def close(self):pass
    monkeypatch.setattr(storage_external,'connect_external',lambda saved:Fake())
    monkeypatch.setattr(dm,'_external_table_snapshot',lambda target,engine:external)
    monkeypatch.setattr(dm,'_external_backup',lambda *a,**k:{'id':'external-backup','path':'safe'})
    if changed_counter:
        external['counters']['gateway_objects']=54321
    result=dm.rollback_from_external(installation)
    if changed_counter:
        assert result['mode']=='reverse-migration' and result['local_backup']
        assert '未合并' in result['message']
        assert dm._sqlite_table_snapshot(installation)['gateway_objects']['highwater']==54321
    else:
        assert result['mode']=='direct' and result['engine']=='sqlite' and '直接切换' in result['message']
    assert read_config(installation/'jev.env')[1]['JEV_STORAGE_ENGINE']=='sqlite'
    manifest=json.loads((installation/'.jev-external-rollback.json').read_text('utf-8'))
    assert manifest['external_matches_migration'] and manifest['local_matches_migration']
    assert all(row['matches_external'] for row in manifest['tables'].values())


def test_external_rollback_reverse_migrates_new_rows_and_highwater(installation,monkeypatch):
    from jev_workspace.collection import storage_retirement_external
    monkeypatch.setattr(storage_retirement_external, 'assert_ready', lambda saved: None)
    from jev_workspace import storage_external
    monkeypatch.setattr(storage_external,'core_identity',lambda *a:['fixture','isolated',7,'created',42])
    dm.migrate(installation);_arm_external_runtime(installation)
    external=_external_snapshot_from_sqlite(installation)
    table=external['tables']['kingdee_settings']
    table['rows'].append(('after-migration',json.dumps({'n':99},separators=(',',':'))))
    table['rows'].sort(key=lambda row:row[0]);table['count']=len(table['rows'])
    table['digest']=dm._row_digest(table['rows'])
    external['identities']['attendance_records']=1000
    external['counters']['gateway_objects']=1000
    class Fake:
        def close(self):pass
    monkeypatch.setattr(storage_external,'connect_external',lambda saved:Fake())
    monkeypatch.setattr(dm,'_external_table_snapshot',lambda target,engine:external)
    monkeypatch.setattr(dm,'_external_backup',lambda *a,**k:{'id':'external-backup','path':'safe'})
    result=dm.rollback_from_external(installation)
    assert result['mode']=='reverse-migration' and result['local_backup']
    store=KingdeeStore(installation/'sqlite.db')
    assert store.setting('after-migration')=={'n':99};store.close()
    attendance=AttendanceStore(installation/'cache.db',job_path=installation/'sqlite.db')
    attendance.upsert_records([{'ding_userid':'u2','source_record_id':'after'}]);attendance.close()
    with sqlite3.connect(installation/'cache.db') as db:
        assert db.execute("SELECT id FROM attendance_records WHERE record_key='after'").fetchone()[0]==1001
    gateway=GatewayStore(installation/'sqlite.db');created=gateway.save('groups',{'name':'after'})
    with sqlite3.connect(installation/'sqlite.db') as db:
        assert db.execute('SELECT sequence FROM gateway_objects WHERE id=?',(created['id'],)).fetchone()[0]==1001
    manifest=json.loads((installation/'.jev-external-rollback.json').read_text('utf-8'))
    assert manifest['mode']=='reverse-migration' and not manifest['external_matches_migration']


def test_portable_digest_treats_sqlserver_bit_as_sqlite_integer():
    assert dm._row_digest([(True, False, None)]) == dm._row_digest([(1, 0, None)])


def test_database_password_replace_only(installation):
    from jev_workspace.settings_api import read_config
    from jev_workspace.desktop_host import ACTIONS
    assert 'reveal-secret' not in ACTIONS
    for entered, expected in [('first-fixture','first-fixture'), ('','first-fixture'), ('next-fixture','next-fixture')]:
        old=dispatch(installation,'settings')
        new=dispatch(installation,'save-settings',{'expected_revision':old['revision'],'values':{'JEV_STORAGE_PASSWORD':entered}})
        assert read_config(installation/'jev.env')[1]['JEV_STORAGE_PASSWORD']==expected
        for view in (new,dispatch(installation,'settings')):
            field=next(i for i in view['items'] if i['key']=='JEV_STORAGE_PASSWORD')
            assert field['configured'] and 'value' not in field and 'effective_value' not in field
            assert expected not in json.dumps(view)
