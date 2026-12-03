"""Opt-in native backup/restore into random databases, not a production restore command."""
import base64
import json
import os
import shutil
import subprocess
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
from test_collection_legacy import legacy as legacy  # noqa: PLC0414 - pytest fixture registration

from jev_workspace import collection_store, data_management, module_settings
from jev_workspace.collection.record_store import quoted
from jev_workspace.collection.repository import KEY
from jev_workspace.collection_store import CollectionStore
from jev_workspace.core.kingdee.source_reader import protect_secret
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.storage_external import connect_external


@pytest.mark.parametrize('engine',['mssql','mysql'])
def test_real_external_collection_pair_restores_data_configuration_and_identity(legacy,engine,monkeypatch,tmp_path):
    path=os.getenv('COLLECTION_TEST_TARGET_CONFIG')
    if not path:
        pytest.skip('Explicit external-test config required; never inspect live deployment credentials')
    saved=json.loads(Path(path).read_text('utf-8'))[engine]
    database='JEVCollectionTest'+uuid4().hex
    restored_name='JEVCollectionRestoreTest'+uuid4().hex
    monkeypatch.setattr(collection_store,'DATABASE',database)  # Only the DB name is substituted; native I/O is real.
    mysql=Path(os.getenv('COLLECTION_TEST_MYSQL_BIN','D:/mysql/MySQLServer8.0/mysql-8.0.44-winx64/bin'))
    if engine=='mysql':
        assert (mysql/'mysql.exe').is_file() and (mysql/'mysqldump.exe').is_file()
    values=saved | {'JEV_STORAGE_BACKUP_TOOL':str(mysql/'mysqldump.exe')}
    env=legacy.root/'jev.env'
    env.write_text('\n'.join(f'{k}="{v}"' for k,v in values.items())+'\n',encoding='utf-8')
    original_env=env.read_bytes()
    original_identity=(legacy.root/'.auth/identity.json').read_bytes()
    original_record=legacy.store.setting(module_settings.RECORD)
    store=CollectionStore(legacy.root,saved)
    server_config=store.config | {'JEV_STORAGE_DATABASE':'master' if engine=='mssql' else 'information_schema'}
    created=[]
    server_backup=None
    try:
        with closing(connect_external(server_config,autocommit=True)) as db,closing(db.cursor()) as cur:
            cur.execute('CREATE DATABASE '+quoted(database,engine)+(' CHARACTER SET utf8mb4' if engine=='mysql' else ''))
            created.append(database)
        store.initialize()
        row={'ding_userid':'synthetic-user','payload':{'id':101,'userId':'synthetic-user','checkType':'OnDuty','userCheckTime':1796083200000}}
        store.write_records([row],'synthetic-application')
        with closing(store.connect()) as db,closing(db.cursor()) as cur:
            cur.execute('SELECT '+','.join(quoted(c,engine) for c in collection_store.COLUMNS)+' FROM '+collection_store.table_name(engine))
            before=list(cur.fetchall())
        p=legacy.preview()
        assert p['can_import'],p
        result=legacy.import_draft(p['expected_revision'],p['fingerprint'],True)
        backup=result['item']['backup']
        pair_path=legacy.root/backup['pair_manifest']
        pair=json.loads(pair_path.read_text('utf-8'))
        native=None; core=None
        for identifier in pair['database_backups']:
            assert data_management.verify_backup(legacy.root,identifier)['verified']
            folder=legacy.root/'backups'/identifier
            manifest=json.loads((folder/'manifest.json').read_text('utf-8'))
            if manifest['format']=='jev-backup-v2-external':
                assert manifest['database']==database
                native=folder/manifest['files'][0]['path']
            elif (folder/'sqlite.db').is_file():
                core=folder/'sqlite.db'
        assert native and core
        # Add post-snapshot data; restoring must NOT retain this row.
        store.write_records([{'ding_userid':'late','payload':{'id':102,'userId':'late'}}],'synthetic-application')
        assert store.status()['rows']==2
        if engine=='mssql':
            with closing(connect_external(server_config,autocommit=True)) as db,closing(db.cursor()) as cur:
                cur.execute("SELECT CAST(SERVERPROPERTY('InstanceDefaultBackupPath') AS nvarchar(4000)),CAST(SERVERPROPERTY('InstanceDefaultDataPath') AS nvarchar(4000)),CAST(SERVERPROPERTY('InstanceDefaultLogPath') AS nvarchar(4000))")
                backup_dir,data_dir,log_dir=map(str,cur.fetchone())
                parent=Path(backup_dir).resolve()
                server_backup=(parent/('JEVCollectionRestoreTest-'+uuid4().hex+'.bak')).resolve()
                assert server_backup.parent==parent
                shutil.copyfile(native,server_backup)
                disk=str(server_backup).replace("'","''")
                cur.execute("RESTORE VERIFYONLY FROM DISK=N'"+disk+"' WITH CHECKSUM")
                while cur.nextset():
                    pass
                cur.execute("RESTORE FILELISTONLY FROM DISK=N'"+disk+"'")
                files=cur.fetchall()
                moves=[]
                for index,f in enumerate(files):
                    logical=str(f[0]).replace("'","''")
                    destination=Path(log_dir if f[2]=='L' else data_dir)/(restored_name+'-'+str(index)+('.ldf' if f[2]=='L' else '.mdf'))
                    moves.append("MOVE N'"+logical+"' TO N'"+str(destination).replace("'","''")+"'")
                created.append(restored_name)
                cur.execute('RESTORE DATABASE '+quoted(restored_name,engine)+" FROM DISK=N'"+disk+"' WITH CHECKSUM,"+','.join(moves))
                while cur.nextset():
                    pass
        else:
            with closing(connect_external(server_config,autocommit=True)) as db,closing(db.cursor()) as cur:
                cur.execute('CREATE DATABASE '+quoted(restored_name,engine)+' CHARACTER SET utf8mb4')
                created.append(restored_name)
            settings=store.config
            command=[str(mysql/'mysql.exe'),'--protocol=TCP','--host',settings['JEV_STORAGE_HOST'],'--port',settings['JEV_STORAGE_PORT'],'--user',settings['JEV_STORAGE_USERNAME'],'--ssl-mode=VERIFY_IDENTITY','--ssl-ca='+settings['JEV_STORAGE_TLS_CA'],restored_name]
            environment=os.environ.copy();environment['MYSQL_PWD']=settings['JEV_STORAGE_PASSWORD']
            try:
                with native.open('rb') as stream:
                    restored=subprocess.run(command,stdin=stream,capture_output=True,env=environment,timeout=120,check=False)
            finally:
                environment.pop('MYSQL_PWD',None)
            assert restored.returncode==0,'Native MySQL restore failed (diagnostics redacted)'
        restored_config=store.config | {'JEV_STORAGE_DATABASE':restored_name}
        with closing(connect_external(restored_config)) as db,closing(db.cursor()) as cur:
            cur.execute('SELECT '+','.join(quoted(c,engine) for c in collection_store.COLUMNS)+' FROM '+collection_store.table_name(engine))
            assert list(cur.fetchall())==before
        companion=pair_path.parent/pair['configuration_file']
        assert data_management.digest(companion)==pair['configuration_sha256']
        payload=json.loads(protect_secret(companion.read_text('ascii'),decrypt=True))
        assert base64.b64decode(payload['jev.env'])==original_env
        assert base64.b64decode(payload['.auth/identity.json'])==original_identity
        restored_root=tmp_path/'paired-restore';restored_root.mkdir()
        shutil.copyfile(core,restored_root/'sqlite.db')
        with closing(KingdeeStore(restored_root/'sqlite.db')) as restored_core:
            assert restored_core.setting(module_settings.RECORD)==original_record
            assert restored_core.setting(KEY) is None
        assert store.status()['rows']==2  # Restore did not rewind the source database.
    finally:
        env.unlink(missing_ok=True)  # Do not leave real connection secrets in pytest's retained temp root.
        if server_backup is not None:
            server_backup.unlink(missing_ok=True)
        with closing(connect_external(server_config,autocommit=True)) as db,closing(db.cursor()) as cur:
            for name in reversed(created):
                assert name in (database,restored_name) and name.startswith('JEVCollection')
                if engine=='mssql':
                    cur.execute('IF DB_ID(%s) IS NOT NULL BEGIN ALTER DATABASE '+quoted(name,engine)+' SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE '+quoted(name,engine)+'; END',(name,))
                    cur.execute('SELECT DB_ID(%s)',(name,));assert cur.fetchone()[0] is None
                else:
                    cur.execute('DROP DATABASE IF EXISTS '+quoted(name,engine))
                    cur.execute('SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME=%s',(name,));assert cur.fetchone() is None
