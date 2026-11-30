"""Disposable local-server acceptance; never writes to an existing database."""
from __future__ import annotations
import json
import os
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import jev_workspace.collection_store as module
from jev_workspace.collection_store import CollectionStore


def run(engine, password):
    database = "JEV_SC_Acceptance_" + datetime.now().strftime("%Y%m%d%H%M%S")
    assert database.startswith("JEV_SC_Acceptance_") and database.replace("_", "").isalnum()
    original = module.DATABASE
    module.DATABASE = database
    saved={"JEV_COLLECTION_ENGINE":engine,"JEV_COLLECTION_HOST":"127.0.0.1",
           "JEV_COLLECTION_PORT":"14333" if engine=="mssql" else "3306",
           "JEV_COLLECTION_USERNAME":"sa" if engine=="mssql" else "root",
           "JEV_COLLECTION_PASSWORD":password,
           "JEV_COLLECTION_TLS_CA":os.environ.get("JEV_MYSQL_CA",r"D:\mysql\JEV-MySQL80\tls\ca.pem")}
    created=False
    try:
        with TemporaryDirectory(prefix="jev-collection-acceptance-") as directory:
            store=CollectionStore(Path(directory),saved)
            with closing(store.connect(server=True,autocommit=True)) as db,closing(db.cursor()) as cursor:
                if engine=="mssql":
                    cursor.execute("SELECT DB_ID(%s)",(database,));exists=cursor.fetchone()[0] is not None
                else:
                    cursor.execute("SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME=%s",(database,));exists=cursor.fetchone() is not None
                if exists:raise RuntimeError("Disposable acceptance database already exists; refusing to use or remove it")
            assert store.test()["connected"]
            state=store.initialize();created=True
            assert state["ready"] and state["rows"]==0
            assert store.initialize()["ready"]
            raw={"id":100,"recordId":11,"userId":"synthetic-user","groupId":1,"planId":2,
                 "workDate":1795968000000,"userCheckTime":1796000000000,"baseCheckTime":1796000000000,
                 "checkType":"OnDuty","sourceType":"ATM","timeResult":"Normal","locationResult":"Normal",
                 "futureField":{"preserved":"合成验收"}}
            assert store.write_records([{"payload":raw}],"acceptance") == 1
            assert store.write_records([{"payload":raw|{"timeResult":"Late"}}],"acceptance") == 1
            assert store.status()["rows"]==1
            with closing(store.connect()) as db,closing(db.cursor()) as cursor:
                q=lambda name: module.quote(name,engine)
                cursor.execute("SELECT "+",".join(q(n) for n in ["userCheckTime","timeResult","payloadJson"])+" FROM "+module.table_name(engine))
                row=cursor.fetchone()
                assert row[0]==1796000000000 and row[1]=="Late" and json.loads(row[2])["futureField"]["preserved"]=="合成验收"
            return {"engine":engine,"database":database,"checks":6,"connected":True,"initialize_idempotent":True,"write_idempotent":True,"milliseconds_exact":True,"raw_json_preserved":True,"existing_databases_untouched":True,"cleanup":"confirmed_after_run"}
    finally:
        if created:
            with closing(store.connect(server=True,autocommit=True)) as db,closing(db.cursor()) as cursor:
                if engine=="mssql":
                    cursor.execute("ALTER DATABASE "+module.quote(database,engine)+" SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
                cursor.execute("DROP DATABASE "+module.quote(database,engine))
                if engine=="mssql":
                    cursor.execute("SELECT DB_ID(%s)",(database,));assert cursor.fetchone()[0] is None
                else:
                    cursor.execute("SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME=%s",(database,));assert cursor.fetchone() is None
        module.DATABASE=original

if __name__=="__main__":
    password=os.environ["JEV_ACCEPTANCE_PASSWORD"]
    report={engine:run(engine,password) for engine in ("mssql","mysql")}
    output=Path("backend/artifacts/jwt-collection-20261130/external-collection.json")
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False))
