"""Headless lifetime owns persistent services; no legacy module-level app import."""
from __future__ import annotations

import hashlib
import logging
import os
import time
from contextlib import asynccontextmanager

from jev_workspace.core.deployment.environment import (
    load_environment_file,
)
from jev_workspace.core.deployment.instance_guard import SingleInstanceGuard
from jev_workspace.core.services.kingdee import KingdeeService
from jev_workspace.core.services.recognition import RecognitionService

from .security import IdentityStore, JwtAuth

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
    host_lease = None
    kingdee = managed = backups = collection = token_sync = None
    app.state.ready = False
    try:
        if os.name == "nt" and callable(getattr(app.state, "request_shutdown", None)):
            from .host_instance import acquire_host_service
            host_lease = acquire_host_service()
        from .collection.storage_retirement_alignment import assert_local_ready
        assert_local_ready(settings.root)
        from .collection.storage_retirement_external import (
            assert_ready as assert_storage_ready,
        )
        assert_storage_ready({key: value for key, value in os.environ.items() if key.startswith("JEV_STORAGE_")})
        from .data_management import BackupScheduler, legacy, migrate, paths, unified
        if not legacy(settings.root) and not unified(settings.root):
            migrate(settings.root, held_service_guard=True)
        storage_paths = paths(settings.root)
        os.environ["JEV_KINGDEE_DB_FILE"] = str(storage_paths["core"])
        gateway_host = getattr(app.state, "gateway_host", None)
        app.state.auth = JwtAuth(IdentityStore(settings.root), lifetime=settings.session_seconds,
                                 gateway=gateway_host.service if gateway_host else None)
        app.state.admin_sessions = app.state.auth
        app.state.access_tokens = app.state.auth
        kingdee = KingdeeService.from_environment()
        app.state.kingdee_service = kingdee
        from .nx_token_sync import NxTokenSynchronizer
        token_sync = NxTokenSynchronizer(kingdee.store, app.state.auth)
        app.state.nx_token_sync = token_sync
        token_sync.start()
        from .collection.principals import Principals
        app.state.auth.collection_accounts = lambda: Principals(kingdee.store)
        from .module_settings import activate_modules
        settings, app.state.module_effective = activate_modules(kingdee.store, settings)
        app.state.settings = settings
        gateway = getattr(app.state, "gateway_host", None)
        if gateway is not None:
            gateway.settings = settings
        policy = kingdee.store.setting("integration-write-policy") or {}
        kingdee.store.put_setting("integration-write-policy", policy | {"task_bound_only": True})
        # Legacy configuration is offline migration input, never a running collector.
        app.state.legacy_attendance_retired = True
        from .collection.service import CollectionService
        collection = CollectionService(kingdee.store, settings.root, legacy_retired=True)
        app.state.collection_service = collection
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
        if token_sync is not None:
            token_sync.close()
        gateway = getattr(app.state, "gateway_host", None)
        if gateway is not None:
            try:
                await gateway.aclose()
            except RuntimeError:
                logger.warning("Gateway shutdown failed safely")
        try:
            if collection is not None:
                collection.close()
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
                    if host_lease is not None:
                        host_lease.release()
