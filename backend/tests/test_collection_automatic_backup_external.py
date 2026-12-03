"""Native pair restoration into explicitly named random databases; never live roots."""
import base64
import json
import os
import shutil
import subprocess
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

from jev_workspace.collection.backup_pairs import PAIR_FILE, create_pair, verify_pair
from jev_workspace.collection.backup_scheduler import CollectionBackups
from jev_workspace.collection.record_store import quoted
from jev_workspace.collection.resources import Resources
from jev_workspace.core.kingdee.source_reader import protect_secret
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.security import IdentityStore, Session
from jev_workspace.storage_external import connect_external, create_target_schema


@pytest.mark.parametrize('engine', ['mssql', 'mysql'])
@pytest.mark.parametrize('external_core', [False, True])
def test_native_selected_target_pair_restores_core_config_identity_and_target(tmp_path, engine, external_core):
    path = os.getenv('COLLECTION_TEST_TARGET_CONFIG')
    if not path:
        pytest.skip('Explicit isolated external configuration required')
    saved = json.loads(Path(path).read_text('utf-8'))[engine]
    server = {'JEV_STORAGE_TARGET':engine, 'JEV_STORAGE_DATABASE':'master' if engine=='mssql' else 'information_schema'}
    for key in ('HOST','PORT','USERNAME','PASSWORD','TLS_CA','TLS_MODE','TLS_SERVER_NAME'):
        if 'JEV_COLLECTION_'+key in saved:server['JEV_STORAGE_'+key] = saved['JEV_COLLECTION_'+key]
    target_name = 'JEVPairTarget'+uuid4().hex
    core_name = 'JEVPairCore'+uuid4().hex
    restored_target = 'JEVPairRestoredTarget'+uuid4().hex
    restored_core = 'JEVPairRestoredCore'+uuid4().hex
    allowed_names = {target_name, core_name, restored_target, restored_core}
    created=[];server_files=[];store=None;manager=None
    mysql=Path(os.getenv('COLLECTION_TEST_MYSQL_BIN','D:/mysql/MySQLServer8.0/mysql-8.0.44-winx64/bin'))
    env=tmp_path/'jev.env'
    core_config=server|{'JEV_STORAGE_DATABASE':core_name,'JEV_STORAGE_ENGINE':engine}

    def create_db(name):
        assert name in allowed_names
        with closing(connect_external(server,autocommit=True)) as db,closing(db.cursor()) as cur:
            cur.execute('CREATE DATABASE '+quoted(name,engine)+(' CHARACTER SET utf8mb4' if engine=='mysql' else ''))
        created.append(name)

    def restore_db(native, name):
        assert name in {restored_target,restored_core}
        if engine=='mssql':
            with closing(connect_external(server,autocommit=True)) as db,closing(db.cursor()) as cur:
                cur.execute("SELECT CAST(SERVERPROPERTY('InstanceDefaultBackupPath') AS nvarchar(4000)),CAST(SERVERPROPERTY('InstanceDefaultDataPath') AS nvarchar(4000)),CAST(SERVERPROPERTY('InstanceDefaultLogPath') AS nvarchar(4000))")
                backup_dir,data_dir,log_dir=map(str,cur.fetchone())
                parent=Path(backup_dir).resolve();file=(parent/('JEVPairRestore-'+uuid4().hex+'.bak')).resolve()
                assert file.parent==parent
                shutil.copyfile(native,file);server_files.append(file)
                disk=str(file).replace("'","''")
                cur.execute("RESTORE VERIFYONLY FROM DISK=N'"+disk+"' WITH CHECKSUM")
                while cur.nextset():pass
                cur.execute("RESTORE FILELISTONLY FROM DISK=N'"+disk+"'")
                moves=[]
                for index,row in enumerate(cur.fetchall()):
                    logical=str(row[0]).replace("'","''")
                    dest=Path(log_dir if row[2]=='L' else data_dir)/(name+'-'+str(index)+('.ldf' if row[2]=='L' else '.mdf'))
                    moves.append("MOVE N'"+logical+"' TO N'"+str(dest).replace("'","''")+"'")
                created.append(name)
                cur.execute('RESTORE DATABASE '+quoted(name,engine)+" FROM DISK=N'"+disk+"' WITH CHECKSUM,"+','.join(moves))
                while cur.nextset():pass
        else:
            create_db(name)
            command=[str(mysql/'mysql.exe'),'--protocol=TCP','--host',server['JEV_STORAGE_HOST'],'--port',server['JEV_STORAGE_PORT'],'--user',server['JEV_STORAGE_USERNAME'],'--ssl-mode=VERIFY_IDENTITY','--ssl-ca='+server['JEV_STORAGE_TLS_CA'],name]
            environment=os.environ.copy();environment['MYSQL_PWD']=server['JEV_STORAGE_PASSWORD']
            try:
                with native.open('rb') as stream: result=subprocess.run(command,stdin=stream,capture_output=True,env=environment,timeout=120,check=False)
            finally:environment.pop('MYSQL_PWD',None)
            assert result.returncode==0,'Native restore failed; diagnostics redacted'

    try:
        env.write_text('JEV_ADMIN_PASSWORD="SyntheticAa123!"\n',encoding='utf-8')
        IdentityStore(tmp_path).initialize()
        config=(core_config if external_core else {'JEV_STORAGE_ENGINE':'sqlite'})|{'JEV_STORAGE_BACKUP_TOOL':str(mysql/'mysqldump.exe')}
        env.write_text('\n'.join(k+'="'+str(v)+'"' for k,v in config.items()),encoding='utf-8')
        if external_core:
            create_db(core_name)
            with closing(connect_external(core_config)) as db:assert create_target_schema(db,engine)['contract_ok']
            store=KingdeeStore(tmp_path/'must-not-exist.db',engine=engine,external_config=core_config)
        else:store=KingdeeStore(tmp_path/'sqlite.db')
        resources=Resources(store)
        profile={'name':'isolated target','engine':engine,'database':target_name}
        for key in ('host','port','username','password','tls_ca','tls_mode','tls_server_name'):
            if 'JEV_COLLECTION_'+key.upper() in saved:
                value=saved['JEV_COLLECTION_'+key.upper()];profile[key]=int(value) if key=='port' else value
        resources.save_resource(0,'targets','target',profile)
        create_db(target_name)
        target=resources.target_store(tmp_path,'target');target.initialize()
        target.write_records([{'ding_userid':'before','payload':{'id':1,'userId':'before'}}],'synthetic')
        manager=CollectionBackups(store,tmp_path)
        manager.save(resources.read()['revision'],{'target_ids':['target']},Session('',0,'admin','admin'))
        state=resources.read();original_env=env.read_bytes();original_identity=(tmp_path/'.auth/identity.json').read_bytes()
        result=create_pair(store,tmp_path,state['revision'],state['backup_policy'],reason='isolated-native-pair')
        assert result['verified'] and len(result['components'])==2
        assert verify_pair(tmp_path,result['id'])['verified']
        target.write_records([{'ding_userid':'after','payload':{'id':2,'userId':'after'}}],'synthetic')
        store.put_setting('post-pair-marker',{'exists':True})
        for component in result['components']:
            folder=tmp_path/'backups'/component['id']
            if component['role']=='core' and not external_core:
                restored_root=tmp_path/'restore';restored_root.mkdir();shutil.copyfile(folder/'sqlite.db',restored_root/'sqlite.db')
                with closing(KingdeeStore(restored_root/'sqlite.db')) as restored:
                    assert Resources(restored).read()==state and restored.setting('post-pair-marker') is None
            else:
                name=restored_core if component['role']=='core' else restored_target
                native=folder/('database.bak' if engine=='mssql' else 'database.sql')
                restore_db(native,name)
                restored_config=server|{'JEV_STORAGE_DATABASE':name}
                if component['role']=='core':
                    with closing(KingdeeStore(tmp_path/'also-must-not-exist.db',engine=engine,external_config=restored_config)) as restored:
                        assert Resources(restored).read()==state and restored.setting('post-pair-marker') is None
                else:
                    with closing(connect_external(restored_config)) as db,closing(db.cursor()) as cur:
                        cur.execute('SELECT COUNT(*) FROM '+quoted('DingDingAttendanceRecordTable',engine))
                        assert cur.fetchone()[0]==1
        manifest=json.loads((tmp_path/'backups'/result['id']/PAIR_FILE).read_text())
        payload=json.loads(protect_secret((tmp_path/'backups'/result['id']/manifest['configuration_file']).read_text('ascii'),decrypt=True))
        assert base64.b64decode(payload['jev.env'])==original_env
        assert base64.b64decode(payload['.auth/identity.json'])==original_identity
        assert target.status()['rows']==2 and store.setting('post-pair-marker')=={'exists':True}
        if external_core:
            # Same engine but wrong configured database must not back up the wrong core.
            drift=core_config|{'JEV_STORAGE_DATABASE':target_name}
            env.write_text('\n'.join(k+'="'+str(v)+'"' for k,v in drift.items()),encoding='utf-8')
            with pytest.raises(ValueError,match='不是同一实例'):
                create_pair(store,tmp_path,state['revision'],state['backup_policy'],reason='reject-drift')
        assert not (tmp_path/'must-not-exist.db').exists()
    finally:
        if manager:manager.close()
        if store:store.close()
        env.unlink(missing_ok=True)
        for file in server_files:file.unlink(missing_ok=True)
        with closing(connect_external(server,autocommit=True)) as db,closing(db.cursor()) as cur:
            for name in reversed(created):
                assert name in allowed_names and name.startswith('JEVPair')
                if engine=='mssql':
                    cur.execute('IF DB_ID(%s) IS NOT NULL BEGIN ALTER DATABASE '+quoted(name,engine)+' SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE '+quoted(name,engine)+'; END',(name,))
                    cur.execute('SELECT DB_ID(%s)',(name,));assert cur.fetchone()[0] is None
                else:
                    cur.execute('DROP DATABASE IF EXISTS '+quoted(name,engine))
                    cur.execute('SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME=%s',(name,));assert cur.fetchone() is None
