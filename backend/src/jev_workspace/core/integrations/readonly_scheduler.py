"""Explicitly started local readonly polling. Never enabled by app/API startup."""

from __future__ import annotations

import threading
from datetime import datetime


class ReadonlyScheduler:
    def __init__(self, tasks, *, interval: float = 10, clock=None):
        if interval <= 0:
            raise ValueError("轮询间隔必须大于零。")
        self.tasks, self.interval = tasks, interval
        self.clock = clock or (lambda: datetime.now().astimezone())
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._closed = False
        self._last = {}

    @property
    def thread(self):
        with self._lock:
            return self._thread

    def status(self) -> dict:
        with self._lock:
            alive = self._thread is not None and self._thread.is_alive()
            state = ("stopping" if self._stop.is_set() else "running") if alive else "stopped"
            return {"state": state, "interval_seconds": self.interval, "mode": "readonly_polling",
                    "dispatch_allowed": False, "last_results": dict(self._last)}

    def start(self) -> bool:
        with self._lock:
            if self._closed:
                raise ValueError("服务正在退出，不能重新启动只读轮询。")
            if self._thread is not None and self._thread.is_alive():
                if self._stop.is_set():
                    raise ValueError("正在等待当前只读查询结束，请稍后再启动。")
                return False
            if not any(plan.get("armed") for plan in self.tasks.plans()):
                raise ValueError("请先登记至少一条只读计划。")
            self._stop.clear()
            self._last = {}
            self._thread = threading.Thread(target=self._run, name="integration-readonly-scheduler", daemon=True)
            self._thread.start()
            return True

    def request_stop(self, *, closing: bool = False) -> None:
        with self._lock:
            self._closed = self._closed or closing
            self._stop.set()

    def stop(self, timeout: float = 5, *, closing: bool = False) -> bool:
        self.request_stop(closing=closing)
        thread = self.thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        return thread is None or not thread.is_alive()

    def _cycle(self):
        plans = self.tasks.plans()
        for plan in plans:
            if self._stop.is_set():
                return
            if not plan.get("armed"):
                continue
            config_id = plan["config_id"]
            try:
                receipt = self.tasks.tick(config_id, now=self.clock(), expected_plan_id=plan["plan_id"])
                if receipt is not None and not self._stop.is_set():
                    result = self.tasks.execute(receipt["run_id"], schedule_plan_id=plan["plan_id"])
                    outcome = {"state": result["status"], "run_id": receipt["run_id"]}
                else:
                    outcome = {"state": "waiting"}
            except Exception:  # noqa: BLE001 - local status must not expose driver/settings details
                outcome = {"state": "blocked", "message": "计划校验或入队失败；请检查配置和待执行任务。"}
            with self._lock:
                self._last[config_id] = outcome

    def _run(self):
        while not self._stop.is_set():
            try:
                self._cycle()
            except Exception:  # noqa: BLE001 - unavailable store; stop rather than spin or expose secrets
                with self._lock:
                    self._last["service"] = {"state": "blocked", "message": "只读计划存储不可用，轮询已停止。"}
                self._stop.set()
            if self._stop.wait(self.interval):
                return
