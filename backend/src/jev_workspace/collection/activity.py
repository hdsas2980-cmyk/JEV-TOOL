"""Process-local exclusion for the single-runtime collection domain.

Reserve work before enqueueing, release on completion OR cancellation. Maintenance
never waits for unknown network I/O and never stops another collector implicitly.
All legacy and new collectors must enter through this coordinator.
"""
from contextlib import contextmanager
from functools import wraps
from threading import Lock, get_ident


class CollectionBusy(ValueError):
    pass


class Activity:
    def __init__(self):
        self._lock = Lock()
        self._workers = 0
        self._maintenance = False
        self._owners = {}

    def reserve(self, owner=None):
        with self._lock:
            if self._maintenance:
                raise CollectionBusy("采集存储正在维护，请稍后重试。")
            if owner and any(key != owner and count for key, count in self._owners.items()):
                raise CollectionBusy("旧考勤与新采集不能并行执行，请先结束当前采集。")
            self._workers += 1
            if owner:
                self._owners[owner] = self._owners.get(owner, 0) + 1
        released = False

        def release():
            nonlocal released
            with self._lock:
                if not released:
                    released = True
                    self._workers -= 1
                    if owner:
                        self._owners[owner] -= 1
        return release

    @contextmanager
    def work(self, owner=None):
        release = self.reserve(owner)
        try:
            yield
        finally:
            release()

    def submit(self, executor, function, *args, collection_owner=None, **kwargs):
        release = self.reserve(collection_owner)
        try:
            future = executor.submit(function, *args, **kwargs)
        except BaseException:
            release()
            raise
        future.add_done_callback(lambda _: release())
        return future

    @contextmanager
    def maintenance(self):
        with self._lock:
            if self._maintenance or self._workers:
                raise CollectionBusy("仍有采集执行、排队或配置操作，请结束后再维护存储。")
            self._maintenance = get_ident()
        try:
            yield
        finally:
            with self._lock:
                self._maintenance = False

    def require_maintenance(self):
        with self._lock:
            if self._maintenance != get_ident():
                raise CollectionBusy("配置导入必须持有当前线程的采集维护锁。")


activity = Activity()


def collection_work(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        with activity.work():
            return function(*args, **kwargs)
    return guarded


def _owned_work(owner):
    def decorate(function):
        @wraps(function)
        def guarded(*args, **kwargs):
            with activity.work(owner):
                if owner == "legacy":
                    args[0]._require_legacy_ownership()
                return function(*args, **kwargs)
        return guarded
    return decorate


legacy_work = _owned_work("legacy")
collection_execution = _owned_work("collection")
