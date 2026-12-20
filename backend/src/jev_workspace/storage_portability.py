"""Read-only current storage contract and explicit legacy compatibility gate.

Current installations have eleven shared business tables. The historical
fourteen-table definition remains available to preserve old rows during
explicit migration, never as a reason to recreate retired attendance data.
"""
from __future__ import annotations

import json
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from sqlite3 import DatabaseError

from .db_drivers import driver_status, sqlite_connect
from .storage_dml import runtime_route_plan


@dataclass(frozen=True)
class TableContract:
    database: str
    columns: tuple[str, ...]
    primary_key: tuple[str, ...]
    stable_order: tuple[str, ...] = ()
    sqlite_order_dependency: bool = False


CONTRACT_VERSION = 2
LEGACY_CONTRACT_VERSION = 1
CURRENT_PROFILE_KEY = "storage-current-profile-v1"
CURRENT_PROFILE = {"schema": 1, "profile": "current-11"}
LEGACY_ATTENDANCE_TABLES = frozenset({"attendance_people", "attendance_records", "attendance_sync_jobs"})
TABLES: dict[str, TableContract] = {
    "attendance_sync_jobs": TableContract("core", (
        "job_id", "kind", "status", "params_json", "result_json", "error_code",
        "error_message", "created_at", "updated_at", "finished_at",
    ), ("job_id",), ("updated_at", "job_id")),
    "gateway_logs": TableContract("core", (
        "id", "created_at", "endpoint", "caller", "status", "duration_ms", "row_count",
        "trace_id", "code", "client_ip", "method", "scope", "http_final",
        "execution_status", "execution_duration_ms",
    ), ("id",), ("created_at", "id")),
    "gateway_objects": TableContract("core", (
        "kind", "id", "payload", "sequence",
    ), ("kind", "id"), ("sequence",)),
    "integration_preparations": TableContract("core", (
        "run_id", "snapshot_json",
    ), ("run_id",)),
    "integration_preview_leases": TableContract("core", (
        "run_id", "owner", "expires_at",
    ), ("run_id",), ("expires_at", "run_id")),
    "integration_readonly_tasks": TableContract("core", (
        "run_id", "config_id", "request_key", "payload_json",
    ), ("run_id",), ("config_id", "run_id")),
    "integration_runs": TableContract("core", (
        "run_id", "config_id", "started_at", "summary_json", "sequence",
    ), ("run_id",), ("started_at", "sequence")),
    "integration_test_evidence": TableContract("core", (
        "evidence_id", "task_id", "task_version", "kind", "title", "detail", "status",
        "source_record_id", "command_id", "supersedes_id", "created_at", "author",
        "snapshot_json", "sequence",
    ), ("evidence_id",), ("created_at", "sequence")),
    "integration_trigger_claims": TableContract("core", (
        "identity_key", "payload_hash", "outbox_id", "created_at",
    ), ("identity_key",), ("created_at", "identity_key")),
    "integration_trigger_keys": TableContract("core", (
        "idempotency_key", "request_hash", "outbox_id", "created_at",
    ), ("idempotency_key",), ("created_at", "idempotency_key")),
    "kingdee_outbox": TableContract("core", (
        "outbox_id", "dedupe_key", "request_id", "source_system", "document_type", "form_id",
        "source_document_id", "source_record_id", "source_document_no", "source_version",
        "mapping_version", "payload_json", "payload_sha256", "status", "attempt_count",
        "next_retry_at", "kingdee_fid", "kingdee_bill_no", "kingdee_save_status",
        "kingdee_submit_status", "kingdee_audit_status", "kingdee_push_status",
        "kingdee_source_fid", "kingdee_source_entry_id", "kingdee_downstream_status",
        "kingdee_voucher_status", "response_json", "error_code", "error_message", "created_at",
        "updated_at", "finished_at", "workflow_target", "push_options_json", "performance_json",
        "sequence",
    ), ("outbox_id",), ("created_at", "sequence")),
    "kingdee_settings": TableContract("core", (
        "name", "value_json",
    ), ("name",)),
    "attendance_people": TableContract("cache", (
        "ding_userid", "name", "mobile", "job_number", "active", "status_source",
        "department_ids_json", "payload_json", "source_updated_at", "first_seen_at",
        "last_seen_at", "updated_at",
    ), ("ding_userid",), ("updated_at", "ding_userid")),
    "attendance_records": TableContract("cache", (
        "id", "record_key", "ding_userid", "work_date", "check_time", "source_record_id",
        "payload_json", "source_updated_at", "collected_at", "updated_at", "nx_status",
        "nx_imported_at", "nx_response_json",
    ), ("id",), ("work_date", "id")),
}

