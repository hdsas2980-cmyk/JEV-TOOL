import json
import re
import sqlite3
from pathlib import Path

import pytest

from jev_workspace.cli import main as cli_main
from jev_workspace.core.attendance.storage import AttendanceStore
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.desktop_control import dispatch
from jev_workspace.gateway.storage import GatewayStore
from jev_workspace.storage_portability import (
    TABLES,
    inspect_source,
    migration_preflight,
    portability_summary,
)


def outbox_values(identity: str, created_at: str) -> dict:
    return {
        "outbox_id": identity,
        "dedupe_key": "dedupe-" + identity,
        "request_id": "request-" + identity,
        "source_system": "nx-task:portable",
        "document_type": "test",
        "form_id": "TEST_FORM",
        "source_document_id": "record-1",
        "source_record_id": "record-1",
        "source_document_no": "record-1",
        "source_version": "1",
        "mapping_version": "1",
        "payload_json": json.dumps({"id": identity}),
        "payload_sha256": "hash-" + identity,
        "status": "pending",
        "workflow_target": "save",
        "attempt_count": 0,
        "next_retry_at": None,
        "kingdee_fid": None,
        "kingdee_bill_no": None,
        "kingdee_save_status": None,
        "kingdee_submit_status": None,
        "kingdee_audit_status": None,
        "kingdee_push_status": None,
        "kingdee_source_fid": None,
        "kingdee_source_entry_id": None,
        "kingdee_downstream_status": None,
        "kingdee_voucher_status": None,
        "response_json": "{}",
        "error_code": None,
        "error_message": None,
        "created_at": created_at,
        "updated_at": created_at,
        "finished_at": None,
    }


def unified_fixture(tmp_path):
    core = tmp_path / "sqlite.db"
    cache = tmp_path / "cache.db"
    kingdee = KingdeeStore(core)
    attendance = AttendanceStore(cache, job_path=core)
    GatewayStore(core)
    attendance.close()
    kingdee.close()
    with sqlite3.connect(core) as db:
        db.execute("CREATE TABLE _jev_storage_layout(id INTEGER PRIMARY KEY,version INTEGER NOT NULL)")
        db.execute("INSERT INTO _jev_storage_layout VALUES(1,1)")
    return core, cache


def test_contract_covers_all_fourteen_tables_and_current_sqlite_layout(tmp_path):
    unified_fixture(tmp_path)
    report = inspect_source(tmp_path, "unified")
    assert len(TABLES) == 14
    assert portability_summary()["core_tables"] == 11
    assert portability_summary()["cache_tables"] == 0
    assert report["contract_ok"] is True
    assert report["found_tables"] == report["expected_tables"] == 14


def test_preflight_reports_runtime_adapters_and_keeps_migration_explicit(tmp_path):
    unified_fixture(tmp_path)
    saved = {
        "JEV_STORAGE_TARGET": "mysql",
        "JEV_STORAGE_HOST": "127.0.0.1",
        "JEV_STORAGE_DATABASE": "jev_empty_acceptance",
        "JEV_STORAGE_USERNAME": "jev_acceptance",
    }
    report = migration_preflight(tmp_path, saved, "unified")
    assert report["ready_for_contract_export"] is True
    assert report["ready_for_external_migration"] is True
    assert report["external_switch_available"] is True
    assert report["runtime_route"]["selected_engine"] == "mysql"
    assert report["runtime_route"]["fallback_engine"] is None
    assert report["runtime_route"]["missing_repositories"] == []
    codes = {row["code"] for row in report["blockers"]}
    assert "explicit-order-keys" not in codes
    assert not codes
    assert portability_summary()["explicit_order_blockers"] == []
    assert portability_summary()["runtime_route"]["selected_engine"] == "mssql"
    assert portability_summary()["sqlite_repository_adapters"] == [
        "gateway", "kingdee"
    ]
    assert set(portability_summary()["repository_plans_available"]) == {
        "gateway", "kingdee"
    }
    assert report["schema_plan"]["engine"] == "mysql"
    assert report["schema_plan"]["table_count"] == 14
    assert report["schema_plan"]["column_count"] == 128
    assert "statements" not in report["schema_plan"]
    assert report["schema_plan"]["execution_allowed"] is False
    assert report["migration_plan"]["source_tables"] == 14
    assert report["migration_plan"]["missing_source_counts"] == []
    assert report["migration_plan"]["ready_for_execution"] is False
    assert report["migration_plan"]["external_switch_available"] is False


