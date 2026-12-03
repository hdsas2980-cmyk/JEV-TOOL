"""Host locking tests never terminate user services."""
import ctypes
import os
import subprocess
import sys
import uuid

import pytest
from jev_workspace import host_instance as host


class Fn:
    def __init__(self, result):
        self.result = result
        self.calls = []
    def __call__(self, *args):
        self.calls.append(args)
        return self.result


class Kernel:
    def __init__(self, wait=0, handle=123):
        self.CreateMutexW = Fn(handle)
        self.WaitForSingleObject = Fn(wait)
        self.ReleaseMutex = Fn(1)
        self.CloseHandle = Fn(1)


@pytest.mark.parametrize("wait", [0, 0x80])
def test_acquired_or_abandoned(monkeypatch, wait):
    kernel = Kernel(wait)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: kernel, raising=False)
    lease = host.HostServiceLease()
    assert lease.acquire()
    assert lease.acquire()
    assert len(kernel.CreateMutexW.calls) == 1
    lease.release()
    lease.release()
    assert len(kernel.ReleaseMutex.calls) == len(kernel.CloseHandle.calls) == 1


@pytest.mark.parametrize("wait", [0x102, 0xffffffff])
def test_busy_or_error_closes_handle(monkeypatch, wait):
    kernel = Kernel(wait)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: kernel, raising=False)
    lease = host.HostServiceLease()
    if wait == 0x102:
        assert not lease.acquire()
    else:
        with pytest.raises(RuntimeError):
            lease.acquire()
    assert lease.handle is None
    assert len(kernel.CloseHandle.calls) == 1
    assert not kernel.ReleaseMutex.calls


def test_permission_failure_closed(monkeypatch):
    kernel = Kernel(handle=0)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: kernel, raising=False)
    with pytest.raises(RuntimeError):
        host.HostServiceLease().acquire()
    assert not kernel.WaitForSingleObject.calls


@pytest.mark.parametrize("conflicts", [True, False])
def test_legacy_conflict_and_scan_error_release(monkeypatch, conflicts):
    kernel = Kernel()
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: kernel, raising=False)
    def scan():
        if conflicts:
            return [{"pid": 123, "executable": "old.exe"}]
        raise RuntimeError("scan failed")
    monkeypatch.setattr(host, "legacy_service_pids", scan)
    with pytest.raises(RuntimeError):
        host.acquire_host_service()
    assert len(kernel.ReleaseMutex.calls) == len(kernel.CloseHandle.calls) == 1


def test_success_keeps_lock_until_shutdown(monkeypatch):
    kernel = Kernel()
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: kernel, raising=False)
    monkeypatch.setattr(host, "legacy_service_pids", lambda: [])
    lease = host.acquire_host_service()
    assert not kernel.ReleaseMutex.calls
    lease.release()
    assert kernel.ReleaseMutex.calls


@pytest.mark.skipif(os.name != "nt", reason="Windows named mutex")
def test_real_cross_process_lock_and_release(monkeypatch):
    # A unique test mutex prevents interference with installed JEV instances.
    name = "Global\\JEV.Test." + uuid.uuid4().hex
    lease = host.HostServiceLease(name=name)
    assert lease.acquire()
    code = "from jev_workspace import host_instance as h; h.NAME=" + repr(name) + "; l=h.HostServiceLease(name=h.NAME); print(l.acquire()); l.release()"
    env = os.environ.copy()
    from pathlib import Path
    env["PYTHONPATH"] = str(Path(host.__file__).parents[1])
    def run():
        return subprocess.check_output([sys.executable, "-c", code], env=env, text=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW).strip()
    try:
        assert run() == "False"
    finally:
        lease.release()
    assert run() == "True"
