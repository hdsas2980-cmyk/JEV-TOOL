"""Cross-release controllers use isolated owner tables, never the live deployment."""
import json
import os
import socket
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from jev_workspace import process_control as control
from jev_workspace import windows_process as windows
from jev_workspace.config import Settings

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows port control")
native_listeners = windows.tcp_listeners


@pytest.fixture(autouse=True)
def isolated_owner_table(monkeypatch):
    monkeypatch.setattr(windows, "tcp_listeners", lambda port: [])


@pytest.fixture
def cross(tmp_path, monkeypatch):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    image = str((old / "jev-workspace.exe").resolve())
    state = {"pid": 4242, "created": "123456", "executable": image, "root": str(old.resolve()),
             "port": 47893, "host": "127.0.0.1", "status": "running", "boot_id": uuid.uuid4().hex}
    alive = {4242: {key: state[key] for key in ("executable", "created")}}
    control._write_state(old, state)
    monkeypatch.setattr(control, "_process_identity", lambda pid: alive.get(pid))
    monkeypatch.setattr(control, "_ready", lambda state: True)
    monkeypatch.setattr(windows, "tcp_listeners", lambda port: [{"pid": 4242, "host": "127.0.0.1", "port": 47893}] if alive else [])
    return Settings(root=new, host="127.0.0.1", port=47893), state, alive


def test_native_port_query_finds_this_process_not_an_arbitrary_pid():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        rows = native_listeners(listener.getsockname()[1])
        assert any(row["pid"] == os.getpid() and row["host"] == "127.0.0.1" for row in rows)


def test_native_ipv6_port_query():
    try:
        listener = socket.socket(socket.AF_INET6)
        listener.bind(("::1", 0))
        listener.listen()
    except OSError:
        pytest.skip("IPv6 unavailable")
    with listener:
        rows = native_listeners(listener.getsockname()[1])
        assert any(row["pid"] == os.getpid() and row["host"] == "::1" for row in rows)


def test_cross_status_and_duplicate_start_discover_real_root(cross, monkeypatch):
    settings, state, _ = cross
    monkeypatch.setattr(control, "_start", lambda *a: pytest.fail("must not spawn"))
    for action in ("status", "start"):
        result = control.control_service(settings, action)
        assert result["status"] == "running"
        assert result["cross_directory"] is True
        assert result["root"] == state["root"]
        assert result["pid"] == 4242


def test_cross_stop_uses_old_roots_event_and_does_not_spawn(cross, monkeypatch):
    settings, state, alive = cross
    seen = []
    class Event:
        def __init__(self, name, *, create):
            seen.append(name)
            assert not create
        def signal(self):
            alive.clear()
        def close(self):
            pass
    monkeypatch.setattr(control, "StopEvent", Event)
    monkeypatch.setattr(control, "_start", lambda *a: pytest.fail("stop must not start"))
    assert control.control_service(settings, "stop", timeout=.1)["status"] == "stopped"
    assert seen == [control._event_name(Path(state["root"]), state["boot_id"])]
    assert not (Path(state["root"]) / control.STATE_FILE).exists()


def test_cross_stop_timeout_does_not_automatically_kill(cross, monkeypatch):
    settings, _state, _ = cross
    monkeypatch.setattr(control, "StopEvent", lambda *a, **k: SimpleNamespace(signal=lambda: None, close=lambda: None))
    monkeypatch.setattr(windows, "terminate_exact", lambda *a: pytest.fail("must require explicit confirmation"))
    assert control.control_service(settings, "stop", timeout=0)["status"] == "stopping"


@pytest.mark.parametrize("confirmed", [None, 4243])
def test_force_requires_current_exact_pid(cross, monkeypatch, confirmed):
    settings, _, _ = cross
    monkeypatch.setattr(windows, "terminate_exact", lambda *a: pytest.fail("no PID confirmation"))
    with pytest.raises(control.ControlError, match="明确确认"):
        control.control_service(settings, "force-stop", confirm_pid=confirmed)