ORDER_BLOCKERS = tuple(name for name, contract in TABLES.items() if contract.sqlite_order_dependency)
REPOSITORY_BLOCKERS = ("kingdee", "attendance", "gateway")
ALLOWED_AUXILIARY_TABLES = {"_jev_storage_layout", "_jev_sequence_counters"}


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _contracts(database: str, *, include_legacy=False) -> dict[str, TableContract]:
    return {name: value for name, value in TABLES.items()
            if value.database == database and (include_legacy or name not in LEGACY_ATTENDANCE_TABLES)}


def valid_current_profile(value):
    return isinstance(value, dict) and type(value.get('schema')) is int and value == CURRENT_PROFILE


def mark_current_profile(path):
    """Called only under offline maintenance after current-schema verification."""
    with closing(sqlite_connect(path)) as db:
        row = db.execute('SELECT value_json FROM kingdee_settings WHERE name=?', (CURRENT_PROFILE_KEY,)).fetchone()
        if row:
            if not valid_current_profile(json.loads(row[0])):
                raise ValueError('当前存储合同标记无效，未覆盖。')
            return False
        db.execute('INSERT INTO kingdee_settings(name,value_json) VALUES(?,?)',
                   (CURRENT_PROFILE_KEY, json.dumps(CURRENT_PROFILE)))
        db.commit()
        return True


def legacy_tables_present(root):
    """Read-only profile detection, never creates or reintroduces retired tables."""
    found = set()
    for relative in ('sqlite.db', 'cache.db'):
        path = Path(root) / relative
        if path.is_file():
            try:
                with closing(sqlite_connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
                    found.update(row[0] for row in db.execute(
                        "SELECT name FROM sqlite_master WHERE name IN (?,?,?)", tuple(LEGACY_ATTENDANCE_TABLES)))
            except (DatabaseError, OSError):
                # The structural audit separately reports corrupt/unreadable files.
                continue
    return found


def _inspect_database(path: Path, database: str, *, include_legacy=False) -> dict:
    expected = _contracts(database, include_legacy=include_legacy)
    result = {
        "database": database,
        "path": str(path),
        "exists": path.is_file(),
        "integrity": False,
        "expected_tables": len(expected),
        "found_tables": 0,
        "missing_tables": [],
        "extra_tables": [],
        "table_mismatches": [],
        "rows": {},
    }
    if not path.is_file():
        result["missing_tables"] = sorted(expected)
        return result
    try:
        uri = path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite_connect(uri, uri=True, timeout=2)) as db:
            result["integrity"] = db.execute("PRAGMA quick_check").fetchone() == ("ok",)
            actual = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )} - ALLOWED_AUXILIARY_TABLES
            result["found_tables"] = len(actual & set(expected))
            result["missing_tables"] = sorted(set(expected) - actual)
            result["extra_tables"] = sorted(actual - set(expected))
            for table in sorted(actual & set(expected)):
                rows = db.execute("PRAGMA table_info(" + _quote(table) + ")").fetchall()
                columns = tuple(str(row[1]) for row in rows)
                primary_key = tuple(str(row[1]) for row in sorted(rows, key=lambda row: row[5]) if row[5])
                contract = expected[table]
                missing = sorted(set(contract.columns) - set(columns))
                extra = sorted(set(columns) - set(contract.columns))
                if missing or extra or primary_key != contract.primary_key:
                    result["table_mismatches"].append({
                        "table": table,
                        "missing_columns": missing,
                        "extra_columns": extra,
                        "expected_primary_key": list(contract.primary_key),
                        "actual_primary_key": list(primary_key),
                    })
                result["rows"][table] = db.execute(
                    "SELECT COUNT(*) FROM " + _quote(table)
                ).fetchone()[0]
    except Exception:  # noqa: BLE001 - never expose database or driver details to GUI
        result["integrity"] = False
    return result


