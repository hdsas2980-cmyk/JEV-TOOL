"""Destructive acceptance for the two dedicated JEV_*_ACCEPTANCE databases only."""
from __future__ import annotations

import argparse
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from jev_workspace.core.attendance.storage import AttendanceStore
from jev_workspace.core.attendance.storage_dml import AttendanceDmlPlan
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.core.kingdee.storage_dml import KingdeeDmlPlan
from jev_workspace.gateway.storage import GatewayStore
from jev_workspace.gateway.storage_dml import GatewayDmlPlan
from jev_workspace.storage_dml import SqlStatement, StorageDmlDialect, execute_plan
from jev_workspace.storage_external import (
    connect_external,
    create_target_schema,
    verify_target_schema,
)
from jev_workspace.storage_schema import (
    CREATE_ORDER,
    PORTABLE_TABLES,
    TARGET_AUXILIARY_TABLES,
)

DATABASES = {"mssql": "JEV_MSSQL_ACCEPTANCE", "mysql": "JEV_MYSQL_ACCEPTANCE"}


def config(engine: str, password: str, mysql_ca: str) -> dict[str, str]:
    if engine == "mssql":
        return {
            "JEV_STORAGE_TARGET": engine,
            "JEV_STORAGE_HOST": "127.0.0.1",
            "JEV_STORAGE_PORT": os.getenv("JEV_MSSQL_ACCEPTANCE_PORT", "14333"),
            "JEV_STORAGE_DATABASE": DATABASES[engine],
            "JEV_STORAGE_USERNAME": os.getenv("JEV_MSSQL_ACCEPTANCE_USER", "jev_acceptance"),
            "JEV_STORAGE_PASSWORD": password,
        }
    return {
        "JEV_STORAGE_TARGET": engine,
        "JEV_STORAGE_HOST": "127.0.0.1",
        "JEV_STORAGE_PORT": os.getenv("JEV_MYSQL_ACCEPTANCE_PORT", "3306"),
        "JEV_STORAGE_DATABASE": DATABASES[engine],
        "JEV_STORAGE_USERNAME": os.getenv("JEV_MYSQL_ACCEPTANCE_USER", "jev_acceptance"),
        "JEV_STORAGE_PASSWORD": password,
        "JEV_STORAGE_TLS_CA": mysql_ca,
    }


def execute_statement(db, engine: str, statement: SqlStatement) -> list[Any]:
    plan = StorageDmlDialect(engine).transaction((statement,))
    return execute_plan(db, plan, approved_external_engine=engine)


def scalar(db, sql: str, params: tuple[Any, ...] = ()) -> Any:
    cursor = db.cursor()
    try:
        cursor.execute(sql, params)
        row = cursor.fetchone()
        return None if row is None else row[0]
    finally:
        cursor.close()


def reset_schema(saved: dict[str, str], engine: str) -> dict[str, Any]:
    if saved["JEV_STORAGE_DATABASE"] != DATABASES[engine]:
        raise RuntimeError("refusing to reset a non-acceptance database")
    db = connect_external(saved, autocommit=True)
    cursor = db.cursor()
    try:
        if engine == "mysql":
            cursor.execute("SET FOREIGN_KEY_CHECKS=0")
        for table in (*reversed(CREATE_ORDER), *TARGET_AUXILIARY_TABLES):
            quoted = f"[{table}]" if engine == "mssql" else f"`{table}`"
            cursor.execute(f"DROP TABLE IF EXISTS {quoted}")
        if engine == "mysql":
            cursor.execute("SET FOREIGN_KEY_CHECKS=1")
    finally:
        cursor.close()
        db.close()
    db = connect_external(saved)
    try:
        return create_target_schema(db, engine, include_legacy=True)  # Historical 14-table compatibility acceptance.
    finally:
        db.close()


