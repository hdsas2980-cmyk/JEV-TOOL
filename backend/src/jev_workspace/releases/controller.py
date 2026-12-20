"""One Python control contract shared by WPF and scripts; never a second service."""
from __future__ import annotations

import ipaddress
import json
import os
import shutil
import socket
import subprocess
import time
import uuid
from pathlib import Path

from .store import (
    ReleaseError,
    ReleaseStore,
    atomic_json,
    digest,
    identifier,
    no_links,
    read_json,
    stamp,
)


class ConfigChanged(ReleaseError):
    """The local env no longer matches the installation record."""


def clean_environment():
    return {k: v for k, v in os.environ.items() if not k.startswith(("JEV_", "DINGTALK_", "NX_", "PYTHONPATH", "PYTHONHOME"))} | {
        "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def env_values(path):
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key in values:
            raise ReleaseError("运行配置含重复键，拒绝不明确的覆盖。")
        values[key] = value.strip().strip("\"'")
    return values


class ReleaseController:
    def __init__(self, root):
        self.store = ReleaseStore(root)

    def profile_dir(self, name):
        return no_links(self.store.root / "profiles" / identifier(name))

    def profile(self, name):
        value = read_json(self.profile_dir(name) / "profile.json", 65536)
        if value.get("name") != name or value.get("format") != "jev-profile-v1":
            raise ReleaseError("运行配置身份不匹配。")
        port = value.get("port")
        test_only = value.get("test_only") is True
        self.validate_address(value.get("host"), port, test_only)
        return value

    @staticmethod
    def validate_address(host, port, test_only=False):
        try:
            address = ipaddress.ip_address(host) if host != "localhost" else ipaddress.ip_address("127.0.0.1")
        except ValueError as exc:
            raise ReleaseError("监听地址必须为IP地址或localhost。") from exc
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ReleaseError("受管端口必须位于1024到65535之间。")
        if test_only and not address.is_loopback:
            raise ReleaseError("测试实例必须使用回环地址。")

    def data(self, profile):
        return no_links(self.store.root.parent / "data" if self.store.installed else self.profile_dir(profile["name"]) / "data")

    def save(self, profile):
        atomic_json(self.profile_dir(profile["name"]) / "profile.json", profile)

    def create_profile(self, name, release_id, port=8766, *, test_only=False,
                       adopt_adjacent_databases=False, seed_configuration=True):
        identifier(name)
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ReleaseError("端口必须位于1024到65535之间。")
        if self.profile_dir(name).exists():
            raise ReleaseError("配置已存在，禁止覆盖数据库或环境。")
        manifest = self.store.manifest(release_id)
        if manifest.get("managed_protocol") != 1 or manifest.get("data_contract") != 1:
            raise ReleaseError("历史版本缺少受管协议，仅可归档；不能假装支持安全切换。")
        self.store.verify(release_id)
        for other in self.list_profiles():
            if other.get("port") == port:
                raise ReleaseError("端口已分配给另一运行配置；不会自动换端口。")
        folder = self.profile_dir(name)
        if self.store.installed and (self.list_profiles() or name != "production"):
            raise ReleaseError("正式安装只允许一个 production 实例。")
        data = self.data({"name": name})
        if data.exists():
            raise ReleaseError("数据目录已存在，拒绝覆盖；请使用已有安装恢复流程。")
        adopted = []
        try:
            folder.mkdir(parents=True, exist_ok=True)
            data.mkdir(parents=True)
            env = (f"# {'独立候选配置，不承接正式业务数据' if test_only else 'JEV受管正式安装配置'}\nJEV_HOST=127.0.0.1\nJEV_PORT={port}\n"
                   f"JEV_DEPLOYMENT_PROFILE={'development' if test_only else 'production'}\n"
                   "JEV_OCR_WARMUP=false\nJEV_GATEWAY_ENABLED=true\nJEV_GATEWAY_ALLOW_WRITES=false\n"
                   "JEV_ATTENDANCE_SCHEDULER_ENABLED=false\nJEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP=false\n"
                   "JEV_JWT_TTL_SECONDS=28800\n")
            (data / "jev.env").write_text(env, encoding="utf-8")
            if adopt_adjacent_databases and not test_only:
                from ..cli import _upgrade_imported_unified_schema, import_database
                legacy_root = no_links(self.store.root.parent)
                core_source = no_links(legacy_root / "sqlite.db")
                cache_source = no_links(legacy_root / "cache.db")
                if core_source.is_file():
                    import_database(core_source, data / "sqlite.db")
                    _upgrade_imported_unified_schema(data, data / "sqlite.db")
                    adopted.append({"name": "sqlite.db", "sha256": digest(core_source)})
                if cache_source.is_file():
                    import_database(cache_source, data / "cache.db")
                    adopted.append({"name": "cache.db", "sha256": digest(cache_source)})
            if (seed_configuration and not test_only and not (data / "sqlite.db").exists()
                    and "configuration_seed_v1" in manifest.get("capabilities", [])):
                from .seed import snapshot, validate_seed
                seed = validate_seed(self.store.payload(release_id))
                snapshot(seed, data / "sqlite.db")
                adopted.append({"name": "sqlite.db", "sha256": digest(seed), "origin": "configuration_seed"})
            profile = {"format": "jev-profile-v1", "name": name, "release_id": release_id,
                       "content_hash": manifest["content_hash"], "data_contract": 1,
                       "host": "127.0.0.1", "port": port, "test_only": bool(test_only),
                       "revision": 1, "previous_release_id": None, "created_at": stamp(),
                       "config_hash": digest(data / "jev.env")}
            self.save(profile)
            self.store.journal("profile_created", profile=name, release_id=release_id, port=port,
                               test_only=bool(test_only), adopted_databases=adopted)
            return profile
        except BaseException:
            if self.store.installed and data.exists():
                recovery = no_links(self.store.root / "backups" / ("uninitialized-" + uuid.uuid4().hex))
                for path in data.rglob("*"):
                    no_links(path)
                os.rename(data, recovery)
            shutil.rmtree(folder, ignore_errors=True)
            raise

    def list_profiles(self):
        result = []
        for folder in sorted((self.store.root / "profiles").iterdir()):
            try:
                result.append(self.profile(folder.name))
            except (ReleaseError, OSError, ValueError) as exc:
                result.append({"name": folder.name, "error": str(exc)})
        return result

    def expected(self, profile):
        payload = self.store.payload(profile["release_id"])
        runtime = payload / "Runtime" / "jev-runtime.exe"
        return runtime if runtime.is_file() else payload / "jev-workspace.exe"

    def validate_config(self, profile, *, hash_check=True) -> str:
        path = no_links(self.data(profile) / "jev.env")
        if hash_check and digest(path) != profile["config_hash"]:
            raise ConfigChanged("运行配置hash漂移；请核对并显式接纳变更，未启动或切换。")
        values = env_values(path)
        required = {"JEV_HOST": profile["host"], "JEV_PORT": str(profile["port"])}
        if profile["test_only"]:
            required.update(JEV_GATEWAY_ALLOW_WRITES="false", JEV_OCR_WARMUP="false",
                            JEV_ATTENDANCE_SCHEDULER_ENABLED="false", JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP="false",
                            JEV_DEPLOYMENT_PROFILE="development")
        if any(values.get(k) != v for k, v in required.items()):
            raise ReleaseError("配置违反受管安装合同（端口/身份/调度/写入）；未自动修正。")
        forbidden = {"JEV_FRONTEND_DIR", "JEV_WORKSPACE_ROOT", "JEV_CONFIG_FILE", "JEV_RELEASE_ID",
                     "JEV_RELEASE_CONTENT_HASH", "JEV_KINGDEE_DB_FILE", "JEV_ATTENDANCE_DB_FILE"}
        if forbidden.intersection(values):
            raise ReleaseError("运行配置试图覆盖代码/前端/数据库身份，拒绝漂移。")
        from fastapi import HTTPException

        from ..settings_api import HOST_SPECS, SettingsUpdate, validate_configuration
        try:
            checked = {key: values[key] for key, spec in HOST_SPECS.items()
                       if key in values and spec["kind"] != "secret"}
            validate_configuration(path, SettingsUpdate(expected_revision=digest(path), values=checked), desktop=True)
        except HTTPException as exc:
            raise ReleaseError("运行配置未通过登录与部署安全校验，未修改。") from exc
        mode = values.get("JEV_DEPLOYMENT_PROFILE", "production")
        if mode not in {"production", "development"}:
            raise ReleaseError("部署模式无效。")
        return mode

    def state(self, profile):
        from ..process_control import _read_state
        return _read_state(self.data(profile), expected_executable=str(self.expected(profile)))

    def require_match(self, profile, state):
        if state and (state.get("port") != profile["port"] or state.get("host") != profile["host"] or
                      state.get("release_id") != profile["release_id"] or
                      state.get("release_content_hash") != profile["content_hash"] or
                      state.get("frontend") != str(self.store.payload(profile["release_id"]) / "frontend")):
            raise ReleaseError("实际进程的版本/前端/端口与配置不一致；拒绝操作其他实例。")

    def unbound_local(self, profile, state):
        # Only call with self.state(): it checks live PID, creation time, binary,
        # data root and boot id. Missing ALL launch tags is not a mismatching tag.
        return bool(self.store.installed and state and state['host'] == profile['host']
                    and state['port'] == profile['port']
                    and not {'release_id', 'release_content_hash', 'frontend'}.intersection(state))

    def require_stopped(self, profile):
        from ..runtime import service_guard
        if self.state(profile):
            raise ReleaseError("请先正常停止当前实例，再切换版本或配置；不会强制结束。")
        probe = service_guard(self.data(profile))
        if not probe.acquire():
            raise ReleaseError("数据目录被其他/漂移实例占用；拒绝切换或重复启动。")
        probe.release()

    def status(self, name):
        from ..process_control import _ready, _url
        profile = self.profile(name)
        state = self.state(profile)
        drift = None
        saved_mode = None
        try:
            if not self.unbound_local(profile, state):
                self.require_match(profile, state)
            saved_mode = self.validate_config(profile)
        except ReleaseError as exc:
            drift = str(exc)
            if isinstance(exc, ConfigChanged):
                drift = "本机配置已更换。请核对后沿用，或在系统设置中修改并保存。"
        if state:
            status = state["status"] if state["status"] == "stopping" else ("running" if _ready(state) else "starting")
        else:
            try:
                self.require_stopped(profile)
                status = "stopped"
            except ReleaseError:
                status = "unmanaged"
        # Runtime state is authoritative while running. Never persist this view into profile.json.
        mode = saved_mode if status == "stopped" else (state or {}).get("deployment_profile")
        display_profile = profile | {"deployment_profile": mode, "saved_deployment_profile": saved_mode}
        if self.unbound_local(profile, state):
            status = 'unbound'
            drift = None
        return {"profile": display_profile, "status": "drifted" if drift else status,
                "stopped_confirmed": status == "stopped" and not state,
                "can_accept_configuration": bool(drift and not state and digest(self.data(profile) / "jev.env") != profile["config_hash"]),
                "pid": state["pid"] if state else None, "message": ("当前安装的服务由旧命令启动，缺少版本信息。请点击重启，或停止后退出。"
                    if status == 'unbound' else drift or "身份核对完成。"),
                "url": _url(profile["host"], profile["port"]), "data_root": str(self.data(profile)),
                "executable": str(self.expected(profile))}

    def _port_guard(self, profile):
        import tempfile

        from ..runtime import DeploymentGuard
        port = profile["port"]
        guard = DeploymentGuard(name="JevWorkspace.Control.Port." + str(port),
            lock_path=Path(tempfile.gettempdir()) / ("jev-control-port-" + str(port) + ".lock"))
        guard.name = "JevWorkspace.Control.Port." + str(port)
        if not guard.acquire():
            raise ReleaseError("该端口正在被其他控制操作使用；请稍后刷新。")
        return guard

    def validate_data_compatibility(self, profile, manifest):
        """Read-only semantic guard: old code cannot safely edit newer endpoint types."""
        root = self.data(profile)
        capabilities = set(manifest.get("capabilities", []))
        if (root / ".auth" / "identity.json").exists() and "username_password_jwt_v1" not in capabilities:
            raise ReleaseError("当前数据已升级JWT身份；目标版本不支持。请使用升级前完整程序和数据快照回滚。")
        if (root / "JEV_SC.db").exists() and "dingtalk_collection_store_v1" not in capabilities:
            raise ReleaseError("当前数据包含独立采集记录库；目标版本不支持，拒绝盲目回退。")
        from .data_compatibility import required_capabilities
        env_path = no_links(root / "jev.env")
        saved = env_values(env_path) if env_path.exists() else {}
        required = required_capabilities(root, saved)
        missing = sorted(required - capabilities)
        if missing:
            raise ReleaseError("目标版本不支持当前数据能力：" + ", ".join(missing) + "；配置未更改，禁止盲目回退。")

    def start(self, name, revision):
        from ..process_control import _ready
        profile = self.profile(name)
        self.cas(profile, revision)
        self.validate_config(profile)
        manifest = self.store.manifest(profile["release_id"])
        if manifest["content_hash"] != profile["content_hash"] or manifest.get("managed_protocol") != 1:
            raise ReleaseError("所选版本清单漂移或不支持受管启动。")
        self.store.verify(profile["release_id"])
        self.validate_data_compatibility(profile, manifest)
        state = self.state(profile)
        self.require_match(profile, state)
        if state:
            return self.status(name)  # Idempotent, never spawn a second copy.
        self.require_stopped(profile)
        guard = self._port_guard(profile)
        try:
            with socket.socket(socket.AF_INET6 if ":" in profile["host"] else socket.AF_INET, socket.SOCK_STREAM) as probe:
                if os.name == "nt":
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                try:
                    probe.bind((profile["host"], profile["port"]))
                except OSError as exc:
                    raise ReleaseError("端口已被占用；未杀占用进程、未自动换端口。") from exc
            command = [str(self.expected(profile)), "--root", str(self.data(profile)),
                       "--host", profile["host"], "--port", str(profile["port"]),
                       "--frontend", str(self.store.payload(profile["release_id"]) / "frontend"),
                       "--release-id", profile["release_id"], "--release-content-hash", profile["content_hash"]]
            proc = subprocess.Popen(command, cwd=self.data(profile), env=clean_environment(),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            self.store.journal("start_requested", profile=name, release_id=profile["release_id"], pid=proc.pid, port=profile["port"])
            deadline = time.monotonic() + 35
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise ReleaseError("服务启动失败，查看本配置的data/.logs；不会重试或换端口。")
                state = self.state(profile)
                self.require_match(profile, state)
                if state and state["pid"] == proc.pid and _ready(state):
                    # First boot may persist generated core settings; accept only the same safe contract.
                    self.validate_config(profile, hash_check=False)
                    profile["config_hash"] = digest(self.data(profile) / "jev.env")
                    self.save(profile)
                    return self.status(name)
                time.sleep(.2)
            return self.status(name) | {"message": "启动等待超时；进程可能仍在初始化，先查询状态，不重复启动。"}
        finally:
            guard.release()

    def stop(self, name, revision, *, unbound_state=None):
        from ..process_control import StopEvent, _event_name, _process_identity
        profile = self.profile(name)
        self.cas(profile, revision)
        state = self.state(profile)
        if not state:
            self.require_stopped(profile)
            return self.status(name)
        if unbound_state is not None and (state != unbound_state or not self.unbound_local(profile, state)):
            raise ReleaseError('停止前进程身份变化，请刷新；没有结束其他实例。')
        if not self.unbound_local(profile, state):
            self.require_match(profile, state)
        guard = self._port_guard(profile)
        try:
            again = self.state(profile)
            if again != state:
                raise ReleaseError("停止前进程身份变化，请刷新；没有结束其他实例。")
            event = StopEvent(_event_name(self.data(profile), state["boot_id"]), create=False)
            try:
                event.signal()
            finally:
                event.close()
            self.store.journal("stop_requested", profile=name, pid=state["pid"], release_id=profile["release_id"])
            deadline = time.monotonic() + 35
            while time.monotonic() < deadline:
                if _process_identity(state["pid"]) != {k: state[k] for k in ("executable", "created")}:
                    return self.status(name)
                time.sleep(.2)
            return self.status(name) | {"message": "仍在等待正常退出；没有强杀或自动启动其他版本。"}
        finally:
            guard.release()

    @staticmethod
    def cas(profile, revision):
        if type(revision) is not int or revision != profile["revision"]:
            raise ReleaseError("界面配置版本已过期，请刷新后重试；本次未修改。")

    def snapshot(self, profile):
        from ..cli import import_database
        data = self.data(profile)
        destination = self.store.root / "backups" / profile["name"] / (stamp().replace(":", "-") + "-" + uuid.uuid4().hex[:8])
        destination.mkdir(parents=True)
        inventory = []
        for path in data.rglob("*"):
            no_links(path)
            if not path.is_file():
                continue
            relative = path.relative_to(data)
            if path.suffix in {".db", ".sqlite", ".sqlite3"}:
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                import_database(path, target)
                inventory.append({"path": relative.as_posix(), "sha256": digest(target), "kind": "sqlite_backup"})
            elif relative.as_posix() == "jev.env":
                target = destination / relative
                shutil.copyfile(path, target)
                inventory.append({"path": "jev.env", "sha256": digest(target), "kind": "config"})
        atomic_json(destination / "snapshot.json", {"profile": profile, "created_at": stamp(), "files": inventory})
        return str(destination)

    def select(self, name, release_id, revision):
        profile = self.profile(name)
        self.cas(profile, revision)
        self.require_stopped(profile)
        self.validate_config(profile)
        next_release = self.store.manifest(release_id)
        if next_release.get("managed_protocol") != 1 or next_release.get("data_contract") != profile["data_contract"]:
            raise ReleaseError("目标版本不支持当前运行数据合同；拒绝盲目回退/切换。")
        self.store.verify(release_id)
        self.validate_data_compatibility(profile, next_release)
        if release_id == profile["release_id"]:
            return {"profile": profile, "changed": False}
        backup = self.snapshot(profile)
        old = profile["release_id"]
        profile.update(release_id=release_id, content_hash=next_release["content_hash"],
                       previous_release_id=old, revision=profile["revision"] + 1, last_backup=backup)
        self.save(profile)
        self.store.journal("selected", profile=name, old_release=old, release_id=release_id, backup=backup)
        return {"profile": profile, "changed": True, "backup": backup,
                "message": "版本已选择，数据未回退；点击启动生效。"}

    def set_port(self, name, port, revision):
        profile = self.profile(name)
        self.cas(profile, revision)
        self.require_stopped(profile)
        self.validate_config(profile)
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ReleaseError("端口必须位于1024到65535之间。")
        if any(p.get("name") != name and p.get("port") == port for p in self.list_profiles()):
            raise ReleaseError("该端口已分配给另一个配置。")
        self.snapshot(profile)
        from jev_workspace.core.deployment.environment import set_environment_value
        set_environment_value(self.data(profile) / "jev.env", "JEV_PORT", str(port))
        profile.update(port=port, revision=profile["revision"] + 1, config_hash=digest(self.data(profile) / "jev.env"))
        self.save(profile)
        return profile

    def copied_profile(self, profile):
        # Only explicit, stopped, installed recovery may adopt a different endpoint.
        if not self.store.installed or profile["test_only"]:
            raise ReleaseError("当前安装不允许更换监听配置。")
        values = env_values(no_links(self.data(profile) / "jev.env"))
        host, port = values.get("JEV_HOST"), values.get("JEV_PORT", "")
        if not host or not port.isascii() or not port.isdecimal() or len(port) > 5:
            raise ReleaseError("监听地址或端口无效。")
        self.validate_address(host, int(port))
        return profile | {"host": host, "port": int(port)}

    def acknowledge(self, name, revision, expected_config_hash=None):
        profile = self.profile(name)
        self.cas(profile, revision)
        self.require_stopped(profile)
        before = digest(self.data(profile) / "jev.env")
        if expected_config_hash is not None and expected_config_hash != before:
            raise ReleaseError("配置在核对后已变化，请重新读取并确认。")
        proposed = profile
        if self.store.installed and not profile["test_only"] and expected_config_hash is not None:
            proposed = self.copied_profile(profile)
        self.validate_config(proposed, hash_check=False)
        self.snapshot(profile)
        if digest(self.data(profile) / "jev.env") != before:
            raise ReleaseError("配置在核对期间已变化，未接纳。")
        profile = proposed | {"config_hash": before, "revision": profile["revision"] + 1}
        self.save(profile)
        self.store.journal("config_acknowledged", profile=name, revision=profile["revision"])
        return profile

    def dispatch(self, request):
        action = request.get("action")
        if action == "inventory":
            result = self.store.inventory()
            result["profiles"] = [self.status(p["name"]) if "error" not in p else p for p in self.list_profiles()]
            return result
        if action == "status":
            return self.status(request["profile"])
        if action == "verify":
            verified = self.store.verify(request["release_id"])
            if request.get("with_status") is True:
                status = self.status(request["profile"])
                if any(status["profile"][k] != verified[k] for k in ("release_id", "content_hash")):
                    raise ReleaseError("已校验程序与当前安装绑定不一致。")
                verified["installation"] = status
            return verified
        # Moving the metadata directory cannot hold its Windows lock file open.
        # Bootstrap serializes this recovery; both installations must be stopped.
        if action == "abandon-installation":
            from .installation import abandon
            return abandon(self)
        with self.store.lock():
            if action == "migrate-installation":
                from .installation import prepare
                return prepare(self, request["profile"], request.get("revision"))
            if action == "finalize-installation":
                from .installation import finalize
                return finalize(self)
            if action == "register":
                manifest = self.store.register(request["bundle"], request.get("release_id"), request.get("label"))["manifest"]
                return {k: manifest[k] for k in ("release_id", "content_hash", "logical_bytes", "managed_protocol", "capabilities")}
            if action == "compact":
                return self.store.compact(request["release_id"], apply=request.get("apply") is True)
            if action == "prune":
                keep = request.get("keep", [])
                if not isinstance(keep, list) or len(keep) > 4:
                    raise ReleaseError("保留版本列表无效。")
                return self.store.prune(keep)
            if action == "create-profile":
                return self.create_profile(request["profile"], request["release_id"], request.get("port", 8766),
                                           test_only=request.get("test_only") is True,
                                           adopt_adjacent_databases=request.get("adopt_adjacent_databases") is True)
            if action == "start":
                return self.start(request["profile"], request.get("revision"))
            if action == "stop":
                return self.stop(request["profile"], request.get("revision"))
            if action == "select":
                return self.select(request["profile"], request["release_id"], request.get("revision"))
            if action == "rollback":
                p = self.profile(request["profile"])
                if not p.get("previous_release_id"):
                    raise ReleaseError("没有可回退的上一版本。")
                return self.select(p["name"], p["previous_release_id"], request.get("revision"))
            if action == "set-port":
                return self.set_port(request["profile"], request["port"], request.get("revision"))
            if action == "acknowledge-config":
                return self.acknowledge(request["profile"], request.get("revision"), request.get("expected_config_hash"))
            raise ReleaseError("不支持的版本控制操作。")


def main(root, request_json):
    try:
        if len(request_json) > 65536:
            raise ReleaseError("请求超过大小限制。")
        request = json.loads(request_json)
        if not isinstance(request, dict):
            raise ReleaseError("请求必须为JSON对象。")
        result = ReleaseController(root).dispatch(request)
        print(json.dumps({"ok": True, "result": result}, ensure_ascii=False))
        return 0
    except (ReleaseError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        # Never emit env values, database credentials or complete arbitrary subprocess stdout.
        message = str(exc) if isinstance(exc, ReleaseError) else "版本控制失败（" + type(exc).__name__ + "），未自动重试；请核对路径、权限和清单。"
        print(json.dumps({"ok": False, "error": message}, ensure_ascii=False))
        return 1
