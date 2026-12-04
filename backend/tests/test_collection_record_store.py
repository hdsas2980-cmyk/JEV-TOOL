"""Real temporary SQLite sink, plus explicitly enabled external-engine checks."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from jev_workspace.collection.record_store import RecordStore, quoted
from jev_workspace.collection.target_schema import TableSchema
from jev_workspace.collection_store import CollectionError
from jev_workspace.db_drivers import sqlite_connect


def schema(table="Telemetry"):
    return {"table": table, "columns": [
        {"name": "EventId", "source_field": "eventId", "type": "text", "max_length": 80},
        {"name": "Reading", "source_field": "reading", "type": "decimal"},
        {"name": "Counter", "source_field": "counter", "type": "integer"},
        {"name": "Active", "source_field": "active", "type": "boolean"},
        {"name": "ObservedAt", "source_field": "observedAt", "type": "timestamp"},
        {"name": "Remark", "source_field": "remark", "type": "text", "nullable": True, "max_length": 80},
    ]}


def event(key="a", **changes):
    return {"eventId": key, "reading": "12.34567890", "counter": 5, "active": True,
            "observedAt": "2026-12-01T08:00:00+08:00", **changes}


@pytest.fixture
def sink(tmp_path):
    return RecordStore(tmp_path, {"JEV_COLLECTION_ENGINE": "sqlite"}, schema())


@pytest.mark.parametrize("table", ["DingDingAttendanceRecordTable", "sqlite_master", "JEV_tasks", "sysobjects", "a;DROP TABLE x", "a.b", "_jev_events"])
def test_target_table_is_isolated_and_identifiers_strict(table):
    with pytest.raises(ValidationError):
        TableSchema.model_validate(schema(table))


def test_field_names_case_collisions_and_precision_rejected():
    spec = schema()
    spec["columns"].append({"name": "eventid", "source_field": "other"})
    with pytest.raises(ValidationError):
        TableSchema.model_validate(spec)
    spec = schema()
    spec["columns"][1]["max_length"] = 10
    with pytest.raises(ValidationError):
        TableSchema.model_validate(spec)


def test_preview_is_readonly_and_does_not_create_dingtalk_table(sink):
    assert "Telemetry" in sink.preview()["table_sql"]
    assert not sink.path.exists()
    with pytest.raises(CollectionError, match="初始化"):
        sink.ready()
    sink.initialize()
    assert sink.ready()
    with closing(sink.connect()) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert tables == {"Telemetry"}


def test_typed_roundtrip_and_stable_key_content_conflict(sink):
    sink.initialize()
    assert sink.write_events("source-a", "topic", [event()], ["eventId"]) == {"inserted": 1, "duplicates": 0}
    assert sink.write_events("source-a", "topic", [event()], ["eventId"]) == {"inserted": 0, "duplicates": 1}
    with pytest.raises(CollectionError, match="不同内容"):
        sink.write_events("source-a", "topic", [event(reading="1")], ["eventId"])
    with closing(sink.connect()) as db:
        row = db.execute('SELECT "Reading","Counter","Active","ObservedAt","Remark" FROM "Telemetry"').fetchone()
    assert row == ("12.34567890", 5, 1, "2026-12-01T00:00:00.000000+00:00", None)


@pytest.mark.parametrize("patch", [{"reading": "1.000000001"}, {"reading": "1e20"}, {"reading": "NaN"},
    {"counter": True}, {"counter": 2**63}, {"active": "true"}, {"observedAt": "2026-12-01"},
    {"eventId": "x" * 81}, {"eventId": 1.5}, {"reading": None}, {"remark": "😀" * 41}])
def test_no_silent_type_coercion_truncation_or_rounding(sink, patch):
    sink.initialize()
    with pytest.raises(CollectionError):
        sink.write_events("source", "topic", [event(**patch)], ["eventId"])
    with closing(sink.connect()) as db:
        assert db.execute('SELECT COUNT(*) FROM "Telemetry"').fetchone()[0] == 0


def test_conflict_rolls_back_prior_rows_in_same_batch(sink):
    sink.initialize()
    sink.write_events("s", "t", [event("old")], ["eventId"])
    with pytest.raises(CollectionError):
        sink.write_events("s", "t", [event("new"), event("old", reading="20")], ["eventId"])
    with closing(sink.connect()) as db:
        assert db.execute('SELECT "EventId" FROM "Telemetry"').fetchall() == [("old",)]


def test_source_namespace_and_topic_are_part_of_event_identity(sink):
    sink.initialize()
    for namespace, topic in [("a", "one"), ("a", "two"), ("b", "one")]:
        assert sink.write_events(namespace, topic, [event()], ["eventId"])["inserted"] == 1


def test_existing_schema_is_never_changed_or_adopted(sink):
    with closing(sqlite_connect(sink.path)) as db:
        db.execute('CREATE TABLE "Telemetry" (Original TEXT)')
        db.execute('INSERT INTO "Telemetry" VALUES ("preserve")')
        db.commit()
    with pytest.raises(CollectionError):
        sink.initialize()
    with closing(sink.connect()) as db:
        assert db.execute('SELECT * FROM "Telemetry"').fetchall() == [("preserve",)]


def test_schema_mapping_change_cannot_silently_reuse_old_event_key(sink):
    sink.initialize()
    row = event(other="a")
    sink.write_events("s", "t", [row], ["eventId"])
    changed = schema()
    changed["columns"][0]["source_field"] = "other"
    another = RecordStore(sink.root, sink.saved, changed)
    with pytest.raises(CollectionError, match="不同内容"):
        another.write_events("s", "t", [row], ["eventId"])


def test_concurrent_duplicate_batches_commit_only_one_row(sink):
    sink.initialize()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: sink.write_events("s", "t", [event()], ["eventId"]), range(12)))
    assert sum(r["inserted"] for r in results) == 1
    assert sum(r["duplicates"] for r in results) == 11


@pytest.mark.parametrize("engine", ["mssql", "mysql"])
def test_real_external_target_roundtrip_atomicity_and_schema_preservation(tmp_path, engine):
    config_path = os.getenv("COLLECTION_TEST_TARGET_CONFIG")
    if not config_path:
        pytest.skip("Explicit synthetic external-target config is required; never read production jev.env")
    config = json.loads(Path(config_path).read_text("utf-8"))[engine]
    database = "JEVCollectionTest" + uuid4().hex
    from jev_workspace.storage_external import connect_external

    class IsolatedStore(RecordStore):
        def connect(self, *, server=False, autocommit=False):
            settings = dict(self.config)
            settings["JEV_STORAGE_DATABASE"] = ("master" if engine == "mssql" else "information_schema") if server else database
            return connect_external(settings, autocommit=autocommit)

        def _ensure_database(self):
            # Test-created database only; never create or initialize the user's JEV_SC.
            pass

    name = "CollectionTest" + uuid4().hex
    store = IsolatedStore(tmp_path, config, schema(name))
    created = False
    try:
        with closing(store.connect(server=True, autocommit=True)) as db, closing(db.cursor()) as cursor:
            cursor.execute("SELECT CAST(SERVERPROPERTY('ProductVersion') AS VARCHAR(100))" if engine == "mssql" else "SELECT VERSION()")
            version = cursor.fetchone()[0]
            cursor.execute("CREATE DATABASE " + quoted(database, engine) + (" CHARACTER SET utf8mb4" if engine == "mysql" else ""))
            created = True
        store.initialize()
        assert store.ready()
        assert store.write_events("test-source", "topic", [event()], ["eventId"])["inserted"] == 1
        assert store.write_events("test-source", "topic", [event()], ["eventId"])["duplicates"] == 1
        with pytest.raises(CollectionError, match="不同内容"):
            store.write_events("test-source", "topic", [event("new"), event(reading="3")], ["eventId"])
        with closing(store.connect()) as db, closing(db.cursor()) as cursor:
            cursor.execute("SELECT " + ",".join(quoted(k, engine) for k in ["Reading", "Active"]) + " FROM " + store.table)
            rows = cursor.fetchall()
            assert len(rows) == 1 and Decimal(str(rows[0][0])) == Decimal("12.34567890") and rows[0][1] == 1
        changed = schema(name)
        changed["columns"][0]["max_length"] = 40
        with pytest.raises(CollectionError):
            IsolatedStore(tmp_path, config, changed).initialize()
        print("Verified external collection target", engine, version)
    finally:
        if created:
            assert database.startswith("JEVCollectionTest") and len(database) == 49
            with closing(store.connect(server=True, autocommit=True)) as db, closing(db.cursor()) as cursor:
                cursor.execute("DROP DATABASE " + quoted(database, engine))
                cursor.execute("SELECT DB_ID(%s)" if engine == "mssql" else "SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME=%s", (database,))
                row = cursor.fetchone()
                assert not row or row[0] is None


def test_generic_ddl_api_requires_revision_confirmation_and_preserves_dingtalk(admin):
    profile = {"expected_revision": 0, "definition": {"name": "本地测试", "engine": "sqlite"}}
    assert admin.put("/v1/collection/targets/item?identifier=local", json=profile).status_code == 200
    body = {"expected_revision": 1, "table_schema": schema()}
    root = admin.app.state.settings.root
    existed = (root / "JEV_SC.db").exists()
    before = (root / "JEV_SC.db").read_bytes() if existed else None
    preview = admin.post("/v1/collection/targets/table/preview?identifier=local", json=body)
    assert preview.status_code == 200, preview.text
    assert ((root / "JEV_SC.db").read_bytes() if (root / "JEV_SC.db").exists() else None) == before
    assert admin.post("/v1/collection/targets/table/initialize?identifier=local", json=body).status_code == 422
    body["confirm"] = True
    response = admin.post("/v1/collection/targets/table/initialize?identifier=local", json=body)
    assert response.status_code == 200, response.text
    assert not response.json()["legacy_target_changed"]
    with closing(sqlite_connect(root / "JEV_SC.db")) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='Telemetry'").fetchall() == [("Telemetry",)]
    body["expected_revision"] = 0
    assert admin.post("/v1/collection/targets/table/initialize?identifier=local", json=body).status_code == 409
    body["expected_revision"] = 1
    body["table_schema"]["table"] = "DingDingAttendanceRecordTable"
    assert admin.post("/v1/collection/targets/table/initialize?identifier=local", json=body).status_code == 422
    admin.headers.pop("X-JEV-CSRF")
    assert admin.post("/v1/collection/targets/table/initialize?identifier=local", json=body).status_code == 403
