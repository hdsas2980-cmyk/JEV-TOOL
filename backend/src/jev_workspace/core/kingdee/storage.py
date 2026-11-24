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

from jev_workspace.core.integrations.execution_scope import measured
from jev_workspace.core.persistence import json_dumps, json_loads, utc_now


class KingdeeStore:
    """Persist one durable outbox and its idempotency key."""

    def __init__(self, path: str | Path = ":memory:") -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).expanduser().resolve().parent.mkdir(
                parents=True, exist_ok=True
            )
        self._connection = sqlite3.connect(self.path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._initialize()

    def _initialize(self) -> None:
        with self._lock, self._connection:
            if self.path != ":memory:":
                self._connection.execute("PRAGMA journal_mode = WAL")
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS kingdee_outbox (
                    outbox_id TEXT PRIMARY KEY,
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
                CREATE TABLE IF NOT EXISTS integration_runs (
                    run_id TEXT PRIMARY KEY,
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
                }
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

    def _ensure_columns(self, columns: dict[str, str]) -> None:
        existing = {
            str(row[1])
            for row in self._connection.execute(
                "PRAGMA table_info(kingdee_outbox)"
            ).fetchall()
        }
        for name, declaration in columns.items():
            if name not in existing:
                self._connection.execute(
                    f"ALTER TABLE kingdee_outbox ADD COLUMN {name} {declaration}"
                )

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
            self._connection.execute(
                "INSERT INTO kingdee_settings(name, value_json) VALUES ('workflow', ?) "
                "ON CONFLICT(name) DO UPDATE SET value_json = excluded.value_json",
                (json_dumps(values),),
            )

    def claim_trigger(self, identity_key: str, payload_hash: str) -> tuple[bool, dict]:
        """Reserve before any network write, across processes and request keys.

        A crash before binding intentionally leaves a blocking reservation.
        Never expire it automatically: the target outcome might be unknown.
        """
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "INSERT OR IGNORE INTO integration_trigger_claims "
                "(identity_key,payload_hash,created_at) VALUES (?,?,?)",
                (identity_key, payload_hash, utc_now()),
            )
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
            self._connection.execute(
                "INSERT INTO integration_trigger_keys(idempotency_key, request_hash, outbox_id, created_at) "
                "VALUES (?, ?, ?, ?)",
                (idempotency_key, request_hash, outbox_id, utc_now()),
            )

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
                "AND source_document_id=? ORDER BY created_at DESC, rowid DESC",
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
                "ORDER BY created_at DESC, rowid DESC",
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

    def latest_task_record(self, task_id: str, record_id: str):
        # Never load/deserialise every historical request to locate one command.
        where = ("source_system=? AND "
                 "COALESCE(NULLIF(source_record_id,''), source_document_id)=?")
        args = ("nx-task:" + task_id, record_id)
        with self._lock:
            row = self._connection.execute(
                "SELECT outbox_id FROM kingdee_outbox WHERE " + where
                + " ORDER BY created_at DESC, rowid DESC LIMIT 1", args,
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
                "source_document_no, document_type, status, attempt_count, "
                "kingdee_fid, kingdee_bill_no, kingdee_save_status, "
                "kingdee_submit_status, kingdee_audit_status, error_code, "
                "error_message, performance_json, created_at, updated_at, finished_at "
                "FROM kingdee_outbox WHERE source_system=? "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?",
                ("nx-task:" + task_id, limit),
            ).fetchall()
        return [
            {
                "command_id": row["outbox_id"],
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
            self._connection.execute(
                "INSERT INTO integration_test_evidence("
                "evidence_id,task_id,task_version,kind,title,detail,status,"
                "source_record_id,command_id,supersedes_id,created_at,author,snapshot_json) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                tuple(row.values()),
            )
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
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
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

    def put_setting(self, name: str, value: dict[str, Any]) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO kingdee_settings(name,value_json) VALUES (?,?) "
                "ON CONFLICT(name) DO UPDATE SET value_json=excluded.value_json",
                (name, json_dumps(value)),
            )

    def compare_and_put_setting(
        self, name: str, expected: dict | None, value: dict
    ) -> None:
        """Reject stale configuration editors, including writers in another process."""
        with self._lock, self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            row = self._connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE name=?",
                (name,),
            ).fetchone()
            current = json_loads(row[0], {}) if row else None
            if current != expected:
                raise ValueError("配置已被其他操作修改，请重新载入后再保存。")
            self._connection.execute(
                "INSERT INTO kingdee_settings(name,value_json) VALUES (?,?) "
                "ON CONFLICT(name) DO UPDATE SET value_json=excluded.value_json",
                (name, json_dumps(value)),
            )

    def put_integration_run(self, summary: dict) -> None:
        """Insert historical/imported records only; lifecycle updates require ownership."""
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO integration_runs(run_id,config_id,started_at,summary_json) VALUES (?,?,?,?)",
                (
                    summary["run_id"],
                    summary["config_id"],
                    summary["started_at"],
                    json_dumps(summary),
                ),
            )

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
            self._connection.execute(
                "INSERT INTO integration_runs(run_id,config_id,started_at,summary_json) VALUES (?,?,?,?)",
                (
                    summary["run_id"],
                    summary["config_id"],
                    summary["started_at"],
                    json_dumps(summary),
                ),
            )
            self._connection.execute(
                "INSERT INTO integration_preview_leases(run_id,owner,expires_at) VALUES (?,?,?)",
                (summary["run_id"], owner, time.time() + lease_seconds),
            )

    def renew_integration_preview(
        self, run_id: str, owner: str, *, lease_seconds: float = 120
    ) -> bool:
        if lease_seconds <= 0:
            raise ValueError("预览租约时长必须大于零。")
        with self._lock, self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            now = time.time()
            cursor = self._connection.execute(
                "UPDATE integration_preview_leases SET expires_at=? WHERE run_id=? AND owner=? AND expires_at>?",
                (now + lease_seconds, run_id, owner, now),
            )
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
            row = self._connection.execute(
                "SELECT r.summary_json FROM integration_runs r JOIN integration_preview_leases l "
                "ON r.run_id=l.run_id WHERE r.run_id=? AND l.owner=? AND l.expires_at>?",
                (run_id, owner, time.time()),
            ).fetchone()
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
                    current = self._connection.execute(
                        "SELECT value_json FROM kingdee_settings WHERE name=?",
                        (name,),
                    ).fetchone()
                    if (
                        current is None
                        or fingerprint(json_loads(current[0], {})) != expected_hash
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
            self._connection.execute(
                "UPDATE integration_runs SET summary_json=? WHERE run_id=?",
                (json_dumps(summary), run_id),
            )
            self._connection.execute(
                "DELETE FROM integration_preview_leases WHERE run_id=?", (run_id,)
            )
            return True

    def recover_integration_previews(self) -> int:
        """Reconcile expired owned previews only. Never retry, collect, or dispatch."""
        with self._lock, self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            rows = self._connection.execute(
                "SELECT r.run_id,r.summary_json FROM integration_runs r JOIN integration_preview_leases l "
                "ON r.run_id=l.run_id WHERE l.expires_at<=?",
                (time.time(),),
            ).fetchall()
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
                    self._connection.execute(
                        "UPDATE integration_runs SET summary_json=? WHERE run_id=?",
                        (json_dumps(summary), row["run_id"]),
                    )
                    count += 1
                self._connection.execute(
                    "DELETE FROM integration_preview_leases WHERE run_id=?",
                    (row["run_id"],),
                )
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
                row = self._connection.execute(
                    "SELECT value_json FROM kingdee_settings WHERE name=?",
                    (name,),
                ).fetchone()
                if row is None or json_loads(row[0], {}) != expected:
                    raise ValueError(
                        "读取期间配置或连接已改变，请重新保存并预检；未生成冻结批次。"
                    )
            self._connection.execute(
                "INSERT INTO integration_preparations(run_id,snapshot_json) VALUES (?,?)",
                (summary["run_id"], json_dumps(snapshot)),
            )
            self._connection.execute(
                "INSERT INTO integration_runs(run_id,config_id,started_at,summary_json) VALUES (?,?,?,?)",
                (
                    summary["run_id"],
                    summary["config_id"],
                    summary["started_at"],
                    json_dumps(summary),
                ),
            )

    def integration_preparation(self, run_id: str) -> dict | None:
        """Local-only payload access; never expose this through the status API."""
        with self._lock:
            row = self._connection.execute(
                "SELECT snapshot_json FROM integration_preparations WHERE run_id=?",
                (run_id,),
            ).fetchone()
        return json_loads(row[0], {}) if row else None

    def integration_run(self, run_id: str) -> dict | None:
        self.recover_integration_previews()
        with self._lock:
            row = self._connection.execute(
                "SELECT summary_json FROM integration_runs WHERE run_id=?",
                (run_id,),
            ).fetchone()
        return json_loads(row[0], {}) if row else None

    def integration_runs(self, config_id: str, limit: int = 20) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("运行记录查询上限为 1~100。")
        self.recover_integration_previews()
        with self._lock:
            rows = self._connection.execute(
                "SELECT summary_json FROM integration_runs WHERE config_id=? ORDER BY started_at DESC, rowid DESC LIMIT ?",
                (config_id, limit),
            ).fetchall()
        return [json_loads(row[0], {}) for row in rows]

    def delete_setting(self, name: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM kingdee_settings WHERE name=?", (name,)
            )

    def archive_and_delete_setting(self, name: str, expected: dict, archive_name: str) -> None:
        """Atomically keep a recovery snapshot and reject concurrent config changes."""
        with self._lock, self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            row = self._connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE name=?", (name,)
            ).fetchone()
            if row is None or json_loads(row[0], {}) != expected:
                raise ValueError("配置已被其他操作修改或删除，请刷新后重试。")
            self._connection.execute(
                "INSERT INTO kingdee_settings(name,value_json) VALUES (?,?)",
                (archive_name, json_dumps({"deleted_at": utc_now(), "config": expected})),
            )
            self._connection.execute("DELETE FROM kingdee_settings WHERE name=?", (name,))

    def settings(self, prefix: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE substr(name,1,?)=? ORDER BY name",
                (len(prefix), prefix),
            ).fetchall()
        return [json_loads(row[0], {}) for row in rows]

    def get(self, outbox_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM kingdee_outbox WHERE outbox_id = ?", (outbox_id,)
            ).fetchone()
        return self._row(row) if row else None

    @measured("outbox_persist")
    def create(self, values: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO kingdee_outbox(
                    outbox_id, dedupe_key, request_id, source_system, document_type,
                    form_id, source_document_id, source_record_id, source_document_no, source_version,
                    mapping_version, payload_json, payload_sha256, status, workflow_target, push_options_json,
                    attempt_count, next_retry_at, kingdee_fid, kingdee_bill_no,
                    kingdee_save_status, kingdee_submit_status, kingdee_audit_status,
                    kingdee_push_status, kingdee_source_fid, kingdee_source_entry_id,
                    kingdee_downstream_status, kingdee_voucher_status,
                    response_json, error_code, error_message,
                    created_at, updated_at, finished_at
                ) VALUES(
                    :outbox_id, :dedupe_key, :request_id, :source_system, :document_type,
                    :form_id, :source_document_id, :source_record_id, :source_document_no, :source_version,
                    :mapping_version, :payload_json, :payload_sha256, :status, :workflow_target, :push_options_json,
                    :attempt_count, :next_retry_at, :kingdee_fid, :kingdee_bill_no,
                    :kingdee_save_status, :kingdee_submit_status, :kingdee_audit_status,
                    :kingdee_push_status, :kingdee_source_fid, :kingdee_source_entry_id,
                    :kingdee_downstream_status, :kingdee_voucher_status,
                    :response_json, :error_code, :error_message,
                    :created_at, :updated_at, :finished_at
                )
                """,
                {
                    "push_options_json": "{}",
                    "source_record_id": values.get("source_record_id")
                    or values.get("source_document_id"),
                    **values,
                },
            )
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
        assignments = ", ".join(f"{key} = ?" for key in changes)
        with self._lock, self._connection:
            self._connection.execute(
                f"UPDATE kingdee_outbox SET {assignments} WHERE outbox_id = ?",
                [*changes.values(), outbox_id],
            )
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
