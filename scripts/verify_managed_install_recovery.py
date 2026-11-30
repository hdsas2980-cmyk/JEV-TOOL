"""Exercise the frozen runtime contract without business dispatch or secret output.

Artifacts stay local. Do not upload the generated data directory or env.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
from contextlib import closing
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def settings_snapshot(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute("SELECT name,value_json FROM kingdee_settings WHERE name != 'workspace-module-settings-v1' ORDER BY name").fetchall()


def run(bundle, source, output, port, modern=False):
    output.mkdir(parents=True, exist_ok=False)
    store = output / (".installation" if modern else "store")
    if modern:
        store.mkdir()
        (store / "installation.json").write_text(json.dumps({"format": "jev-installation-v2"}), encoding="utf-8")
    exe = bundle / "Runtime" / "jev-runtime.exe"
    root = output / "data" if modern else store / "profiles" / "production" / "data"
    config = root / "jev.env"
    env = {key: value for key, value in os.environ.items() if not key.startswith(("JEV_", "NX_", "DINGTALK_", "PYTHON"))}
    checks = []

    def call(arguments, payload=None, reject=False):
        result = subprocess.run([str(exe), *arguments], input=None if payload is None else json.dumps(payload),
                                capture_output=True, text=True, encoding="utf-8", env=env, timeout=360, check=False,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        response = json.loads(result.stdout)
        if reject:
            assert not response["ok"], "operation unexpectedly accepted"
            return response
        if not response["ok"]:
            raise RuntimeError(response.get("error", "runtime operation failed"))
        assert result.returncode == 0
        return response["result"]

    def release(action, **values):
        return call(["--release-store", str(store), "--release-control", json.dumps({"action": action, **values})])

    def desktop(action, payload=None, reject=False):
        return call(["--root", str(root), "--desktop-control", action], payload, reject)

    def status():
        return release("status", profile="production")

    def control(action):
        return release(action, profile="production", revision=status()["profile"]["revision"])

    def save(values):
        view = desktop("settings")
        return desktop("save-settings", {"expected_revision": view["revision"], "values": values})

    source_before = sha(source)
    source_settings = settings_snapshot(source)
    manifest = release("register", bundle=str(bundle), release_id=bundle.parent.name)
    release("create-profile", profile="production", release_id=bundle.parent.name, port=port, test_only=False)
    try:
        assert desktop("data-status")["integration"] == {"sources": 0, "targets": 0, "tasks": 0, "available": True}
        control("start")
        assert status()["status"] == "running"
        checks.append("fresh managed install starts")

        save({"JEV_DEPLOYMENT_PROFILE": "development", "JEV_DEV_AUTO_LOGIN": "true"})
        assert status()["status"] == "running"
        control("stop")
        assert status()["status"] == "stopped"
        control("start")
        assert status()["status"] == "running"
        checks.append("GUI settings contract: running save, stop, restart without drift")
        control("stop")

        preview = desktop("data-import-preview", {"path": str(source)})
        current_cache = sha(root / "cache.db")
        current_env = sha(root / "jev.env")
        imported = desktop("data-import", preview)
        assert imported["imported"] and imported["backup"]
        assert sha(root / "cache.db") == current_cache and sha(root / "jev.env") == current_env
        assert settings_snapshot(root / "sqlite.db") == source_settings
        assert desktop("data-verify", {"id": imported["backup"]["id"]})["verified"]
        checks.append("empty profile imports selected core DB, backs up previous DB, retains cache and env")

        control("start")
        base = f"http://127.0.0.1:{port}"
        browser = build_opener(HTTPCookieProcessor(CookieJar()))
        with browser.open(base + "/v1/workspace/session", timeout=20) as response:
            session = json.load(response)
            assert session["authenticated"]
        with browser.open(base + "/v1/workspace/settings", timeout=20) as response:
            module_view = json.load(response)
        host_env = sha(config)
        host_identity = status()["profile"]["config_hash"]
        assert module_view["storage"] == "core_database"
        assert not {"JEV_HOST", "JEV_PORT", "JEV_API_KEY"} & {item["key"] for item in module_view["items"]}
        edit = {"expected_revision": module_view["revision"], "values": {"JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS": "1234"}}
        request = Request(base + "/v1/workspace/settings", data=json.dumps(edit).encode(), headers={"Content-Type": "application/json", "X-JEV-CSRF": session["csrf_token"]}, method="PUT")
        with browser.open(request, timeout=20) as response:
            assert json.load(response)["restart_required"]
        assert sha(config) == host_env and status()["profile"]["config_hash"] == host_identity
        checks.append("Web module saves use core database without env/managed hash drift")
        for route, expected in (("sources", preview["incoming"]["sources"]), ("targets", preview["incoming"]["targets"]),
                                ("tasks", preview["incoming"]["tasks"])):
            with browser.open(base + "/v1/integration/" + route, timeout=20) as response:
                body = json.load(response)
            items = body if isinstance(body, list) else body["items"]
            assert len(items) == expected
        checks.append("development mode management APIs read preserved sources, targets and tasks")
        desktop("data-import", desktop("data-import-preview", {"path": str(source)}), reject=True)
        checks.append("online import refused")
        save({"JEV_DEPLOYMENT_PROFILE": "production", "JEV_DEV_AUTO_LOGIN": "false"})
        assert status()["status"] == "running"
        control("stop")
        control("start")
        try:
            urlopen(base + "/v1/integration/sources", timeout=20)
            raise AssertionError("production management API allows anonymous access")
        except HTTPError as error:
            assert error.code == 401
        checks.append("production login enforcement returns after restart")
        control("stop")

        config = root / "jev.env"
        config.write_bytes(config.read_bytes() + b"\n# explicit recovery smoke check\n")
        assert status()["status"] == "drifted" and status()["can_accept_configuration"]
        desktop("save-settings", {"expected_revision": sha(config), "values": {"JEV_BACKUP_ENABLED": "false"}}, reject=True)
        desktop("accept-settings", {"expected_revision": "0" * 64}, reject=True)
        desktop("accept-settings", {"expected_revision": sha(config)})
        assert status()["status"] == "stopped"
        control("start")
        assert status()["status"] == "running"
        control("stop")
        checks.append("external drift blocks save, requires explicit revision-bound recovery, then restarts")
        assert settings_snapshot(root / "sqlite.db") == source_settings
        assert sha(source) == source_before
        checks.append("all integration settings and source database retained")

        selected = status()["profile"]
        payload = (output / "app" if modern else store / "releases") / selected["release_id"] / "payload"
        controller = payload / "Runtime" / "jev-runtime.exe"
        manifest_file = payload.parent / "manifest.json"
        binding = {"format": "jev-service-console-v1", "store": str(store), "controller": str(controller),
                   "controller_sha256": sha(controller), "controller_manifest": str(manifest_file),
                   "controller_manifest_sha256": sha(manifest_file), "installed_instance": {
                       "profile": "production", "release_id": selected["release_id"], "content_hash": selected["content_hash"],
                       "data_root": str(root), "host": "127.0.0.1", "port": port, "test_only": False}}
        (output / "launcher.settings.json").write_text(json.dumps(binding, indent=2), encoding="utf-8")
        evidence = {"release_id": selected["release_id"], "content_hash": manifest["content_hash"],
                    "checks": checks, "passed": len(checks), "integration": desktop("data-status")["integration"],
                    "source_unchanged": True, "status": status()["status"], "business_dispatch_performed": False}
        (output / "verification.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(evidence, ensure_ascii=False, indent=2))
    finally:
        current = status()
        if current.get("pid"):
            control("stop")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--source-db", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18766)
    parser.add_argument("--modern", action="store_true")
    args = parser.parse_args()
    run(args.bundle.resolve(), args.source_db.resolve(), args.output.resolve(), args.port, args.modern)
