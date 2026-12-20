"""Private Electron host process. Owns only itself and its newly spawned children.

The global desktop lease matches WPF. A Windows kill-on-close Job contains this
helper before it can start Runtime, so even startup waits are lifecycle-bound.
No process discovery result is ever assigned, stopped or killed by this helper.
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
from ctypes import wintypes
from pathlib import Path
from threading import Thread

from .desktop_errors import desktop_error
from .desktop_session import _unique_object, _write

LAUNCHER_MUTEX = "Global\\JEV.Launcher.SingleHost.v1"
ACTIONS = frozenset({"status", "settings", "module-settings", "data-status", "start", "stop", "save-settings", "save-module-settings",
    "accept-settings", "auth-reset", "data-test", "data-backup", "data-verify",
    "data-preflight", "data-legacy-preview", "data-migrate", "data-external-migrate", "data-external-rollback",
    "data-import-preview", "data-import", "data-legacy-retire", "data-legacy-restore", "data-legacy-restore-preview", "data-legacy-resume", "data-legacy-align-preview", "data-legacy-align", "data-legacy-unalign-preview", "data-legacy-unalign"})


class BasicLimits(ctypes.Structure):
    _fields_ = [("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
        ("flags", wintypes.DWORD), ("min_working_set", ctypes.c_size_t),
        ("max_working_set", ctypes.c_size_t), ("active_processes", wintypes.DWORD),
        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]


class IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in ("read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [("basic", BasicLimits), ("io", IoCounters), ("process_memory", ctypes.c_size_t),
        ("job_memory", ctypes.c_size_t), ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]


class RuntimeJob:
    def __init__(self):
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        k = self.kernel
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = k.CreateJobObjectW(None, None)
        self.self_assigned = False
        if not self.handle:
            raise RuntimeError("无法创建桌面服务生命周期保护。")
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE; no breakaway.
        if not k.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            self.close()
            raise RuntimeError("无法配置桌面服务生命周期保护。")

    def assign(self, process_handle):
        if not self.kernel.AssignProcessToJobObject(self.handle, process_handle):
            raise RuntimeError("不能建立所属服务生命周期绑定，已阻止启动。")

    def assign_self(self):
        self.assign(self.kernel.GetCurrentProcess())
        self.self_assigned = True

    def contains_pid(self, pid):
        """Only a held process handle and this exact Job establish ownership."""
        if type(pid) is not int or pid <= 0 or not self.handle:
            return False
        k = self.kernel
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenProcess.restype = wintypes.HANDLE
        k.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
        handle = k.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            belongs = wintypes.BOOL()
            return bool(k.IsProcessInJob(handle, self.handle, ctypes.byref(belongs)) and belongs.value)
        finally:
            k.CloseHandle(handle)

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def _parent_pid(pid):
    """Resolve one already identified ancestor, never select by executable name."""
    class Entry(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD),
            ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t),
            ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
            ("parent", wintypes.DWORD), ("priority", wintypes.LONG),
            ("flags", wintypes.DWORD), ("image", wintypes.WCHAR * 260)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = k.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise RuntimeError("无法核验桌面父进程链。")
    try:
        entry = Entry(); entry.size = ctypes.sizeof(entry)
        found = k.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            if entry.pid == pid:
                return entry.parent
            found = k.Process32NextW(snapshot, ctypes.byref(entry))
        raise RuntimeError("桌面父进程已经退出。")
    finally:
        k.CloseHandle(snapshot)


def watch_parent():
    """Use a held parent handle; no image-name search and no termination of parent."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.WaitForSingleObject.restype = wintypes.DWORD
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    parent_pid = os.getppid()
    handle = k.OpenProcess(0x100000 | 0x1000, False, parent_pid)
    # Windows venv python.exe is a redirector which waits for this interpreter.
    # Watching that redirector creates a lifecycle cycle; watch its actual parent.
    if handle and not getattr(sys, "frozen", False):
        from .process_control import _process_identity
        parent = _process_identity(parent_pid)
        base = getattr(sys, "_base_executable", sys.executable)
        if (parent and Path(base).resolve() != Path(sys.executable).resolve()
                and Path(parent["executable"]).resolve() == Path(sys.executable).resolve()):
            ancestor_handle = None
            try:
                ancestor_pid = _parent_pid(parent_pid)
                ancestor_handle = k.OpenProcess(0x100000 | 0x1000, False, ancestor_pid)
                ancestor = _process_identity(ancestor_pid)
                if not ancestor_handle or not ancestor or int(ancestor["created"]) > int(parent["created"]):
                    raise RuntimeError("桌面父进程链无法核验。")
            except BaseException:
                if ancestor_handle:
                    k.CloseHandle(ancestor_handle)
                k.CloseHandle(handle)
                raise
            k.CloseHandle(handle)
            handle = ancestor_handle
    if not handle:
        raise RuntimeError("无法核验桌面父进程，拒绝继续。")
    def monitor():
        result = k.WaitForSingleObject(handle, 0xFFFFFFFF)
        k.CloseHandle(handle)
        if result == 0:
            os._exit(5)  # Closes this helper's Job; only owned descendants terminate.
        os._exit(6)  # Losing parent ownership is also fail-closed.
    Thread(target=monitor, name="jev-desktop-parent", daemon=True).start()


