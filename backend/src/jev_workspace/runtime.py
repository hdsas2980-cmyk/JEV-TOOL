"""Headless lifetime owns persistent services; no legacy module-level app import."""
from __future__ import annotations

import hashlib
import logging
import os
import time
from contextlib import asynccontextmanager

from jev_workspace.core.api.nx_auth import NxAccessTokenService
from jev_workspace.core.deployment.environment import (
    ensure_api_key,
    load_environment_file,
)
from jev_workspace.core.deployment.instance_guard import SingleInstanceGuard
from jev_workspace.core.services.attendance import AttendanceService
from jev_workspace.core.services.kingdee import KingdeeService
from jev_workspace.core.services.recognition import RecognitionService

from .admin_password import load_admin_password_hash
from .security import AdminSessions

logger = logging.getLogger(__name__)


class DeploymentGuard(SingleInstanceGuard):
    """Also lock the deployment file across Windows logon/service sessions."""
    def acquire(self):
        if self._acquired:
            return True
        if os.name == "nt" and self._acquire_windows_mutex() is False:
            return False
        try:
            if not self._acquire_file_lock():
                self.release()
                return False
        except BaseException:
            self.release()
            raise
        self._acquired = True
        return True


def service_guard(root):
    digest = hashlib.sha256(str(root.resolve()).casefold().encode()).hexdigest()[:20]
    guard = DeploymentGuard(name="JevWorkspace.Service." + digest,
                                lock_path=root / ".jev-service.lock")
    # A desktop mutex override must not merge two unrelated runtime lifetimes.
    guard.name = "JevWorkspace.Service." + digest
    return guard


@asynccontextmanager
async def lifespan(app):
    started = time.monotonic()
    logger.info("JEV startup: begin")
    settings = app.state.settings
    settings.root.mkdir(parents=True, exist_ok=True)
    os.environ["JEV_CONFIG_FILE"] = str(settings.config_file)
    load_environment_file(settings.config_file)
    # Keep storage deployment-scoped, never silently open the desktop/AppData database.
    guard = service_guard(settings.root)
    if not guard.acquire():
        raise RuntimeError("该工作台目录已有服务进程，请勿重复启动。")
    attendance = kingdee = managed = backups = None
    app.state.ready = False
    try:
        from .data_management import legacy, migrate, paths, unified, BackupScheduler
        if not legacy(settings.root) and not unified(settings.root):
            migrate(settings.root, held_service_guard=True)
        storage_paths = paths(settings.root)
        os.environ["JEV_KINGDEE_DB_FILE"] = str(storage_paths["core"])
        os.environ["JEV_ATTENDANCE_DB_FILE"] = str(storage_paths["cache"])
        os.environ["JEV_ATTENDANCE_JOBS_DB_FILE"] = str(storage_paths["core"]) if unified(settings.root) else ""
        ensure_api_key(settings.config_file)
        password_hash = load_admin_password_hash(settings.config_file)
        app.state.admin_sessions = AdminSessions(password_hash, lifetime=settings.session_seconds)
        app.state.access_tokens = NxAccessTokenService()
        kingdee = KingdeeService.from_environment()
        app.state.kingdee_service = kingdee
        from .module_settings import activate_modules
        settings, app.state.module_effective = activate_modules(kingdee.store, settings)
        app.state.settings = settings
        gateway = getattr(app.state, "gateway_host", None)
        if gateway is not None:
            gateway.settings = settings
        policy = kingdee.store.setting("integration-write-policy") or {}
        kingdee.store.put_setting("integration-write-policy", policy | {"task_bound_only": True})
        attendance = AttendanceService.from_environment()
        app.state.attendance_service = attendance
        recognition = RecognitionService()
        app.state.recognition_service = recognition
        app.state.allow_lan_review = False
        app.state.ocr_warmed_up = False
        # Publish verified ownership BEFORE expensive optional initialization.
        # Status reports 'starting' until HTTP readiness, never a false stop.
        if os.name == "nt" and callable(getattr(app.state, "request_shutdown", None)):
            from .process_control import ManagedInstance
            managed = ManagedInstance(settings, app.state.request_shutdown)
            managed.start()
        logger.info("JEV startup: core services ready after %.3fs", time.monotonic() - started)
        from starlette.concurrency import run_in_threadpool
        if settings.warmup_ocr:
            warmup_started = time.monotonic()
            logger.info("JEV startup: OCR warmup begin")
            await run_in_threadpool(recognition.warm_up)
            app.state.ocr_warmed_up = True
            logger.info("JEV startup: OCR warmup complete in %.3fs", time.monotonic() - warmup_started)
        backups = BackupScheduler(settings.root, os.getenv("JEV_BACKUP_ENABLED", "false") == "true",
                                  os.getenv("JEV_BACKUP_INTERVAL_HOURS", "24"),
                                  os.getenv("JEV_BACKUP_INCLUDE_CACHE", "true") == "true")
        backups.start()
        app.state.ready = True
        logger.info("JEV startup: ready after %.3fs", time.monotonic() - started)
        yield
    finally:
        app.state.ready = False
        if backups is not None:
            backups.close()
        gateway = getattr(app.state, "gateway_host", None)
        if gateway is not None:
            try:
                gateway.close()
            except Exception:
                logger.warning("Gateway shutdown failed safely")
        try:
            if attendance is not None:
                attendance.stop_scheduler()
                # Wait for accepted collectors before closing their SQLite connection.
                attendance._executor.shutdown(wait=True, cancel_futures=True)
                attendance.close()
        finally:
            try:
                if kingdee is not None:
                    kingdee.close()
            finally:
                try:
                    if managed is not None:
                        await managed.close()
                finally:
                    guard.release()