def typed_roundtrip(db, engine: str) -> dict[str, Any]:
    q = (lambda value: f"[{value}]") if engine == "mssql" else (lambda value: f"`{value}`")
    cursor = db.cursor()
    try:
        cursor.execute(f"DROP TABLE IF EXISTS {q('_jev_type_probe')}")
        text_type = "NVARCHAR(191)" if engine == "mssql" else "VARCHAR(191)"
        cursor.execute(
            f"CREATE TABLE {q('_jev_type_probe')} ("
            f"{q('id')} BIGINT PRIMARY KEY,{q('label')} {text_type} NOT NULL,"
            f"{q('optional')} {text_type} NULL,{q('amount')} DECIMAL(18,4) NOT NULL,"
            f"{q('work_date')} CHAR(10) NOT NULL)"
        )
        cursor.execute(
            f"INSERT INTO {q('_jev_type_probe')} VALUES (%s,%s,%s,%s,%s)",
            (1, "中文-网关-金蝶", None, Decimal("123456789.4321"), "2026-11-27"),
        )
        db.commit()
        cursor.execute(f"SELECT {q('label')},{q('optional')},{q('amount')},{q('work_date')} FROM {q('_jev_type_probe')}")
        row = cursor.fetchone()
        if row[0] != "中文-网关-金蝶" or row[1] is not None or row[2] != Decimal("123456789.4321"):
            raise AssertionError("typed roundtrip mismatch")
        return {"unicode": True, "null": True, "decimal": str(row[2]), "date": row[3]}
    finally:
        try:
            cursor.execute(f"DROP TABLE IF EXISTS {q('_jev_type_probe')}")
            db.commit()
        finally:
            cursor.close()


def rollback_probe(db, engine: str) -> bool:
    plan = KingdeeDmlPlan(engine)
    transaction = plan.dialect.transaction((
        plan.insert_setting("rollback-probe", '{"value":1}'),
        plan.insert_setting("rollback-probe", '{"value":2}'),
    ))
    failed = False
    try:
        execute_plan(db, transaction, approved_external_engine=engine)
    except Exception:  # noqa: BLE001 - both database drivers expose different error classes
        failed = True
    else:
        raise AssertionError("duplicate transaction unexpectedly committed")
    if not failed:
        raise AssertionError("rollback probe did not fail")
    q = "[kingdee_settings]" if engine == "mssql" else "`kingdee_settings`"
    return scalar(db, f"SELECT COUNT(*) FROM {q} WHERE name=%s", ("rollback-probe",)) == 0


def attendance_probe(db, engine: str) -> dict[str, Any]:
    dml = AttendanceDmlPlan(engine)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    person = {
        "ding_userid": "accept-user",
        "name": "验收用户",
        "mobile": None,
        "job_number": "A-001",
        "active": 1,
        "status_source": "acceptance",
        "department_ids_json": '["研发"]',
        "payload_json": '{"name":"验收用户"}',
        "source_updated_at": None,
        "first_seen_at": now,
        "last_seen_at": now,
        "updated_at": now,
    }
    execute_statement(db, engine, dml.upsert_person(person))
    person["name"] = "验收用户-更新"
    person["first_seen_at"] = "2099-01-01T00:00:00+00:00"
    execute_statement(db, engine, dml.upsert_person(person))
    record = {
        "record_key": "accept-record",
        "ding_userid": "accept-user",
        "work_date": "2026-11-27",
        "check_time": now,
        "source_record_id": None,
        "payload_json": '{"temperature":36.5}',
        "source_updated_at": None,
        "collected_at": now,
        "updated_at": now,
        "nx_status": "cached",
        "nx_imported_at": None,
        "nx_response_json": None,
    }
    execute_statement(db, engine, dml.upsert_record(record))
    execute_statement(
        db,
        engine,
        dml.mark_records(
            ["accept-record"],
            status="imported",
            imported_at=now,
            response_json='{"ok":true}',
            updated_at=now,
        ),
    )
    execute_statement(db, engine, dml.create_job("accept-job", "records", "{}", now))
    execute_statement(db, engine, dml.update_job("accept-job", {"status": "completed", "updated_at": now}))
    cursor = db.cursor()
    try:
        page = dml.people_page(updated_since=None, cursor=None, limit=10, include_inactive=False)
        cursor.execute(page.sql, page.params)
        people = cursor.fetchall()
        records = dml.records_page(
            work_date_from="2026-11-27",
            work_date_to="2026-11-27",
            ding_userid="accept-user",
            cursor=None,
            limit=10,
        )
        cursor.execute(records.sql, records.params)
        record_rows = cursor.fetchall()
    finally:
        cursor.close()
    q = "[attendance_people]" if engine == "mssql" else "`attendance_people`"
    first_seen = scalar(db, f"SELECT first_seen_at FROM {q} WHERE ding_userid=%s", ("accept-user",))
    return {"people": len(people), "records": len(record_rows), "first_seen_preserved": first_seen == now}