class HostController:
    """Shared Python host operations, fixed root and pinned managed release."""
    def __init__(self, root):
        from .releases.configuration import binding
        from .releases.store import no_links
        self.root = no_links(Path(root)).resolve(strict=True)
        no_links(self.root / "jev.env")
        self.runtime_job = None
        if not (self.root / "jev.env").is_file():
            raise ValueError("安装目录缺少jev.env。")
        self.managed = binding(self.root / "jev.env")
        self.pinned = None
        if self.managed:
            controller, profile = self.managed
            self.pinned = (profile["name"], profile["release_id"], profile["content_hash"])
            if getattr(sys, "frozen", False) and controller.expected(profile).resolve() != Path(sys.executable).resolve():
                raise ValueError("当前内部组件与安装绑定不一致。")

    def dispatch(self, action, payload=None):
        from .releases.store import no_links
        no_links(self.root / "jev.env")
        # A persistent helper must not retain values loaded by an earlier start.
        keys = lambda name: name.upper().startswith(("JEV_", "NX_", "DINGTALK_"))
        before = {name:value for name,value in os.environ.items() if keys(name)}
        for name in before:
            os.environ.pop(name, None)
        try:
            return self._dispatch(action, payload)
        finally:
            for name in list(os.environ):
                if keys(name):
                    os.environ.pop(name, None)
            os.environ.update(before)

    def _dispatch(self, action, payload=None):
        from .desktop_control import dispatch
        if action not in ACTIONS:
            raise ValueError("不支持的本机操作。")
        if action == 'start' and self.managed:
            from .security import IdentityStore
            IdentityStore(self.root).check_start()
        if action == "stop":
            current = self._dispatch("status")
            pid = current.get("pid")
            if pid is not None and (self.runtime_job is None or not self.runtime_job.contains_pid(pid)):
                # One recovery case: an old untagged launch of this exact installed
                # binary. Never adopt a process into our Job or terminate by PID.
                if self.managed and self.runtime_job is not None and current.get('status') == 'unbound':
                    controller, _ = self.managed
                    profile = current['profile']
                    with controller.store.lock():
                        state = controller.state(profile)
                        if controller.unbound_local(profile, state) and state['pid'] == pid:
                            stopped = controller.stop(profile['name'], profile['revision'], unbound_state=state)
                            return stopped | {'root': str(self.root)}
                raise ValueError("服务不属于本桌面会话，拒绝停止其他进程。")
        if self.managed:
            controller, _ = self.managed
            profile = controller.profile(self.pinned[0])
            if (profile["name"], profile["release_id"], profile["content_hash"]) != self.pinned:
                raise ValueError("安装绑定已变化，请退出后重新打开当前安装。")
            if action in {"status", "start", "stop"}:
                request = {"action":action, "profile":profile["name"], "revision":profile["revision"]}
                result = controller.dispatch(request)
                if action == 'status' and result.get('status') == 'stopped':
                    from .security import IdentityStore, IdentityFileError, IdentityKeyError
                    try:
                        identity = IdentityStore(self.root).read()
                        if not identity or not identity['password_hash']:
                            result['message'] = '首次使用请到「系统设置 → 账户与密码重置」设置登录密码。'
                    except (IdentityFileError, IdentityKeyError) as exc:
                        result['message'] = str(exc)
                return result | {"root":str(self.root)}
        return dispatch(self.root, action, payload)


