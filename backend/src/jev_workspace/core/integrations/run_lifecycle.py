"""Owned preview heartbeat, deliberately unrelated to business dispatch."""

from __future__ import annotations

import threading
import uuid


class PreviewLease:
    def __init__(self, store, summary: dict, *, lease_seconds: float = 120, interval: float = 20,
                 claimed_owner: str | None = None):
        if not 0 < interval < lease_seconds:
            raise ValueError("心跳周期必须小于预览租约时长。")
        self.store, self.summary = store, summary
        self.lease_seconds, self.interval = lease_seconds, interval
        self.owner = claimed_owner or uuid.uuid4().hex
        self._claimed = claimed_owner is not None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._heartbeat, name="integration-preview-heartbeat", daemon=True)

    def __enter__(self):
        if self._claimed:
            if not self.store.renew_integration_preview(self.summary["run_id"], self.owner,
                                                       lease_seconds=self.lease_seconds):
                raise ValueError("只读任务租约已失效，禁止继续执行。")
        else:
            self.store.begin_integration_preview(self.summary, self.owner, lease_seconds=self.lease_seconds)
        self._thread.start()
        return self

    def _heartbeat(self):
        while not self._stop.wait(self.interval):
            try:
                if not self.store.renew_integration_preview(
                    self.summary["run_id"], self.owner, lease_seconds=self.lease_seconds,
                ):
                    return
            except Exception:  # noqa: BLE001 - store unavailable; leave durable lease to expire
                return

    def finish(self, outcome: dict, *, expected_settings: dict | None = None) -> bool:
        return self.store.finish_integration_preview(self.summary["run_id"], self.owner, outcome,
                                                      expected_settings=expected_settings)

    def __exit__(self, *_):
        self._stop.set()
        self._thread.join(timeout=6)