def gateway_probe(db, engine: str) -> dict[str, Any]:
    gateway = GatewayDmlPlan(engine)
    kingdee = KingdeeDmlPlan(engine)
    allocation = kingdee.allocate_sequence("gateway_objects")
    values = execute_plan(db, allocation.transaction, approved_external_engine=engine)
    sequence = int(values[allocation.result_statement])
    execute_statement(db, engine, gateway.insert_object("groups", "acceptance", '{"name":"验收分组"}', sequence))
    execute_statement(db, engine, gateway.update_object("groups", "acceptance", '{"name":"验收分组-更新"}'))
    now = datetime.now(UTC).isoformat(timespec="seconds")
    log = gateway.insert_log({
        "created_at": now,
        "endpoint": "/acceptance",
        "caller": "apifox",
        "status": 200,
        "duration_ms": 12,
        "row_count": 1,
        "trace_id": "accept-trace",
        "code": "ok",
        "client_ip": "127.0.0.1",
        "method": "POST",
        "scope": "acceptance",
        "http_final": 1,
        "execution_status": 200,
        "execution_duration_ms": 10,
    })
    execute_plan(db, gateway.log_transaction(log, retention=2000), approved_external_engine=engine)
    q_objects = "[gateway_objects]" if engine == "mssql" else "`gateway_objects`"
    q_logs = "[gateway_logs]" if engine == "mssql" else "`gateway_logs`"
    return {
        "objects": scalar(db, f"SELECT COUNT(*) FROM {q_objects}"),
        "logs": scalar(db, f"SELECT COUNT(*) FROM {q_logs}"),
        "sequence": sequence,
    }


def required_row(table: str, *, suffix: str, sequence: int | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {}
    for column in PORTABLE_TABLES[table].columns:
        if column.name == "sequence" and sequence is not None:
            row[column.name] = sequence
        elif column.nullable:
            row[column.name] = None
        elif column.kind in {"integer", "boolean"}:
            row[column.name] = 0
        elif column.kind == "real":
            row[column.name] = 0.0
        elif column.kind == "json":
            row[column.name] = "{}"
        elif column.kind == "date":
            row[column.name] = "2026-11-27"
        elif column.kind == "timestamp":
            row[column.name] = datetime.now(UTC).isoformat(timespec="seconds")
        else:
            row[column.name] = f"{column.name}-{suffix}"[: column.max_length or 255]
    return row


def kingdee_probe(db, engine: str) -> dict[str, Any]:
    dml = KingdeeDmlPlan(engine)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    execute_statement(db, engine, dml.upsert_setting("workflow", '{"mode":"save"}'))
    execute_statement(db, engine, dml.upsert_setting("workflow", '{"mode":"submit"}'))
    execute_statement(db, engine, dml.claim_trigger("identity-1", "hash-1", now))
    execute_statement(db, engine, dml.claim_trigger("identity-1", "hash-1", now))

    allocation = dml.allocate_sequence("integration_runs")
    run_sequence = int(execute_plan(db, allocation.transaction, approved_external_engine=engine)[allocation.result_statement])
    summary = {"run_id": "run-accept", "config_id": "config-accept", "started_at": now, "status": "running"}
    execute_plan(
        db,
        dml.begin_preview_transaction(summary, json.dumps(summary, ensure_ascii=False), run_sequence, "owner-1", 9999999999.0),
        approved_external_engine=engine,
    )
    execute_statement(db, engine, dml.insert_readonly_task("run-accept", "config-accept", "request-accept", "{}"))
    cursor = db.cursor()
    try:
        active = dml.readonly_active("config-accept")
        cursor.execute(active.sql, active.params)
        active_row = cursor.fetchone()
    finally:
        cursor.close()

    allocation = dml.allocate_sequence("kingdee_outbox")
    outbox_sequence = int(execute_plan(db, allocation.transaction, approved_external_engine=engine)[allocation.result_statement])
    outbox = required_row("kingdee_outbox", suffix="accept", sequence=outbox_sequence)
    outbox.update({
        "outbox_id": "outbox-accept",
        "dedupe_key": "dedupe-accept",
        "request_id": "request-accept",
        "source_system": "apifox",
        "document_type": "PURCHASE_ORDER",
        "form_id": "PUR_PurchaseOrder",
        "source_document_id": "PO-验收-001",
        "source_record_id": "PO-验收-001",
        "payload_json": '{"中文":true}',
        "payload_sha256": "0" * 64,
        "status": "prepared",
        "push_options_json": "{}",
        "response_json": "{}",
        "created_at": now,
        "updated_at": now,
    })
    execute_statement(db, engine, dml.insert_outbox(outbox, outbox_sequence))
    q_outbox = "[kingdee_outbox]" if engine == "mssql" else "`kingdee_outbox`"
    return {
        "active_readonly": active_row is not None,
        "run_sequence": run_sequence,
        "outbox_sequence": outbox_sequence,
        "outbox": scalar(db, f"SELECT COUNT(*) FROM {q_outbox}"),
    }


def concurrent_sequences(saved: dict[str, str], engine: str, count: int = 20) -> dict[str, Any]:
    barrier = threading.Barrier(count)

    def allocate(_index: int) -> int:
        db = connect_external(saved)
        try:
            barrier.wait(timeout=10)
            plan = KingdeeDmlPlan(engine).allocate_sequence("integration_test_evidence")
            values = execute_plan(db, plan.transaction, approved_external_engine=engine)
            return int(values[plan.result_statement])
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=count) as pool:
        values = sorted(pool.map(allocate, range(count)))
    if len(set(values)) != count or values != list(range(values[0], values[0] + count)):
        raise AssertionError("concurrent sequence allocation was not unique and contiguous")
    return {"workers": count, "first": values[0], "last": values[-1], "unique": True}


