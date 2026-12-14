"""A delivered candidate can test both deployment modes without replacing data."""
import importlib.util
import sqlite3
from pathlib import Path

from test_release_store import bundle

from jev_workspace.desktop_host import HostController
from jev_workspace.releases.controller import ReleaseController, env_values
from jev_workspace.releases.store import atomic_json, digest


RELEASE_ID = "release-20261212-171958"


def test_prepared_candidate_saves_deployment_both_ways(tmp_path):
    script = Path(__file__).parents[1] / "packaging/prepare_installation.py"
    spec = importlib.util.spec_from_file_location("prepare_installation", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = bundle(tmp_path, RELEASE_ID)
    atomic_json(source / "BUILD-IDENTITY.json", {
        "release_id": RELEASE_ID, "managed_protocol": 1, "data_contract": 1,
    })
    (source / "Jev.Launcher.exe").write_bytes(b"desktop")
    (source / "jev.env").write_text(
        "JEV_HOST=127.0.0.1\nJEV_PORT=8766\nJEV_DEPLOYMENT_PROFILE=development\n"
        "JEV_GATEWAY_ALLOW_WRITES=false\nJEV_OCR_WARMUP=false\n"
        "JEV_ATTENDANCE_SCHEDULER_ENABLED=false\nJEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP=false\n",
        encoding="utf-8",
    )
    with sqlite3.connect(source / "sqlite.db") as db:
        db.execute("CREATE TABLE kingdee_settings (name TEXT, value_json TEXT)")
        db.execute("INSERT INTO kingdee_settings VALUES ('sample', '{}')")
    atomic_json(source / "SHA256SUMS.json", [
        {"path": p.relative_to(source).as_posix(), "bytes": p.stat().st_size, "sha256": digest(p)}
        for p in sorted(source.rglob("*")) if p.is_file() and p.name != "SHA256SUMS.json"
    ])
    bootstrap = tmp_path / "bootstrap.exe"
    bootstrap.write_bytes(b"bootstrap")
    root = tmp_path / "candidate"
    module.prepare(source, root, bootstrap, public=False, port=8766)
    env = root / "data/jev.env"
    from jev_workspace.security import IdentityStore
    identity = IdentityStore(root / "data")
    assert not identity.path.exists()
    module.initialize_private_account(root)
    account = identity.view()
    assert account["configured"] and account["username"] == "admin"
    identity.reset("admin", "New!2026pass", "New!2026pass", account["revision"])
    prior = digest(identity.path)
    module.initialize_private_account(root)
    assert digest(identity.path) == prior
    db_hash = digest(root / "data/sqlite.db")
    local = HostController(root / "data")
    controller = ReleaseController(root / ".installation")
    revision = local.dispatch("settings")["revision"]
    assert env_values(env)["JEV_DEPLOYMENT_PROFILE"] == "development"
    assert env_values(env)["JEV_HOST"] == "127.0.0.1"
    for mode, host in (("production", "0.0.0.0"), ("development", "127.0.0.1")):
        result = local.dispatch("save-settings", {"expected_revision": revision, "values": {
            "JEV_DEPLOYMENT_PROFILE": mode, "JEV_HOST": host,
        }})
        revision = result["revision"]
        profile = controller.profile("production")
        assert profile["host"] == host and profile["config_hash"] == digest(env) == revision
        assert profile["port"] == 8766 and profile["release_id"] == RELEASE_ID
        assert profile["test_only"] is False
        status = local.dispatch("status")
        assert status["status"] == "stopped"
        assert status["profile"]["deployment_profile"] == mode
        assert "deployment_profile" not in profile
        assert env_values(env)["JEV_DEPLOYMENT_PROFILE"] == mode
        assert env_values(env)["JEV_GATEWAY_ALLOW_WRITES"] == "false"
        assert digest(root / "data/sqlite.db") == db_hash
