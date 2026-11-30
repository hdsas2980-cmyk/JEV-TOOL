"""Attendance repository SQL plans shared by SQLite and external dry-runs."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from jev_workspace.storage_dml import ConflictStrategy, SqlStatement, StorageDmlDialect

PERSON_COLUMNS = (
    "ding_userid", "name", "mobile", "job_number", "active", "status_source",
    "department_ids_json", "payload_json", "source_updated_at", "first_seen_at",
    "last_seen_at", "updated_at",
)
PERSON_UPDATE_COLUMNS = tuple(column for column in PERSON_COLUMNS if column not in {
    "ding_userid", "first_seen_at",
})
RECORD_COLUMNS = (
    "record_key", "ding_userid", "work_date", "check_time", "source_record_id",
    "payload_json", "source_updated_at", "collected_at", "updated_at", "nx_status",
    "nx_imported_at", "nx_response_json",
)
RECORD_UPDATE_COLUMNS = (
    "ding_userid", "work_date", "check_time", "source_record_id", "payload_json",
    "source_updated_at", "updated_at",
)


class AttendanceDmlPlan:
    def __init__(self, engine: str):
        self.dialect = StorageDmlDialect(engine)

    @property
    def engine(self) -> str:
        return self.dialect.engine

    def upsert_person(self, values: Mapping[str, Any]) -> SqlStatement:
        return self.dialect.insert(
            "attendance_people",
            {column: values[column] for column in PERSON_COLUMNS},
            conflict=ConflictStrategy.UPDATE,
            conflict_columns=("ding_userid",),
            update_columns=PERSON_UPDATE_COLUMNS,
        )

    def upsert_record(self, values: Mapping[str, Any]) -> SqlStatement:
        return self.dialect.insert(
            "attendance_records",
            {column: values[column] for column in RECORD_COLUMNS},
            conflict=ConflictStrategy.UPDATE,
            conflict_columns=("record_key",),
            update_columns=RECORD_UPDATE_COLUMNS,
        )

    def mark_records(
        self,
        record_keys: list[str],
        *,
        status: str,
        imported_at: str | None,
        response_json: str,
        updated_at: str,
    ) -> SqlStatement:
        return self.dialect.update_in(
            "attendance_records",
            {
                "nx_status": status,
                "nx_imported_at": imported_at,
                "nx_response_json": response_json,
                "updated_at": updated_at,
            },
            in_column="record_key",
            in_values=record_keys,
            coalesce_columns=("nx_imported_at",),
        )

    def create_job(
        self, job_id: str, kind: str, params_json: str, created_at: str
    ) -> SqlStatement:
        return self.dialect.insert("attendance_sync_jobs", {
            "job_id": job_id,
            "kind": kind,
            "status": "queued",
            "params_json": params_json,
            "result_json": "{}",
            "error_code": None,
            "error_message": None,
            "created_at": created_at,
            "updated_at": created_at,
            "finished_at": None,
        })

    def update_job(self, job_id: str, changes: Mapping[str, Any]) -> SqlStatement:
        return self.dialect.update("attendance_sync_jobs", changes, {"job_id": job_id})

    def people_page(
        self,
        *,
        updated_since: str | None,
        cursor: str | None,
        limit: int,
        include_inactive: bool,
    ) -> SqlStatement:
        q = self.dialect.quote
        mark = self.dialect.placeholder
        conditions = []
        params: list[Any] = []
        if not include_inactive:
            conditions.append(f"({q('active')} IS NULL OR {q('active')} = 1)")
        if updated_since:
            conditions.append(f"{q('updated_at')} > {mark}")
            params.append(updated_since)
        if cursor:
            conditions.append(f"{q('ding_userid')} > {mark}")
            params.append(cursor)
        sql = f"SELECT * FROM {q('attendance_people')}"
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += f" ORDER BY {q('ding_userid')}"
        sql, params = self._limit(sql, params, limit)
        return SqlStatement(sql, tuple(params))

    def records_page(
        self,
        *,
        work_date_from: str | None,
        work_date_to: str | None,
        ding_userid: str | None,
        cursor: int | None,
        limit: int,
    ) -> SqlStatement:
        q = self.dialect.quote
        mark = self.dialect.placeholder
        values = (
            ("work_date", ">=", work_date_from),
            ("work_date", "<=", work_date_to),
            ("ding_userid", "=", ding_userid),
            ("id", ">", cursor),
        )
        conditions = []
        params: list[Any] = []
        for column, operator, value in values:
            if value is not None:
                conditions.append(f"{q(column)} {operator} {mark}")
                params.append(value)
        sql = f"SELECT * FROM {q('attendance_records')}"
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += f" ORDER BY {q('id')}"
        sql, params = self._limit(sql, params, limit)
        return SqlStatement(sql, tuple(params))

    def active_jobs(self, kind: str) -> SqlStatement:
        q = self.dialect.quote
        mark = self.dialect.placeholder
        return SqlStatement(
            f"SELECT * FROM {q('attendance_sync_jobs')} WHERE {q('kind')} = {mark} "
            f"AND {q('status')} IN ('queued', 'running') ORDER BY {q('created_at')} DESC",
            (kind,),
        )

    def get_job(self, job_id: str) -> SqlStatement:
        q = self.dialect.quote
        return SqlStatement(
            f"SELECT * FROM {q('attendance_sync_jobs')} "
            f"WHERE {q('job_id')} = {self.dialect.placeholder}",
            (job_id,),
        )

    def recent_jobs(self, limit: int) -> SqlStatement:
        q = self.dialect.quote
        sql = f"SELECT * FROM {q('attendance_sync_jobs')} ORDER BY {q('created_at')} DESC, {q('job_id')} DESC"
        sql, params = self._limit(sql, [], limit)
        return SqlStatement(sql, tuple(params))

    def latest_job(self, kind: str) -> SqlStatement:
        q = self.dialect.quote
        sql = (
            f"SELECT * FROM {q('attendance_sync_jobs')} "
            f"WHERE {q('kind')} = {self.dialect.placeholder} "
            f"ORDER BY {q('created_at')} DESC"
        )
        sql, params = self._limit(sql, [kind], 1)
        return SqlStatement(sql, tuple(params))

    def batch_transaction(self, statements: list[SqlStatement]):
        return self.dialect.transaction(statements)

    def _limit(self, sql: str, params: list[Any], limit: int) -> tuple[str, list[Any]]:
        if self.engine == "mssql":
            sql += f" OFFSET 0 ROWS FETCH NEXT {self.dialect.placeholder} ROWS ONLY"
        else:
            sql += f" LIMIT {self.dialect.placeholder}"
        return sql, [*params, limit]
