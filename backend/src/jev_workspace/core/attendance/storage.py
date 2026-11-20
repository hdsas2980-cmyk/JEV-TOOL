"""SQLite-backed attendance cache and durable sync-job state."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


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

    def __init__(self, path: str | Path = ":memory:") -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self.path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._initialize()

    def _initialize(self) -> None:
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
                """
            )

    def close(self) -> None:
        with self._lock:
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
                self._connection.execute(
                    """
                    INSERT INTO attendance_people(
                        ding_userid, name, mobile, job_number, active, status_source,
                        department_ids_json, payload_json, source_updated_at,
                        first_seen_at, last_seen_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(ding_userid) DO UPDATE SET
                        name=excluded.name,
                        mobile=excluded.mobile,
                        job_number=excluded.job_number,
                        active=excluded.active,
                        status_source=excluded.status_source,
                        department_ids_json=excluded.department_ids_json,
                        payload_json=excluded.payload_json,
                        source_updated_at=excluded.source_updated_at,
                        last_seen_at=excluded.last_seen_at,
                        updated_at=excluded.updated_at
                    """,
                    (
                        userid,
                        person.get("name"),
                        person.get("mobile"),
                        person.get("job_number"),
                        _as_sql_bool(person.get("active")),
                        person.get("status_source", "dingtalk"),
                        json_dumps(department_ids),
                        json_dumps(person.get("payload", person)),
                        person.get("source_updated_at"),
                        now,
                        now,
                        now,
                    ),
                )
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
        conditions: list[str] = []
        values: list[Any] = []
        if not include_inactive:
            conditions.append("(active IS NULL OR active = 1)")
        if updated_since:
            conditions.append("updated_at > ?")
            values.append(updated_since)
        if cursor:
            conditions.append("ding_userid > ?")
            values.append(cursor)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        with self._lock:
            rows = self._connection.execute(
                f"""
                SELECT * FROM attendance_people
                {where}
                ORDER BY ding_userid
                LIMIT ?
                """,
                [*values, limit + 1],
            ).fetchall()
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
                self._connection.execute(
                    """
                    INSERT INTO attendance_records(
                        record_key, ding_userid, work_date, check_time, source_record_id,
                        payload_json, source_updated_at, collected_at, updated_at,
                        nx_status, nx_imported_at, nx_response_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'cached', NULL, NULL)
                    ON CONFLICT(record_key) DO UPDATE SET
                        ding_userid=excluded.ding_userid,
                        work_date=excluded.work_date,
                        check_time=excluded.check_time,
                        source_record_id=excluded.source_record_id,
                        payload_json=excluded.payload_json,
                        source_updated_at=excluded.source_updated_at,
                        updated_at=excluded.updated_at
                    """,
                    (
                        record_key,
                        userid,
                        record.get("work_date"),
                        record.get("check_time"),
                        source_id or None,
                        json_dumps(record.get("payload", record)),
                        record.get("source_updated_at"),
                        now,
                        now,
                    ),
                )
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
        conditions: list[str] = []
        values: list[Any] = []
        if work_date_from:
            conditions.append("work_date >= ?")
            values.append(work_date_from)
        if work_date_to:
            conditions.append("work_date <= ?")
            values.append(work_date_to)
        if ding_userid:
            conditions.append("ding_userid = ?")
            values.append(ding_userid)
        if cursor:
            try:
                values.append(int(cursor))
                conditions.append("id > ?")
            except ValueError:
                return [], None
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        with self._lock:
            rows = self._connection.execute(
                f"""
                SELECT * FROM attendance_records
                {where}
                ORDER BY id
                LIMIT ?
                """,
                [*values, limit + 1],
            ).fetchall()
        page = [self._record_row(row) for row in rows[:limit]]
        next_cursor = str(page[-1]["id"]) if len(rows) > limit and page else None
        return page, next_cursor

    def mark_records_nx(
        self, record_keys: list[str], *, status: str, response: dict[str, Any] | None = None
    ) -> None:
        if not record_keys:
            return
        now = utc_now() if status == "imported" else None
        placeholders = ",".join("?" for _ in record_keys)
        with self._lock, self._connection:
            self._connection.execute(
                f"""
                UPDATE attendance_records
                SET nx_status = ?, nx_imported_at = COALESCE(?, nx_imported_at),
                    nx_response_json = ?, updated_at = ?
                WHERE record_key IN ({placeholders})
                """,
                [status, now, json_dumps(response or {}), utc_now(), *record_keys],
            )

    def create_job(self, job_id: str, kind: str, params: dict[str, Any]) -> dict[str, Any]:
        now = utc_now()
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO attendance_sync_jobs(
                    job_id, kind, status, params_json, result_json,
                    created_at, updated_at
                ) VALUES (?, ?, 'queued', ?, '{}', ?, ?)
                """,
                (job_id, kind, json_dumps(params), now, now),
            )
        return self.get_job(job_id) or {}

    def find_active_job(self, kind: str, params: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT * FROM attendance_sync_jobs
                WHERE kind = ? AND status IN ('queued', 'running')
                ORDER BY created_at DESC
                """,
                (kind,),
            ).fetchall()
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
        assignments = ", ".join(f"{key} = ?" for key in changes)
        with self._lock, self._connection:
            self._connection.execute(
                f"UPDATE attendance_sync_jobs SET {assignments} WHERE job_id = ?",
                [*changes.values(), job_id],
            )
        return self.get_job(job_id)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM attendance_sync_jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
        return self._job_row(row) if row else None

    def latest_job(self, kind: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT * FROM attendance_sync_jobs
                WHERE kind = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (kind,),
            ).fetchone()
        return self._job_row(row) if row else None

    def stats(self) -> dict[str, int]:
        with self._lock:
            people = self._connection.execute("SELECT COUNT(*) FROM attendance_people").fetchone()[0]
            records = self._connection.execute("SELECT COUNT(*) FROM attendance_records").fetchone()[0]
            jobs = self._connection.execute("SELECT COUNT(*) FROM attendance_sync_jobs").fetchone()[0]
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
