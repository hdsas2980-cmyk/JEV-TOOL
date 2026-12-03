"""Lazy initialization and dedicated bounded worker pool; fail within gateway only."""
from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from .sql import GatewayError

logger = logging.getLogger(__name__)


class GatewayHost:
    def __init__(self, settings):
        self.settings = settings
        self._service = None
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(4)
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="jev-gateway")
        self._closed = False
        self._business_tasks = set()
        self._business_lock = threading.Lock()
        self._audit_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="jev-gateway-audit")
        self._audit_slots = threading.BoundedSemaphore(64)
        self._audit_lock = threading.Lock()
        self._audit_counts = {"pending": 0, "failed": 0, "dropped": 0, "delayed": 0}

    def service(self):
        if not self.settings.gateway_enabled or self._closed:
            raise GatewayError("网关已隔离关闭；其他 JEV 工具不受影响。", 503, "gateway_disabled")
        with self._lock:
            if self._service is None:
                try:
                    from .service import GatewayService
                    self._service = GatewayService(self.settings)
                except Exception:  # noqa: BLE001 - optional gateway failure stays isolated
                    logger.warning("Gateway initialization failed; core services remain available")
                    raise GatewayError("网关初始化失败，请检查网关独立配置库；其他模块仍可使用。", 503, "gateway_unavailable") from None
            return self._service

    async def run(self, action, timeout=12):
        if self._closed or not self.settings.gateway_enabled:
            raise GatewayError("网关已隔离关闭；其他 JEV 工具不受影响。", 503, "gateway_disabled")
        if not self._slots.acquire(blocking=False):
            raise GatewayError("网关执行名额已满，请稍后重试。", 429, "gateway_busy")
        try:
            future = self._executor.submit(lambda: action(self.service()))
        except Exception:
            self._slots.release()
            raise
        # Release only when the actual worker finishes, never on HTTP cancellation.
        future.add_done_callback(lambda _: self._slots.release())
        wrapped = asyncio.wrap_future(future)
        # A timed-out HTTP waiter may no longer retrieve a later driver error.
        wrapped.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        try:
            return await asyncio.wait_for(asyncio.shield(wrapped), timeout)
        except TimeoutError:
            raise GatewayError("请求等待超时；写入结果可能未确定，请核查数据库，勿自动重试。", 504, "gateway_timeout") from None

    async def run_business(self, action, *, preserve_on_cancel=lambda: True):
        """Bound actual asynchronous business work, not just its HTTP waiter."""
        if self._closed or not self.settings.gateway_enabled:
            raise GatewayError("网关已隔离关闭。", 503, "gateway_disabled")
        if not self._slots.acquire(blocking=False):
            raise GatewayError("网关执行名额已满，请稍后重试。", 429, "gateway_busy")
        try:
            task = asyncio.create_task(action())
        except BaseException:
            self._slots.release()
            raise
        with self._business_lock:
            self._business_tasks.add(task)
        def finished(done):
            with self._business_lock:
                self._business_tasks.discard(done)
            self._slots.release()
            if not done.cancelled():
                done.exception()
        task.add_done_callback(finished)
        # No generic SQL timeout: the module owns its timeout and recovery policy.
        # Client cancellation must not free capacity while a write still runs.
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if not preserve_on_cancel():
                task.cancel()  # Only incomplete body reads; no handler has started.
            raise

    async def aclose(self):
        """Drain admitted business work before the application's core stores close."""
        self._closed = True
        with self._business_lock:
            pending = list(self._business_tasks)
        if pending:
            await asyncio.shield(asyncio.gather(*pending, return_exceptions=True))
        self.close()

    def audit_metrics(self):
        with self._audit_lock:
            return dict(self._audit_counts)

    async def record_http(self, entry):
        # Separate bounded audit lane can record admission rejections even while SQL slots are full.
        if self._closed or not self.settings.gateway_enabled:
            return
        if not self._audit_slots.acquire(blocking=False):
            with self._audit_lock:
                self._audit_counts["dropped"] += 1
            return
        with self._audit_lock:
            self._audit_counts["pending"] += 1
        def write():
            try:
                (self._service or self.service()).store.log_http(entry)
            except Exception:  # noqa: BLE001 - never fail business response on audit storage failure
                with self._audit_lock:
                    self._audit_counts["failed"] += 1
                logger.warning("Gateway HTTP audit unavailable; counters expose incomplete coverage")
            finally:
                self._audit_slots.release()
                with self._audit_lock:
                    self._audit_counts["pending"] -= 1
        try:
            future = self._audit_executor.submit(write)
        except RuntimeError:
            self._audit_slots.release()
            with self._audit_lock:
                self._audit_counts["pending"] -= 1
                self._audit_counts["failed"] += 1
            return
        wrapped = asyncio.wrap_future(future)
        wrapped.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        try:
            await asyncio.wait_for(asyncio.shield(wrapped), timeout=1)
        except TimeoutError:
            with self._audit_lock:
                self._audit_counts["delayed"] += 1

    def close(self):
        self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)
        self._audit_executor.shutdown(wait=False, cancel_futures=False)
