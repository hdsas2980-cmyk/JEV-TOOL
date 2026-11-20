"""Windows process identity, stop event and safe local management boundaries."""
import asyncio
import json
import os
import socket
import sys
import uuid
from pathlib import Path

import pytest

from jev_workspace import process_control as control
from jev_workspace.config import Settings
from jev_workspace.runtime import DeploymentGuard, service_guard

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows local control")



@pytest.fixture(autouse=True)
def no_live_port_discovery(monkeypatch):
    # Never let a unit test discover, stop or restart a real deployment on 8766.
    monkeypatch.setattr(control, "_port_instances", lambda settings: [])

def state_for(root):
    return {"root": str(root.resolve()), "pid": os.getpid(), **control._process_identity(os.getpid()),
            "boot_id": uuid.uuid4().hex, "host": "127.0.0.1", "port": 8766, "status": "running"}


def test_real_process_identity_and_stale_pid():
    identity = control._process_identity(os.getpid())
    assert Path(identity["executable"]) == Path(getattr(sys, "_base_executable", sys.executable)).resolve()
    assert identity["created"].isdigit()
    assert control._process_identity(-1) is None
    assert control._process_identity(4294967294) is None


@pytest.mark.parametrize("change", [
    {"pid": 4294967294}, {"created": "1"}, {"executable": r"C:\unrelated.exe"},
    {"root": r"C:\unrelated"}, {"boot_id": "bad"}, {"status": "invented"},
    {"port": 0}, {"pid": "not-an-integer"}, {"host": None},
])
def test_state_cannot_adopt_unrelated_process(tmp_path, change):
    state = state_for(tmp_path) | change
    control._write_state(tmp_path, state)
    assert control._read_state(tmp_path) is None


def test_valid_state_keeps_real_pid_identity(tmp_path):
    state = state_for(tmp_path)
    control._write_state(tmp_path, state)
    assert control._read_state(tmp_path) == state


def test_invalid_or_oversize_state_is_not_trusted(tmp_path):
    path = tmp_path / control.STATE_FILE
    for text in ("not json", "[]", "x" * 17000):
        path.write_text(text, encoding="utf-8")
        assert control._read_state(tmp_path) is None


def test_local_stop_event_calls_graceful_shutdown_and_cleans_state(tmp_path):
    async def run():
        called = asyncio.Event()
        managed = control.ManagedInstance(Settings(root=tmp_path), called.set)
        managed.start()
        state = control._read_state(tmp_path)
        event = control.StopEvent(control._event_name(tmp_path, state["boot_id"]), create=False)
        try:
            event.signal()
            await asyncio.wait_for(called.wait(), timeout=3)
            assert control._read_state(tmp_path)["status"] == "stopping"
        finally:
            event.close()
            await managed.close()
        assert not (tmp_path / control.STATE_FILE).exists()
        with pytest.raises(control.ControlError):
            control.StopEvent(control._event_name(tmp_path, state["boot_id"]), create=False)
    asyncio.run(run())


def test_cleanup_never_removes_a_new_instances_state(tmp_path):
    async def run():
        managed = control.ManagedInstance(Settings(root=tmp_path), lambda: None)
        managed.start()
        replacement = state_for(tmp_path)
        control._write_state(tmp_path, replacement)
        await managed.close()
        assert control._read_state(tmp_path) == replacement
    asyncio.run(run())


def test_no_metadata_does_not_mean_stopped_if_service_still_holds_lock(tmp_path):
    guard = service_guard(tmp_path)
    assert guard.acquire()
    try:
        assert control._view(tmp_path)["status"] == "unmanaged"
        assert control._stop(tmp_path, .1)["status"] == "unmanaged"
        with pytest.raises(control.ControlError, match="拒绝重复启动"):
            control._start(Settings(root=tmp_path), .1)
    finally:
        guard.release()
    assert control._view(tmp_path)["status"] == "stopped"