def inspect_source(root: Path, layout: str) -> dict:
    root = Path(root).resolve()
    if layout != "unified":
        return {
            "layout": layout,
            "contract_version": CONTRACT_VERSION,
            "contract_ok": False,
            "expected_tables": len(TABLES),
            "found_tables": 0,
            "databases": [],
        }
    include_legacy = bool(legacy_tables_present(root))
    expected_count = len(TABLES) if include_legacy else len(TABLES) - len(LEGACY_ATTENDANCE_TABLES)
    reports = [
        _inspect_database(root / "sqlite.db", "core", include_legacy=include_legacy),
        _inspect_database(root / "cache.db", "cache", include_legacy=include_legacy),
    ]
    marker_ok = True
    if (root / 'sqlite.db').is_file():
        try:
            with closing(sqlite_connect((root / 'sqlite.db').resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='kingdee_settings'").fetchone():
                    marker = db.execute('SELECT value_json FROM kingdee_settings WHERE name=?', (CURRENT_PROFILE_KEY,)).fetchone()
                    marker_ok = marker is None or (valid_current_profile(json.loads(marker[0])) and not include_legacy)
        except (ValueError, TypeError, DatabaseError, OSError):
            marker_ok = False
    ok = marker_ok and all(
        report["exists"] and report["integrity"] and not report["missing_tables"]
        and not report["extra_tables"] and not report["table_mismatches"]
        for report in reports
    )
    return {
        "layout": layout,
        "contract_version": LEGACY_CONTRACT_VERSION if include_legacy else CONTRACT_VERSION,
        "profile": "legacy-14" if include_legacy else "current-11",
        "profile_marker_ok": marker_ok,
        "include_legacy": include_legacy,
        "contract_ok": ok,
        "expected_tables": expected_count,
        "found_tables": sum(report["found_tables"] for report in reports),
        "databases": reports,
    }


def portability_summary() -> dict:
    from .storage_schema import schema_summary

    schema = schema_summary()
    return {
        "contract_version": CONTRACT_VERSION,
        "expected_tables": len(TABLES) - len(LEGACY_ATTENDANCE_TABLES),
        "core_tables": len(_contracts("core")),
        "cache_tables": len(_contracts("cache")),
        "explicit_order_blockers": list(ORDER_BLOCKERS),
        "repository_adapters_pending": [],
        "dml_plan_engines": ["sqlite", "mssql", "mysql"],
        "sqlite_repository_adapters": ["gateway", "kingdee"],
        "repository_plans_available": {
            "gateway": ["sqlite", "mssql", "mysql"],
            "kingdee": ["sqlite", "mssql", "mysql"],
        },
        "external_dml_execution_allowed": True,
        "runtime_route": runtime_route_plan("mssql", external_switch_enabled=True),
        "schema_contract": schema,
        "external_switch_available": True,
        "message": "当前11表用于Gateway/Kingdee及共用元数据；旧14表仅作显式兼容迁移，迁移仍要求停服、专用空库、备份与逐表指纹核对。",
    }


def migration_preflight(root: Path, saved: dict[str, str], layout: str) -> dict:
    target = saved.get("JEV_STORAGE_TARGET", "sqlite")
    engine = saved.get("JEV_STORAGE_ENGINE", "sqlite")
    if engine != "sqlite":
        label = {"mssql": "SQL Server", "mysql": "MySQL"}.get(engine)
        message = (f"当前已使用 {label}，无需从 SQLite 迁移。请使用「测试连接」核对当前库。"
                   if label and target == engine else "当前运行库与目标类型不一致或无效，请核对已保存的连接配置。")
        return {"target": target, "ready_for_external_migration": False,
                "external_switch_available": False, "message": message,
                "blockers": [{"code": "source-engine", "message": message}]}
    source = inspect_source(root, layout)
    drivers = {row["id"]: row for row in driver_status()}
    required = ("HOST", "DATABASE", "USERNAME")
    missing_config = ["JEV_STORAGE_" + key for key in required if not saved.get("JEV_STORAGE_" + key)]
    blockers: list[dict] = []
    if layout != "unified":
        reason = ("无法读取本地 SQLite，请核对文件完整性和读取权限。" if layout == "unreadable"
                  else "请先完成本地 SQLite 存储初始化或整理。")
        blockers.append({"code": "source-layout", "message": reason})
    elif not source["contract_ok"]:
        blockers.append({"code": "source-contract", "message": "源库表结构或完整性未通过存储合同核对。"})
    if target not in {"mssql", "mysql"}:
        blockers.append({"code": "target-engine", "message": "请选择MSSQL或MySQL迁移目标。"})
    elif not drivers.get("pymssql" if target == "mssql" else "pymysql", {}).get("available"):
        blockers.append({"code": "target-driver", "message": "目标数据库驱动不可用。"})
    if target in {"mssql", "mysql"} and missing_config:
        labels = {"JEV_STORAGE_HOST": "主机", "JEV_STORAGE_DATABASE": "库名", "JEV_STORAGE_USERNAME": "账号"}
        fields = "、".join(labels[key] for key in missing_config)
        blockers.append({"code": "target-config", "message": f"请填写数据库{fields}。", "missing": missing_config})
    if ORDER_BLOCKERS:
        blockers.append({
            "code": "explicit-order-keys",
            "message": "仍有SQLite rowid排序依赖。",
            "tables": list(ORDER_BLOCKERS),
        })
    schema_plan = None
    migration_plan = None
    if target in {"mssql", "mysql"}:
        from .storage_schema import migration_skeleton, render_schema

        rendered = render_schema(target, include_legacy=source.get("include_legacy", False))
        source_rows = {
            table: count
            for database in source["databases"]
            for table, count in database["rows"].items()
        }
        skeleton = migration_skeleton(target, source_rows, include_legacy=source.get("include_legacy", False))
        schema_plan = {
            key: rendered[key]
            for key in (
                "engine",
                "contract_version",
                "contract_digest",
                "ddl_digest",
                "table_count",
                "column_count",
                "secondary_index_count",
                "foreign_key_count",
                "statement_count",
                "generated_columns",
                "application_defaults_required",
                "placeholder",
                "pagination",
                "execution_allowed",
                "external_write_performed",
            )
        }
        migration_plan = {
            key: skeleton[key]
            for key in (
                "engine",
                "contract_version",
                "contract_digest",
                "ddl_digest",
                "source_tables",
                "source_row_count",
                "missing_source_counts",
                "unexpected_source_counts",
                "phases",
                "ready_for_execution",
                "external_switch_available",
                "external_write_performed",
            )
        }
    return {
        "contract_version": CONTRACT_VERSION,
        "source": source,
        "target": target,
        "runtime_route": runtime_route_plan(target, external_switch_enabled=True) if target in {"sqlite", "mssql", "mysql"} else None,
        "missing_target_config": missing_config,
        "ready_for_contract_export": source["contract_ok"],
        "ready_for_external_migration": not blockers,
        "external_switch_available": not blockers,
        "schema_plan": schema_plan,
        "migration_plan": migration_plan,
        "blockers": blockers,
        "requirements": ["service-stop", "empty-dedicated-target", "backup", "row-count-and-content-fingerprint"],
        "message": (f"迁移预检完成：已核对{source['found_tables']}/{source['expected_tables']}张表；可执行停服迁移。"
                    if not blockers else f"迁移预检完成：已核对{source['found_tables']}/{source['expected_tables']}张表；仍有阻断项。"),
    }