def acquire_desktop_lease():
    from .host_instance import HostServiceLease, legacy_service_pids
    lease = HostServiceLease(name=LAUNCHER_MUTEX)
    if not lease.acquire():
        raise RuntimeError("本机已有JEV主程序，请先停止并退出旧版本。")
    try:
        probe = HostServiceLease()
        if not probe.acquire():
            raise RuntimeError("本机已有JEV服务，请先停止并退出旧版本；未接管其他进程。")
        probe.release()
        if legacy_service_pids():
            raise RuntimeError("检测到旧JEV服务，请先停止；未接管或强制结束任何进程。")
        return lease
    except BaseException:
        lease.release()
        raise


def serve(root, source, destination, *, controller=None, lease_factory=acquire_desktop_lease,
          job_factory=RuntimeJob, parent_watch=watch_parent):
    lease = job = None
    try:
        controller = controller or HostController(root)
        lease = lease_factory()
        job = job_factory()
        job.assign_self()
        controller.runtime_job = job
        parent_watch()
        _write(destination, {"id":0,"ok":True,"result":{"root":str(controller.root),"host_protocol":1}})
        last_identifier = 0
        while True:
            raw = source.readline(65537)
            if not raw:
                # Broken IPC is a host failure, not a request to abandon a live Runtime.
                # No discovery/stop on EOF: another controller may have started a
                # service since hello. Kernel cleanup affects only this Job.
                return 0
            identifier = None
            try:
                if len(raw.encode("utf-8")) > 65536 or not raw.endswith("\n"):
                    return 2
                request = json.loads(raw, object_pairs_hook=_unique_object)
                if not isinstance(request, dict) or set(request) - {"id","action","payload"}:
                    raise ValueError()
                identifier = request["id"]
                if type(identifier) is not int or not last_identifier < identifier <= 2147483647:
                    identifier = None
                    raise ValueError()
                last_identifier = identifier
                action = request["action"]
                payload_actions = {"save-settings", "save-module-settings", "accept-settings", "auth-reset", "data-test", "data-verify", "data-external-migrate", "data-import-preview", "data-import", "data-legacy-retire", "data-legacy-restore", "data-legacy-restore-preview", "data-legacy-resume", "data-legacy-align-preview", "data-legacy-align", "data-legacy-unalign-preview", "data-legacy-unalign"}
                if isinstance(action, str) and action in payload_actions:
                    if not isinstance(request.get("payload"), dict):
                        raise ValueError()
                elif "payload" in request:
                    raise ValueError()
                if action == "close":
                    state = controller.dispatch("status")
                    if state.get("pid") is not None or not (state.get("status") == "stopped" or state.get("stopped_confirmed") is True):
                        raise ValueError("服务未确认停止。")
                    _write(destination, {"id":identifier,"ok":True,"result":{"closed":True}})
                    return 0
                if not isinstance(action, str) or action not in ACTIONS:
                    raise ValueError()
                result = controller.dispatch(action, request.get("payload"))
                response = {"id":identifier,"ok":True,"result":result}
                if len(json.dumps(response, ensure_ascii=False, allow_nan=False).encode()) > 2*1024*1024:
                    raise ValueError()
            except Exception as error:  # noqa: BLE001 - only allowlisted error codes cross IPC
                response = {"id": identifier, **desktop_error(error)}
            _write(destination, response)
    except Exception:  # noqa: BLE001 - fail closed without leaking host internals
        _write(destination, {"id":0,"ok":False,"error":"无法取得主机控制权或初始化失败，请先停止并退出旧JEV，核对安装目录。"})
        return 2
    finally:
        if lease:
            lease.release()
        # Closing a Job containing ourselves terminates this process immediately.
        # Let normal process exit close it after stdio has flushed instead.
        if job and not job.self_assigned:
            job.close()