def test_occupied_port_never_spawns_or_kills_another_service(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Must not spawn a process on an occupied port")
    monkeypatch.setattr(control.subprocess, "Popen", forbidden)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        settings = Settings(root=tmp_path, host="127.0.0.1", port=listener.getsockname()[1])
        with pytest.raises(control.ControlError, match="端口已被占用"):
            control._start(settings, .1)
        assert listener.getsockname()[1] == settings.port


def test_missing_stop_event_does_not_kill_a_pid(tmp_path):
    state = state_for(tmp_path)
    control._write_state(tmp_path, state)
    with pytest.raises(control.ControlError, match="同一Windows账户"):
        control._stop(tmp_path, .1)
    assert control._process_identity(os.getpid()) == {key: state[key] for key in ("executable", "created")}


def test_restart_must_wait_for_old_instance_to_finish(tmp_path, monkeypatch):
    monkeypatch.setattr(control, "_stop", lambda *a: {"status": "stopping", "ready": False})
    def forbidden(*args, **kwargs):
        pytest.fail("Restart cannot spawn while the old service is stopping")
    monkeypatch.setattr(control, "_start", forbidden)
    assert control.control_service(Settings(root=tmp_path), "restart")["status"] == "stopping"


def test_concurrent_management_is_serialized(tmp_path):
    guard = DeploymentGuard(name="JevWorkspace.Control." + control._digest(tmp_path), lock_path=tmp_path / ".jev-control.lock")
    assert guard.acquire()
    try:
        with pytest.raises(control.ControlError, match="另一管理操作"):
            control.control_service(Settings(root=tmp_path), "status")
    finally:
        guard.release()


def test_default_stop_when_already_stopped_is_idempotent(tmp_path):
    assert control.control_service(Settings(root=tmp_path), "stop")["status"] == "stopped"


def test_cli_control_outputs_json_without_starting_web_app(tmp_path, monkeypatch, capsys):
    from jev_workspace.cli import main
    monkeypatch.setattr(control, "control_service", lambda *a: {"status": "stopped", "message": "已停止", "ready": False})
    main(["--root", str(tmp_path), "--control", "status", "--control-json"])
    assert json.loads(capsys.readouterr().out)["status"] == "stopped"


def test_cli_rejects_control_and_database_import_together(tmp_path):
    from jev_workspace.cli import main
    with pytest.raises(SystemExit) as raised:
        main(["--root", str(tmp_path), "--control", "start", "--import-database", str(tmp_path / "source.db")])
    assert raised.value.code == 2

    with pytest.raises(SystemExit) as raised:
        main(["--root", str(tmp_path), "--control", "start", "--import-attendance-database", str(tmp_path / "attendance.db")])
    assert raised.value.code == 2


def test_cli_pending_restart_is_not_reported_as_success(tmp_path, monkeypatch, capsys):
    from jev_workspace.cli import main
    monkeypatch.setattr(control, "control_service", lambda *a: {"status": "stopping", "message": "等待停止", "ready": True})
    with pytest.raises(SystemExit) as raised:
        main(["--root", str(tmp_path), "--control", "restart", "--control-json"])
    assert raised.value.code == 1
    assert json.loads(capsys.readouterr().out)["status"] == "stopping"


def test_frozen_controller_explicitly_emits_utf8(tmp_path, monkeypatch):
    import io

    from jev_workspace.cli import main
    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="ascii")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(control, "control_service", lambda *a: {"status": "stopped", "message": "服务已停止", "ready": False})
    main(["--root", str(tmp_path), "--control", "status", "--control-json"])
    stream.flush()
    assert json.loads(buffer.getvalue().decode("utf-8"))["message"] == "服务已停止"


@pytest.mark.parametrize("action", ["stop", "status"])
def test_invalid_edited_env_cannot_lock_out_status_or_stop(tmp_path, monkeypatch, capsys, action):
    from jev_workspace.cli import main
    (tmp_path / "jev.env").write_text("JEV_PORT=not-a-number\nJEV_ADMIN_SESSION_SECONDS=bad\n", encoding="utf-8")
    monkeypatch.setenv("JEV_PORT", "also-invalid")
    monkeypatch.setattr(control, "control_service", lambda settings, operation: {"status": "stopped", "message": "已停止", "ready": False})
    main(["--root", str(tmp_path), "--control", action, "--control-json"])
    assert json.loads(capsys.readouterr().out)["status"] == "stopped"


def test_invalid_restart_config_does_not_stop_running_service(tmp_path, monkeypatch, capsys):
    from jev_workspace.cli import main
    (tmp_path / "jev.env").write_text("JEV_PORT=not-a-number\n", encoding="utf-8")
    def forbidden(*args):
        pytest.fail("Invalid restart parameters must be rejected before stopping the old service")
    monkeypatch.setattr(control, "control_service", forbidden)
    with pytest.raises(SystemExit) as raised:
        main(["--root", str(tmp_path), "--control", "restart", "--control-json"])
    assert raised.value.code == 1
    assert json.loads(capsys.readouterr().out)["status"] == "blocked"
