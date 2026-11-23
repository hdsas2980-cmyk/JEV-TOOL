"""Bounded concurrency and non-secret, request-local delivery measurements."""
from __future__ import annotations

import logging
import threading
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from functools import wraps
from time import perf_counter

from jev_workspace.core.persistence import json_dumps

_trace = ContextVar("delivery_trace", default=None)


@contextmanager
def stage(name):
    trace = _trace.get()
    start = perf_counter()
    try:
        yield
    finally:
        if trace is not None:
            value = trace.setdefault(name, {"calls": 0, "ms": 0.0})
            value["calls"] += 1
            value["ms"] = round(value["ms"] + (perf_counter() - start) * 1000, 3)


def measured(name):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            with stage(name):
                return fn(*args, **kwargs)
        return wrapped
    return decorate


def traced_trigger(fn):
    @wraps(fn)
    def wrapped(self, task_id, **kwargs):
        trace = {}
        token = _trace.set(trace)
        result = None
        start = perf_counter()
        try:
            scope = getattr(self.sources, "execution_scope", nullcontext)
            with scope():
                result = fn(self, task_id, **kwargs)
            return result
        finally:
            trace["total"] = {"calls": 1, "ms": round((perf_counter() - start) * 1000, 3)}
            _trace.reset(token)
            command = result.get("outbox_id") if isinstance(result, dict) else None
            if command and not result.get("deduplicated"):
                try:
                    self.store.update(command, performance_json=json_dumps(trace))
                    result["performance"] = trace
                except Exception:  # noqa: BLE001 - telemetry must not change delivery outcome
                    logging.getLogger(__name__).warning("delivery timing persistence failed")
            logging.getLogger(__name__).info("delivery_timing %s", json_dumps({
                "command_id": command, "returned": result is not None, "stages": trace,
            }))
    return wrapped


class KeyedLocks:
    """Remove locks after the last owner/waiter to bound record-lock memory."""
    def __init__(self):
        self._guard = threading.Lock()
        self._items = {}

    @contextmanager
    def hold(self, key):
        with self._guard:
            entry = self._items.setdefault(key, [threading.RLock(), 0])
            entry[1] += 1
        try:
            with stage("record_lock_wait"):
                entry[0].acquire()
            try:
                yield
            finally:
                entry[0].release()
        finally:
            with self._guard:
                entry[1] -= 1
                if not entry[1]:
                    del self._items[key]


class ConfigurationGate:
    """Concurrent executions, exclusive configuration edits, writer preference."""
    def __init__(self):
        self._condition = threading.Condition(threading.RLock())
        self._readers = {}
        self._writer = None
        self._depth = 0
        self._waiting = 0

    @contextmanager
    def reader(self):
        owner = threading.get_ident()
        with self._condition:
            while self._writer not in (None, owner) or (
                self._waiting and owner not in self._readers and self._writer != owner
            ):
                self._condition.wait()
            self._readers[owner] = self._readers.get(owner, 0) + 1
        try:
            yield
        finally:
            with self._condition:
                self._readers[owner] -= 1
                if not self._readers[owner]:
                    del self._readers[owner]
                self._condition.notify_all()

    def __enter__(self):
        owner = threading.get_ident()
        with self._condition:
            if self._writer == owner:
                self._depth += 1
                return self
            if owner in self._readers:
                raise RuntimeError("Configuration cannot be edited inside a delivery execution")
            self._waiting += 1
            try:
                while self._writer is not None or self._readers:
                    self._condition.wait()
                self._writer, self._depth = owner, 1
            finally:
                self._waiting -= 1
        return self

    def __exit__(self, *_):
        with self._condition:
            self._depth -= 1
            if not self._depth:
                self._writer = None
                self._condition.notify_all()


@contextmanager
def execution_slot(slots, gate):
    with stage("capacity_wait"):
        slots.acquire()
    try:
        with stage("configuration_wait"):
            lease = gate.reader()
            lease.__enter__()
        try:
            yield
        finally:
            lease.__exit__(None, None, None)
    finally:
        slots.release()
