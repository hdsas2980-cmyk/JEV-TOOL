"""SQLite-backed Kingdee outbox state.

The store keeps the NX snapshot and delivery state, but never writes to a
Kingdee database.  It is deliberately independent from the attendance cache
so that either integration can be upgraded or recovered without touching the
other one's data.
"""

from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from jev_workspace.core.integrations.configuration import execution_setting
from jev_workspace.core.integrations.task_storage import compact_task_setting
from jev_workspace.core.integrations.execution_scope import measured
from jev_workspace.core.persistence import json_dumps, json_loads, utc_now
from jev_workspace.db_drivers import sqlite_connect
from jev_workspace.storage_connection import external_repository_connection
from jev_workspace.storage_dml import GeneratedKeyStrategy, require_repository_engine
from jev_workspace.storage_external import verify_target_schema

from .storage_dml import KingdeeDmlPlan


class KingdeeStore:
    """Persist one durable outbox and its idempotency key."""

    def __init__(
        self,
        path: str | Path = ":memory:",
        *,
        engine: str = "sqlite",
        external_config: dict[str, str] | None = None,
        initialize: bool = True,
    ) -> None:
        if engine == "sqlite":
            self.engine = require_repository_engine("kingdee", engine)
        elif external_config and external_config.get("JEV_STORAGE_TARGET") == engine:
            self.engine = engine
        else:
            self.engine = require_repository_engine("kingdee", engine)
        self.dml = KingdeeDmlPlan(self.engine)
        self.path = str(path)
        if initialize and self.engine == "sqlite" and self.path != ":memory:":
            Path(self.path).expanduser().resolve().parent.mkdir(
                parents=True, exist_ok=True
            )
        if self.engine == "sqlite":
            if initialize:
                self._connection = sqlite_connect(self.path, check_same_thread=False)
            else:
                # Desktop metadata access must never create or migrate a database.
                uri = Path(self.path).resolve().as_uri() + "?mode=rw"
                self._connection = sqlite_connect(uri, uri=True, check_same_thread=False)
            self._connection.row_factory = sqlite3.Row
        else:
            self._connection = external_repository_connection(external_config or {})
        self._lock = threading.RLock()
        if initialize or self.engine != "sqlite":
            self._initialize()

    def _initialize(self) -> None:
        if self.engine != "sqlite":
            report = verify_target_schema(self._connection.raw, self.engine)
            if not report["contract_ok"]:
                raise RuntimeError("外部集成仓储结构不完整。")
            return
        with self._lock, self._connection:
            if self.path != ":memory:":
                self._connection.execute("PRAGMA journal_mode = WAL")
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS kingdee_outbox (
                    outbox_id TEXT PRIMARY KEY,
                    sequence INTEGER,
                    dedupe_key TEXT NOT NULL UNIQUE,
                    request_id TEXT NOT NULL,
                    source_system TEXT NOT NULL,
                    document_type TEXT NOT NULL,
                    form_id TEXT NOT NULL,
                    source_document_id TEXT NOT NULL,
                    source_record_id TEXT,
                    source_document_no TEXT,
                    source_version TEXT,
                    mapping_version TEXT,
                    payload_json TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    next_retry_at TEXT,
                    kingdee_fid TEXT,
                    kingdee_bill_no TEXT,
                    kingdee_save_status TEXT,
                    kingdee_submit_status TEXT,
                    kingdee_audit_status TEXT,
                    kingdee_push_status TEXT,
                    kingdee_source_fid TEXT,
                    kingdee_source_entry_id TEXT,
                    kingdee_downstream_status TEXT,
                    kingdee_voucher_status TEXT,
                    response_json TEXT NOT NULL DEFAULT '{}',
                    error_code TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    finished_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_kingdee_outbox_status
                    ON kingdee_outbox(status, updated_at);
                CREATE INDEX IF NOT EXISTS idx_kingdee_outbox_source
                    ON kingdee_outbox(source_document_id, source_version);
                CREATE TABLE IF NOT EXISTS kingdee_settings (
                    name TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS _jev_sequence_counters (
                    name TEXT PRIMARY KEY,
                    value INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS integration_runs (
                    run_id TEXT PRIMARY KEY,
                    sequence INTEGER,
                    config_id TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    summary_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_integration_runs_config
                    ON integration_runs(config_id, started_at DESC);
                CREATE TABLE IF NOT EXISTS integration_preparations (
                    run_id TEXT PRIMARY KEY,
                    snapshot_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS integration_preview_leases (
                    run_id TEXT PRIMARY KEY REFERENCES integration_runs(run_id),
                    owner TEXT NOT NULL,
                    expires_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_integration_preview_expiry
                    ON integration_preview_leases(expires_at);
                CREATE TABLE IF NOT EXISTS integration_readonly_tasks (
                    run_id TEXT PRIMARY KEY REFERENCES integration_runs(run_id),
                    config_id TEXT NOT NULL,
                    request_key TEXT NOT NULL UNIQUE,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_integration_readonly_config
                    ON integration_readonly_tasks(config_id);
                CREATE TABLE IF NOT EXISTS integration_trigger_claims (
                    identity_key TEXT PRIMARY KEY,
                    payload_hash TEXT NOT NULL,
                    outbox_id TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS integration_trigger_keys (
                    idempotency_key TEXT PRIMARY KEY,
                    request_hash TEXT NOT NULL,
                    outbox_id TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_integration_trigger_outbox
                    ON integration_trigger_keys(outbox_id);
                CREATE TABLE IF NOT EXISTS integration_test_evidence (
                    evidence_id TEXT PRIMARY KEY,
                    sequence INTEGER,
                    task_id TEXT NOT NULL,
                    task_version INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    status TEXT NOT NULL,
                    source_record_id TEXT,
                    command_id TEXT,
                    supersedes_id TEXT,
                    created_at TEXT NOT NULL,
                    author TEXT NOT NULL,
                    snapshot_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS idx_integration_evidence_task
                    ON integration_test_evidence(task_id, created_at DESC);
                """
            )
            self._ensure_columns(
                "kingdee_outbox",
                {
                    "kingdee_submit_status": "TEXT",
                    "kingdee_audit_status": "TEXT",
                    "kingdee_push_status": "TEXT",
                    "kingdee_source_fid": "TEXT",
                    "kingdee_source_entry_id": "TEXT",
                    "kingdee_downstream_status": "TEXT",
                    "kingdee_voucher_status": "TEXT",
                    "workflow_target": "TEXT",
                    "push_options_json": "TEXT NOT NULL DEFAULT '{}'",
                    "source_record_id": "TEXT",
                    "performance_json": "TEXT NOT NULL DEFAULT '{}'",
                    "sequence": "INTEGER",
                }
            )
            self._ensure_columns("integration_runs", {"sequence": "INTEGER"})
            self._ensure_columns("integration_test_evidence", {"sequence": "INTEGER"})
            for table in (
                "kingdee_outbox",
                "integration_runs",
                "integration_test_evidence",
            ):
                self._connection.execute(
                    f"UPDATE {table} SET sequence=rowid WHERE sequence IS NULL"
                )
                self._connection.execute(
                    f"CREATE UNIQUE INDEX IF NOT EXISTS {table}_sequence ON {table}(sequence)"
                )
                high_water = self._connection.execute(
                    f"SELECT COALESCE(MAX(sequence),0) FROM {table}"
                ).fetchone()[0]
                self._connection.execute(
                    "INSERT INTO _jev_sequence_counters(name,value) VALUES (?,?) "
                    "ON CONFLICT(name) DO UPDATE SET value=MAX(value,excluded.value)",
                    (table, high_water),
                )
            self._connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_kingdee_outbox_task_record "
                "ON kingdee_outbox(source_system, source_record_id, created_at DESC)"
            )
            self._connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_kingdee_outbox_record_lookup "
                "ON kingdee_outbox(source_system, "
                "COALESCE(NULLIF(source_record_id,''), source_document_id), created_at DESC)"
            )
            self._connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_kingdee_outbox_created "
                "ON kingdee_outbox(created_at DESC)"
            )
        self.recover_integration_previews()

    def _ensure_columns(self, table: str, columns: dict[str, str]) -> None:
        existing = {
            str(row[1])
            for row in self._connection.execute(
                f"PRAGMA table_info({table})"
            ).fetchall()
        }
        for name, declaration in columns.items():
            if name not in existing:
                self._connection.execute(
                    f"ALTER TABLE {table} ADD COLUMN {name} {declaration}"
                )

    def _next_sequence(self, db: sqlite3.Connection, table: str) -> int:
        plan = self.dml.allocate_sequence(table)
        if self.engine != "sqlite":
            results = []
            for statement in plan.transaction.statements:
                cursor = db.execute(statement.sql, statement.params)
                if statement.generated_key in {
                    GeneratedKeyStrategy.RETURNING,
                    GeneratedKeyStrategy.OUTPUT_INSERTED,
                }:
                    row = cursor.fetchone()
                    results.append(None if row is None else row[0])
                else:
                    results.append(None)
            value = results[plan.result_statement]
            if value is None:
                raise RuntimeError(f"sequence counter is missing for {table}")
            return int(value)
        statement = plan.transaction.statements[plan.result_statement]
        row = db.execute(statement.sql, statement.params).fetchone()
        if row is None:
            raise RuntimeError(f"sequence counter is missing for {table}")
        return int(row[0])

    def _insert_integration_run(self, db: sqlite3.Connection, summary: dict) -> None:
        sequence = self._next_sequence(db, "integration_runs")
        statement = self.dml.insert_run(summary, sequence, json_dumps(summary))
        db.execute(statement.sql, statement.params)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def workflow_settings(self) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE name = 'workflow'"
            ).fetchone()
        return json_loads(row[0], {}) if row else None

    def save_workflow_settings(self, values: dict[str, Any]) -> None:
        with self._lock, self._connection:
            statement = self.dml.upsert_setting("workflow", json_dumps(values))
            self._connection.execute(statement.sql, statement.params)

    def claim_trigger(self, identity_key: str, payload_hash: str) -> tuple[bool, dict]:
        """Reserve before any network write, across processes and request keys.

        A crash before binding intentionally leaves a blocking reservation.
        Never expire it automatically: the target outcome might be unknown.
        """
        with self._lock, self._connection:
            statement = self.dml.claim_trigger(identity_key, payload_hash, utc_now())
            cursor = self._connection.execute(statement.sql, statement.params)
            created = cursor.rowcount == 1
            row = self._connection.execute(
                "SELECT * FROM integration_trigger_claims WHERE identity_key=?",
                (identity_key,),
            ).fetchone()
        return created, dict(row)

    def bind_trigger_claim(self, identity_key: str, outbox_id: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "UPDATE integration_trigger_claims SET outbox_id=? "
                "WHERE identity_key=? AND outbox_id IS NULL",
                (outbox_id, identity_key),
            )

    def release_bound_trigger_claim(self, identity_key: str, outbox_id: str) -> bool:
        """Release a claim only after the target command is confirmed absent."""
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "DELETE FROM integration_trigger_claims "
                "WHERE identity_key=? AND outbox_id=?",
                (identity_key, outbox_id),
            )
        return cursor.rowcount == 1

    def release_unbound_trigger_claim(
        self, identity_key: str, payload_hash: str
    ) -> bool:
        """Release a reservation only when no target command was created.

        Bound claims remain permanent because a target outcome may already exist.
        Matching the payload prevents one request from clearing another request's
        reservation.
        """
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "DELETE FROM integration_trigger_claims "
                "WHERE identity_key=? AND payload_hash=? AND outbox_id IS NULL",
                (identity_key, payload_hash),
            )
        return cursor.rowcount == 1

    def reclaim_abandoned_request_claim(
        self,
        request_key: str,
        request_hash: str,
        document_identity: str,
        *,
        created_before: str,
    ) -> bool:
        """Recover an old request-only reservation that cannot have written.

        A document identity is reserved before target dispatch. An old request
        claim is safe to remove when either no document claim exists, or the
        document claim is already bound to an outbox (the target command is
        known and the request-only placeholder cannot be the live operation).
        A document claim that is still unbound remains protected because a
        request may be in the preflight window. The age threshold avoids racing
        a live request in the small interval between reservations.
        """
        with self._lock, self._connection:
            document_claim = self._connection.execute(
                "SELECT outbox_id FROM integration_trigger_claims WHERE identity_key=?",
                (document_identity,),
            ).fetchone()
            if document_claim is not None and document_claim[0] is None:
                return False
            cursor = self._connection.execute(
                "DELETE FROM integration_trigger_claims "
                "WHERE identity_key=? AND payload_hash=? AND outbox_id IS NULL "
                "AND created_at<=?",
                (request_key, request_hash, created_before),
            )
        return cursor.rowcount == 1

    def get_trigger_key(self, idempotency_key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT idempotency_key, request_hash, outbox_id, created_at "
                "FROM integration_trigger_keys WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
        return dict(row) if row else None

    def put_trigger_key(
        self, idempotency_key: str, request_hash: str, outbox_id: str
    ) -> None:
        with self._lock, self._connection:
            statement = self.dml.insert_trigger_key(
                idempotency_key, request_hash, outbox_id, utc_now()
            )
            self._connection.execute(statement.sql, statement.params)

    def delete_trigger_key(self, idempotency_key: str, outbox_id: str) -> bool:
        """Forget an idempotency pointer only after its target is gone."""
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "DELETE FROM integration_trigger_keys "
                "WHERE idempotency_key=? AND outbox_id=?",
                (idempotency_key, outbox_id),
            )
        return cursor.rowcount == 1

    def get_by_dedupe_key(self, dedupe_key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM kingdee_outbox WHERE dedupe_key = ?", (dedupe_key,)
            ).fetchone()
        return self._row(row) if row else None

    def setting(self, name: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE name=?",
                (name,),
            ).fetchone()
        return json_loads(row[0], {}) if row else None

    def source_history(
        self, source_system: str, document_type: str, record_id: str
    ) -> list[dict]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM kingdee_outbox WHERE source_system=? AND document_type=? "
                "AND source_document_id=? ORDER BY created_at DESC, sequence DESC",
                (source_system, document_type, record_id),
            ).fetchall()
        return [self._row(row) for row in rows]

    def task_record_history(self, task_id: str, record_id: str) -> list[dict]:
        """Return durable command history without reopening the source task.

        The caller-owned lookup identity is the immutable task id plus the NX
        root RecordID.  Do not read the current task configuration here: the
        task may have been disabled, edited, or removed after dispatch, while
        its command history must remain queryable.
        """
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM kingdee_outbox WHERE source_system=? "
                "AND COALESCE(NULLIF(source_record_id,''), source_document_id)=? "
                "ORDER BY created_at DESC, sequence DESC",
                ("nx-task:" + task_id, record_id),
            ).fetchall()
        return [self._row(row) for row in rows]

    def retire_reconciled_dedupe(self, outbox_id: str) -> None:
        """Keep history intact after live target absence retires its active key."""
        with self._lock, self._connection:
            self._connection.execute(
                "UPDATE kingdee_outbox SET dedupe_key=? WHERE outbox_id=?",
                ("retired:" + outbox_id, outbox_id),
            )

    def command_recovery_state(self, outbox_id: str) -> dict:
        """Counts only; internal identity hashes and payloads stay private."""
        with self._lock:
            claims = self._connection.execute(
                "SELECT COUNT(*) FROM integration_trigger_claims WHERE outbox_id=?",
                (outbox_id,),
            ).fetchone()[0]
            keys = self._connection.execute(
                "SELECT COUNT(*) FROM integration_trigger_keys WHERE outbox_id=?",
                (outbox_id,),
            ).fetchone()[0]
            receipt = self.setting("integration-command-release:" + outbox_id)
        return {"claim_count": claims, "request_key_count": keys, "release": receipt}

    def release_command_dedupe(self, expected: dict, evidence: dict) -> dict:
        """Retire exactly one terminal command and audit in the SAME transaction.

        Uses portable DML and the existing evidence/settings tables on all three
        storage engines. Failure anywhere rolls back keys AND the audit record.
        The caller owns the exclusive dispatch gate (or the trigger record lock).
        """
        from jev_workspace.core.integrations.command_recovery import TERMINAL_STATUSES

        command_id = expected["outbox_id"]
        with self._lock, self._connection:
            prior = self._connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE name=?",
                ("integration-command-release:" + command_id,),
            ).fetchone()
            if prior:
                return {**json_loads(prior[0], {}), "already_released": True}
            row = self._connection.execute(
                "SELECT * FROM kingdee_outbox WHERE outbox_id=?", (command_id,)
            ).fetchone()
            compared = ("source_system", "dedupe_key", "status", "updated_at",
                        "attempt_count", "kingdee_fid")
            if row is None or any(row[key] != expected.get(key) for key in compared):
                raise ValueError("命令状态已变化，请重新核查。")
            if row["status"] not in TERMINAL_STATUSES:
                raise ValueError("命令仍在排队或执行，不能解除重投限制。")
            # Older releases retired the outbox but left some request pointers.
            # They can be cleaned through the same scoped, verified operation.
            if not str(row["dedupe_key"]).startswith("retired:"):
                cursor = self._connection.execute(
                    "UPDATE kingdee_outbox SET dedupe_key=? WHERE outbox_id=? "
                    "AND dedupe_key=? AND status=? AND updated_at=? AND attempt_count=?",
                    ("retired:" + command_id, command_id, row["dedupe_key"],
                     row["status"], row["updated_at"], row["attempt_count"]),
                )
                if cursor.rowcount != 1:
                    raise ValueError("命令被并发修改，请重新核查。")
            claims = self._connection.execute(
                "DELETE FROM integration_trigger_claims WHERE outbox_id=?", (command_id,)
            ).rowcount
            keys = self._connection.execute(
                "DELETE FROM integration_trigger_keys WHERE outbox_id=?", (command_id,)
            ).rowcount
            receipt = {
                "command_id": command_id, "task_id": evidence["task_id"],
                "source_record_id": row["source_record_id"] or row["source_document_id"],
                "released": True, "already_released": False,
                "new_dispatch_started": False, "released_at": evidence["created_at"],
                "mode": evidence["snapshot"]["mode"], "reason": evidence["detail"],
                "author": evidence["author"], "evidence_id": evidence["evidence_id"],
                "released_claim_count": claims, "released_request_key_count": keys,
            }
            audit = {key: value for key, value in evidence.items() if key != "snapshot"}
            audit["snapshot_json"] = json_dumps({**evidence["snapshot"], "release": receipt})
            sequence = self._next_sequence(self._connection, "integration_test_evidence")
            statement = self.dml.insert_evidence(audit, sequence)
            self._connection.execute(statement.sql, statement.params)
            statement = self.dml.upsert_setting(
                "integration-command-release:" + command_id, json_dumps(receipt)
            )
            self._connection.execute(statement.sql, statement.params)
        return receipt

    def latest_task_record(self, task_id: str, record_id: str):
        # Never load/deserialise every historical request to locate one command.
        where = ("source_system=? AND "
                 "COALESCE(NULLIF(source_record_id,''), source_document_id)=?")
        args = ("nx-task:" + task_id, record_id)
        with self._lock:
            row = self._connection.execute(
                "SELECT outbox_id FROM kingdee_outbox WHERE " + where
                + " ORDER BY created_at DESC, sequence DESC LIMIT 1", args,
            ).fetchone()
            count = self._connection.execute(
                "SELECT COUNT(*) FROM kingdee_outbox WHERE " + where, args,
            ).fetchone()[0]
        return (row[0] if row else None), count

    def integration_execution_records(
        self, task_id: str, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Return a redacted, task-scoped execution projection.

        Payload and response bodies deliberately stay inside the store.  The
        execution menu only needs status, target identifiers, errors and timing.
        """
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("执行记录查询上限为 1~500。")
        with self._lock:
            rows = self._connection.execute(
                "SELECT outbox_id, source_record_id, source_document_id, "
                "source_document_no, document_type, status, attempt_count, dedupe_key, "
                "kingdee_fid, kingdee_bill_no, kingdee_save_status, "
                "kingdee_submit_status, kingdee_audit_status, error_code, "
                "error_message, performance_json, created_at, updated_at, finished_at, "
                "CASE WHEN EXISTS (SELECT 1 FROM integration_trigger_claims c "
                "WHERE c.outbox_id=kingdee_outbox.outbox_id) OR EXISTS "
                "(SELECT 1 FROM integration_trigger_keys k WHERE k.outbox_id=kingdee_outbox.outbox_id) "
                "THEN 1 ELSE 0 END AS has_dedupe_pointers "
                "FROM kingdee_outbox WHERE source_system=? "
                "ORDER BY created_at DESC, sequence DESC LIMIT ?",
                ("nx-task:" + task_id, limit),
            ).fetchall()
        return [
            {
                "command_id": row["outbox_id"],
                "dedupe_retired": (str(row["dedupe_key"]).startswith("retired:")
                                   and not row["has_dedupe_pointers"]),
                "source_record_id": row["source_record_id"] or row["source_document_id"],
                "source_document_no": row["source_document_no"],
                "document_type": row["document_type"],
                "status": row["status"],
                "attempt_count": row["attempt_count"],
                "kingdee_fid": row["kingdee_fid"],
                "kingdee_bill_no": row["kingdee_bill_no"],
                "kingdee_save_status": row["kingdee_save_status"],
                "kingdee_submit_status": row["kingdee_submit_status"],
                "kingdee_audit_status": row["kingdee_audit_status"],
                "error_code": row["error_code"],
                "error_message": row["error_message"],
                "performance": json_loads(row["performance_json"], {}),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "finished_at": row["finished_at"],
            }
            for row in rows
        ]

    def add_integration_test_evidence(self, item: dict[str, Any]) -> dict[str, Any]:
        required = {"evidence_id", "task_id", "task_version", "kind", "title", "detail", "status", "author"}
        if not required.issubset(item):
            raise ValueError("联调证据字段不完整。")
        row = {
            "evidence_id": str(item["evidence_id"]),
            "task_id": str(item["task_id"]),
            "task_version": int(item["task_version"]),
            "kind": str(item["kind"]),
            "title": str(item["title"]),
            "detail": str(item["detail"]),
            "status": str(item["status"]),
            "source_record_id": item.get("source_record_id"),
            "command_id": item.get("command_id"),
            "supersedes_id": item.get("supersedes_id"),
            "created_at": item.get("created_at") or utc_now(),
            "author": str(item["author"]),
            "snapshot_json": json_dumps(item.get("snapshot") or {}),
        }
        with self._lock, self._connection:
            sequence = self._next_sequence(self._connection, "integration_test_evidence")
            statement = self.dml.insert_evidence(row, sequence)
            self._connection.execute(statement.sql, statement.params)
        return self._evidence_public(row)

    def integration_test_evidence(
        self, task_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("联调证据查询上限为 1~500。")
        query = "SELECT * FROM integration_test_evidence"
        args: list[Any] = []
        if task_id:
            query += " WHERE task_id=?"
            args.append(task_id)
        query += " ORDER BY created_at DESC, sequence DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._connection.execute(query, args).fetchall()
        return [self._evidence_public(dict(row)) for row in rows]

    @staticmethod
    def _evidence_public(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "evidence_id": row["evidence_id"],
            "task_id": row["task_id"],
            "task_version": row["task_version"],
            "kind": row["kind"],
            "title": row["title"],
            "detail": row["detail"],
            "status": row["status"],
            "source_record_id": row.get("source_record_id"),
            "command_id": row.get("command_id"),
            "supersedes_id": row.get("supersedes_id"),
            "created_at": row["created_at"],
            "author": row["author"],
            "snapshot": json_loads(row.get("snapshot_json") or "{}", {}),
        }

    def bind_source_record_id(
        self, outbox_id: str, source_system: str, record_id: str
    ) -> dict[str, Any] | None:
        """Attach the caller-owned NX RecordID without changing the stable source key.

        This is safe for deduplicated commands: the task/selector claim has already
        proven which durable outbox row belongs to the request.  A conflicting
        existing RecordID is never overwritten.
        """
        value = str(record_id).strip()
        if not value:
            raise ValueError("source record id cannot be empty")
        with self._lock, self._connection:
            row = self._connection.execute(
                "SELECT source_system, source_record_id FROM kingdee_outbox WHERE outbox_id=?",
                (outbox_id,),
            ).fetchone()
            if row is None:
                return None
            if row["source_system"] != source_system:
                raise ValueError(
                    "source record identity does not match the command source"
                )
            existing = str(row["source_record_id"] or "").strip()
            if existing and existing != value:
                raise ValueError(
                    "source record identity is already bound to another RecordID"
                )
            if not existing:
                self._connection.execute(
                    "UPDATE kingdee_outbox SET source_record_id=?, updated_at=? WHERE outbox_id=?",
                    (value, utc_now(), outbox_id),
                )
        return self.get(outbox_id)

    @staticmethod
    def _setting_json(name: str, value: dict) -> str:
        return json_dumps(compact_task_setting(name, value))

    def put_setting(self, name: str, value: dict[str, Any]) -> None:
        with self._lock, self._connection:
            statement = self.dml.upsert_setting(name, self._setting_json(name, value))
            self._connection.execute(statement.sql, statement.params)

    def compare_and_put_setting(
        self, name: str, expected: dict | None, value: dict
    ) -> None:
        """Reject stale configuration editors, including writers in another process."""
        try:
            with self._lock, self._connection:
                self._connection.execute("BEGIN IMMEDIATE")
                lookup = self.dml.get_setting(name, for_update=True)
                row = self._connection.execute(lookup.sql, lookup.params).fetchone()
                current = json_loads(row[0], {}) if row else None
                if current != expected:
                    raise ValueError("配置已被其他操作修改，请重新载入后再保存。")
                statement = (self.dml.insert_setting(name, self._setting_json(name, value)) if row is None
                             else self.dml.upsert_setting(name, self._setting_json(name, value)))
                self._connection.execute(statement.sql, statement.params)
        except Exception as exc:
            # Under MySQL READ COMMITTED an absent key has no gap lock. A unique
            # insert, not an upsert, makes concurrent initialization lose safely.
            if type(exc).__name__ == "IntegrityError" and expected is None:
                raise ValueError("配置已被其他操作创建，请重新载入后再保存。") from exc
            raise

    def compare_and_archive_setting(self, name: str, expected: dict, value: dict,
                                    archive_name: str, archive: dict) -> None:
        """Atomically insert immutable history and advance its live setting pointer.

        Uses the same shared SQLite/MSSQL/MySQL transaction and CAS as settings.
        No overwrite/upsert for history: a collision must roll back both writes.
        """
        if name == archive_name:
            raise ValueError("历史归档不能覆盖当前配置。")
        with self._lock, self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            lookup = self.dml.get_setting(name, for_update=True)
            row = self._connection.execute(lookup.sql, lookup.params).fetchone()
            current = json_loads(row[0], {}) if row else None
            if current != expected:
                raise ValueError("配置已被其他操作修改，请重新载入后再归档。")
            statement = self.dml.insert_setting(archive_name, json_dumps(archive))
            self._connection.execute(statement.sql, statement.params)
            statement = self.dml.upsert_setting(name, self._setting_json(name, value))
            self._connection.execute(statement.sql, statement.params)

    def compare_and_archive_settings(self, expected: dict, replacements: dict,
                                     archive_name: str, archive: dict) -> None:
        """Atomic maintenance across named settings, with immutable pre-change evidence."""
        if set(expected) != set(replacements) or not expected or archive_name in expected:
            raise ValueError("维护配置范围不匹配。")
        with self._lock, self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            existing = {}
            for name in sorted(expected):
                lookup = self.dml.get_setting(name, for_update=True)
                row = self._connection.execute(lookup.sql, lookup.params).fetchone()
                existing[name] = row is not None
                if (json_loads(row[0], {}) if row else None) != expected[name]:
                    raise ValueError("配置已被其他操作修改，请重新预览后维护。")
            statement = self.dml.insert_setting(archive_name, json_dumps(archive))
            self._connection.execute(statement.sql, statement.params)
            for name, value in replacements.items():
                if value is None:
                    statement = self.dml.delete_setting(name)
                elif existing[name]:
                    statement = self.dml.upsert_setting(name, self._setting_json(name, value))
                else:
                    statement = self.dml.insert_setting(name, self._setting_json(name, value))
                self._connection.execute(statement.sql, statement.params)

    def put_integration_run(self, summary: dict) -> None:
        """Insert historical/imported records only; lifecycle updates require ownership."""
        with self._lock, self._connection:
            self._insert_integration_run(self._connection, summary)

    def begin_integration_preview(
        self, summary: dict, owner: str, *, lease_seconds: float = 120
    ) -> None:
        if (
            summary.get("mode") != "preview_only"
            or summary.get("status") != "running"
            or summary.get("target_written") is not False
            or summary.get("dispatch_allowed") is not False
            or not owner
            or lease_seconds <= 0
        ):
            raise ValueError("无效的只读预览运行记录。")
        with self._lock, self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            self._insert_integration_run(self._connection, summary)
            statement = self.dml.insert_preview_lease(
                summary["run_id"], owner, time.time() + lease_seconds
            )
            self._connection.execute(statement.sql, statement.params)

    def renew_integration_preview(
        self, run_id: str, owner: str, *, lease_seconds: float = 120
    ) -> bool:
        if lease_seconds <= 0:
            raise ValueError("预览租约时长必须大于零。")
        with self._lock, self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            now = time.time()
            statement = self.dml.renew_preview_lease(
                run_id, owner, expires_at=now + lease_seconds, active_after=now
            )
            cursor = self._connection.execute(statement.sql, statement.params)
            return cursor.rowcount == 1

    def finish_integration_preview(
        self,
        run_id: str,
        owner: str,
        outcome: dict,
        *,
        expected_settings: dict | None = None,
    ) -> bool:
        if outcome.get("status") not in {
            "sample_validated",
            "empty",
            "blocked",
            "failed",
        }:
            raise ValueError("无效的预览终态。")
        # Only non-sensitive counters are accepted; caller cannot replace identity or safety flags.
        allowed = {
            "status",
            "source_count",
            "matched_count",
            "document_count",
            "error_count",
            "source_document_count",
            "has_more",
            "read_count",
        }
        with self._lock, self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            lookup = self.dml.owned_preview(run_id, owner, time.time())
            row = self._connection.execute(lookup.sql, lookup.params).fetchone()
            if row is None:
                return False
            summary = json_loads(row[0], {})
            if (
                summary.get("status") != "running"
                or summary.get("mode") != "preview_only"
            ):
                return False
            summary.update({key: outcome[key] for key in allowed if key in outcome})
            if expected_settings is not None:
                from jev_workspace.core.kingdee.mapping import fingerprint

                for name, expected_hash in expected_settings.items():
                    lookup = self.dml.get_setting(name)
                    current = self._connection.execute(lookup.sql, lookup.params).fetchone()
                    if (
                        current is None
                        or fingerprint(execution_setting(name, json_loads(current[0], {}))) != expected_hash
                    ):
                        summary.update(
                            status="blocked",
                            error_code="task_configuration_changed",
                            document_count=0,
                            matched_count=0,
                            has_more=False,
                            error_count=1,
                        )
                        break
            summary["finished_at"] = utc_now()
            update = self.dml.update_run_summary(run_id, json_dumps(summary))
            self._connection.execute(update.sql, update.params)
            delete = self.dml.delete_preview_lease(run_id)
            self._connection.execute(delete.sql, delete.params)
            return True

    def recover_integration_previews(self) -> int:
        """Reconcile expired owned previews only. Never retry, collect, or dispatch."""
        with self._lock, self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            lookup = self.dml.expired_previews(time.time())
            rows = self._connection.execute(lookup.sql, lookup.params).fetchall()
            count = 0
            for row in rows:
                summary = json_loads(row["summary_json"], {})
                if (
                    summary.get("mode") == "preview_only"
                    and summary.get("status") == "running"
                    and summary.get("target_written") is False
                    and summary.get("dispatch_allowed") is False
                ):
                    summary.update(
                        status="interrupted",
                        finished_at=utc_now(),
                        error_code="preview_lease_expired",
                        error_count=1,
                        message="预览心跳已过期，结果未确认；可手动重新预览，未执行目标投递。",
                    )
                    update = self.dml.update_run_summary(
                        row["run_id"], json_dumps(summary)
                    )
                    self._connection.execute(update.sql, update.params)
                    count += 1
                delete = self.dml.delete_preview_lease(row["run_id"])
                self._connection.execute(delete.sql, delete.params)
            return count

    def freeze_integration_preparation(
        self, snapshot: dict, summary: dict, expected_settings: dict
    ) -> None:
        """Atomically freeze a local review snapshot and its public, redacted receipt.

        No overwrite API: a later preparation receives a new run ID. This is not
        delivery idempotency and never enqueues a legacy Kingdee outbox item.
        """
        with self._lock, self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            for name, expected in expected_settings.items():
                lookup = self.dml.get_setting(name)
                row = self._connection.execute(lookup.sql, lookup.params).fetchone()
                if row is None or execution_setting(name, json_loads(row[0], {})) != expected:
                    raise ValueError(
                        "读取期间配置或连接已改变，请重新保存并预检；未生成冻结批次。"
                    )
            statement = self.dml.insert_preparation(
                summary["run_id"], json_dumps(snapshot)
            )
            self._connection.execute(statement.sql, statement.params)
            self._insert_integration_run(self._connection, summary)

    def integration_preparation(self, run_id: str) -> dict | None:
        """Local-only payload access; never expose this through the status API."""
        with self._lock:
            statement = self.dml.get_preparation(run_id)
            row = self._connection.execute(statement.sql, statement.params).fetchone()
        return json_loads(row[0], {}) if row else None

    def integration_run(self, run_id: str) -> dict | None:
        self.recover_integration_previews()
        with self._lock:
            statement = self.dml.get_run(run_id)
            row = self._connection.execute(statement.sql, statement.params).fetchone()
        return json_loads(row[0], {}) if row else None

    def integration_runs(self, config_id: str, limit: int = 20) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("运行记录查询上限为 1~100。")
        self.recover_integration_previews()
        with self._lock:
            statement = self.dml.list_runs(config_id, limit)
            rows = self._connection.execute(statement.sql, statement.params).fetchall()
        return [json_loads(row[0], {}) for row in rows]

    def connection_unresolved_commands(self, kind: str, identifier: str, task_ids: set[str]) -> list[dict]:
        """Read all nonclosed commands, including ones whose task was archived."""
        with self._lock:
            rows = self._connection.execute(
                "SELECT outbox_id, source_system, status, dedupe_key FROM kingdee_outbox "
                "WHERE status NOT IN ('saved','submitted','audited','completed')"
            ).fetchall()
        result = []
        for row in rows:
            if str(row["dedupe_key"]).startswith("retired:"):
                continue
            binding = self.setting("integration-command-target:" + row["outbox_id"]) or {}
            task_id = str(row["source_system"]).removeprefix("nx-task:")
            if (kind == "target" and binding.get("profile_id") == identifier
                    or str(row["source_system"]).startswith("nx-task:") and task_id in task_ids):
                result.append({"command_id": row["outbox_id"], "task_id": task_id, "status": row["status"]})
        return result

    def delete_setting(self, name: str) -> None:
        with self._lock, self._connection:
            statement = self.dml.delete_setting(name)
            self._connection.execute(statement.sql, statement.params)

    def archive_and_delete_setting(self, name: str, expected: dict, archive_name: str) -> None:
        """Atomically keep a recovery snapshot and reject concurrent config changes."""
        with self._lock, self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            lookup = self.dml.get_setting(name, for_update=True)
            row = self._connection.execute(lookup.sql, lookup.params).fetchone()
            if row is None or json_loads(row[0], {}) != expected:
                raise ValueError("配置已被其他操作修改或删除，请刷新后重试。")
            archive = self.dml.insert_setting(
                archive_name, json_dumps({"deleted_at": utc_now(), "config": expected})
            )
            self._connection.execute(archive.sql, archive.params)
            delete = self.dml.delete_setting(name)
            self._connection.execute(delete.sql, delete.params)

    def settings(self, prefix: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE substr(name,1,?)=? ORDER BY name",
                (len(prefix), prefix),
            ).fetchall()
        return [json_loads(row[0], {}) for row in rows]

    def settings_page(self, prefix: str, *, after: str = "", limit: int = 51) -> list[dict[str, Any]]:
        """Bounded keyset page; caller supplies a fixed namespace, not SQL."""
        if not prefix or (after and not after.startswith(prefix)) or type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("Invalid settings page")
        with self._lock:
            rows = self._connection.execute(
                "SELECT name,value_json FROM kingdee_settings "
                "WHERE substr(name,1,?)=? AND name>? ORDER BY name LIMIT ?",
                (len(prefix), prefix, after or prefix, limit),
            ).fetchall()
        return [{"name": row[0], "value": json_loads(row[1], {})} for row in rows]

    def get(self, outbox_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM kingdee_outbox WHERE outbox_id = ?", (outbox_id,)
            ).fetchone()
        return self._row(row) if row else None

    @measured("outbox_persist")
    def create(self, values: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._connection:
            sequence = self._next_sequence(self._connection, "kingdee_outbox")
            statement = self.dml.insert_outbox(values, sequence)
            self._connection.execute(statement.sql, statement.params)
        return self.get(values["outbox_id"]) or {}

    @measured("outbox_persist")
    def update(self, outbox_id: str, **changes: Any) -> dict[str, Any] | None:
        allowed = {
            "status",
            "workflow_target",
            "attempt_count",
            "next_retry_at",
            "kingdee_fid",
            "kingdee_bill_no",
            "kingdee_save_status",
            "kingdee_submit_status",
            "kingdee_audit_status",
            "kingdee_push_status",
            "kingdee_source_fid",
            "kingdee_source_entry_id",
            "kingdee_downstream_status",
            "kingdee_voucher_status",
            "response_json",
            "performance_json",
            "error_code",
            "error_message",
            "finished_at",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"unsupported Kingdee outbox fields: {sorted(unknown)}")
        if "response_json" in changes and not isinstance(changes["response_json"], str):
            changes["response_json"] = json_dumps(changes["response_json"])
        changes["updated_at"] = utc_now()
        statement = self.dml.update_outbox(outbox_id, changes)
        with self._lock, self._connection:
            self._connection.execute(statement.sql, statement.params)
        return self.get(outbox_id)

    def stats(self) -> dict[str, int]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT status, COUNT(*) AS count FROM kingdee_outbox GROUP BY status"
            ).fetchall()
        result = {str(row["status"]): int(row["count"]) for row in rows}
        result["total"] = sum(result.values())
        return result

    @staticmethod
    def payload_hash(payload: dict[str, Any]) -> str:
        return hashlib.sha256(json_dumps(payload).encode("utf-8")).hexdigest()

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "outbox_id": row["outbox_id"],
            "dedupe_key": row["dedupe_key"],
            "request_id": row["request_id"],
            "source_system": row["source_system"],
            "document_type": row["document_type"],
            "form_id": row["form_id"],
            "source_document_id": row["source_document_id"],
            "source_record_id": row["source_record_id"] or row["source_document_id"],
            "source_document_no": row["source_document_no"],
            "source_version": row["source_version"],
            "mapping_version": row["mapping_version"],
            "data": json_loads(row["payload_json"], {}),
            "payload_sha256": row["payload_sha256"],
            "status": row["status"],
            "workflow_target": row["workflow_target"],
            "push_options": json_loads(row["push_options_json"], {}),
            "attempt_count": row["attempt_count"],
            "next_retry_at": row["next_retry_at"],
            "kingdee_fid": row["kingdee_fid"],
            "kingdee_bill_no": row["kingdee_bill_no"],
            "kingdee_save_status": row["kingdee_save_status"],
            "kingdee_submit_status": row["kingdee_submit_status"],
            "kingdee_audit_status": row["kingdee_audit_status"],
            "kingdee_push_status": row["kingdee_push_status"],
            "kingdee_source_fid": row["kingdee_source_fid"],
            "kingdee_source_entry_id": row["kingdee_source_entry_id"],
            "kingdee_downstream_status": row["kingdee_downstream_status"],
            "kingdee_voucher_status": row["kingdee_voucher_status"],
            "response": json_loads(row["response_json"], {}),
            "performance": json_loads(row["performance_json"], {}),
            "error_code": row["error_code"],
            "error_message": row["error_message"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "finished_at": row["finished_at"],
        }
