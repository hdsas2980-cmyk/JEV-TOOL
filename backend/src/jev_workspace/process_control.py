"""Windows local and cross-release service control, without a public shutdown API."""
from __future__ import annotations

import asyncio
import ctypes
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from .config import Settings

STATE_FILE = ".jev-service.json"


class ControlError(RuntimeError):
    pass


def _digest(root: Path) -> str:
    return hashlib.sha256(str(root.resolve()).casefold().encode()).hexdigest()[:20]


def _process_identity(pid: int) -> dict | None:
    if os.name != "nt" or pid <= 0:
        return None
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
    handle = kernel.OpenProcess(0x1000 | 0x100000, False, pid)
    if not handle:
        return None
    try:
        if kernel.WaitForSingleObject(handle, 0) != 258:
            return None
        image, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
        created, exited, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
        if not kernel.QueryFullProcessImageNameW(handle, 0, image, ctypes.byref(size)):
            return None
        if not kernel.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel_time), ctypes.byref(user_time)):
            return None
        return {"executable": str(Path(image.value).resolve()),
                "created": str((created.dwHighDateTime << 32) | created.dwLowDateTime)}
    finally:
        kernel.CloseHandle(handle)


class StopEvent:
    def __init__(self, name: str, *, create: bool):
        from ctypes import wintypes

        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel.CreateEventW.restype = wintypes.HANDLE
        self.kernel.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel.OpenEventW.restype = wintypes.HANDLE
        self.kernel.SetEvent.argtypes = [wintypes.HANDLE]
        self.kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = (self.kernel.CreateEventW(None, True, False, name) if create
                       else self.kernel.OpenEventW(0x0002, False, name))
        if not self.handle:
            raise ControlError("无法访问本机服务控制信号，请使用启动服务的同一Windows账户。")

    def signal(self):
        if not self.kernel.SetEvent(self.handle):
            raise ControlError("停止信号发送失败，未强制终止任何进程。")

    def signalled(self):
        return self.kernel.WaitForSingleObject(self.handle, 0) == 0

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def _event_name(root: Path, boot_id: str) -> str:
    # Default Windows event ACL allows the owning user/administrators, not remote HTTP.
    return "Global\\JevWorkspace.Stop." + _digest(root) + "." + boot_id


def _write_state(root: Path, state: dict):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, prefix=".jev-state-", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(state, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, root / STATE_FILE)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def _read_state(root: Path, *, expected_executable: str | None = None) -> dict | None:
    path = root / STATE_FILE
    try:
        if path.stat().st_size > 16384:
            return None
        state = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or state.get("root") != str(root.resolve()):
            return None
        if not isinstance(state.get("pid"), int) or not isinstance(state.get("created"), str):
            return None
        if not isinstance(state.get("boot_id"), str) or len(state["boot_id"]) != 32:
            return None
        int(state["boot_id"], 16)
        if not isinstance(state.get("port"), int) or not 1 <= state["port"] <= 65535:
            return None
        if state.get("status") not in {"running", "stopping"}:
            return None
        if not isinstance(state.get("host"), str):
            return None
        actual = _process_identity(state["pid"])
        if actual is None or actual != {key: state.get(key) for key in ("executable", "created")}:
            return None
        # Never control a different program merely because a PID file says so.
        expected_image = expected_executable or (sys.executable if getattr(sys, "frozen", False) else getattr(sys, "_base_executable", sys.executable))
        if Path(state["executable"]).resolve() != Path(expected_image).resolve():
            return None
        return state
    except (OSError, UnicodeError, ValueError, TypeError, KeyError):
        return None


def _url(host: str, port: int) -> str:
    host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
    return f"http://{'[' + host + ']' if ':' in host else host}:{port}/"


def _ready(state: dict) -> bool:
    try:
        opener = build_opener(ProxyHandler({}))
        with opener.open(_url(state["host"], state["port"]) + "v1/workspace/status", timeout=1) as response:
            value = json.load(response)
        return value.get("product") == "JEV工作台" and value.get("ready") is True
    except (OSError, URLError, ValueError, AttributeError):
        return False


