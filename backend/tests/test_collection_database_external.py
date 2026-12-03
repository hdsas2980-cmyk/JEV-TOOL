"""Real source -> target experiments in random throwaway databases, never business DBs."""
import json
import os
from contextlib import closing
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest

from jev_workspace.collection.contracts import TaskDefinition
from jev_workspace.collection.database_job import ProgressStore, collect_database
from jev_workspace.collection.database_preview import DatabasePreviewRequest, preview
from jev_workspace.collection.database_source import DatabaseReader, DatabaseReadError
from jev_workspace.collection.record_store import RecordStore, quoted
from jev_workspace.collection.resources import Resources
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.storage_external import connect_external


@pytest.mark.parametrize("engine", ["mssql", "mysql"])
def test_real_database_source_metadata_full_incremental_schema_drift_and_progress(tmp_path, engine, admin, monkeypatch):
    path = os.getenv("COLLECTION_TEST_TARGET_CONFIG")
    if not path:
        pytest.skip("Explicit isolated external config required")
    saved = json.loads(Path(path).read_text("utf-8"))[engine]
    database = "JEVCollectionTest" + uuid4().hex
    settings = {"JEV_STORAGE_TARGET": engine, "JEV_STORAGE_DATABASE": "master" if engine == "mssql" else "information_schema"}
    for key in ("HOST", "PORT", "USERNAME", "PASSWORD", "TLS_CA"):
        settings["JEV_STORAGE_" + key] = saved.get("JEV_COLLECTION_" + key, "")
    created = False
    principal = "JEVReaderTest" + uuid4().hex[:16]
    principal_password = "Aa!" + uuid4().hex
    principal_created = False
    core = KingdeeStore(tmp_path / "sqlite.db")
    try:
        with closing(connect_external(settings, autocommit=True)) as db, closing(db.cursor()) as cursor:
            cursor.execute("CREATE DATABASE " + quoted(database, engine) + (" CHARACTER SET utf8mb4" if engine == "mysql" else ""))
            created = True
        settings["JEV_STORAGE_DATABASE"] = database
        table = ("[dbo]." if engine == "mssql" else "") + quoted("InputFacts", engine)
        with closing(connect_external(settings)) as db, closing(db.cursor()) as cursor:
            cursor.execute("CREATE TABLE " + table + " (id BIGINT NOT NULL PRIMARY KEY, changed BIGINT NOT NULL, label VARCHAR(80) NOT NULL, amount DECIMAL(18,8) NULL, enabled BIT NULL, event_day DATE NULL, event_time " + ("DATETIME2(6)" if engine == "mssql" else "DATETIME(6)") + " NULL)")
            cursor.executemany("INSERT INTO " + table + " (id,changed,label) VALUES (%s,%s,%s)", [(i, 100, "value" + str(i)) for i in range(1, 7)])
            cursor.execute("UPDATE " + table + " SET amount=123.45678901,enabled=0,event_day='2026-12-01',event_time='2026-12-01 08:00:00.123456'")
            db.commit()
        with closing(connect_external(settings, autocommit=True)) as db, closing(db.cursor()) as cursor:
            if engine == "mssql":
                cursor.execute("CREATE LOGIN " + quoted(principal, engine) + " WITH PASSWORD='" + principal_password + "'")
                principal_created = True
                cursor.execute("CREATE USER " + quoted(principal, engine) + " FOR LOGIN " + quoted(principal, engine))
                cursor.execute("GRANT SELECT ON SCHEMA::dbo TO " + quoted(principal, engine))
            else:
                cursor.execute("CREATE USER '" + principal + "'@'localhost' IDENTIFIED BY '" + principal_password + "'")
                principal_created = True
                cursor.execute("GRANT SELECT ON " + quoted(database, engine) + ".* TO '" + principal + "'@'localhost'")
        readonly_settings = settings | {"JEV_STORAGE_USERNAME": principal, "JEV_STORAGE_PASSWORD": principal_password}
        # Prove authorization using a normal transaction, not read-only intent.
        with closing(connect_external(readonly_settings)) as db, closing(db.cursor()) as cursor:
            cursor.execute("SELECT COUNT(*) FROM " + table)
            assert cursor.fetchone()[0] == 6
            with pytest.raises(Exception) as denied:
                cursor.execute("INSERT INTO " + table + " (id,changed,label) VALUES (999,100,'must-not-write')")
            assert denied.value.args[0] in (229, 1142), type(denied.value).__name__
            db.rollback()
        profile = {"name": "isolated reader", "engine": engine, "host": saved["JEV_COLLECTION_HOST"],
                   "port": int(saved["JEV_COLLECTION_PORT"]), "database": database,
                   "username": principal, "tls_ca": saved.get("JEV_COLLECTION_TLS_CA", ""),
                   **({"tls_mode": saved.get("JEV_COLLECTION_TLS_MODE", "verify"),
                       "tls_server_name": saved.get("JEV_COLLECTION_TLS_SERVER_NAME", "")} if engine == "mssql" else {})}
        reader = DatabaseReader(profile, principal_password)
        assert reader.test()["connected"]
        assert any(item["table"].casefold() == "inputfacts" for item in reader.tables()["items"])
        metadata = reader.describe("dbo" if engine == "mssql" else database, "InputFacts")
        assert ["id"] in metadata["unique_keys"]
        schema = {"table": "OutputFacts", "columns": [{"name": "Id", "source_field": "id", "type": "integer"},
                  {"name": "Changed", "source_field": "changed", "type": "integer"}, {"name": "Label", "source_field": "label"},
                  {"name":"Amount","source_field":"amount","type":"decimal","nullable":True},
                  {"name":"Enabled","source_field":"enabled","type":"boolean","nullable":True},
                  {"name":"EventDay","source_field":"event_day","nullable":True},
                  {"name":"EventTime","source_field":"event_time","type":"timestamp","nullable":True}]}
        definition = TaskDefinition.model_validate({"name": "isolated database source", "source": {
            "kind": "database.reader", "connection_ref": "source", "namespace": metadata["namespace"],
            "table": "InputFacts", "columns": ["id", "changed", "label", "amount", "enabled", "event_day", "event_time"], "key_fields": ["id"],
            "mode": "incremental", "cursor_fields": ["changed", "id"], "batch_size": 2,
            "schema_fingerprint": metadata["fingerprint"], "acknowledge_polling_limits": True},
            "sink": {"connection_ref": "target", "table": "OutputFacts", "write_mode": "upsert", "table_schema": schema}})
        preview_resources = Resources(core)
        preview_resources.save_resource(0, "databases", "source", profile | {"password": principal_password})
        before_preview = preview_resources.read()
        from jev_workspace.collection.source_confirmation import SourceConfirmations
        confirmations = SourceConfirmations()
        confirmed = confirmations.confirm(preview_resources, definition.source, 1, acknowledged=True)
        assert confirmed["basis"] == "database_metadata" and confirmed["schema_fingerprint"] == metadata["fingerprint"]
        confirmations.verify(confirmed["source_confirmation"], preview_resources.read(), definition.source)
        preview_source = definition.source.model_dump() | {"mode": "full", "cursor_fields": []}
        observed = preview(preview_resources, DatabasePreviewRequest(expected_revision=1, source=preview_source, table_schema=schema, confirm=True))
        assert observed["record_count"] == 5 and observed["mapping_checked"]
        assert not observed["progress_changed"] and not observed["persisted"]
        assert "value1" not in json.dumps(observed)
        assert preview_resources.read() == before_preview
        with reader.connect() as readonly, closing(readonly.cursor()) as cursor:
            cursor.execute("SELECT COUNT(*) FROM " + table)
            assert cursor.fetchone()[0] == 6
        # Preview happens before target initialization and never receives a sink.
        class IsolatedStore(RecordStore):
            def connect(self, *, server=False, autocommit=False):
                assert not server
                return connect_external(settings, autocommit=autocommit)
            def _ensure_database(self):
                pass
        sink = IsolatedStore(tmp_path, saved, schema)
        sink.initialize()
        progress = ProgressStore(core)
        def collect():
            return collect_database("external-task", definition, reader, sink, progress, cancel=Event())
        first = collect()
        assert first["stored"] == 6 and first["pages"] == 3
        assert collect()["collected"] == 0
        with closing(connect_external(settings)) as db, closing(db.cursor()) as cursor:
            cursor.execute("SELECT " + ",".join(quoted(c,engine) for c in ["Amount","Enabled","EventDay","EventTime"]) + " FROM " + sink.table + " WHERE " + quoted("Id",engine) + "=1")
            amount, enabled, day, instant = cursor.fetchone()
            assert str(amount) == "123.45678901" and not enabled
            assert day == "2026-12-01" and instant == "2026-12-01T00:00:00.123456+00:00"

        with closing(connect_external(settings)) as db, closing(db.cursor()) as cursor:
            cursor.execute("UPDATE " + table + " SET changed=101,label='modified' WHERE id=1")
            cursor.execute("INSERT INTO " + table + " (id,changed,label) VALUES (7,101,'new')")
            db.commit()
        second = collect()
        assert second["updated"] == 1 and second["stored"] == 1
        with closing(connect_external(settings)) as db, closing(db.cursor()) as cursor:
            cursor.execute("SELECT COUNT(*) FROM " + table)
            assert cursor.fetchone()[0] == 7
            cursor.execute("SELECT " + quoted("Label", engine) + " FROM " + sink.table + " WHERE " + quoted("Id", engine) + "=1")
            assert cursor.fetchone()[0] == "modified"
            cursor.execute("ALTER TABLE " + table + " ADD extra_column BIGINT NULL")
            db.commit()
        with pytest.raises(DatabaseReadError, match="结构"):
            collect()
        wrong = definition.source.model_copy(update={"key_fields": ["changed"]})
        with pytest.raises(DatabaseReadError, match="唯一键"):
            reader.validate(wrong)
        # Rotate only this random SELECT-only test principal, never sa/root or business users.
        from jev_workspace.collection.credentials import Rotation
        from jev_workspace.collection.service import CollectionService
        rotated_password = "Bb!" + uuid4().hex
        with closing(connect_external(settings, autocommit=True)) as db, closing(db.cursor()) as cursor:
            if engine == "mssql":
                cursor.execute("ALTER LOGIN " + quoted(principal, engine) + " WITH PASSWORD='" + rotated_password + "'")
            else:
                cursor.execute("ALTER USER '" + principal + "'@'localhost' IDENTIFIED BY '" + rotated_password + "'")
        with pytest.raises(DatabaseReadError):
            reader.test()
        service = CollectionService(core, tmp_path)
        try:
            result = service.rotate_credential("databases", "source", Rotation(expected_revision=1,
                resource_revision=1, secret=rotated_password, secret_confirmation=rotated_password,
                reason="expired", confirm=True), "isolated-test")
            assert result["item"]["network_verified"] is False
            new_reader = service.resources.database_reader("source")
            assert new_reader.test()["connected"]
            with new_reader.connect() as readonly, closing(readonly.cursor()) as cursor:
                cursor.execute("SELECT COUNT(*) FROM " + table)
                assert cursor.fetchone()[0] == 7
            assert service.runs() == []
            assert len(service.credential_preview("databases", "source")["history"]) == 1
            assert rotated_password not in json.dumps(service.resources.list())
        finally:
            service.close()
        print("Verified read-only source discovery/incremental/upsert/schema drift:", engine)
    finally:
        core.close()
        if created:
            assert database.startswith("JEVCollectionTest") and len(database) == 49
            settings["JEV_STORAGE_DATABASE"] = "master" if engine == "mssql" else "information_schema"
            with closing(connect_external(settings, autocommit=True)) as db, closing(db.cursor()) as cursor:
                cursor.execute("DROP DATABASE " + quoted(database, engine))
                cursor.execute("SELECT DB_ID(%s)" if engine == "mssql" else "SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME=%s", (database,))
                row = cursor.fetchone()
                assert not row or row[0] is None

        if principal_created:
            settings["JEV_STORAGE_DATABASE"] = "master" if engine == "mssql" else "information_schema"
            with closing(connect_external(settings, autocommit=True)) as db, closing(db.cursor()) as cursor:
                if engine == "mssql":
                    cursor.execute("DROP LOGIN " + quoted(principal, engine))
                    cursor.execute("SELECT COUNT(*) FROM sys.server_principals WHERE name=%s", (principal,))
                else:
                    cursor.execute("DROP USER '" + principal + "'@'localhost'")
                    cursor.execute("SELECT COUNT(*) FROM mysql.user WHERE User=%s", (principal,))
                assert cursor.fetchone()[0] == 0