def test_force_targets_only_verified_generation_and_never_restarts(cross, monkeypatch):
    settings, state, alive = cross
    seen = []
    def terminate(pid, identity, timeout):
        seen.append((pid, identity))
        alive.clear()
    monkeypatch.setattr(windows, "terminate_exact", terminate)
    monkeypatch.setattr(control, "_start", lambda *a: pytest.fail("force must not restart"))
    result = control.control_service(settings, "force-stop", confirm_pid=4242)
    assert result["status"] == "stopped"
    assert seen == [(4242, {key: state[key] for key in ("executable", "created")})]
    assert "提交结果可能不确定" in result["message"]


def test_unrelated_listener_is_reported_but_never_terminated(cross, monkeypatch):
    settings, _, alive = cross
    alive[4242]["executable"] = r"C:\other-app.exe"
    monkeypatch.setattr(windows, "terminate_exact", lambda *a: pytest.fail("unrelated process"))
    for action in ("status", "start", "stop", "force-stop"):
        with pytest.raises(control.ControlError, match="无法核验"):
            control.control_service(settings, action, confirm_pid=4242)


def test_same_filename_without_matching_state_is_not_enough(cross):
    settings, _state, alive = cross
    alive[4242]["created"] = "different-generation"
    with pytest.raises(control.ControlError, match="无法核验"):
        control.control_service(settings, "force-stop", confirm_pid=4242)


def test_runtime_subdirectory_listener_resolves_package_root(tmp_path, monkeypatch):
    package = tmp_path / "candidate"
    image = package / "Runtime" / "jev-runtime.exe"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"fixture")
    settings = Settings(root=tmp_path / "controller", host="127.0.0.1", port=47894)
    state = {"pid": 4244, "port": 47894, "root": str(package), "executable": str(image)}
    seen = []
    monkeypatch.setattr(windows, "tcp_listeners", lambda port: [{"pid": 4244, "host": "127.0.0.1", "port": port}])
    monkeypatch.setattr(control, "_process_identity", lambda pid: {"executable": str(image), "created": "1"})
    monkeypatch.setattr(control, "_read_state", lambda root, expected_executable=None: seen.append((Path(root), expected_executable)) or state)
    assert control._port_instances(settings) == [state]
    assert seen == [(package, str(image))]


def test_cross_restart_preserves_active_executable_root_and_environment(cross, monkeypatch):
    settings, state, _ = cross
    calls = []
    monkeypatch.setenv("JEV_API_KEY", "controller-key-must-not-leak")
    monkeypatch.setenv("JEV_PORT", "different-port")
    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(stdout=json.dumps({"status": "running", "message": "ok", "root": state["root"], "ready": True}))
    monkeypatch.setattr(control.subprocess, "run", run)
    result = control.control_service(settings, "restart")
    command, kwargs = calls[0]
    assert command[0] == state["executable"]
    assert command[2] == state["root"]
    assert "JEV_API_KEY" not in kwargs["env"]
    assert "JEV_PORT" not in kwargs["env"]
    assert result["root"] == state["root"]


def test_control_routing_reads_only_host_port_not_invalid_session(tmp_path):
    (tmp_path / "jev.env").write_text('JEV_HOST="127.0.0.1"\nJEV_PORT=47892\nJEV_ADMIN_SESSION_SECONDS=wrong\n', encoding="utf-8")
    value = control.control_settings(tmp_path)
    assert value.port == 47892
    assert value.host == "127.0.0.1"


def test_invalid_port_never_guesses_a_real_default_listener(tmp_path):
    (tmp_path / "jev.env").write_text('JEV_PORT=wrong\n', encoding="utf-8")
    value = control.control_settings(tmp_path)
    with pytest.raises(control.ControlError, match="不.*|未按默认端口"):
        control.control_service(value, "stop")


def test_handle_bound_termination_rejects_stale_identity_then_ends_only_test_child():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        identity = control._process_identity(child.pid)
        with pytest.raises(OSError, match="身份已变化"):
            windows.terminate_exact(child.pid, identity | {"created": "0"}, 2)
        assert child.poll() is None
        windows.terminate_exact(child.pid, identity, 3)
        child.wait(timeout=3)
        assert child.returncode is not None
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=3)
