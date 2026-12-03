"""Opt-in native 11/14 table migrations, including new writes and reverse migration."""
import json
import os
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

from jev_workspace import data_management as dm
from jev_workspace.core.attendance.storage import AttendanceStore
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.releases.data_compatibility import required_capabilities
from jev_workspace.storage_external import (
    connect_external,
    target_tables,
    verify_target_schema,
)
from jev_workspace.storage_portability import LEGACY_ATTENDANCE_TABLES, inspect_source


@pytest.mark.parametrize('engine',['mssql','mysql'])
@pytest.mark.parametrize('legacy',[False,True])
def test_real_profile_forward_new_writes_and_reverse_migration(tmp_path, engine, legacy):
    path=os.getenv('COLLECTION_TEST_TARGET_CONFIG')
    if not path:pytest.skip('Explicit isolated external configuration required')
    supplied=json.loads(Path(path).read_text('utf-8'))[engine]
    saved={k.replace('JEV_COLLECTION_','JEV_STORAGE_'):v for k,v in supplied.items()}
    name='JEVProfile'+uuid4().hex
    saved.update(JEV_STORAGE_ENGINE='sqlite',JEV_STORAGE_TARGET=engine,JEV_STORAGE_DATABASE=name)
    if engine=='mysql':saved['JEV_STORAGE_BACKUP_TOOL']='D:/mysql/MySQLServer8.0/mysql-8.0.44-winx64/bin/mysqldump.exe'
    server=saved|{'JEV_STORAGE_DATABASE':'master' if engine=='mssql' else 'information_schema'}
    quote=lambda value:'['+value+']' if engine=='mssql' else '`'+value+'`'
    created=False
    try:
        with closing(connect_external(server,autocommit=True)) as db,closing(db.cursor()) as cur:
            cur.execute('CREATE DATABASE '+quote(name)+(' CHARACTER SET utf8mb4' if engine=='mysql' else ''))
        created=True
        if legacy:
            with closing(AttendanceStore(tmp_path/'attendance.sqlite3')) as old:
                old.upsert_people([{'ding_userid':'legacy','name':'history'}])
                old.upsert_records([{'ding_userid':'legacy','source_record_id':'record'}])
        dm.migrate(tmp_path,held_service_guard=True)
        (tmp_path/'jev.env').write_text('\n'.join(k+'='+json.dumps(v,ensure_ascii=False) for k,v in saved.items())+'\n',encoding='utf-8')
        with closing(KingdeeStore(tmp_path/'sqlite.db')) as core:core.put_setting('profile-preserved',{'before':True})
        before=dm._sqlite_table_snapshot(tmp_path)
        forward=dm.migrate_to_external(tmp_path,held_service_guard=True)
        expected=14 if legacy else 11
        assert forward['tables']==expected and forward['switched']
        with closing(connect_external(saved)) as db:
            report=verify_target_schema(db,engine)
            assert report['contract_ok'] and report['business_tables']==expected
            assert bool(target_tables(db,engine)&LEGACY_ATTENDANCE_TABLES)==legacy
            external=dm._external_table_snapshot(db,engine)
        assert {k:v['digest'] for k,v in external['tables'].items()}=={k:v['digest'] for k,v in before.items()}
        with closing(KingdeeStore(tmp_path/'sqlite.db',engine=engine,external_config=saved)) as core:
            core.put_setting('profile-after-migration',{'new':True})
        assert ('storage_current_profile_v1' in required_capabilities(tmp_path,saved|{'JEV_STORAGE_ENGINE':engine})) is (not legacy)
        # Force a real reverse migration, not an unchanged local-file switch.
        reverse=dm.rollback_from_external(tmp_path,held_service_guard=True)
        assert reverse['tables']==expected and reverse['switched']
        assert reverse['mode']=='reverse-migration'
        after=inspect_source(tmp_path,'unified')
        assert after['contract_ok'] and after['found_tables']==expected
        with closing(KingdeeStore(tmp_path/'sqlite.db')) as core:
            assert core.setting('profile-after-migration')=={'new':True}
            assert core.setting('profile-preserved')=={'before':True}
        final=dm._sqlite_table_snapshot(tmp_path)
        for key in set(before)-{'kingdee_settings'}:assert final[key]['digest']==before[key]['digest']
        if legacy:assert final['attendance_records']['count']==1
        dm.migrate(tmp_path,held_service_guard=True)
        assert inspect_source(tmp_path,'unified')['found_tables']==expected
    finally:
        (tmp_path/'jev.env').unlink(missing_ok=True)
        if created:
            with closing(connect_external(server,autocommit=True)) as db,closing(db.cursor()) as cur:
                if engine=='mssql':cur.execute('ALTER DATABASE '+quote(name)+' SET SINGLE_USER WITH ROLLBACK IMMEDIATE')
                cur.execute('DROP DATABASE '+quote(name))
