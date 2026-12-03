"""Real multi-setting maintenance transactions in disposable test databases only."""
import json
import os
from contextlib import closing
from pathlib import Path
from uuid import uuid4
import pytest
from jev_workspace.collection.mqtt_retirement import MqttRetirement, KEY, SESSIONS_KEY, PREFIX
from jev_workspace.collection.record_store import quoted
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.storage_external import connect_external, create_target_schema
from test_collection_mqtt_retirement import fixture_state


@pytest.mark.parametrize("engine", ["mssql", "mysql"])
def test_external_retirement_archive_rollback_and_restart(tmp_path, monkeypatch, engine):
    path = os.getenv("COLLECTION_TEST_TARGET_CONFIG")
    if not path: pytest.skip("Explicit isolated external configuration required")
    saved = json.loads(Path(path).read_text("utf-8"))[engine]
    server = {"JEV_STORAGE_TARGET":engine, "JEV_STORAGE_DATABASE":"master" if engine=="mssql" else "information_schema"}
    for key in ("HOST", "PORT", "USERNAME", "PASSWORD", "TLS_CA", "TLS_MODE", "TLS_SERVER_NAME"):
        if "JEV_COLLECTION_"+key in saved: server["JEV_STORAGE_"+key] = saved["JEV_COLLECTION_"+key]
    name = "JEVRetirementTest" + uuid4().hex
    target = server | {"JEV_STORAGE_DATABASE":name}
    created = False
    try:
        with closing(connect_external(server, autocommit=True)) as db, closing(db.cursor()) as cur:
            cur.execute("CREATE DATABASE "+quoted(name,engine)+(" CHARACTER SET utf8mb4" if engine=="mysql" else ""))
            created = True
        with closing(connect_external(target)) as db: assert create_target_schema(db,engine)["contract_ok"]
        with closing(KingdeeStore(tmp_path/"must-not-create.db",engine=engine,external_config=target)) as store:
            before = fixture_state(store)
            retirement = MqttRetirement(store)
            original = retirement.snapshot()
            store.put_setting(PREFIX+"collision", {"existing":True})
            with monkeypatch.context() as patch:
                patch.setattr("jev_workspace.collection.mqtt_retirement.uuid4",lambda:type("ID",(),{"hex":"collision"})())
                with pytest.raises(Exception): retirement.apply(retirement.preview()["fingerprint"],confirm=True,actor="admin")
            assert retirement.snapshot()==original
            assert store.setting(PREFIX+"collision")=={"existing":True}
            with pytest.raises(ValueError):
                store.compare_and_archive_settings(original | {SESSIONS_KEY:None}, original, PREFIX+"late", {})
            assert store.setting(PREFIX+"late") is None
            assert retirement.snapshot()==original
            result=retirement.apply(retirement.preview()["fingerprint"],confirm=True,actor="admin")
            assert store.setting(KEY)["tasks"]=={"keep":before["tasks"]["keep"]}
            assert store.setting(SESSIONS_KEY) is None
            assert not retirement.preview()["has_retired_data"]
            archive = store.setting(PREFIX+result["archive_id"])
            assert archive is not None
        with closing(KingdeeStore(tmp_path/"must-not-create.db",engine=engine,external_config=target)) as store:
            assert store.setting(PREFIX+result["archive_id"])==archive
            assert not MqttRetirement(store).preview()["has_retired_data"]
        assert not (tmp_path/"must-not-create.db").exists()
    finally:
        if created:
            assert name.startswith("JEVRetirementTest") and len(name)==49
            with closing(connect_external(server,autocommit=True)) as db, closing(db.cursor()) as cur:
                cur.execute("DROP DATABASE "+quoted(name,engine))
                cur.execute("SELECT name FROM sys.databases WHERE name=%s" if engine=="mssql" else
                    "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s",(name,))
                assert cur.fetchone() is None


@pytest.mark.parametrize("engine", ["mssql", "mysql"])
def test_external_web_target_backup_uses_selected_database(tmp_path,engine):
    from jev_workspace.collection.resources import Resources
    from jev_workspace.collection.backups import create, preview
    from jev_workspace import data_management
    path=os.getenv("COLLECTION_TEST_TARGET_CONFIG")
    if not path: pytest.skip("Explicit isolated external configuration required")
    saved=json.loads(Path(path).read_text("utf-8"))[engine]
    name="JEVTargetBackupTest"+uuid4().hex
    server={"JEV_STORAGE_TARGET":engine,"JEV_STORAGE_DATABASE":"master" if engine=="mssql" else "information_schema"}
    for key in ("HOST","PORT","USERNAME","PASSWORD","TLS_CA","TLS_MODE","TLS_SERVER_NAME"):
        if "JEV_COLLECTION_"+key in saved: server["JEV_STORAGE_"+key]=saved["JEV_COLLECTION_"+key]
    profile={"name":"isolated target","engine":engine,"database":name}
    for key in ("host","port","username","password","tls_ca","tls_mode","tls_server_name"):
        value=saved.get("JEV_COLLECTION_"+key.upper())
        if value is not None: profile[key]=int(value) if key=="port" else value
    mysql=Path(os.getenv("COLLECTION_TEST_MYSQL_BIN","D:/mysql/MySQLServer8.0/mysql-8.0.44-winx64/bin"))
    (tmp_path/"jev.env").write_text('JEV_STORAGE_BACKUP_TOOL="'+str(mysql/"mysqldump.exe")+'"',encoding="utf-8")
    created=False
    try:
        with closing(connect_external(server,autocommit=True)) as db, closing(db.cursor()) as cur:
            cur.execute("CREATE DATABASE "+quoted(name,engine)+(" CHARACTER SET utf8mb4" if engine=="mysql" else ""))
            created=True
        with closing(KingdeeStore(tmp_path/"sqlite.db")) as store:
            resources=Resources(store)
            resources.save_resource(0,"targets","isolated",profile)
            target=resources.target_store(tmp_path,"isolated")
            target.initialize()
            target.write_records([{"ding_userid":"test","payload":{"id":1,"userId":"test"}}],"synthetic")
            assert preview(resources,"isolated")["database"]==name
            result=create(store,tmp_path,"isolated",1,confirm=True)
            assert result["verified"] and result["database"]==name and not result["core_included"]
            manifest=json.loads((tmp_path/"backups"/result["id"]/"manifest.json").read_text("utf-8"))
            assert manifest["database"]==name and manifest["format"]=="jev-backup-v2-external"
            assert data_management.verify_backup(tmp_path,result["id"])["verified"]
            assert target.status()["rows"]==1
    finally:
        if created:
            assert name.startswith("JEVTargetBackupTest") and len(name)==51
            with closing(connect_external(server,autocommit=True)) as db, closing(db.cursor()) as cur:
                cur.execute("DROP DATABASE "+quoted(name,engine))
                cur.execute("SELECT name FROM sys.databases WHERE name=%s" if engine=="mssql" else
                    "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s",(name,))
                assert cur.fetchone() is None
