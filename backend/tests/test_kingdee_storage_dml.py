import sqlite3

import pytest

from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.core.kingdee.storage_dml import KingdeeDmlPlan
from jev_workspace.storage_dml import StorageExecutionBlocked, execute_sqlite_plan


def outbox_values(identity="o1"):
    now = "2026-11-27T00:00:00+00:00"
    return {
        "outbox_id": identity,
        "dedupe_key": "d-" + identity,
        "request_id": "r-" + identity,
        "source_system": "nx-task:test",
        "document_type": "test",
        "form_id": "FORM",
        "source_document_id": "record-1",
        "source_document_no": None,
        "source_version": "1",
        "mapping_version": "1",
        "payload_json": "{}",
        "payload_sha256": "hash",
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
        "created_at": now,
        "updated_at": now,
        "finished_at": None,
    }


@pytest.mark.parametrize("engine", ("sqlite", "mssql", "mysql"))
def test_kingdee_plans_cover_sequence_claim_settings_and_outbox(engine):
    plan = KingdeeDmlPlan(engine)
    sequence = plan.allocate_sequence("kingdee_outbox")
    setting = plan.upsert_setting("workflow", "{}")
    claim = plan.claim_trigger("identity", "hash", "now")
    trigger = plan.insert_trigger_key("key", "hash", "o1", "now")
    outbox = plan.insert_outbox(outbox_values(), 9)
    updated = plan.update_outbox("o1", {"status": "completed", "updated_at": "later"})
    assert sequence.transaction.engine == engine
    assert sequence.transaction.execution_allowed is (engine == "sqlite")
    assert ("JEV_KingdeeSettings" if engine == "mssql" else "kingdee_settings") in setting.sql
    assert ("JEV_IntegrationTriggerClaims" if engine == "mssql" else "integration_trigger_claims") in claim.sql
    assert trigger.params == ("key", "hash", "o1", "now")
    assert 9 in outbox.params and "record-1" in outbox.params
    assert updated.params == ("completed", "later", "o1")


def test_external_kingdee_transaction_templates_do_not_execute():
    class Forbidden:
        def cursor(self):
            raise AssertionError("must not connect")

    summary = {
        "run_id": "run-1", "config_id": "task", "started_at": "now",
        "mode": "preview_only", "status": "running",
    }
    for engine in ("mssql", "mysql"):
        plan = KingdeeDmlPlan(engine)
        transaction = plan.begin_preview_transaction(
            summary, "{}", 1, "owner", 100.0
        )
        with pytest.raises(StorageExecutionBlocked):
            execute_sqlite_plan(Forbidden(), transaction)


@pytest.mark.parametrize("engine", ("sqlite", "mssql", "mysql"))
def test_kingdee_preview_and_configuration_transaction_statements(engine):
    plan = KingdeeDmlPlan(engine)
    assert plan.get_setting("task:x").params == ("task:x",)
    assert plan.renew_preview_lease(
        "run", "owner", expires_at=20.0, active_after=10.0
    ).params == (20.0, "run", "owner", 10.0)
    assert plan.owned_preview("run", "owner", 10.0).params == ("run", "owner", 10.0)
    assert plan.update_run_summary("run", "{}").params == ("{}", "run")
    assert plan.expired_previews(10.0).params == (10.0,)
    assert plan.insert_preparation("run", "{}").params == ("run", "{}")
    runs = plan.list_runs("task", 20)
    assert runs.params == ("task", 20)
    assert ("OFFSET 0 ROWS FETCH NEXT" in runs.sql) is (engine == "mssql")
    duplicate = plan.readonly_duplicate("request")
    active = plan.readonly_active("task")
    task = plan.readonly_task("run")
    listed = plan.list_readonly_tasks("task", 50)
    assert duplicate.params == ("request",)
    assert active.params == (("task",) if engine == "mssql" else ("task", 1))
    assert task.params == ("run",)
    assert listed.params == (("task",) if engine == "mssql" else ("task", 50))
    if engine == "sqlite":
        assert "json_extract" in active.sql and "json_extract" in listed.sql
    elif engine == "mssql":
        assert "JSON_VALUE" not in active.sql + listed.sql
        assert "UPDLOCK, HOLDLOCK" in active.sql and "UPDLOCK" not in listed.sql
        assert "FETCH NEXT" not in active.sql + listed.sql
    else:
        assert "JSON_UNQUOTE(JSON_EXTRACT" in active.sql


def test_kingdee_sqlite_paths_keep_sequence_claim_and_outbox_behavior(tmp_path):
    store = KingdeeStore(tmp_path / "core.db")
    try:
        store.save_workflow_settings({"target": "save"})
        assert store.workflow_settings() == {"target": "save"}
        store.put_setting("task:test", {"version": 1})
        store.put_setting("task:test", {"version": 2})
        assert store.setting("task:test") == {"version": 2}

        created, claim = store.claim_trigger("identity", "hash")
        duplicate, same = store.claim_trigger("identity", "hash")
        assert created and not duplicate and claim == same
        store.bind_trigger_claim("identity", "o1")

        store.put_trigger_key("key", "hash", "o1")
        assert store.get_trigger_key("key")["outbox_id"] == "o1"
        item = store.create(outbox_values())
        assert item["outbox_id"] == "o1" and item["source_record_id"] == "record-1"
        changed = store.update("o1", status="completed", response_json={"ok": True})
        assert changed["status"] == "completed" and changed["response"] == {"ok": True}
    finally:
        store.close()


def test_kingdee_rejects_external_engine_before_creating_database(tmp_path):
    with pytest.raises(StorageExecutionBlocked, match="kingdee"):
        KingdeeStore(tmp_path / "core.db", engine="mysql")
    assert not (tmp_path / "core.db").exists()


def test_kingdee_failed_outbox_insert_rolls_back_sequence_high_water(tmp_path):
    store = KingdeeStore(tmp_path / "core.db")
    try:
        store.create(outbox_values("o1"))
        duplicate = outbox_values("o2")
        duplicate["dedupe_key"] = "d-o1"
        with pytest.raises(sqlite3.IntegrityError):
            store.create(duplicate)
        counter = store._connection.execute(
            "SELECT value FROM _jev_sequence_counters WHERE name='kingdee_outbox'"
        ).fetchone()[0]
        assert counter == 1
        assert store.get("o2") is None
    finally:
        store.close()


def test_mssql_2012_active_before_paging_and_not_nested_status():
    from jev_workspace.core.integrations.readonly_tasks import _prioritize_summaries
    rows = [('{' + '"status":"completed","detail":{"status":"running"}}',)] * 151
    late = [('{"status":"pending","seq":2}',), ('{"status":"running","seq":1}',)]
    assert not _prioritize_summaries(iter(rows), 1, active_only=True)
    assert _prioritize_summaries(iter(rows + late), 1, active_only=True) == [{"status": "pending", "seq": 2}]
    assert [item["status"] for item in _prioritize_summaries(iter(rows + late), 3)] == ["pending", "running", "completed"]
