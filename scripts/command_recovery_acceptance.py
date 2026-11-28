"""Snapshot-only local review acceptance. Never call business dispatch endpoints."""
from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
TASK = "yp-review-20261031-material_group"
COMMAND = "kdx-06a3acfbc7bb471bb620cfaa8dd8a3c3"


def clone(source: Path, root: Path, port: int):
    root.mkdir(parents=True, exist_ok=False)
    for name in ("sqlite.db", "cache.db"):
        with sqlite3.connect((source / name).as_uri() + "?mode=ro", uri=True) as src:
            with sqlite3.connect(root / name) as dst:
                src.backup(dst)
                assert dst.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    # Keep target secrets only inside the copied database. No source environment secrets needed.
    values = {"JEV_HOST": "127.0.0.1", "JEV_PORT": str(port),
              "JEV_DEPLOYMENT_PROFILE": "development", "JEV_DEV_AUTO_LOGIN": "true",
              "JEV_GATEWAY_ENABLED": "true", "JEV_GATEWAY_ALLOW_WRITES": "false",
              "JEV_OCR_WARMUP": "false", "JEV_ATTENDANCE_SCHEDULER_ENABLED": "false",
              "JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP": "false", "JEV_BACKUP_ENABLED": "false",
              "JEV_STORAGE_ENGINE": "sqlite", "JEV_API_KEY": secrets.token_urlsafe(32),
              "JEV_ADMIN_PASSWORD": secrets.token_urlsafe(32)}
    (root / "jev.env").write_text("\n".join(f"{k}={v}" for k, v in values.items()) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18891)
    parser.add_argument("--exe", type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    with socket.socket() as probe:
        assert probe.connect_ex(("127.0.0.1", args.port)) != 0, "port in use; nothing stopped"
    root = ROOT / "backend/artifacts" / ("command-recovery-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    clone(source, root, args.port)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("JEV_", "NX_", "DINGTALK_", "PYTHONPATH", "PYTHONHOME"))}
    env["PYTHONPATH"] = str(ROOT / "backend/src")
    env["PYTHONIOENCODING"] = "utf-8"
    command = [str(args.exe)] if args.exe else [sys.executable, "-m", "jev_workspace"]
    command += ["--root", str(root), "--host", "127.0.0.1", "--port", str(args.port), "--frontend",
                str(args.exe.parent / "frontend" if args.exe else ROOT / "frontend/dist")]
    with (root / "server.log").open("wb") as log:
        proc = subprocess.Popen(command, env=env, stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
    report = {"root": str(root), "source": str(source), "pid": proc.pid, "port": args.port,
              "command": COMMAND, "task": TASK, "real_business_dispatch_performed": False}
    (ROOT / "backend/artifacts/command-recovery-qa-path.txt").write_text(str(root), encoding="utf-8")
    (root / "runtime.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    with httpx.Client(base_url=f"http://127.0.0.1:{args.port}", trust_env=False, timeout=90) as client:
        for _ in range(80):
            assert proc.poll() is None, "isolated server exited; inspect local log"
            try:
                response = client.get("/v1/workspace/session")
                if response.status_code == 200:
                    break
            except httpx.TransportError:
                pass
            time.sleep(.25)
        else:
            raise RuntimeError("isolated server startup timeout")
        assert response.json()["authenticated"]
        review = client.get(f"/v1/integration/execution/tasks/{TASK}/commands/{COMMAND}/review")
        review.raise_for_status()
        report["review"] = review.json()
        tasks = client.get("/v1/integration/tasks").json()
        (root / "tasks-before.json").write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")
        (root / "runtime.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"root": str(root), "pid": proc.pid, "port": args.port,
                          "target_exists": report["review"]["kingdee_document_exists"],
                          "query_status": report["review"]["query_status"],
                          "can_release_verified": report["review"]["can_release_verified"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
