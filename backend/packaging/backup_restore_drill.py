"""Disposable backup/restore/start/stop drill for a built Windows candidate."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import tempfile
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import ProxyHandler, build_opener


def runtime_executable(candidate: Path) -> Path:
    current = candidate / "Runtime" / "jev-runtime.exe"
    if current.is_file():
        return current
    legacy = candidate / "jev-workspace.exe"
    if legacy.is_file():
        return legacy
    raise RuntimeError(f"candidate runtime not found: {candidate}")


def database_summary(path: Path, *, immutable: bool = False):
    digest = hashlib.sha256()
    target = f"{path.resolve().as_uri()}?mode=ro&immutable=1" if immutable else path
    with closing(sqlite3.connect(target, uri=immutable)) as connection:
        quick_check = connection.execute("PRAGMA quick_check").fetchone()[0]
        tables = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )]
        counts = {table: connection.execute(
            'SELECT COUNT(*) FROM "' + table.replace('"', '""') + '"'
        ).fetchone()[0] for table in tables}
        for line in connection.iterdump():
            digest.update(line.encode("utf-8"))
            digest.update(b"\n")
    return {"quick_check": quick_check, "tables": counts, "logical_sha256": digest.hexdigest()}


def create_immutable_snapshot(source: Path, destination: Path):
    target = f"{source.resolve().as_uri()}?mode=ro&immutable=1"
    with (
        closing(sqlite3.connect(target, uri=True)) as source_connection,
        closing(sqlite3.connect(destination)) as destination_connection,
    ):
        source_connection.backup(destination_connection)


def run_json(command, *, timeout=90):
    result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace",
                            timeout=timeout, check=False)
    if result.returncode != 0:
        raise RuntimeError(result.stdout + result.stderr)
    return json.loads(result.stdout)


def select_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def wait_for_file_release(paths, timeout=15):
    deadline = time.monotonic() + timeout
    while True:
        blocked = None
        for path in paths:
            if not path.exists():
                continue
            probe = path.with_name(path.name + ".release-probe")
            try:
                os.replace(path, probe)
                os.replace(probe, path)
            except PermissionError:
                blocked = path
                break
        if blocked is None:
            return
        if time.monotonic() >= deadline:
            raise RuntimeError(f"File handle was not released after service stop: {blocked.name}")
        time.sleep(0.2)


def drill(candidate: Path, source_database: Path, source_attendance: Path, evidence: Path):
    executable = runtime_executable(candidate)
    port = select_port()
    source = {"sqlite.db": database_summary(source_database, immutable=True),
              "attendance.sqlite3": database_summary(source_attendance, immutable=True)}
    with tempfile.TemporaryDirectory(prefix="jev-restore-drill-") as temporary:
        root = Path(temporary)
        source_snapshot = root / "source-sqlite.db"
        attendance_snapshot = root / "source-attendance.sqlite3"
        create_immutable_snapshot(source_database, source_snapshot)
        create_immutable_snapshot(source_attendance, attendance_snapshot)
        password = secrets.token_urlsafe(24)
        api_key = secrets.token_urlsafe(48)
        (root / "jev.env").write_text(
            "\n".join([
                "JEV_CONFIG_VERSION=1",
                "JEV_DEPLOYMENT_PROFILE=production",
                "JEV_HOST=127.0.0.1",
                f"JEV_PORT={port}",
                "JEV_COOKIE_SECURE=false",
                "JEV_ADMIN_SESSION_SECONDS=28800",
                "JEV_DEV_AUTO_LOGIN=false",
                f'JEV_ADMIN_PASSWORD="{password}"',
                f"JEV_API_KEY={api_key}",
                "JEV_TOKEN_TTL_SECONDS=600",
                "JEV_OCR_WARMUP=false",
                "JEV_ATTENDANCE_SCHEDULER_ENABLED=false",
                "JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP=false",
                "JEV_ATTENDANCE_PEOPLE_INTERVAL_SECONDS=86400",
                "JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS=3600",
                "JEV_ATTENDANCE_RECORD_LOOKBACK_DAYS=2",
                "JEV_DINGTALK_APP_KEY=",
                "JEV_DINGTALK_APP_SECRET=",
                "",
            ]), encoding="utf-8"
        )
        imported = subprocess.run(
            [str(executable), "--root", str(root), "--import-database", str(source_snapshot),
             "--import-attendance-database", str(attendance_snapshot)],
            capture_output=True, encoding="utf-8", errors="replace", timeout=90, check=False,
        )
        if imported.returncode != 0:
            raise RuntimeError(imported.stdout + imported.stderr)
        restored_before = {name: database_summary(root / name) for name in source}
        if restored_before != source:
            raise RuntimeError("Restored database summary differs before startup")
        start = run_json([str(executable), "--root", str(root), "--control", "start", "--control-json"])
        opener = build_opener(ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/v1/workspace/status", timeout=10) as response:
            status = json.load(response)
        stop = run_json([str(executable), "--root", str(root), "--control", "stop", "--control-json"])
        deadline = time.monotonic() + 30
        final_status = stop
        while final_status.get("status") != "stopped" and time.monotonic() < deadline:
            time.sleep(0.2)
            final_status = run_json([str(executable), "--root", str(root), "--control", "status", "--control-json"])
        if final_status.get("status") != "stopped":
            raise RuntimeError("Restored service did not stop cleanly")
        wait_for_file_release([root / "sqlite.db", root / "attendance.sqlite3", root / "jev.env.lock"])
        restored_after = {name: database_summary(root / name) for name in source}
        if restored_after != source:
            raise RuntimeError("Restored database summary changed after start/stop")
        log_files = sorted(path.name for path in (root / ".logs").glob("service.log*"))
    report = {
        "performed_at": datetime.now(UTC).isoformat(),
        "candidate": str(candidate),
        "source": source,
        "restored_before_start": restored_before,
        "restored_after_stop": restored_after,
        "start": {key: start.get(key) for key in ("status", "ready", "port")},
        "http_status": status,
        "stop": {key: final_status.get(key) for key in ("status", "ready")},
        "log_files": log_files,
        "temporary_restore_removed": True,
        "result": "passed",
    }
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--source-database", type=Path, required=True)
    parser.add_argument("--source-attendance", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(drill(args.candidate.resolve(), args.source_database.resolve(),
                           args.source_attendance.resolve(), args.evidence.resolve()),
                     ensure_ascii=False))