class ManagedInstance:
    """Lifespan-owned state and same-account stop signal; no extra service process."""
    def __init__(self, settings: Settings, shutdown):
        self.root, self.shutdown = settings.root.resolve(), shutdown
        identity = _process_identity(os.getpid())
        if identity is None:
            raise ControlError("无法核验本机服务进程身份，拒绝创建不可靠的控制状态。")
        self.state = {"root": str(self.root), "pid": os.getpid(), **identity,
                      "boot_id": uuid.uuid4().hex, "host": settings.host, "port": settings.port,
                      "deployment_profile": settings.deployment_profile, "status": "running"}
        if os.environ.get("JEV_RELEASE_ID"):
            self.state.update(release_id=os.environ["JEV_RELEASE_ID"],
                              release_content_hash=os.environ.get("JEV_RELEASE_CONTENT_HASH", ""),
                              frontend=str(settings.frontend.resolve()))
        self.event = StopEvent(_event_name(self.root, self.state["boot_id"]), create=True)
        self.watcher = None

    def start(self):
        _write_state(self.root, self.state)
        self.watcher = asyncio.create_task(self._watch(), name="jev-local-stop")

    async def _watch(self):
        while True:
            if self.event.signalled():
                self.state["status"] = "stopping"
                try:
                    _write_state(self.root, self.state)
                except OSError:
                    pass  # A damaged status file must not prevent graceful shutdown.
                self.shutdown()
                return
            await asyncio.sleep(0.2)

    async def close(self):
        if self.watcher:
            self.watcher.cancel()
            try:
                await self.watcher
            except asyncio.CancelledError:
                pass
        self.event.close()
        path = self.root / STATE_FILE
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            if saved.get("boot_id") == self.state["boot_id"]:
                path.unlink(missing_ok=True)
        except (OSError, ValueError, AttributeError):
            pass


def _view(root: Path) -> dict:
    state = _read_state(root)
    if state is None:
        from .runtime import service_guard
        probe = service_guard(root)
        if not probe.acquire():
            return {"status": "unmanaged", "root": str(root), "pid": None, "ready": False,
                    "message": "当前目录已有未纳管服务持锁；拒绝误报停止或强杀，请先正常停止旧版服务。"}
        probe.release()
        return {"status": "stopped", "root": str(root), "pid": None, "ready": False,
                "message": "服务已停止，当前目录没有运行中的实例。"}
    ready = _ready(state)
    return {"status": "stopping" if state["status"] == "stopping" else ("running" if ready else "starting"),
            "root": str(root), "pid": state["pid"], "ready": ready, "url": _url(state["host"], state["port"]),
            "message": "服务正在停止，请等待已接收任务结束。" if state["status"] == "stopping" else ("服务运行正常。" if ready else "进程存在，服务尚未就绪。")}


