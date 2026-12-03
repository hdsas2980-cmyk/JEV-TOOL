"""Machine-wide Windows service lifetime guard; independent of data root/port.

Only real server lifetimes acquire it, not desktop-control helper processes.
No env bypass: running on another port is still a second JEV service.
"""
from __future__ import annotations
import ctypes
import os
from ctypes import wintypes

NAME = "Global\\JEV.Service.SingleHost.v1"

class HostServiceLease:
    def __init__(self, *, name=NAME):
        self.name = name
        self.handle = None
        self.kernel = None

    def acquire(self):
        if self.handle is not None:
            return True
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.CreateMutexW.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.CreateMutexW(None, False, self.name)
        if not handle:
            raise RuntimeError("无法核验主机级JEV实例锁，请检查权限；未启动第二个服务。")
        result = kernel.WaitForSingleObject(handle, 0)
        if result not in (0, 0x80):  # acquired or abandoned owner
            kernel.CloseHandle(handle)
            if result == 0x102:
                return False
            raise RuntimeError("主机级JEV实例锁异常，拒绝继续启动。")
        self.kernel, self.handle = kernel, handle
        return True

    def release(self):
        if self.handle is not None:
            try:
                self.kernel.ReleaseMutex(self.handle)
            finally:
                self.kernel.CloseHandle(self.handle)
                self.handle = None


def legacy_service_pids():
    """Find already running packaged versions predating the host-wide lock.

    Control helpers have no matching managed state and must not be mistaken for
    servers. Unknown processes are never terminated by this check.
    """
    from pathlib import Path
    from .process_control import _process_identity, _read_state
    api = ctypes.WinDLL("psapi", use_last_error=True)
    api.EnumProcesses.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    api.EnumProcesses.restype = wintypes.BOOL
    size = 1024
    while True:
        pids = (wintypes.DWORD * size)()
        used = wintypes.DWORD()
        if not api.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(used)):
            raise RuntimeError("无法枚举服务进程，拒绝启动。")
        if used.value < ctypes.sizeof(pids):
            break
        size *= 2
    found = []
    for pid in pids[:used.value // ctypes.sizeof(wintypes.DWORD)]:
        if pid == os.getpid() or not pid:
            continue
        identity = _process_identity(pid)
        if not identity:
            continue
        image = Path(identity['executable'])
        if image.name.casefold() not in {'jev-runtime.exe', 'jev-workspace.exe'}:
            continue
        root = image.parent.parent if image.parent.name.casefold() == 'runtime' else image.parent
        for candidate in (root, root / 'data', root.parent / 'data'):
            state = _read_state(candidate, expected_executable=str(image))
            if state and state['pid'] == pid:
                found.append({'pid': pid, 'executable': str(image), 'root': state['root']})
                break
    return found


def acquire_host_service():
    lease = HostServiceLease()
    if not lease.acquire():
        raise RuntimeError("本机已有JEV服务运行（可能来自其他版本或端口）。请先停止并退出旧版本。")
    try:
        conflicts = legacy_service_pids()
        if conflicts:
            details = '; '.join(f"PID {p['pid']} {p['executable']}" for p in conflicts)
            raise RuntimeError("检测到旧版本JEV服务，请先停止并退出：" + details)
        return lease
    except BaseException:
        lease.release()
        raise
