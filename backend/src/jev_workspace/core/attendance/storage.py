"""SQLite-backed attendance cache and durable sync-job state."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jev_workspace.db_drivers import sqlite_connect
from jev_workspace.storage_connection import external_repository_connection
from jev_workspace.storage_dml import require_repository_engine
from jev_workspace.storage_external import verify_target_schema

from .storage_dml import AttendanceDmlPlan


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def json_loads(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


class AttendanceStore:
    """Small self-contained store; no business calculations are performed here."""

    def __init__(
        self,
        path: str | Path = ":memory:",
        *,
        job_path: str | Path | None = None,
        engine: str = "sqlite",
        external_config: dict[str, str] | None = None,
    ) -> None:
        if engine == "sqlite":
            self.engine = require_repository_engine("attendance", engine)
        elif external_config and external_config.get("JEV_STORAGE_TARGET") == engine:
            self.engine = engine
        else:
            self.engine = require_repository_engine("attendance", engine)
        self.dml = AttendanceDmlPlan(self.engine)
        self.path = str(path)
        if self.engine == "sqlite" and self.path != ":memory:":
            Path(self.path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        if self.engine == "sqlite":
            self._connection = sqlite_connect(self.path, check_same_thread=False)
            self._connection.row_factory = sqlite3.Row
        else:
            self._connection = external_repository_connection(external_config or {})
        self._job_connection = self._connection
        if self.engine == "sqlite" and job_path is not None and str(job_path) != self.path:
            Path(job_path).resolve().parent.mkdir(parents=True, exist_ok=True)
            self._job_connection = sqlite_connect(str(job_path), check_same_thread=False)
            self._job_connection.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._initialize()

    def _initialize(self) -> None:
        if self.engine != "sqlite":
            report = verify_target_schema(self._connection.raw, self.engine)
            if not report["contract_ok"]:
                raise RuntimeError("外部考勤仓储结构不完整。")
            return
        with self._lock, self._connection:
            self._connection.execute("PRAGMA foreign_keys = ON")
            if self.path != ":memory:":
                self._connection.execute("PRAGMA journal_mode = WAL")
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS attendance_people (
                    ding_userid TEXT PRIMARY KEY,
                    name TEXT,
                    mobile TEXT,
                    job_number TEXT,
                    active INTEGER,
                    status_source TEXT,
                    department_ids_json TEXT NOT NULL DEFAULT '[]',
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    source_updated_at TEXT,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_attendance_people_updated
                    ON attendance_people(updated_at);
                CREATE INDEX IF NOT EXISTS idx_attendance_people_active
                    ON attendance_people(active);

                CREATE TABLE IF NOT EXISTS attendance_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    record_key TEXT NOT NULL UNIQUE,
                    ding_userid TEXT NOT NULL,
                    work_date TEXT,
                    check_time TEXT,
                    source_record_id TEXT,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    source_updated_at TEXT,
                    collected_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    nx_status TEXT NOT NULL DEFAULT 'cached',
                    nx_imported_at TEXT,
                    nx_response_json TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_attendance_records_user_time
                    ON attendance_records(ding_userid, check_time);
                CREATE INDEX IF NOT EXISTS idx_attendance_records_work_date
                    ON attendance_records(work_date, id);

                """
            )

        with self._lock, self._job_connection:
            self._job_connection.executescript("""
                CREATE TABLE IF NOT EXISTS attendance_sync_jobs (
                    job_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    params_json TEXT NOT NULL DEFAULT '{}',
                    result_json TEXT NOT NULL DEFAULT '{}',
                    error_code TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    finished_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_attendance_sync_jobs_status
                    ON attendance_sync_jobs(status, updated_at);
                """)

    def close(self) -> None:
        with self._lock:
            if self._job_connection is not self._connection:
                self._job_connection.close()
            self._connection.close()

    def upsert_people(self, people: list[dict[str, Any]]) -> int:
        now = utc_now()
        count = 0
        with self._lock, self._connection:
            for person in people:
                userid = str(person.get("ding_userid") or "").strip()
                if not userid:
                    continue
                department_ids = [str(item) for item in person.get("department_ids", []) if item]
                statement = self.dml.upsert_person({
                    "ding_userid": userid,
                    "name": person.get("name"),
                    "mobile": person.get("mobile"),
                    "job_number": person.get("job_number"),
                    "active": _as_sql_bool(person.get("active")),
                    "status_source": person.get("status_source", "dingtalk"),
                    "department_ids_json": json_dumps(department_ids),
                    "payload_json": json_dumps(person.get("payload", person)),
                    "source_updated_at": person.get("source_updated_at"),
                    "first_seen_at": now,
                    "last_seen_at": now,
                    "updated_at": now,
                })
                self._connection.execute(statement.sql, statement.params)
                count += 1
        return count

    def list_people(
        self,
        *,
        updated_since: str | None = None,
        cursor: str | None = None,
        limit: int = 100,
        include_inactive: bool = False,
    ) -> tuple[list[dict[str, Any]], str | None]:
        limit = min(max(limit, 1), 500)
        statement = self.dml.people_page(
            updated_since=updated_since,
            cursor=cursor,
            limit=limit + 1,
            include_inactive=include_inactive,
        )
        with self._lock:
            rows = self._connection.execute(statement.sql, statement.params).fetchall()
        page = [self._person_row(row) for row in rows[:limit]]
        next_cursor = page[-1]["ding_userid"] if len(rows) > limit and page else None
        return page, next_cursor

    def upsert_records(self, records: list[dict[str, Any]]) -> tuple[int, int]:
        now = utc_now()
        inserted_or_updated = 0
        skipped = 0
        with self._lock, self._connection:
            for record in records:
                userid = str(record.get("ding_userid") or "").strip()
                if not userid:
                    skipped += 1
                    continue
                source_id = str(record.get("source_record_id") or "").strip()
                record_key = source_id or _record_digest(userid, record)
                record["record_key"] = record_key
                statement = self.dml.upsert_record({
                    "record_key": record_key,
                    "ding_userid": userid,
                    "work_date": record.get("work_date"),
                    "check_time": record.get("check_time"),
                    "source_record_id": source_id or None,
                    "payload_json": json_dumps(record.get("payload", record)),
                    "source_updated_at": record.get("source_updated_at"),
                    "collected_at": now,
                    "updated_at": now,
                    "nx_status": "cached",
                    "nx_imported_at": None,
                    "nx_response_json": None,
                })
                self._connection.execute(statement.sql, statement.params)
                inserted_or_updated += 1
        return inserted_or_updated, skipped

    def list_records(
        self,
        *,
        work_date_from: str | None = None,
        work_date_to: str | None = None,
        ding_userid: str | None = None,
        cursor: str | None = None,
        limit: int = 100,
    ) -> tuple[list[dict[str, Any]], str | None]:
        limit = min(max(limit, 1), 500)
        cursor_value = None
        if cursor:
            try:
                cursor_value = int(cursor)
            except ValueError:
                return [], None
        statement = self.dml.records_page(
            work_date_from=work_date_from,
            work_date_to=work_date_to,
            ding_userid=ding_userid,
            cursor=cursor_value,
            limit=limit + 1,
        )
        with self._lock:
            rows = self._connection.execute(statement.sql, statement.params).fetchall()
        page = [self._record_row(row) for row in rows[:limit]]
        next_cursor = str(page[-1]["id"]) if len(rows) > limit and page else None
        return page, next_cursor

    def mark_records_nx(
        self, record_keys: list[str], *, status: str, response: dict[str, Any] | None = None
    ) -> None:
        if not record_keys:
            return
        now = utc_now() if status == "imported" else None
        statement = self.dml.mark_records(
            record_keys,
            status=status,
            imported_at=now,
            response_json=json_dumps(response or {}),
            updated_at=utc_now(),
        )
        with self._lock, self._connection:
            self._connection.execute(statement.sql, statement.params)

    def create_job(self, job_id: str, kind: str, params: dict[str, Any]) -> dict[str, Any]:
        now = utc_now()
        with self._lock, self._job_connection:
            statement = self.dml.create_job(job_id, kind, json_dumps(params), now)
            self._job_connection.execute(statement.sql, statement.params)
        return self.get_job(job_id) or {}

    def find_active_job(self, kind: str, params: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock:
            statement = self.dml.active_jobs(kind)
            rows = self._job_connection.execute(statement.sql, statement.params).fetchall()
        expected = json_dumps(params)
        for row in rows:
            if row["params_json"] == expected:
                return self._job_row(row)
        return None

    def update_job(self, job_id: str, **changes: Any) -> dict[str, Any] | None:
        allowed = {
            "status",
            "result_json",
            "error_code",
            "error_message",
            "finished_at",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"unsupported job fields: {sorted(unknown)}")
        if "result_json" in changes and not isinstance(changes["result_json"], str):
            changes["result_json"] = json_dumps(changes["result_json"])
        changes["updated_at"] = utc_now()
        statement = self.dml.update_job(job_id, changes)
        with self._lock, self._job_connection:
            self._job_connection.execute(statement.sql, statement.params)
        return self.get_job(job_id)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            statement = self.dml.get_job(job_id)
            row = self._job_connection.execute(statement.sql, statement.params).fetchone()
        return self._job_row(row) if row else None

    def recent_jobs(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            statement = self.dml.recent_jobs(limit)
            rows = self._job_connection.execute(statement.sql, statement.params).fetchall()
        return [self._job_row(row) for row in rows]

    def latest_job(self, kind: str) -> dict[str, Any] | None:
        with self._lock:
            statement = self.dml.latest_job(kind)
            row = self._job_connection.execute(statement.sql, statement.params).fetchone()
        return self._job_row(row) if row else None

    def stats(self) -> dict[str, int]:
        with self._lock:
            people = self._connection.execute("SELECT COUNT(*) FROM attendance_people").fetchone()[0]
            records = self._connection.execute("SELECT COUNT(*) FROM attendance_records").fetchone()[0]
            jobs = self._job_connection.execute("SELECT COUNT(*) FROM attendance_sync_jobs").fetchone()[0]
        return {"people": people, "records": records, "jobs": jobs}

    @staticmethod
    def _person_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "ding_userid": row["ding_userid"],
            "name": row["name"],
            "mobile": row["mobile"],
            "job_number": row["job_number"],
            "active": None if row["active"] is None else bool(row["active"]),
            "status_source": row["status_source"],
            "department_ids": json_loads(row["department_ids_json"], []),
            "payload": json_loads(row["payload_json"], {}),
            "source_updated_at": row["source_updated_at"],
            "first_seen_at": row["first_seen_at"],
            "last_seen_at": row["last_seen_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _record_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "record_key": row["record_key"],
            "ding_userid": row["ding_userid"],
            "work_date": row["work_date"],
            "check_time": row["check_time"],
            "source_record_id": row["source_record_id"],
            "payload": json_loads(row["payload_json"], {}),
            "source_updated_at": row["source_updated_at"],
            "collected_at": row["collected_at"],
            "updated_at": row["updated_at"],
            "nx_status": row["nx_status"],
            "nx_imported_at": row["nx_imported_at"],
            "nx_response": json_loads(row["nx_response_json"], {}),
        }

    @staticmethod
    def _job_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "job_id": row["job_id"],
            "kind": row["kind"],
            "status": row["status"],
            "params": json_loads(row["params_json"], {}),
            "result": json_loads(row["result_json"], {}),
            "error_code": row["error_code"],
            "error_message": row["error_message"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "finished_at": row["finished_at"],
        }


def _as_sql_bool(value: Any) -> int | None:
    if value is None:
        return None
    return int(bool(value))


def _record_digest(userid: str, record: dict[str, Any]) -> str:
    stable = {
        "ding_userid": userid,
        "work_date": record.get("work_date"),
        "check_time": record.get("check_time"),
        "payload": record.get("payload", record),
    }
    return "sha256:" + hashlib.sha256(json_dumps(stable).encode("utf-8")).hexdigest()