def _start(settings: Settings, timeout: float) -> dict:
    root = settings.root.resolve()
    if _read_state(root) is not None:
        return {**_view(root), "message": "已有服务实例，未重复启动。"}
    from .runtime import service_guard

    guard = service_guard(root)
    if not guard.acquire():
        raise ControlError("当前目录已有服务持锁，但无匹配的受管状态；拒绝重复启动，请先正常停止旧版服务。")
    guard.release()
    try:
        with socket.socket(socket.AF_INET6 if ":" in settings.host else socket.AF_INET, socket.SOCK_STREAM) as probe:
            if os.name == "nt":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind((settings.host, settings.port))
    except OSError:
        raise ControlError("配置端口已被占用或地址不可用；未启动新进程，也未停止占用端口的程序。") from None
    command = [sys.executable]
    if not getattr(sys, "frozen", False):
        command += ["-m", "jev_workspace"]
    command += ["--root", str(root), "--host", settings.host, "--port", str(settings.port)]
    env = os.environ | {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    # Explicitly edited env must win after restart; do not pass old loaded JEV values
    # from the controller to the new worker (e.g. port, key, token TTL or schedules).
    config_keys = []
    if settings.config_file.is_file():
        for line in settings.config_file.read_text(encoding="utf-8-sig").splitlines():
            if not line.lstrip().startswith("#") and "=" in line:
                config_keys.append(line.split("=", 1)[0].strip())
    for key in config_keys:
        if key.startswith(("JEV_", "DINGTALK_", "NX_")):
            env.pop(key, None)
    process = subprocess.Popen(command, cwd=root, env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise ControlError("服务启动失败，请查看当前目录 .logs\\service.log；未启动其他实例。")
        state = _read_state(root)
        if state and (state["pid"] == process.pid or not getattr(sys, "frozen", False)) and _ready(state):
            return _view(root)
        time.sleep(0.2)
    return {**_view(root), "message": "启动等待超时；请查看日志和状态，禁止反复启动。"}


def _stop(root: Path, timeout: float) -> dict:
    state = _read_state(root)
    if state is None:
        return _view(root)
    event = StopEvent(_event_name(root, state["boot_id"]), create=False)
    try:
        event.signal()
    finally:
        event.close()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _process_identity(state["pid"]) != {key: state[key] for key in ("executable", "created")}:
            return _view(root)
        time.sleep(0.2)
    return {**_view(root), "status": "stopping", "message": "已请求正常停止，仍在等待后台任务；未强杀，未重启。"}




def control_settings(root: Path, *, host: str | None = None, port: int | None = None) -> Settings:
    """Read only routing fields; an invalid session/password must not block stop."""
    local = _read_state(root)
    if local:
        return Settings(root=root, host=local["host"], port=local["port"])
    values = {}
    try:
        for raw in (root / "jev.env").read_text(encoding="utf-8-sig").splitlines():
            if not raw.lstrip().startswith("#") and "=" in raw:
                key, value = raw.split("=", 1)
                if key.strip() in {"JEV_HOST", "JEV_PORT"}:
                    value = value.strip()
                    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                        value = value[1:-1]
                    values[key.strip()] = value
    except OSError:
        pass
    try:
        selected_port = int(port if port is not None else values.get("JEV_PORT", "8766"))
        return Settings(root=root, host=host or values.get("JEV_HOST") or "0.0.0.0", port=selected_port)
    except ValueError:
        # Local status/stop remain usable even after a typo in the env.  No
        # cross-directory discovery on a guessed port when routing is invalid.
        return Settings(root=root, host="invalid-config", port=8766)

def _port_instances(settings: Settings) -> list[dict]:
    from .windows_process import tcp_listeners

    if settings.host == "invalid-config":
        raise ControlError("env端口无效且本目录没有可核验实例；请修正端口后重试，未按默认端口猜测或结束其他实例。")
    try:
        listeners = tcp_listeners(settings.port)
    except OSError as error:
        raise ControlError("无法查询端口占用进程；未启动或结束任何进程。") from error
    instances = []
    seen = set()
    for listener in listeners:
        # A wildcard bind conflicts with every listener; specific addresses need only
        # include the same interface and wildcard listeners (including dual-stack).
        if settings.host not in {"0.0.0.0", "::"} and listener["host"] not in {settings.host, "0.0.0.0", "::"}:
            continue
        pid = listener["pid"]
        if pid in seen:
            continue
        seen.add(pid)
        identity = _process_identity(pid)
        image = Path(identity["executable"]) if identity else None
        state = None
        if image and image.name.casefold() in {"jev-workspace.exe", "jev-runtime.exe"}:
            runtime_root = image.parent.parent if image.name.casefold() == "jev-runtime.exe" and image.parent.name.casefold() == "runtime" else image.parent
            state = _read_state(runtime_root, expected_executable=str(image))
            if state and (state["pid"] != pid or state["port"] != settings.port):
                state = None
        if state is None:
            path = str(image) if image else "无法读取路径（可能权限不足）"
            raise ControlError(f"端口已被占用：{settings.port}，PID {pid}，程序 {path}。无法核验为受管JEV实例，未结束进程。")
        instances.append(state)
    if len(instances) > 1:
        raise ControlError("该端口存在多个实例，拒绝自动选择；请根据状态中的部署目录逐一处理。")
    return instances


def _active_state(settings: Settings) -> dict | None:
    return _read_state(settings.root.resolve()) or next(iter(_port_instances(settings)), None)


def _instance_view(settings: Settings, state: dict) -> dict:
    ready = _ready(state)
    cross = Path(state["root"]).resolve() != settings.root.resolve()
    return {"status": "stopping" if state["status"] == "stopping" else ("running" if ready else "starting"),
            "root": state["root"], "controller_root": str(settings.root.resolve()),
            "pid": state["pid"], "executable": state["executable"], "port": state["port"],
            "cross_directory": cross, "ready": ready, "url": _url(state["host"], state["port"]),
            "message": ("已按端口找到其他发布目录中的JEV实例；以下为实际运行目录。" if cross else "已找到当前JEV实例。")
                       + ("服务正在停止，请等待。" if state["status"] == "stopping" else ("服务运行正常。" if ready else "进程存在，服务尚未就绪。"))}


def _stop_discovered(settings: Settings, state: dict, timeout: float, *, force: bool = False, confirm_pid: int | None = None) -> dict:
    root = Path(state["root"])
    identity = {key: state[key] for key in ("executable", "created")}
    current = _read_state(root, expected_executable=state["executable"])
    if current != state:
        raise ControlError("目标实例状态已变化，请重新查询；未结束进程。")
    if force:
        if confirm_pid != state["pid"]:
            raise ControlError(f"强制结束需要明确确认当前进程号 {state['pid']}；未结束进程。")
        from .windows_process import terminate_exact
        try:
            terminate_exact(state["pid"], identity, timeout)
        except OSError as error:
            raise ControlError(str(error)) from error
    else:
        event = StopEvent(_event_name(root, state["boot_id"]), create=False)
        try:
            event.signal()
        finally:
            event.close()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if _process_identity(state["pid"]) != identity:
                break
            time.sleep(.2)
        else:
            return {**_instance_view(settings, state), "status": "stopping",
                    "message": "已请求正常停止，仍在等待后台任务；如确认必须结束，请使用强制结束并确认进程号。未启动替代实例。"}
    # Remove only this stopped generation's stale metadata, never a newer process's.
    try:
        saved = json.loads((root / STATE_FILE).read_text(encoding="utf-8"))
        if saved.get("boot_id") == state["boot_id"] and _process_identity(state["pid"]) != identity:
            (root / STATE_FILE).unlink(missing_ok=True)
    except (OSError, ValueError, AttributeError):
        pass
    return {"status": "stopped", "root": str(root), "pid": state["pid"], "ready": False,
            "message": ("已强制结束指定JEV进程；未自动重启。业务提交结果可能不确定，请先检查执行记录，禁止盲目重试。" if force else "已正常停止该JEV实例。")}


def _require_unmanaged_root(root: Path):
    if root.name.casefold() == 'data' and (root.parent / '.installation' / 'installation.json').is_file():
        raise ControlError('当前目录由 JEV 启动器管理，请在安装目录打开 Jev.Launcher.exe 启动或重启服务。')


def _restart_discovered(state: dict, timeout: float) -> dict:
    _require_unmanaged_root(Path(state['root']).resolve())
    # Restart is not an upgrade: retain the active executable, env and databases.
    # Do not silently run a new release against another release's database.
    command = [state["executable"], "--root", state["root"], "--control", "restart", "--control-json"]
    try:
        clean_env = {key: value for key, value in os.environ.items()
                     if not key.startswith(("JEV_", "NX_", "DINGTALK_"))}
        clean_env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        result = subprocess.run(command, check=False, cwd=state["root"], env=clean_env, stdin=subprocess.DEVNULL,
                                capture_output=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW,
                                timeout=timeout * 3 + 10)
        value = json.loads(result.stdout)
        if not isinstance(value, dict) or "status" not in value or "message" not in value:
            raise ValueError("invalid controller response")
        return {**value, "message": "重启实际运行目录（不自动升级或切换数据库）。" + value["message"]}
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise ControlError("实际实例重启未确认完成，请查询状态和日志；禁止反复启动。") from error


def control_service(settings: Settings, action: str, *, timeout: float = 30, confirm_pid: int | None = None) -> dict:
    if os.name != "nt":
        raise ControlError("当前交互式进程管理仅支持Windows。")
    if action not in {"start", "stop", "restart", "status", "force-stop"}:
        raise ControlError("未知服务管理操作。")
    root = settings.root.resolve()
    # A detached child would not belong to the desktop Job, even with the right port.
    if action in {'start', 'restart'}:
        _require_unmanaged_root(root)
    root.mkdir(parents=True, exist_ok=True)
    from .runtime import DeploymentGuard

    guard = DeploymentGuard(name="JevWorkspace.Control." + _digest(root), lock_path=root / ".jev-control.lock")
    # One controller per port, even when two release directories are opened.
    port_path = Path(tempfile.gettempdir()) / ("jev-control-port-" + str(settings.port) + ".lock")
    port_guard = DeploymentGuard(name="JevWorkspace.Control.Port." + str(settings.port), lock_path=port_path)
    port_guard.name = "JevWorkspace.Control.Port." + str(settings.port)
    if not guard.acquire():
        raise ControlError("另一管理操作正在执行，请等待完成后再试。")
    locked = False
    try:
        if not port_guard.acquire():
            raise ControlError("该端口已有另一管理操作正在执行，请等待完成后再试。")
        locked = True
        # Restart first observes the local generation.  This preserves the
        # in-flight stop guard and makes it safe to discover a cross-release
        # generation only after the current directory has no live instance.
        local_state = _read_state(root)
        if action == "restart" and local_state is None:
            local_result = _stop(root, timeout)
            if local_result["status"] != "stopped":
                return local_result
        state = _active_state(settings)
        if state:
            cross = Path(state["root"]).resolve() != root
            if action in {"status", "start"}:
                result = _instance_view(settings, state)
                if action == "start":
                    result["message"] += "已有服务，未重复启动；切换版本请先停止，再从选定部署目录启动。"
                return result
            if action == "force-stop":
                return _stop_discovered(settings, state, timeout, force=True, confirm_pid=confirm_pid)
            if action == "stop":
                return _stop_discovered(settings, state, timeout)
            if cross and action == "restart":
                # The old controller keeps the active env/database.  Do not let
                # a new release silently start against its own sample database.
                port_guard.release()
                locked = False
                if _read_state(Path(state["root"]), expected_executable=state["executable"]) != state:
                    raise ControlError("目标实例已变化，请重新查询状态。")
                return _restart_discovered(state, timeout)
        if action == "status":
            return _view(root)
        if action in {"stop", "force-stop"}:
            return _stop(root, timeout)
        if action == "restart":
            result = _stop(root, timeout)
            if result["status"] != "stopped":
                return result
        return _start(settings, timeout)
    finally:
        if locked:
            port_guard.release()
        guard.release()