def test_legacy_gateway_objects_gain_stable_sequence_and_updates_preserve_it(tmp_path):
    path = tmp_path / "gateway.db"
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE gateway_objects(kind TEXT NOT NULL,id TEXT NOT NULL,payload TEXT NOT NULL,"
            "PRIMARY KEY(kind,id))"
        )
        db.execute("INSERT INTO gateway_objects VALUES ('sources','first','{\"name\":\"first\"}')")
        db.execute("INSERT INTO gateway_objects VALUES ('sources','second','{\"name\":\"second\"}')")
    store = GatewayStore(path)
    assert [row["name"] for row in store.list("sources")] == ["second", "first"]
    with sqlite3.connect(path) as db:
        before = db.execute(
            "SELECT sequence FROM gateway_objects WHERE kind='sources' AND id='first'"
        ).fetchone()[0]
    updated = store.save("sources", {"name": "updated"}, "first", expected_version=1)
    assert updated["version"] == 1
    with sqlite3.connect(path) as db:
        after = db.execute(
            "SELECT sequence FROM gateway_objects WHERE kind='sources' AND id='first'"
        ).fetchone()[0]
    assert before == after == 1
    created = store.save("sources", {"name": "temporary"})
    with sqlite3.connect(path) as db:
        deleted_sequence = db.execute(
            "SELECT sequence FROM gateway_objects WHERE kind='sources' AND id=?",
            (created["id"],),
        ).fetchone()[0]
    store.delete("sources", created["id"], created["version"])
    replacement = store.save("sources", {"name": "replacement"})
    with sqlite3.connect(path) as db:
        replacement_sequence = db.execute(
            "SELECT sequence FROM gateway_objects WHERE kind='sources' AND id=?",
            (replacement["id"],),
        ).fetchone()[0]
    assert replacement_sequence == deleted_sequence + 1


def test_legacy_kingdee_tables_backfill_sequence_and_keep_tie_order(tmp_path):
    path = tmp_path / "legacy.db"
    same_time = "2026-11-26T12:00:00+00:00"
    def seed_evidence(store, identity):
        audit = dict(evidence_id=identity, task_id="portable", task_version=1,
                     kind="command_release", title=identity, detail=identity, status="verified",
                     source_record_id=None, command_id=None, supersedes_id=None,
                     created_at=same_time, author="test", snapshot_json="{}")
        with store._connection:
            sequence = store._next_sequence(store._connection, "integration_test_evidence")
            statement = store.dml.insert_evidence(audit, sequence)
            store._connection.execute(statement.sql, statement.params)

    store = KingdeeStore(path)
    store.create(outbox_values("outbox-1", same_time))
    store.create(outbox_values("outbox-2", same_time))
    for identity in ("run-1", "run-2"):
        store.put_integration_run({
            "run_id": identity,
            "config_id": "portable",
            "started_at": same_time,
        })
    for identity in ("evidence-1", "evidence-2"):
        seed_evidence(store, identity)
    store.close()
    with sqlite3.connect(path) as db:
        db.execute("DROP INDEX idx_kingdee_outbox_task_created")
        for table in ("kingdee_outbox", "integration_runs", "integration_test_evidence"):
            db.execute(f"DROP INDEX {table}_sequence")
            db.execute(f"ALTER TABLE {table} DROP COLUMN sequence")
        db.execute("DROP TABLE _jev_sequence_counters")
    migrated = KingdeeStore(path)
    try:
        assert [row["sequence"] for row in migrated._connection.execute(
            "SELECT sequence FROM kingdee_outbox ORDER BY rowid"
        )] == [1, 2]
        assert [row["outbox_id"] for row in migrated.source_history(
            "nx-task:portable", "test", "record-1"
        )] == ["outbox-2", "outbox-1"]
        assert [row["run_id"] for row in migrated.integration_runs("portable")] == ["run-2", "run-1"]
        assert [row[0] for row in migrated._connection.execute(
            "SELECT evidence_id FROM integration_test_evidence ORDER BY created_at DESC, sequence DESC"
        )] == [
            "evidence-2", "evidence-1"
        ]
        with migrated._connection:
            migrated._connection.execute("DELETE FROM kingdee_outbox WHERE outbox_id='outbox-2'")
            migrated._connection.execute("DELETE FROM integration_test_evidence WHERE evidence_id='evidence-2'")
        migrated.create(outbox_values("outbox-3", same_time))
        seed_evidence(migrated, "evidence-3")
        assert migrated._connection.execute(
            "SELECT sequence FROM kingdee_outbox WHERE outbox_id='outbox-3'"
        ).fetchone()[0] == 3
        assert migrated._connection.execute(
            "SELECT sequence FROM integration_test_evidence WHERE evidence_id='evidence-3'"
        ).fetchone()[0] == 3
    finally:
        migrated.close()


