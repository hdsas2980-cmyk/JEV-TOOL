"""Scoped management repair; default dry-run; never writes Kingdee or source data."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
import argparse
import json

import httpx

TASK_ID = "yp-review-20261031-material_group"
TASK_PATH = "/v1/integration/tasks/" + TASK_ID


def repair(task, columns):
    if task.get("id") != TASK_ID or task.get("target_type") != "material_group":
        raise ValueError("Only the named material-group task is in scope.")
    if not any(s.get("name") == "WMMG" and s.get("alias", s["name"]) == "WMMG"
               for s in task.get("source_entities", [])):
        raise ValueError("Expected the existing WMMG source binding.")
    result = deepcopy(task)
    existing = {row["target"] for row in result["mappings"]}
    if "FParentId" not in existing:
        result["mappings"].append({
            "target": "FParentId", "target_type": "integer", "scope": "header",
            "required": False, "use_target_default": True,
            "expression": {"kind": "constant", "value": None},
        })
    if "FDescription" not in existing:
        if not any(c.get("name") == "rem" and c.get("type", "").lower()
                   in {"nvarchar", "varchar", "ntext", "text", "nchar", "char"}
                   for c in columns):
            raise ValueError("WMMG.rem must exist and be a text field.")
        result["mappings"].append({
            "target": "FDescription", "target_type": "text", "scope": "header",
            "required": False, "use_target_default": False,
            "expression": {"kind": "field", "value": "WMMG.rem"},
        })
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--apply", action="store_true")
    actions.add_argument("--restore", type=Path)
    args = parser.parse_args()
    with httpx.Client(base_url="http://127.0.0.1:8766", timeout=60, trust_env=False) as client:
        def request(method, path, **kwargs):
            response = client.request(method, path, **kwargs)
            response.raise_for_status()
            return response.json()

        auth = request("GET", "/v1/workspace/session")
        if not auth.get("authenticated"):
            raise RuntimeError("Authenticated local management session required.")
        client.headers["X-JEV-CSRF"] = auth["csrf_token"]
        before_all = request("GET", "/v1/integration/tasks")["items"]
        original = request("GET", TASK_PATH)
        if args.restore:
            expected = json.loads((args.restore / "after.json").read_text(encoding="utf-8"))
            if original != expected:
                raise RuntimeError("Task changed after repair; refusing newer edits.")
            desired = json.loads((args.restore / "before.json").read_text(encoding="utf-8"))
            if desired.get("id") != TASK_ID:
                raise ValueError("Backup belongs to another task.")
            desired["version"] = original["version"]
        else:
            columns = request("GET", "/v1/integration/sources/" + original["source_id"]
                              + "/columns", params={"schema": "dbo", "table": "WMMG"})["items"]
            desired = repair(original, columns)
        if desired == original:
            print(json.dumps({"changed": False, "version": original["version"]}))
            return
        validation = request("POST", "/v1/integration/tasks/validate", json=desired)
        if not validation.get("valid"):
            raise RuntimeError("Configuration validation failed: " + json.dumps(
                validation.get("errors"), ensure_ascii=False))
        if not (args.apply or args.restore):
            print(json.dumps({"dry_run": True, "valid": True, "task_id": TASK_ID,
                              "before_mappings": len(original["mappings"]),
                              "after_mappings": len(desired["mappings"])}))
            return
        apply_change(request, original, desired, before_all)


def apply_change(request, original, desired, before_all):
    directory = (Path(__file__).resolve().parents[1] / "backend" / "artifacts"
                 / ("material-group-fields-" + datetime.now().strftime("%Y%m%d-%H%M%S")))
    directory.mkdir(parents=True, exist_ok=False)

    def snapshot(name, value):
        with (directory / name).open("x", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)

    snapshot("before.json", original)
    snapshot("all-tasks-before.json", before_all)
    print("Recovery snapshot: " + str(directory), flush=True)
    # Never retry an uncertain write. Read the task before recovery.
    saved = request("PUT", TASK_PATH, json=desired)
    if desired["enabled"]:
        request("POST", TASK_PATH + "/status", json={
            "status": "enabled", "expected_version": saved["version"]})
    actual = request("GET", TASK_PATH)
    snapshot("after.json", actual)
    expected = deepcopy(desired)
    expected["version"] = actual["version"]
    if actual != expected:
        raise RuntimeError("Read-back differs from requested configuration; inspect snapshots.")
    after_all = request("GET", "/v1/integration/tasks")["items"]
    snapshot("all-tasks-after.json", after_all)
    untouched = {t["id"]: t for t in before_all if t["id"] != TASK_ID}
    if untouched != {t["id"]: t for t in after_all if t["id"] != TASK_ID}:
        raise RuntimeError("Other tasks changed during repair; inspect snapshots.")
    print(json.dumps({"task_id": TASK_ID, "before_version": original["version"],
                      "after_version": actual["version"], "enabled": actual["enabled"],
                      "mapping_count": len(actual["mappings"]), "other_tasks_unchanged": len(untouched),
                      "target_written": False, "backup": str(directory)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
