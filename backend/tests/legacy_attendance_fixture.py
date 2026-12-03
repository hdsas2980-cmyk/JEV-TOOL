# Historical executor fixture for isolated migration/retirement tests only; never shipped.
"""Orchestration for controlled DingTalk collection into local cache."""

from __future__ import annotations

import os
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from jev_workspace.collection.activity import CollectionBusy, activity, legacy_work
from jev_workspace.core.attendance.storage import AttendanceStore, utc_now
from jev_workspace.core.integrations.dingtalk.basic import DingTalkBasicClient


class AttendanceSource(Protocol):
    def fetch_people(self) -> list[dict[str, Any]]: ...

    def fetch_attendance(
        self, work_date_from: date, work_date_to: date, userids: list[str]
    ) -> list[dict[str, Any]]: ...


class AttendanceService:
    """Keeps DingTalk calls behind explicit jobs and never calculates attendance."""

    def __init__(
        self,
        store: AttendanceStore,
        *,
        source: AttendanceSource,
        max_workers: int = 2,
        record_sink=None,
        ownership_check=None,
    ) -> None:
        self.store = store
        self.source = source
        self.record_sink = record_sink
        self._ownership_check = ownership_check
        self._executor = ThreadPoolExecutor(max_workers=max(1, min(max_workers, 4)))
        self._jobs_lock = threading.Lock()
        self._scheduler_stop = threading.Event()
        self._scheduler_thread: threading.Thread | None = None
        self._scheduler_config = {
            "enabled": False,
            "run_on_startup": False,
            "people_interval_seconds": 86400,
            "records_interval_seconds": 3600,
            "records_lookback_days": 2,
        }

    @classmethod
    def in_memory(
        cls,
        *,
        source: AttendanceSource | None = None,
    ) -> AttendanceService:
        return cls(
            AttendanceStore(":memory:"),
            source=source or DingTalkBasicClient(),
        )

    @classmethod
    def from_environment(cls, *, ownership_check=None) -> AttendanceService:
        from jev_workspace.collection_store import CollectionStore
        from jev_workspace.db_drivers import runtime_storage_config
        root = Path(os.environ["JEV_CONFIG_FILE"]).parent
        sink = CollectionStore(root)
        if sink.engine == "sqlite" and not sink.path.exists():
            sink.initialize()
        storage = runtime_storage_config()
        if storage["JEV_STORAGE_TARGET"] != "sqlite":
            store = AttendanceStore(
                ":external:",
                engine=storage["JEV_STORAGE_TARGET"],
                external_config=storage,
            )
            service = cls(
                store,
                source=DingTalkBasicClient.from_environment(),
                max_workers=int(os.getenv("JEV_ATTENDANCE_MAX_WORKERS", "2")),
                record_sink=sink, ownership_check=ownership_check,
            )
            service.start_scheduler_from_environment()
            return service
        configured_path = os.getenv("JEV_ATTENDANCE_DB_FILE", "").strip()
        if configured_path:
            store_path: str | Path = configured_path
        elif getattr(sys, "frozen", False):
            from jev_workspace.core.deployment.environment import runtime_root
            store_path = runtime_root() / "attendance.sqlite3"
        else:
            base = Path(os.getenv("LOCALAPPDATA", Path.home() / ".local/share"))
            store_path = base / "jev-workspace" / "attendance.sqlite3"
        service = cls(
            AttendanceStore(store_path, job_path=os.getenv("JEV_ATTENDANCE_JOBS_DB_FILE") or None),
            source=DingTalkBasicClient.from_environment(),
            max_workers=int(os.getenv("JEV_ATTENDANCE_MAX_WORKERS", "2")),
                record_sink=sink, ownership_check=ownership_check,
        )
        service.start_scheduler_from_environment()
        return service

    def _require_legacy_ownership(self):
        if self._ownership_check:
            self._ownership_check()

    def close(self) -> None:
        self.stop_scheduler()
        self._executor.shutdown(wait=True, cancel_futures=True)
        self.store.close()

    def start_scheduler_from_environment(self) -> bool:
        """Start the optional workbench scheduler from explicit environment settings."""
        enabled = _env_bool("JEV_ATTENDANCE_SCHEDULER_ENABLED", False)
        self._scheduler_config = {
            "enabled": enabled,
            "run_on_startup": _env_bool("JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP", False),
            "people_interval_seconds": _env_int(
                "JEV_ATTENDANCE_PEOPLE_INTERVAL_SECONDS", 86400, minimum=60
            ),
            "records_interval_seconds": _env_int(
                "JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS", 3600, minimum=60
            ),
            "records_lookback_days": _env_int(
                "JEV_ATTENDANCE_RECORD_LOOKBACK_DAYS", 2, minimum=1, maximum=7
            ),
        }
        try:
            self._require_legacy_ownership()
        except CollectionBusy:
            self._scheduler_config.update(enabled=False, ownership_transferred=True)
            return False
        if not enabled:
            return False
        self.start_scheduler(
            run_on_startup=self._scheduler_config["run_on_startup"],
            people_interval_seconds=self._scheduler_config["people_interval_seconds"],
            records_interval_seconds=self._scheduler_config["records_interval_seconds"],
            records_lookback_days=self._scheduler_config["records_lookback_days"],
        )
        return True

    @legacy_work
    def start_scheduler(
        self,
        *,
        run_on_startup: bool = False,
        people_interval_seconds: int = 86400,
        records_interval_seconds: int = 3600,
        records_lookback_days: int = 2,
    ) -> bool:
        """Run controlled collection in the workbench process, never through HTTP."""
        if self._scheduler_thread and self._scheduler_thread.is_alive():
            return False
        people_interval_seconds = max(int(people_interval_seconds), 60)
        records_interval_seconds = max(int(records_interval_seconds), 60)
        records_lookback_days = min(max(int(records_lookback_days), 1), 7)
        self._scheduler_config.update(
            {
                "enabled": True,
                "run_on_startup": bool(run_on_startup),
                "people_interval_seconds": people_interval_seconds,
                "records_interval_seconds": records_interval_seconds,
                "records_lookback_days": records_lookback_days,
            }
        )
        self._scheduler_stop.clear()
        self._scheduler_thread = threading.Thread(
            target=self._scheduler_loop,
            name="jev-attendance-scheduler",
            daemon=True,
        )
        self._scheduler_thread.start()
        return True

    def stop_scheduler(self) -> bool:
        thread = self._scheduler_thread
        if thread is None:
            self._scheduler_config["enabled"] = False
            return False
        self._scheduler_stop.set()
        if thread is not threading.current_thread():
            thread.join(timeout=2)
        if thread.is_alive():
            return False
        self._scheduler_thread = None
        self._scheduler_config["enabled"] = False
        return True

    def scheduler_status(self) -> dict[str, Any]:
        thread = self._scheduler_thread
        latest_people = self.store.latest_job("people")
        latest_records = self.store.latest_job("records")
        return {
            **self._scheduler_config,
            "running": bool(thread and thread.is_alive()),
            "latest_people_job": _job_summary(latest_people),
            "latest_records_job": _job_summary(latest_records),
        }

    def _scheduler_loop(self) -> None:
        now = datetime.now().timestamp()
        next_people = now if self._scheduler_config["run_on_startup"] else now + self._scheduler_config[
            "people_interval_seconds"
        ]
        next_records = now if self._scheduler_config["run_on_startup"] else now + self._scheduler_config[
            "records_interval_seconds"
        ]
        while not self._scheduler_stop.is_set():
            now = datetime.now().timestamp()
            if now >= next_people:
                try:
                    self.start_people_sync()
                except CollectionBusy:
                    self._scheduler_stop.wait(timeout=1)
                    continue
                next_people = now + self._scheduler_config["people_interval_seconds"]
            if now >= next_records:
                # Attendance needs the cached userids. On a fresh install, let the
                # people job finish before attempting the first records job.
                if self.store.stats()["people"]:
                    today = date.today()
                    lookback = self._scheduler_config["records_lookback_days"]
                    try:
                        self.start_records_sync(
                            work_date_from=today - timedelta(days=lookback - 1),
                            work_date_to=today,
                        )
                    except CollectionBusy:
                        self._scheduler_stop.wait(timeout=1)
                        continue
                    next_records = now + self._scheduler_config["records_interval_seconds"]
                else:
                    next_records = now + min(
                        60, self._scheduler_config["records_interval_seconds"]
                    )
            self._scheduler_stop.wait(timeout=1)

    @legacy_work
    def start_people_sync(self) -> dict[str, Any]:
        params: dict[str, Any] = {}
        with self._jobs_lock:
            active = self.store.find_active_job("people", params)
            if active:
                return active
            job_id = uuid.uuid4().hex
            job = self.store.create_job(job_id, "people", params)
        activity.submit(self._executor, self._run_people, job_id, collection_owner="legacy")
        return job

    @legacy_work
    def start_records_sync(
        self,
        *,
        work_date_from: date,
        work_date_to: date,
        ding_userids: list[str] | None = None,
    ) -> dict[str, Any]:
        params = {
            "work_date_from": work_date_from.isoformat(),
            "work_date_to": work_date_to.isoformat(),
            "ding_userids": sorted({item.strip() for item in (ding_userids or []) if item.strip()}),
        }
        with self._jobs_lock:
            active = self.store.find_active_job("records", params)
            if active:
                return active
            job_id = uuid.uuid4().hex
            job = self.store.create_job(job_id, "records", params)
        activity.submit(self._executor, self._run_records, job_id, work_date_from, work_date_to, params, collection_owner="legacy")
        return job

    @legacy_work
    def sync_people_now(self) -> dict[str, Any]:
        job_id = uuid.uuid4().hex
        self.store.create_job(job_id, "people", {})
        self._run_people(job_id)
        return self.store.get_job(job_id) or {}

    @legacy_work
    def sync_records_now(
        self,
        *,
        work_date_from: date,
        work_date_to: date,
        ding_userids: list[str] | None = None,
    ) -> dict[str, Any]:
        params = {
            "work_date_from": work_date_from.isoformat(),
            "work_date_to": work_date_to.isoformat(),
            "ding_userids": sorted({item.strip() for item in (ding_userids or []) if item.strip()}),
        }
        job_id = uuid.uuid4().hex
        self.store.create_job(job_id, "records", params)
        self._run_records(job_id, work_date_from, work_date_to, params)
        return self.store.get_job(job_id) or {}

    def _run_people(self, job_id: str) -> None:
        self.store.update_job(job_id, status="running")
        try:
            people = self.source.fetch_people()
            count = self.store.upsert_people(people)
            self.store.update_job(
                job_id,
                status="completed",
                result_json={
                    "collected": len(people),
                    "cached": count,
                    "completed_at": utc_now(),
                },
                finished_at=utc_now(),
            )
        except Exception as error:  # noqa: BLE001 - job status must survive connector errors
            self.store.update_job(
                job_id,
                status="failed",
                error_code=type(error).__name__,
                error_message=str(error)[:500],
                finished_at=utc_now(),
            )

    def _run_records(
        self,
        job_id: str,
        work_date_from: date,
        work_date_to: date,
        params: dict[str, Any],
    ) -> None:
        self.store.update_job(job_id, status="running")
        try:
            userids = params["ding_userids"]
            if not userids:
                userids = self._cached_active_userids()
            if not userids:
                raise RuntimeError("人员缓存为空，请先完成人员采集。")
            records: list[dict[str, Any]] = []
            for slice_from, slice_to in _date_slices(work_date_from, work_date_to, days=7):
                records.extend(self.source.fetch_attendance(slice_from, slice_to, userids))
            from jev_workspace.collection_management import namespace
            stored = self.record_sink.write_records(records, namespace(os.environ)) if self.record_sink else 0
            cached, skipped = self.store.upsert_records(records)
            result: dict[str, Any] = {
                "collected": len(records),
                "stored": stored,
                "storage_target": self.record_sink.target if self.record_sink else "test-memory",
                "cached": cached,
                "skipped": skipped,
                "completed_at": utc_now(),
            }
            self.store.update_job(
                job_id,
                status="completed",
                result_json=result,
                finished_at=utc_now(),
            )
        except Exception as error:  # noqa: BLE001 - job status must survive connector errors
            self.store.update_job(
                job_id,
                status="failed",
                error_code=type(error).__name__,
                error_message=str(error)[:500],
                finished_at=utc_now(),
            )

    def _cached_active_userids(self) -> list[str]:
        userids: list[str] = []
        cursor: str | None = None
        while True:
            people, cursor = self.store.list_people(
                include_inactive=False, cursor=cursor, limit=500
            )
            userids.extend(item["ding_userid"] for item in people)
            if not cursor:
                return userids



def _date_slices(start: date, end: date, *, days: int) -> list[tuple[date, date]]:
    if end < start:
        raise ValueError("work_date_to 不能早于 work_date_from。")
    window = max(1, min(days, 7))
    slices: list[tuple[date, date]] = []
    current = start
    while current <= end:
        slice_end = min(current + timedelta(days=window - 1), end)
        slices.append((current, slice_end))
        current = slice_end + timedelta(days=1)
    return slices


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(
    name: str, default: int, *, minimum: int | None = None, maximum: int | None = None
) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        value = default
    if minimum is not None:
        value = max(value, minimum)
    if maximum is not None:
        value = min(value, maximum)
    return value


def _job_summary(job: dict[str, Any] | None) -> dict[str, Any] | None:
    if job is None:
        return None
    return {
        key: job.get(key)
        for key in ("job_id", "kind", "status", "created_at", "updated_at", "finished_at")
    }
