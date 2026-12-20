import sqlite3

import pytest

from jev_workspace.gateway.storage import GatewayStore
from jev_workspace.gateway.storage_dml import GatewayDmlPlan
from jev_workspace.storage_dml import (
    SqlStatement,
    StorageExecutionBlocked,
    execute_sqlite_plan,
)


def log_values(trace="trace-1"):
    return {
        "created_at": "2026-11-27T00:00:00+00:00",
        "endpoint": "api/test",
        "caller": "app",
        "status": 200,
        "duration_ms": 10,
        "row_count": 1,
        "trace_id": trace,
        "code": "ok",
        "client_ip": "127.0.0.1",
        "method": "GET",
        "scope": "http",
        "http_final": 1,
        "execution_status": 200,
        "execution_duration_ms": 9,
    }


@pytest.mark.parametrize("engine", ("sqlite", "mssql", "mysql"))
def test_gateway_plans_cover_objects_logs_and_retention(engine):
    plan = GatewayDmlPlan(engine)
    inserted = plan.insert_object("sources", "s1", "{}", 1)
    updated = plan.update_object("sources", "s1", '{"name":"x"}')
    deleted = plan.delete_object("sources", "s1")
    logged = plan.insert_log(log_values())
    merged = plan.update_log(3, {"status": 504, "duration_ms": 100})
    retention = plan.retention(2000)
    assert inserted.params == ("sources", "s1", "{}", 1)
    assert updated.params == ('{"name":"x"}', "sources", "s1")
    assert deleted.params == ("sources", "s1")
    assert ("JEV_GatewayLogs" if engine == "mssql" else "gateway_logs") in logged.sql and logged.params[0].startswith("2026-")
    assert merged.params == (504, 100, 3)
    assert retention.params == (2000,)
    assert ("TOP (%s)" in retention.sql) is (engine == "mssql")


def test_external_gateway_log_transactions_do_not_execute():
    class Forbidden:
        def cursor(self):
            raise AssertionError("must not connect")

    for engine in ("mssql", "mysql"):
        plan = GatewayDmlPlan(engine)
        transaction = plan.log_transaction(plan.insert_log(log_values()))
        with pytest.raises(StorageExecutionBlocked):
            execute_sqlite_plan(Forbidden(), transaction)


def test_gateway_sqlite_log_merge_and_retention_behavior(tmp_path):
    store = GatewayStore(tmp_path / "gateway.db")
    for index in range(2005):
        store.log(
            "api/test", "app", 200, index, 1, f"trace-{index}", "ok",
            client_ip="127.0.0.1", method="GET", scope="http", http_final=True,
        )
    report = store.query_logs(page=1, size=20)
    assert report["total"] == report["retention"]["count"] == 2000
    store.log(
        "api/test", "worker", 200, 5, 2, "trace-2004", "ok",
        execution_status=200, execution_duration_ms=5, merge_trace=True,
    )
    latest = store.query_logs(query="trace-2004")["items"][0]
    assert latest["http_final"] == 1 and latest["execution_status"] == 200


def test_gateway_log_failure_rolls_back_insert(tmp_path, monkeypatch):
    store = GatewayStore(tmp_path / "gateway.db")
    monkeypatch.setattr(
        store.dml,
        "retention",
        lambda limit=2000: SqlStatement("DELETE FROM missing_gateway_table"),
    )
    with pytest.raises(sqlite3.OperationalError):
        store.log("api/test", "app", 200, 1, 1, "rollback-trace", "ok")
    assert store.query_logs(query="rollback-trace")["total"] == 0
