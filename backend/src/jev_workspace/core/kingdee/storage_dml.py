"""Kingdee repository DML plans; external engines remain non-executable."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from jev_workspace.storage_dml import (
    ConflictStrategy,
    GeneratedKeyStrategy,
    SqlStatement,
    StorageDmlDialect,
    TransactionPlan,
)

OUTBOX_COLUMNS = (
    "outbox_id", "sequence", "dedupe_key", "request_id", "source_system",
    "document_type", "form_id", "source_document_id", "source_record_id",
    "source_document_no", "source_version", "mapping_version", "payload_json",
    "payload_sha256", "status", "workflow_target", "push_options_json",
    "attempt_count", "next_retry_at", "kingdee_fid", "kingdee_bill_no",
    "kingdee_save_status", "kingdee_submit_status", "kingdee_audit_status",
    "kingdee_push_status", "kingdee_source_fid", "kingdee_source_entry_id",
    "kingdee_downstream_status", "kingdee_voucher_status", "response_json",
    "error_code", "error_message", "performance_json", "created_at", "updated_at", "finished_at",
)
EVIDENCE_COLUMNS = (
    "evidence_id", "sequence", "task_id", "task_version", "kind", "title",
    "detail", "status", "source_record_id", "command_id", "supersedes_id",
    "created_at", "author", "snapshot_json",
)


@dataclass(frozen=True)
class SequenceAllocationPlan:
    transaction: TransactionPlan
    result_statement: int


class KingdeeDmlPlan:
    def __init__(self, engine: str):
        self.dialect = StorageDmlDialect(engine)

    @property
    def engine(self) -> str:
        return self.dialect.engine

    def allocate_sequence(self, counter: str) -> SequenceAllocationPlan:
        q = self.dialect.quote
        mark = self.dialect.placeholder
        if self.engine == "sqlite":
            statements = (SqlStatement(
                f"UPDATE {q('_jev_sequence_counters')} SET {q('value')}={q('value')}+1 "
                f"WHERE {q('name')}={mark} RETURNING {q('value')}",
                (counter,),
                GeneratedKeyStrategy.RETURNING,
            ),)
        elif self.engine == "mssql":
            statements = (SqlStatement(
                f"UPDATE {q('_jev_sequence_counters')} SET {q('value')}={q('value')}+1 "
                f"OUTPUT INSERTED.{q('value')} WHERE {q('name')}={mark}",
                (counter,),
                GeneratedKeyStrategy.OUTPUT_INSERTED,
            ),)
        else:
            statements = (
                SqlStatement(
                    f"UPDATE {q('_jev_sequence_counters')} "
                    f"SET {q('value')}=LAST_INSERT_ID({q('value')}+1) "
                    f"WHERE {q('name')}={mark}",
                    (counter,),
                ),
                SqlStatement("SELECT LAST_INSERT_ID()", generated_key=GeneratedKeyStrategy.RETURNING),
            )
        return SequenceAllocationPlan(
            self.dialect.transaction(statements), len(statements) - 1
        )

    def upsert_setting(self, name: str, value_json: str) -> SqlStatement:
        return self.dialect.insert(
            "kingdee_settings",
            {"name": name, "value_json": value_json},
            conflict=ConflictStrategy.UPDATE,
            conflict_columns=("name",),
            update_columns=("value_json",),
        )

    def insert_setting(self, name: str, value_json: str) -> SqlStatement:
        return self.dialect.insert(
            "kingdee_settings", {"name": name, "value_json": value_json}
        )

    def get_setting(self, name: str, *, for_update: bool = False) -> SqlStatement:
        q = self.dialect.quote
        lock = " WITH (UPDLOCK,HOLDLOCK)" if for_update and self.engine == "mssql" else ""
        tail = " FOR UPDATE" if for_update and self.engine == "mysql" else ""
        return SqlStatement(
            f"SELECT {q('value_json')} FROM {q('kingdee_settings')}{lock} "
            f"WHERE {q('name')}={self.dialect.placeholder}{tail}",
            (name,),
        )

    def delete_setting(self, name: str) -> SqlStatement:
        return self.dialect.delete("kingdee_settings", {"name": name})

    def claim_trigger(self, identity_key: str, payload_hash: str, created_at: str) -> SqlStatement:
        return self.dialect.insert(
            "integration_trigger_claims",
            {
                "identity_key": identity_key,
                "payload_hash": payload_hash,
                "outbox_id": None,
                "created_at": created_at,
            },
            conflict=ConflictStrategy.IGNORE,
            conflict_columns=("identity_key",),
        )

    def insert_trigger_key(
        self, idempotency_key: str, request_hash: str, outbox_id: str, created_at: str
    ) -> SqlStatement:
        return self.dialect.insert("integration_trigger_keys", {
            "idempotency_key": idempotency_key,
            "request_hash": request_hash,
            "outbox_id": outbox_id,
            "created_at": created_at,
        })

    def insert_run(self, summary: Mapping[str, Any], sequence: int, summary_json: str) -> SqlStatement:
        return self.dialect.insert("integration_runs", {
            "run_id": summary["run_id"],
            "sequence": sequence,
            "config_id": summary["config_id"],
            "started_at": summary["started_at"],
            "summary_json": summary_json,
        })

    def insert_evidence(self, values: Mapping[str, Any], sequence: int) -> SqlStatement:
        row = {"evidence_id": values["evidence_id"], "sequence": sequence}
        row.update({column: values[column] for column in EVIDENCE_COLUMNS[2:]})
        return self.dialect.insert("integration_test_evidence", row)

    def insert_outbox(self, values: Mapping[str, Any], sequence: int) -> SqlStatement:
        row = {column: values.get(column) for column in OUTBOX_COLUMNS}
        row["sequence"] = sequence
        row["source_record_id"] = (
            values.get("source_record_id")
            if "source_record_id" in values
            else values.get("source_document_id")
        )
        row["push_options_json"] = values.get("push_options_json", "{}")
        row["performance_json"] = values.get("performance_json", "{}")
        return self.dialect.insert("kingdee_outbox", row)

    def update_outbox(self, outbox_id: str, changes: Mapping[str, Any]) -> SqlStatement:
        return self.dialect.update("kingdee_outbox", changes, {"outbox_id": outbox_id})

    def insert_preview_lease(self, run_id: str, owner: str, expires_at: float) -> SqlStatement:
        return self.dialect.insert("integration_preview_leases", {
            "run_id": run_id,
            "owner": owner,
            "expires_at": expires_at,
        })

    def renew_preview_lease(
        self, run_id: str, owner: str, *, expires_at: float, active_after: float
    ) -> SqlStatement:
        q = self.dialect.quote
        mark = self.dialect.placeholder
        return SqlStatement(
            f"UPDATE {q('integration_preview_leases')} SET {q('expires_at')}={mark} "
            f"WHERE {q('run_id')}={mark} AND {q('owner')}={mark} "
            f"AND {q('expires_at')}>{mark}",
            (expires_at, run_id, owner, active_after),
        )

    def owned_preview(self, run_id: str, owner: str, active_after: float) -> SqlStatement:
        q = self.dialect.quote
        mark = self.dialect.placeholder
        return SqlStatement(
            f"SELECT r.{q('summary_json')} FROM {q('integration_runs')} r "
            f"JOIN {q('integration_preview_leases')} l ON r.{q('run_id')}=l.{q('run_id')} "
            f"WHERE r.{q('run_id')}={mark} AND l.{q('owner')}={mark} "
            f"AND l.{q('expires_at')}>{mark}",
            (run_id, owner, active_after),
        )

    def update_run_summary(self, run_id: str, summary_json: str) -> SqlStatement:
        return self.dialect.update(
            "integration_runs", {"summary_json": summary_json}, {"run_id": run_id}
        )

    def delete_preview_lease(self, run_id: str) -> SqlStatement:
        return self.dialect.delete("integration_preview_leases", {"run_id": run_id})

    def expired_previews(self, expires_at: float) -> SqlStatement:
        q = self.dialect.quote
        mark = self.dialect.placeholder
        return SqlStatement(
            f"SELECT r.{q('run_id')},r.{q('summary_json')} "
            f"FROM {q('integration_runs')} r JOIN {q('integration_preview_leases')} l "
            f"ON r.{q('run_id')}=l.{q('run_id')} WHERE l.{q('expires_at')}<={mark}",
            (expires_at,),
        )

    def insert_preparation(self, run_id: str, snapshot_json: str) -> SqlStatement:
        return self.dialect.insert("integration_preparations", {
            "run_id": run_id,
            "snapshot_json": snapshot_json,
        })

    def get_preparation(self, run_id: str) -> SqlStatement:
        q = self.dialect.quote
        return SqlStatement(
            f"SELECT {q('snapshot_json')} FROM {q('integration_preparations')} "
            f"WHERE {q('run_id')}={self.dialect.placeholder}",
            (run_id,),
        )

    def get_run(self, run_id: str) -> SqlStatement:
        q = self.dialect.quote
        return SqlStatement(
            f"SELECT {q('summary_json')} FROM {q('integration_runs')} "
            f"WHERE {q('run_id')}={self.dialect.placeholder}",
            (run_id,),
        )

    def list_runs(self, config_id: str, limit: int) -> SqlStatement:
        q = self.dialect.quote
        mark = self.dialect.placeholder
        sql = (
            f"SELECT {q('summary_json')} FROM {q('integration_runs')} "
            f"WHERE {q('config_id')}={mark} "
            f"ORDER BY {q('started_at')} DESC,{q('sequence')} DESC"
        )
        if self.engine == "mssql":
            sql += f" OFFSET 0 ROWS FETCH NEXT {mark} ROWS ONLY"
        else:
            sql += f" LIMIT {mark}"
        return SqlStatement(sql, (config_id, limit))

    def insert_readonly_task(
        self, run_id: str, config_id: str, request_key: str, payload_json: str
    ) -> SqlStatement:
        return self.dialect.insert("integration_readonly_tasks", {
            "run_id": run_id,
            "config_id": config_id,
            "request_key": request_key,
            "payload_json": payload_json,
        })

    def readonly_duplicate(self, request_key: str) -> SqlStatement:
        q = self.dialect.quote
        mark = self.dialect.placeholder
        return SqlStatement(
            f"SELECT t.{q('payload_json')},r.{q('summary_json')} "
            f"FROM {q('integration_readonly_tasks')} t "
            f"JOIN {q('integration_runs')} r ON r.{q('run_id')}=t.{q('run_id')} "
            f"WHERE t.{q('request_key')}={mark}",
            (request_key,),
        )

    def readonly_active(self, config_id: str) -> SqlStatement:
        q = self.dialect.quote
        mark = self.dialect.placeholder
        if self.engine == "mssql":
            return self._ordered_mssql_summaries(config_id, locking=True)
        status = self._json_status("r")
        sql = (
            f"SELECT r.{q('summary_json')} FROM {q('integration_readonly_tasks')} t "
            f"JOIN {q('integration_runs')} r ON r.{q('run_id')}=t.{q('run_id')} "
            f"WHERE t.{q('config_id')}={mark} AND {status} IN ('pending','running') "
            f"ORDER BY r.{q('started_at')} DESC,r.{q('sequence')} DESC"
        )
        if self.engine == "mssql":
            sql += f" OFFSET 0 ROWS FETCH NEXT {mark} ROWS ONLY"
        else:
            sql += f" LIMIT {mark}"
        return SqlStatement(sql, (config_id, 1))

    def readonly_task(self, run_id: str) -> SqlStatement:
        q = self.dialect.quote
        return SqlStatement(
            f"SELECT r.{q('summary_json')},t.{q('payload_json')} "
            f"FROM {q('integration_readonly_tasks')} t "
            f"JOIN {q('integration_runs')} r ON r.{q('run_id')}=t.{q('run_id')} "
            f"WHERE t.{q('run_id')}={self.dialect.placeholder}",
            (run_id,),
        )

    def readonly_receipt(self, run_id: str) -> SqlStatement:
        q = self.dialect.quote
        return SqlStatement(
            f"SELECT r.{q('summary_json')} FROM {q('integration_runs')} r "
            f"JOIN {q('integration_readonly_tasks')} t "
            f"ON r.{q('run_id')}=t.{q('run_id')} "
            f"WHERE r.{q('run_id')}={self.dialect.placeholder}",
            (run_id,),
        )

    def list_readonly_tasks(self, config_id: str, limit: int) -> SqlStatement:
        q = self.dialect.quote
        mark = self.dialect.placeholder
        if self.engine == "mssql":
            return self._ordered_mssql_summaries(config_id, locking=False)
        status = self._json_status("r")
        sql = (
            f"SELECT r.{q('summary_json')} FROM {q('integration_runs')} r "
            f"JOIN {q('integration_readonly_tasks')} t "
            f"ON r.{q('run_id')}=t.{q('run_id')} "
            f"WHERE t.{q('config_id')}={mark} "
            f"ORDER BY CASE WHEN {status} IN ('pending','running') THEN 0 ELSE 1 END,"
            f"r.{q('started_at')} DESC,r.{q('sequence')} DESC"
        )
        if self.engine == "mssql":
            sql += f" OFFSET 0 ROWS FETCH NEXT {mark} ROWS ONLY"
        else:
            sql += f" LIMIT {mark}"
        return SqlStatement(sql, (config_id, limit))

    def readonly_belongs(self, run_id: str, config_id: str) -> SqlStatement:
        q = self.dialect.quote
        mark = self.dialect.placeholder
        return SqlStatement(
            f"SELECT 1 FROM {q('integration_readonly_tasks')} "
            f"WHERE {q('run_id')}={mark} AND {q('config_id')}={mark}",
            (run_id, config_id),
        )

    def _ordered_mssql_summaries(self, config_id: str, *, locking: bool) -> SqlStatement:
        # SQL Server 2012 has no JSON functions. Filter before taking the limit
        # in the repository, so an older active run cannot disappear off-page.
        lock = " WITH (UPDLOCK, HOLDLOCK)" if locking else ""
        return SqlStatement(
            "SELECT r.[summary_json] FROM [integration_readonly_tasks] t" + lock
            + " JOIN [integration_runs] r ON r.[run_id]=t.[run_id]"
            " WHERE t.[config_id]=%s ORDER BY r.[started_at] DESC, r.[sequence] DESC",
            (config_id,),
        )

    def _json_status(self, alias: str) -> str:
        column = f"{alias}.{self.dialect.quote('summary_json')}"
        if self.engine == "sqlite":
            return f"json_extract({column},'$.status')"
        if self.engine == "mssql":
            raise ValueError("MSSQL summaries must be classified before pagination")
        return f"JSON_UNQUOTE(JSON_EXTRACT({column},'$.status'))"

    def begin_preview_transaction(
        self,
        summary: Mapping[str, Any],
        summary_json: str,
        sequence: int,
        owner: str,
        expires_at: float,
    ) -> TransactionPlan:
        return self.dialect.transaction((
            self.insert_run(summary, sequence, summary_json),
            self.insert_preview_lease(str(summary["run_id"]), owner, expires_at),
        ))