def repository_runtime_probe(saved: dict[str, str], engine: str) -> dict[str, Any]:
    attendance = AttendanceStore(":external:", engine=engine, external_config=saved)
    try:
        attendance.upsert_people([
            {"ding_userid": "runtime-user", "name": "运行仓储", "department_ids": ["验收"]}
        ])
        attendance.upsert_records([
            {
                "ding_userid": "runtime-user",
                "source_record_id": "runtime-record",
                "work_date": "2026-11-27",
            }
        ])
        attendance_result = {
            "stats": attendance.stats(),
            "people_page": len(attendance.list_people(limit=50)[0]),
            "records_page": len(attendance.list_records(limit=50)[0]),
        }
    finally:
        attendance.close()

    gateway = GatewayStore(Path("external-runtime.db"), engine=engine, external_config=saved)
    group = gateway.save("groups", {"name": "运行仓储分组"})
    gateway.log(
        "/runtime",
        "apifox",
        200,
        8,
        1,
        "runtime-trace",
        "ok",
        client_ip="127.0.0.1",
        method="POST",
        scope="acceptance",
        http_final=True,
    )
    gateway_result = {
        "groups": len(gateway.list("groups")),
        "saved_group": gateway.get("groups", group["id"])["name"],
        "query_logs": gateway.query_logs()["total"],
    }

    kingdee = KingdeeStore(":external:", engine=engine, external_config=saved)
    try:
        kingdee.put_setting("runtime:task", {"version": 1})
        created, claim = kingdee.claim_trigger("runtime-identity", "runtime-hash")
        kingdee_result = {
            "setting": kingdee.setting("runtime:task"),
            "claim_created": created,
            "claim_identity": claim["identity_key"],
        }
    finally:
        kingdee.close()
    return {"attendance": attendance_result, "gateway": gateway_result, "kingdee": kingdee_result}


def run_engine(engine: str, saved: dict[str, str]) -> dict[str, Any]:
    schema = reset_schema(saved, engine)
    db = connect_external(saved)
    try:
        result = {
            "schema": schema,
            "types": typed_roundtrip(db, engine),
            "rollback": rollback_probe(db, engine),
            "attendance": attendance_probe(db, engine),
            "gateway": gateway_probe(db, engine),
            "kingdee": kingdee_probe(db, engine),
        }
        result["schema_after"] = verify_target_schema(db, engine)
    finally:
        db.close()
    result["runtime_repositories"] = repository_runtime_probe(saved, engine)
    result["concurrency"] = concurrent_sequences(saved, engine)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    password = os.environ.get("JEV_ACCEPTANCE_PASSWORD", "")
    if not password:
        raise SystemExit("JEV_ACCEPTANCE_PASSWORD is required")
    mysql_ca = os.environ.get("JEV_MYSQL_ACCEPTANCE_CA", r"D:\mysql\JEV-MySQL80\tls\ca.pem")
    report = {
        "format": "jev-external-storage-acceptance-v1",
        "created_at": datetime.now(UTC).isoformat(),
        "databases": DATABASES,
        "engines": {},
    }
    for engine in ("mssql", "mysql"):
        report["engines"][engine] = run_engine(engine, config(engine, password, mysql_ca))
    encoded = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
