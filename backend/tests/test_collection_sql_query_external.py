"""Read-only real SQL queries against random source + target databases only."""
import json
import os
from contextlib import closing
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest

from jev_workspace.collection.contracts import (
    DatabaseSource,
    SourceQuery,
    TaskDefinition,
)
from jev_workspace.collection.database_job import ProgressStore, collect_database
from jev_workspace.collection.database_source import DatabaseReader, DatabaseReadError
from jev_workspace.collection.record_store import RecordStore, quoted
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.storage_external import connect_external


@pytest.mark.parametrize("engine", ["mssql", "mysql"])
def test_native_query_join_cte_typed_fields_and_persisted_incremental_upsert(tmp_path, engine):
    path = os.getenv("COLLECTION_TEST_TARGET_CONFIG")
    if not path:
        pytest.skip("Explicit isolated external configuration required")
    saved = json.loads(Path(path).read_text("utf-8"))[engine]
    server = {"JEV_STORAGE_TARGET": engine, "JEV_STORAGE_DATABASE": "master" if engine=="mssql" else "information_schema"}
    for key in ("HOST", "PORT", "USERNAME", "PASSWORD", "TLS_CA", "TLS_MODE", "TLS_SERVER_NAME"):
        if "JEV_COLLECTION_"+key in saved:
            server["JEV_STORAGE_"+key] = saved["JEV_COLLECTION_"+key]
    source_name="JEVSqlQuerySource"+uuid4().hex
    target_name="JEVSqlQueryTarget"+uuid4().hex
    names=[];principal="JEVSqlReader"+uuid4().hex[:16];principal_created=False;password="Aa!"+uuid4().hex
    core=KingdeeStore(tmp_path/"core.db")
    source_config=server|{"JEV_STORAGE_DATABASE":source_name}
    try:
        with closing(connect_external(server,autocommit=True)) as db,closing(db.cursor()) as cur:
            for name in (source_name,target_name):
                cur.execute("CREATE DATABASE "+quoted(name,engine)+(" CHARACTER SET utf8mb4" if engine=="mysql" else ""))
                names.append(name)
        with closing(connect_external(source_config)) as db,closing(db.cursor()) as cur:
            cur.execute("CREATE TABLE Facts(id BIGINT NOT NULL PRIMARY KEY, group_id BIGINT NOT NULL, changed BIGINT NOT NULL, amount DECIMAL(20,8) NOT NULL)")
            cur.execute("CREATE TABLE LookupGroups(id BIGINT NOT NULL PRIMARY KEY, label VARCHAR(80) NOT NULL)")
            cur.execute("INSERT INTO LookupGroups VALUES(1,'first'),(2,'second')")
            cur.execute("INSERT INTO Facts VALUES(1,1,100,123.45678901),(2,2,100,2),(3,1,101,3),(4,2,102,4)")
            db.commit()
        with closing(connect_external(source_config,autocommit=True)) as db,closing(db.cursor()) as cur:
            if engine=="mssql":
                cur.execute("CREATE LOGIN "+quoted(principal,engine)+" WITH PASSWORD='"+password+"'")
                principal_created=True
                cur.execute("CREATE USER "+quoted(principal,engine)+" FOR LOGIN "+quoted(principal,engine))
                cur.execute("GRANT SELECT ON SCHEMA::dbo TO "+quoted(principal,engine))
            else:
                cur.execute("CREATE USER '"+principal+"'@'localhost' IDENTIFIED BY '"+password+"'")
                principal_created=True
                cur.execute("GRANT SELECT ON "+quoted(source_name,engine)+".* TO '"+principal+"'@'localhost'")
        readonly=source_config|{"JEV_STORAGE_USERNAME":principal,"JEV_STORAGE_PASSWORD":password}
        with closing(connect_external(readonly)) as db,closing(db.cursor()) as cur:
            with pytest.raises(Exception) as denied:
                cur.execute("DELETE FROM Facts WHERE id=1")
            assert denied.value.args[0] in (229,1142)
            db.rollback()
        profile={"name":"query","engine":engine,"host":saved["JEV_COLLECTION_HOST"],"port":int(saved["JEV_COLLECTION_PORT"]),
                 "database":source_name,"username":principal,"tls_ca":saved["JEV_COLLECTION_TLS_CA"]}
        if engine=="mssql":
            profile.update(tls_mode=saved.get("JEV_COLLECTION_TLS_MODE","verify"),tls_server_name=saved.get("JEV_COLLECTION_TLS_SERVER_NAME",""))
        reader=DatabaseReader(profile,password)
        query=SourceQuery.model_validate({"sql":"WITH picked AS (SELECT id,group_id,changed,amount FROM Facts WHERE id>=:minimum) SELECT p.id,g.label,p.changed,p.amount FROM picked p JOIN LookupGroups g ON p.group_id=g.id",
            "parameters":[{"name":"minimum","type":"integer","value":"1"}],
            "result_columns":[{"name":"id","type":"integer"},{"name":"label","type":"text","max_length":80},{"name":"changed","type":"integer"},{"name":"amount","type":"decimal"}]})
        metadata=reader.describe_query(query)
        source=DatabaseSource(connection_ref="source",query=query,columns=["id","label","changed","amount"],key_fields=["id"],
            mode="incremental",cursor_fields=["changed","id"],acknowledge_polling_limits=True,batch_size=2,schema_fingerprint=metadata["fingerprint"])
        assert reader.validate(source)
        assert str(reader.read_page(source)[0]["amount"])=="123.45678901"
        task=TaskDefinition(name="native SQL",source=source,sink={"connection_ref":"target","table":"QueryRows","write_mode":"upsert","table_schema":{"table":"QueryRows","columns":[
            {"name":"Id","source_field":"id","type":"integer","unique_key":True},
            {"name":"Label","source_field":"label","type":"text","max_length":80},
            {"name":"Amount","source_field":"amount","type":"decimal"}]}})
        sink=RecordStore(tmp_path,saved|{"JEV_COLLECTION_DATABASE":target_name},task.sink.table_schema)
        sink.initialize()
        progress=ProgressStore(core)
        result=collect_database("query",task,reader,sink,progress,cancel=Event())
        assert result["stored"]==4 and result["pages"]==2
        with closing(connect_external(source_config)) as db,closing(db.cursor()) as cur:
            cur.execute("UPDATE Facts SET changed=103,group_id=2 WHERE id=1")
            cur.execute("INSERT INTO Facts VALUES(5,1,103,5)");db.commit()
        result=collect_database("query",task,reader,sink,ProgressStore(core),cancel=Event())
        assert result["updated"]==1 and result["stored"]==1
        with closing(sink.connect()) as db,closing(db.cursor()) as cur:
            cur.execute("SELECT "+quoted("Label",engine)+" FROM "+sink.table+" WHERE "+quoted("Id",engine)+"=1")
            assert cur.fetchone()[0]=="second"
        duplicate=query.model_copy(update={"sql":"SELECT f.id,g.label,f.changed,f.amount FROM Facts f CROSS JOIN LookupGroups g WHERE f.id>=:minimum"})
        changed=source.model_copy(update={"query":duplicate,"schema_fingerprint":reader.describe_query(duplicate)["fingerprint"]})
        with pytest.raises(DatabaseReadError,match="重复或为空"):
            reader.validate(changed)
        if engine=="mssql":
            too_precise=SourceQuery(sql="SELECT CAST('2026-12-03T00:00:00.1234567' AS DATETIME2(7)) AS stamp")
            with pytest.raises(DatabaseReadError,match="无损"):
                reader.describe_query(too_precise)
        with closing(connect_external(source_config)) as db,closing(db.cursor()) as cur:
            cur.execute("ALTER TABLE LookupGroups ADD added BIGINT NULL");db.commit()
        with pytest.raises(DatabaseReadError,match="已变化"):
            reader.validate(source)
    finally:
        core.close()
        for name in reversed(names):
            assert name in {source_name,target_name} and name.startswith("JEVSqlQuery")
            with closing(connect_external(server,autocommit=True)) as db,closing(db.cursor()) as cur:
                cur.execute("DROP DATABASE "+quoted(name,engine))
                cur.execute("SELECT name FROM sys.databases WHERE name=%s" if engine=="mssql" else "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s",(name,))
                assert cur.fetchone() is None
        if principal_created:
            with closing(connect_external(server,autocommit=True)) as db,closing(db.cursor()) as cur:
                cur.execute("DROP LOGIN "+quoted(principal,engine) if engine=="mssql" else "DROP USER '"+principal+"'@'localhost'")
                cur.execute("SELECT COUNT(*) FROM sys.server_principals WHERE name=%s" if engine=="mssql" else "SELECT COUNT(*) FROM mysql.user WHERE User=%s",(principal,))
                assert cur.fetchone()[0]==0
