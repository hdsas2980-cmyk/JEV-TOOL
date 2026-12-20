"""A delivered candidate can test both deployment modes without replacing data."""
import importlib.util
import sqlite3

import pytest
from pathlib import Path

from test_release_store import bundle

from jev_workspace.desktop_host import HostController
from jev_workspace.releases.controller import ReleaseController, env_values
from jev_workspace.releases.store import atomic_json, digest


RELEASE_ID = "release-20261212-171958"


@pytest.mark.parametrize("initial_mode, initial_host", [
    ("development", "127.0.0.1"), ("production", "0.0.0.0"), ("production", "127.0.0.1"),
])
def test_prepared_candidate_saves_deployment_both_ways(tmp_path, initial_mode, initial_host):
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
        f"JEV_HOST={initial_host}\nJEV_PORT=8766\nJEV_DEPLOYMENT_PROFILE={initial_mode}\n"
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
    assert not identity.path.parent.exists()
    account = HostController(root / 'data').dispatch('settings')['account']
    assert not account["configured"] and account["username"] == "admin"
    identity.reset("admin", "New!2026pass", "New!2026pass", account["revision"])
    prior = digest(identity.path)
    assert HostController(root / 'data').dispatch('settings')['account']['configured']
    assert digest(identity.path) == prior
    db_hash = digest(root / "data/sqlite.db")
    local = HostController(root / "data")
    controller = ReleaseController(root / ".installation")
    revision = local.dispatch("settings")["revision"]
    assert env_values(env)["JEV_DEPLOYMENT_PROFILE"] == initial_mode
    assert env_values(env)["JEV_HOST"] == initial_host
    request = dict(action="verify", release_id=RELEASE_ID)
    assert "installation" not in controller.dispatch(request)
    check = controller.dispatch(dict(request, profile="production", with_status=True))
    assert check["verified"] and check["installation"]["profile"]["host"] == initial_host
    assert check["installation"]["profile"]["deployment_profile"] == initial_mode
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


def test_trim_only_migrated_module_settings(tmp_path):
    import json
    script = Path(__file__).parents[1] / 'packaging/prepare_installation.py'
    spec = importlib.util.spec_from_file_location('prepare_installation', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = tmp_path / 'sqlite.db'
    env = dict(JEV_HOST='127.0.0.1', JEV_GATEWAY_ENABLED='false', JEV_OCR_WARMUP='true')
    with sqlite3.connect(source) as db:
        db.execute('CREATE TABLE kingdee_settings (name TEXT, value_json TEXT)')
        assert module.bootstrap_values(env, source) == env
        db.execute('INSERT INTO kingdee_settings VALUES (?,?)', ('workspace-module-settings-v1',
            json.dumps(dict(format=1, values=dict(JEV_GATEWAY_ENABLED='true')))))
    assert module.bootstrap_values(env, source) == dict(JEV_HOST='127.0.0.1', JEV_OCR_WARMUP='true')
    other = dict(env, JEV_STORAGE_ENGINE='mssql')
    assert module.bootstrap_values(other, source) == other
