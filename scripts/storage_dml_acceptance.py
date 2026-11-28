"""Verify one storage-DML candidate without starting JEV or external databases."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

from runtime_layout import runtime_executable


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def desktop_control(candidate: Path, root: Path, action: str) -> dict:
    completed = subprocess.run(
        [str(runtime_executable(candidate)), "--root", str(root),
         "--desktop-control", action],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    envelope = json.loads(completed.stdout)
    if envelope.get("ok") is not True or not isinstance(envelope.get("result"), dict):
        raise SystemExit(f"invalid desktop-control response: {action}")
    return envelope["result"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()

    project = args.project.resolve()
    candidate = args.candidate.resolve()
    evidence = args.evidence.resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    if not candidate.is_dir() or not runtime_executable(candidate).is_file():
        raise SystemExit("candidate executable not found")

    sys.path.insert(0, str(project / "backend" / "packaging"))
    from release_identity import source_state

    current = source_state(project)
    (evidence / "source-current.json").write_text(
        json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    identity = load_json(candidate / "BUILD-IDENTITY.json")
    entries = load_json(candidate / "SHA256SUMS.json")
    failures = []
    for entry in entries:
        path = candidate.joinpath(*entry["path"].split("/"))
        if not path.is_file():
            failures.append({"path": entry["path"], "reason": "missing"})
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != entry["sha256"]:
            failures.append({"path": entry["path"], "reason": "sha256"})

    preflights = {}
    for engine in ("mssql", "mysql"):
        root = evidence / f"preflight-{engine}-root"
        root.mkdir(exist_ok=True)
        shutil.copy2(candidate / "sqlite.db", root / "sqlite.db")
        shutil.copy2(candidate / "cache.db", root / "cache.db")
        (root / "jev.env").write_text(
            "\n".join((
                f"JEV_STORAGE_TARGET={engine}",
                "JEV_STORAGE_HOST=127.0.0.1",
                "JEV_STORAGE_DATABASE=jev_empty_acceptance",
                "JEV_STORAGE_USERNAME=jev_acceptance",
                "",
            )),
            encoding="utf-8",
        )
        report = desktop_control(candidate, root, "data-preflight")
        preflights[engine] = report
        (evidence / f"preflight-{engine}.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    data_status = desktop_control(candidate, candidate, "data-status")
    service_status = desktop_control(candidate, candidate, "status")
    portability = data_status["portability"]
    expected_repositories = ["attendance", "gateway", "kingdee"]
    expected_engines = ["sqlite", "mssql", "mysql"]
    repository_plan_ok = all(
        portability["repository_plans_available"].get(repository) == expected_engines
        for repository in expected_repositories
    )
    preflight_closed = all(
        report["source"]["found_tables"] == 14
        and report["source"]["expected_tables"] == 14
        and report["source"]["contract_ok"] is True
        and report["ready_for_external_migration"] is False
        and report["external_switch_available"] is False
        and report["runtime_route"]["selected_engine"] is None
        and report["runtime_route"]["fallback_engine"] is None
        and "repository-adapters" in {row["code"] for row in report["blockers"]}
        for report in preflights.values()
    )
    runtime_closed = (
        data_status["engine"] == "sqlite"
        and data_status["external_switch_available"] is False
        and portability["external_dml_execution_allowed"] is False
        and portability["sqlite_repository_adapters"] == expected_repositories
        and repository_plan_ok
        and service_status.get("status") == "stopped"
    )
    summary = {
        "candidate": str(candidate),
        "release_id": identity["release_id"],
        "candidate_source_hash": identity["source"]["source_hash"],
        "current_source_hash": current["source_hash"],
        "source_matches": identity["source"]["source_hash"] == current["source_hash"],
        "source_files": len(current["files"]),
        "sha_entries": len(entries),
        "sha_verified": len(entries) - len(failures),
        "sha_failures": failures,
        "data_status": {
            "engine": data_status["engine"],
            "layout": data_status["layout"],
            "target": data_status["target"],
            "external_switch_available": data_status["external_switch_available"],
            "external_dml_execution_allowed": portability["external_dml_execution_allowed"],
            "sqlite_repository_adapters": portability["sqlite_repository_adapters"],
            "repository_plans_available": portability["repository_plans_available"],
            "repository_adapters_pending": portability["repository_adapters_pending"],
        },
        "service_status": {
            "status": service_status.get("status"),
            "pid": service_status.get("pid"),
        },
        "preflight": {
            engine: {
                "found_tables": report["source"]["found_tables"],
                "expected_tables": report["source"]["expected_tables"],
                "contract_ok": report["source"]["contract_ok"],
                "ready_for_external_migration": report["ready_for_external_migration"],
                "external_switch_available": report["external_switch_available"],
                "selected_engine": report["runtime_route"]["selected_engine"],
                "fallback_engine": report["runtime_route"]["fallback_engine"],
                "blockers": [row["code"] for row in report["blockers"]],
            }
            for engine, report in preflights.items()
        },
        "external_connection_attempted": False,
        "service_started": False,
        "repository_plan_ok": repository_plan_ok,
        "preflight_closed": preflight_closed,
        "runtime_closed": runtime_closed,
    }
    (evidence / "acceptance-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False))
    accepted = (
        summary["source_matches"]
        and not failures
        and repository_plan_ok
        and preflight_closed
        and runtime_closed
    )
    return 0 if accepted else 1


if __name__ == "__main__":
    raise SystemExit(main())