def test_business_queries_no_longer_sort_by_sqlite_rowid():
    root = Path(__file__).parents[1] / "src" / "jev_workspace"
    paths = (
        root / "core" / "kingdee" / "storage.py",
        root / "core" / "integrations" / "readonly_tasks.py",
        root / "gateway" / "storage.py",
        root / "management.py",
    )
    for path in paths:
        assert re.search(r"ORDER BY[^\n]*rowid", path.read_text(encoding="utf-8"), re.IGNORECASE) is None


def test_unknown_table_blocks_contract_export(tmp_path):
    core, _ = unified_fixture(tmp_path)
    with sqlite3.connect(core) as db:
        db.execute("CREATE TABLE unexpected_business_data(id INTEGER PRIMARY KEY)")
    report = inspect_source(tmp_path, "unified")
    assert report["contract_ok"] is False
    core_report = next(row for row in report["databases"] if row["database"] == "core")
    assert core_report["extra_tables"] == ["unexpected_business_data"]


def test_incomplete_target_config_is_reported_without_values(tmp_path):
    unified_fixture(tmp_path)
    report = migration_preflight(tmp_path, {"JEV_STORAGE_TARGET": "mssql"}, "unified")
    assert report["missing_target_config"] == [
        "JEV_STORAGE_HOST", "JEV_STORAGE_DATABASE", "JEV_STORAGE_USERNAME"
    ]
    assert "password" not in str(report).lower()
    assert report["schema_plan"]["engine"] == "mssql"
    assert report["migration_plan"]["external_write_performed"] is False


def test_desktop_preflight_returns_machine_readable_open_migration_gate(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from jev_workspace import storage_external
    monkeypatch.setattr(storage_external, "connect_external", lambda saved: Mock())
    monkeypatch.setattr(storage_external, "target_tables", lambda db, engine: set())
    unified_fixture(tmp_path)
    (tmp_path / "jev.env").write_text(
        "JEV_STORAGE_TARGET=mysql\n"
        "JEV_STORAGE_HOST=127.0.0.1\n"
        "JEV_STORAGE_DATABASE=jev_empty_acceptance\n"
        "JEV_STORAGE_USERNAME=jev_acceptance\n",
        encoding="utf-8",
    )
    report = dispatch(tmp_path, "data-preflight")
    status = dispatch(tmp_path, "data-status")
    assert report["source"]["contract_ok"] is True
    assert report["external_switch_available"] is True
    assert status["portability"]["expected_tables"] == 11
    assert status["external_switch_available"] is True


def test_cli_exposes_desktop_preflight_action(tmp_path, monkeypatch):
    from jev_workspace import desktop_control

    monkeypatch.setattr(desktop_control, "main", lambda root, action: 0 if action == "data-preflight" else 1)
    with pytest.raises(SystemExit) as stopped:
        cli_main(["--root", str(tmp_path), "--desktop-control", "data-preflight"])
    assert stopped.value.code == 0
