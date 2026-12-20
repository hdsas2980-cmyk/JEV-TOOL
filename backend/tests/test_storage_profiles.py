"""Current schema never recreates retired storage; explicit old profiles preserve rows."""
import sqlite3
from contextlib import closing

import pytest

from jev_workspace import data_management as dm
from jev_workspace.core.attendance.storage import AttendanceStore
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.storage_portability import LEGACY_ATTENDANCE_TABLES, inspect_source
from jev_workspace.storage_schema import (
    CREATE_ORDER,
    CURRENT_CREATE_ORDER,
    contract_digest,
    contract_order,
    migration_skeleton,
    render_schema,
    schema_summary,
)


def actual_tables(root):
    found=set()
    for name in ('sqlite.db','cache.db'):
        with closing(sqlite3.connect(root/name)) as db:
            found.update(row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'"))
    return found


@pytest.mark.parametrize('engine',['mssql','mysql'])
def test_default_schema_is_current_and_legacy_is_explicit(engine):
    now=render_schema(engine);old=render_schema(engine,include_legacy=True)
    assert now['contract_version']==4 and old['contract_version']==3
    assert now['table_count']==11 and old['table_count']==14
    assert now['contract_digest']!=old['contract_digest']
    assert now['copy_order']==list(CURRENT_CREATE_ORDER)
    assert not any(name in '\n'.join(now['statements']) for name in LEGACY_ATTENDANCE_TABLES)
    assert set(old['copy_order'])-set(now['copy_order'])==LEGACY_ATTENDANCE_TABLES
    assert schema_summary()['tables']==11
    assert schema_summary()['generated_columns']==5
    assert contract_digest()!=contract_digest(include_legacy=True)
    plan=migration_skeleton(engine,dict.fromkeys(CURRENT_CREATE_ORDER,0))
    assert not plan['missing_source_counts'] and not plan['unexpected_source_counts']
    assert plan['source_tables']==11


def test_new_install_and_repeated_organize_do_not_create_legacy_tables(tmp_path):
    dm.migrate(tmp_path,held_service_guard=True)
    report=inspect_source(tmp_path,'unified')
    assert report['contract_ok'] and report['profile']=='current-11'
    assert report['found_tables']==11
    assert not (actual_tables(tmp_path)&LEGACY_ATTENDANCE_TABLES)
    with closing(KingdeeStore(tmp_path/'sqlite.db')) as store:store.put_setting('preserved',{'value':1})
    result=dm.migrate(tmp_path,held_service_guard=True)
    assert result['changed'] is False
    assert not (actual_tables(tmp_path)&LEGACY_ATTENDANCE_TABLES)
    with closing(KingdeeStore(tmp_path/'sqlite.db')) as store:assert store.setting('preserved')=={'value':1}


def test_simulated_retired_layout_is_not_recreated_and_reverse_snapshot_preserves_current_data(tmp_path):
    AttendanceStore(tmp_path/'attendance.sqlite3').close()
    dm.migrate(tmp_path,held_service_guard=True)
    assert inspect_source(tmp_path,'unified')['profile']=='legacy-14'
    # Only fixture-owned files are altered. This is not the production retirement command.
    for name in ('sqlite.db','cache.db'):
        with closing(sqlite3.connect(tmp_path/name)) as db:
            for table in LEGACY_ATTENDANCE_TABLES:db.execute('DROP TABLE IF EXISTS "'+table+'"')
            db.commit()
    assert inspect_source(tmp_path,'unified')['profile']=='current-11'
    dm.migrate(tmp_path,held_service_guard=True)
    assert not (actual_tables(tmp_path)&LEGACY_ATTENDANCE_TABLES)
    with closing(KingdeeStore(tmp_path/'sqlite.db')) as store:store.put_setting('preserved',{'value':'new-business'})
    snapshot=dm._sqlite_table_snapshot(tmp_path)
    assert set(snapshot)==set(CURRENT_CREATE_ORDER)
    restored=tmp_path/'restored';restored.mkdir()
    dm._build_sqlite_from_external(restored,{'tables':snapshot,'identities':{},'counters':{}})
    assert inspect_source(restored,'unified')['contract_ok']
    assert not (actual_tables(restored)&LEGACY_ATTENDANCE_TABLES)
    with closing(KingdeeStore(restored/'sqlite.db')) as store:assert store.setting('preserved')=={'value':'new-business'}


def test_legacy_compatibility_preserves_records_but_partial_contract_is_not_current(tmp_path):
    with closing(AttendanceStore(tmp_path/'attendance.sqlite3')) as old:
        old.upsert_people([{'ding_userid':'legacy','name':'history'}])
        old.upsert_records([{'ding_userid':'legacy','source_record_id':'record'}])
    dm.migrate(tmp_path,held_service_guard=True)
    report=inspect_source(tmp_path,'unified')
    assert report['contract_ok'] and report['profile']=='legacy-14'
    snapshot=dm._sqlite_table_snapshot(tmp_path)
    assert snapshot['attendance_records']['count']==1
    assert contract_order(snapshot)==CREATE_ORDER
    with closing(sqlite3.connect(tmp_path/'cache.db')) as db:db.execute('DROP TABLE attendance_records');db.commit()
    assert inspect_source(tmp_path,'unified')['contract_ok'] is False
    with pytest.raises(ValueError,match='完整'):
        contract_order(set(CREATE_ORDER)-{'attendance_records'})


@pytest.mark.parametrize('marker',[{'schema':True,'profile':'current-11'}, {'schema':2,'profile':'current-11'}, {'schema':1,'profile':'other'}])
def test_invalid_marker_blocks_managed_operations(tmp_path, marker):
    from jev_workspace.releases.data_compatibility import required_capabilities
    from jev_workspace.releases.store import ReleaseError
    dm.migrate(tmp_path,held_service_guard=True)
    with closing(KingdeeStore(tmp_path/'sqlite.db')) as core:core.put_setting('storage-current-profile-v1',marker)
    assert not inspect_source(tmp_path,'unified')['contract_ok']
    with pytest.raises(ValueError,match='标记'):dm.migrate(tmp_path,held_service_guard=True)
    with pytest.raises(ReleaseError):required_capabilities(tmp_path,{})


def test_current_profile_rejects_old_managed_program_and_unknown_reverse_range(tmp_path):
    from jev_workspace.releases.controller import ReleaseController
    from jev_workspace.releases.data_compatibility import required_capabilities
    from jev_workspace.releases.store import ReleaseError
    dm.migrate(tmp_path,held_service_guard=True)
    assert required_capabilities(tmp_path,{})=={'storage_current_profile_v1'}
    controller=ReleaseController(tmp_path/'store');controller.data=lambda _:tmp_path
    with pytest.raises(ReleaseError,match='storage_current_profile_v1'):
        controller.validate_data_compatibility({}, {'capabilities':[]})
    controller.validate_data_compatibility({}, {'capabilities':['storage_current_profile_v1']})
    with pytest.raises(ValueError,match='完整'):
        dm._build_sqlite_from_external(tmp_path/'never-created', {'tables':{'kingdee_settings':{}}})
    assert not (tmp_path/'never-created').exists()


def test_corrupt_profile_inspection_fails_closed_without_repair(tmp_path):
    (tmp_path/'sqlite.db').write_bytes(b'not a database')
    value=inspect_source(tmp_path,'unified')
    assert not value['contract_ok']
    assert (tmp_path/'sqlite.db').read_bytes()==b'not a database'

@pytest.mark.parametrize('local_legacy', [False, True])
def test_reverse_rejects_local_profile_drift_before_backup_or_switch(tmp_path, monkeypatch, local_legacy):
    from jev_workspace.collection import storage_retirement_external
    monkeypatch.setattr(storage_retirement_external, 'assert_ready', lambda saved: None)
    import json

    from jev_workspace import storage_external
    from jev_workspace.settings_api import read_config
    if local_legacy:
        AttendanceStore(tmp_path / 'attendance.sqlite3').close()
    dm.migrate(tmp_path, held_service_guard=True)
    local = dm._sqlite_table_snapshot(tmp_path)
    other = CURRENT_CREATE_ORDER if local_legacy else CREATE_ORDER
    external = {'tables': {table: {'count': 0, 'digest': 'remote'} for table in other}}
    (tmp_path / 'jev.env').write_text('JEV_STORAGE_ENGINE="mssql"\nJEV_STORAGE_TARGET="mssql"\nJEV_STORAGE_DATABASE="isolated"\n', encoding='utf-8')
    (tmp_path / '.jev-external-migration.json').write_text(json.dumps({
        'format': 'jev-external-migration-v1', 'engine': 'mssql', 'database': 'isolated',
        'database_identity': ['fixture','isolated',7,'created',42],
        'tables': {table: {'rows': 0, 'digest': 'a'*64, 'matches': True} for table in other}}), encoding='utf-8')
    class Connection:
        def close(self): pass
    monkeypatch.setattr(storage_external, 'core_identity', lambda *args: ['fixture','isolated',7,'created',42])
    monkeypatch.setattr(storage_external, 'connect_external', lambda saved: Connection())
    monkeypatch.setattr(dm, '_external_table_snapshot', lambda *args: external)
    def forbidden(*args, **kwargs): raise AssertionError('Must not backup or replace mismatched profiles')
    monkeypatch.setattr(dm, '_external_backup', forbidden)
    monkeypatch.setattr(dm, '_backup', forbidden)
    monkeypatch.setattr(dm, '_build_sqlite_from_external', forbidden)
    with pytest.raises(dm.DataError, match='本地SQLite存储合同范围'):
        dm.rollback_from_external(tmp_path, held_service_guard=True)
    assert dm._sqlite_table_snapshot(tmp_path) == local
    assert read_config(tmp_path / 'jev.env')[1]['JEV_STORAGE_ENGINE'] == 'mssql'
    assert not (tmp_path / '.jev-external-rollback.json').exists()
