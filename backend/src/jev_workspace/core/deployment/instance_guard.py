"""Cross-platform single-process guard for the JEV Web service."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Self


class InstanceAlreadyRunning(RuntimeError):
    """Raised when another service process owns the instance guard."""


class SingleInstanceGuard:
    """Hold an OS-owned lock for the whole service-process lifetime.

    Windows uses a named mutex so a crashed process cannot leave a stale lock
    file.  POSIX uses an advisory file lock for local development and tests.
    The handle/file descriptor intentionally stays open until ``release``.
    """

    def __init__(self, *, name: str = "JevWorkspace.Service", lock_path: Path | None = None) -> None:
        self.name = os.getenv("JEV_INSTANCE_MUTEX_NAME", name)
        self.lock_path = lock_path or self._default_lock_path()
        self._handle: Any = None
        self._stream: Any = None
        self._acquired = False

    @staticmethod
    def _default_lock_path() -> Path:
        override = os.getenv("JEV_INSTANCE_LOCK_FILE", "").strip()
        if override:
            return Path(override).expanduser().resolve()
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent / ".jev-workspace.instance.lock"
        return Path(__file__).resolve().parents[4] / ".jev-workspace.instance.lock"

    @property
    def acquired(self) -> bool:
        return self._acquired

    def acquire(self) -> bool:
        if self._acquired:
            return True
        if os.name == "nt":
            mutex_result = self._acquire_windows_mutex()
            if mutex_result is not None:
                self._acquired = mutex_result
                return mutex_result
        acquired = self._acquire_file_lock()
        self._acquired = acquired
        return acquired

    def _acquire_windows_mutex(self) -> bool | None:
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            create_mutex = kernel32.CreateMutexW
            create_mutex.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
            create_mutex.restype = wintypes.HANDLE
            close_handle = kernel32.CloseHandle
            close_handle.argtypes = [wintypes.HANDLE]
            close_handle.restype = wintypes.BOOL
            ctypes.set_last_error(0)
            handle = create_mutex(None, True, f"Local\\{self.name}")
            if not handle:
                return None
            if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
                close_handle(handle)
                return False
            self._handle = (kernel32, handle)
            return True
        except (AttributeError, OSError, TypeError):
            return None

    def _acquire_file_lock(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        stream = self.lock_path.open("a+b")
        stream.seek(0)
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, OSError):
            stream.close()
            return False
        self._stream = stream
        return True

    def release(self) -> None:
        if self._stream is not None:
            try:
                if os.name == "nt":
                    import msvcrt

                    self._stream.seek(0)
                    msvcrt.locking(self._stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(self._stream.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            finally:
                self._stream.close()
                self._stream = None
        if self._handle is not None:
            kernel32, handle = self._handle
            try:
                kernel32.CloseHandle(handle)
            finally:
                self._handle = None
        self._acquired = False

    def __enter__(self) -> Self:
        if not self.acquire():
            raise InstanceAlreadyRunning("JEV 工作台已有一个服务进程正在运行。")
        return self

    def __exit__(self, _type, _value, _traceback) -> None:
        self.release()
