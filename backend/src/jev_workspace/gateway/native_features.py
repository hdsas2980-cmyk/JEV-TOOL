"""Small bounded native alternatives to arbitrary gateway plugins."""
from __future__ import annotations

import copy
import hashlib
import json
import threading
import time
from collections import OrderedDict


class ResponseCache:
    """Process-local LRU cache; never executes user code or persists credentials."""

    def __init__(self, max_entries: int = 256, max_bytes: int = 16_000_000):
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self._entries = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()

    @staticmethod
    def key(endpoint: dict, values: dict) -> str:
        payload = json.dumps(
            [endpoint.get("id"), endpoint.get("version"), values],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def get(self, key: str):
        now = time.monotonic()
        with self._lock:
            entry = self._entries.pop(key, None)
            if entry is None:
                return None
            expires, size, value = entry
            if expires <= now:
                self._bytes -= size
                return None
            self._entries[key] = entry
            return copy.deepcopy(value)

    def put(self, key: str, value: dict, ttl_seconds: int) -> bool:
        encoded = json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        size = len(encoded)
        if ttl_seconds <= 0 or size > self.max_bytes // 2:
            return False
        with self._lock:
            old = self._entries.pop(key, None)
            if old:
                self._bytes -= old[1]
            self._entries[key] = (
                time.monotonic() + min(300, ttl_seconds),
                size,
                copy.deepcopy(value),
            )
            self._bytes += size
            while len(self._entries) > self.max_entries or self._bytes > self.max_bytes:
                _, removed = self._entries.popitem(last=False)
                self._bytes -= removed[1]
        return True

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._bytes = 0

    def status(self) -> dict:
        with self._lock:
            return {
                "entries": len(self._entries),
                "bytes": self._bytes,
                "max_entries": self.max_entries,
                "max_bytes": self.max_bytes,
            }
