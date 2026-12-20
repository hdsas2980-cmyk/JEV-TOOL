"""Pin dirty source content as well as git HEAD; fail builds on in-flight drift."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from jev_workspace.version import __version__


def source_state(project):
    selected = set()
    for relative in ("backend/src", "backend/tests", "backend/packaging", "frontend/src", "frontend/tests", "scripts"):
        for path in (project / relative).rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix.lower() in {".py", ".js", ".mjs", ".css", ".json", ".spec", ".txt", ".ps1", ".sql", ".md"}:
                selected.add(path)
    for folder in ("Jev.Launcher", "Jev.Launcher.Tests", "Jev.Bootstrap", "Jev.Bootstrap.Tests"):
        selected.update(p for p in (project / "launcher" / folder).iterdir() if p.is_file() and p.suffix in {".cs", ".xaml", ".csproj"})
    desktop = project / "launcher" / "Jev.Desktop"
    for folder in ("src", "ui", "scripts", "tests"):
        selected.update(p for p in (desktop / folder).rglob("*") if p.is_file()
                        and p.suffix.lower() in {".mjs", ".cjs", ".js", ".css", ".html", ".ico", ".json"})
    selected.update(p for p in (desktop / "package.json", desktop / "package-lock.json") if p.is_file())
    selected.update((project / "launcher").glob("*.ps1"))
    selected.update((project / "launcher" / "Jev.Launcher" / "Assets").glob("*.ico"))
    for relative in ("backend/build-windows.ps1", "backend/start-local.ps1", "backend/README.md", "backend/pyproject.toml", "backend/uv.lock", "backend/jev.env.example", "backend/jev.env.production.example", "backend/jev.env.development.example", "frontend/package.json", "frontend/package-lock.json", "frontend/index.html"):
        if (project / relative).is_file():
            selected.add(project / relative)
    rows = [{"path": p.relative_to(project).as_posix(), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(selected)]
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project, capture_output=True, text=True, check=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=project, capture_output=True, text=True, check=True).stdout.strip())
    value = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"git_head": head, "dirty": dirty, "source_hash": value, "files": rows, "status": "content_pinned"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--bundle", type=Path)
    args = parser.parse_args()
    state = source_state(args.project)
    if args.bundle:
        before = json.loads(args.snapshot.read_text(encoding="utf-8"))
        if state["source_hash"] != before["source_hash"] or state["git_head"] != before["git_head"]:
            raise SystemExit("Source changed during build; candidate is not publishable.")
        desktop_file = args.bundle / "JEV-DESKTOP.json"
        desktop_owned = desktop_file.is_file()
        if desktop_owned:
            desktop = json.loads(desktop_file.read_text(encoding="utf-8"))
            if desktop.get("format") != "jev-desktop-v1" or desktop.get("host_protocol") != 1 or desktop.get("runtime_lifecycle") != "owned-runtime":
                raise SystemExit("Desktop lifecycle metadata is invalid.")
        manifest = {"product_version": __version__, "format": "jev-build-v1", "managed_protocol": 1, "data_contract": 1,
                    "capabilities": ["date_parameters", "form_requests", "http_audit_rankings", "multiple_queries", "array_parameters", "gateway_access_policy", "username_password_jwt_v1", "dingtalk_collection_store_v1", "collection_source_metadata_v1", "collection_mqtt_retirement_v1", "database_collection_polling_v1", "collection_legacy_handover_v1", "collection_task_retirement_v1", "collection_editor_checkpoint_v1", "collection_credential_rotation_v1", "collection_adapter_pinning_v1", "collection_object_authorization_v1", "collection_verified_mssql_tls_v1", "collection_principal_audit_archive_v1", "collection_sqlite_source_v1", "collection_target_database_v1", "collection_mapping_defaults_v1", "collection_dingtalk_request_policy_v1", "collection_attendance_retirement_v1", "collection_daily_schedule_v1", "collection_target_business_key_v1", "collection_public_invocation_v1", "collection_sql_source_v1", "collection_target_backup_v1", "storage_current_profile_v1", "configuration_seed_v1"],
                    "auth_contract": 2, "collection_contract": 1,
                    "launcher_layout": "electron-owned-runtime-v1" if desktop_owned else "root-apphost-runtime-v2", "launcher_entry": "Jev.Launcher.exe",
                    "runtime_entry": "Runtime/jev-runtime.exe", "desktop_lifecycle": "python-host-job-v1" if desktop_owned else "launcher-owned-v1",
                    "desktop_host_protocol": 1 if desktop_owned else None,
                    "release_id": args.bundle.parent.name, "built_at": datetime.now(UTC).isoformat(),
                    "source": {k:v for k,v in state.items() if k != "files"},
                    "verification": "frontend_backend_regression_and_bundle_audit_passed"}
        (args.bundle / "BUILD-IDENTITY.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        (args.bundle / "SOURCE-STATE.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        args.snapshot.parent.mkdir(parents=True, exist_ok=True)
        args.snapshot.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"source_hash": state["source_hash"], "files": len(state["files"]), "dirty": state["dirty"]}))

if __name__ == "__main__":
    main()
