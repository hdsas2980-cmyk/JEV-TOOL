"""Scoped management repair; default dry-run; never writes Kingdee or source data."""
import argparse
import json
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import httpx

TASK_ID = "yp-review-20261031-material_group"
TASK_PATH = "/v1/integration/tasks/" + TASK_ID


def node(kind, value, *args):
    return {"kind": kind, "value": value, **({"args": list(args)} if args else {})}


def parent_contract():
    def field(path):
        return node("field", path)

    def constant(value):
        return node("constant", value)

    def function(name, *args):
        return node("function", name, *args)

    parent_id = function("去空格", function("空值取代", field("WMMG.pmgID"), constant("")))
    current_id = function("去空格", field("WMMG.mgID"))
    root = node("comparison", "eq", parent_id, constant(""))
    fid = field("WMMG.kdCode2")
    valid_parent = function("并且",
        node("comparison", "ne", parent_id, current_id),
        node("comparison", "gt", function("空值取代", fid, constant(0)), constant(0)))
    predicate = function("或者", root, valid_parent)
    expression = function("条件取值", root, constant(0), fid)
    return predicate, expression


def reject_legacy_identity_references(task):
    """Do not silently retain old mappings or remove user-owned joins."""
    aliases = {str(s.get("alias") or s["name"]).casefold()
               for s in task.get("source_entities", [])
               if s.get("name", "").casefold() == "wmmg"}
    legacy = {"kgcode", "kgcode2", "pkdcode"}

    def check(owner, name):
        if owner.casefold() in aliases and name.casefold() in legacy:
            raise ValueError(
                f"Legacy WMMG identity field {owner}.{name}; review the old mapping/join "
                "before applying kdCode (current FID) / kdCode2 (parent FID).")

    def visit(value):
        if isinstance(value, dict):
            if value.get("kind") == "field" and isinstance(value.get("value"), str):
                owner, _, name = value["value"].rpartition(".")
                check(owner, name)
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    for key in ("mappings", "filters"):
        visit(task.get(key, []))
    for join in task.get("joins", []):
        for side in ("left", "right"):
            check(join.get(side + "_entity", ""), join.get(side + "_field", ""))


def repair(task, columns):
    if task.get("id") != TASK_ID or task.get("target_type") != "material_group":
        raise ValueError("Only the named material-group task is in scope.")
    if not any(s.get("name") == "WMMG" and s.get("alias", s["name"]) == "WMMG"
               for s in task.get("source_entities", [])):
        raise ValueError("Expected the existing WMMG source binding.")
    reject_legacy_identity_references(task)
    result = deepcopy(task)
    existing = {row["target"] for row in result["mappings"]}
    parent = next((m for m in result["mappings"] if m["target"] == "FParentId"), None)
    placeholder = parent is not None and parent.get("use_target_default") and (
        parent.get("expression", {}).get("kind") == "constant"
        and parent["expression"].get("value") is None)
    predicate, expression = parent_contract()
    if parent is None or placeholder or parent.get("expression") == expression:
        types = {c["name"]: c.get("type", "").lower() for c in columns}
        if types.get("kdCode2") not in {"bigint", "int", "numeric", "decimal"}:
            raise ValueError("WMMG.kdCode2 must exist and be numeric; update YP first. "
                             "No fallback to kgCode, kgCode2 or pkdCode is allowed.")
        if (types.get("mgID") not in {"varchar", "nvarchar", "char", "nchar"}
                or types.get("pmgID") != types["mgID"]):
            raise ValueError("WMMG mgID/pmgID must be matching text keys.")
    if parent is None or placeholder:
        result.setdefault("filters", []).append(predicate)
        mapping = {
            "target": "FParentId", "target_type": "integer", "scope": "header",
            "required": False, "use_target_default": False, "expression": expression,
        }
        if parent is None:
            result["mappings"].append(mapping)
        else:
            parent.clear()
            parent.update(mapping)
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



def verify_applied_configuration(original, desired, actual):
    """Verify business configuration and the server's normal audit invalidation.

    Saving changed mappings intentionally invalidates prior confirmation evidence.
    Compare against that same normalization, not stale client-side audit flags;
    never write again merely because a completed save was normalized by the API.
    """
    from jev_workspace.configuration_review import preserve_confirmation_audit
    from jev_workspace.core.integrations.configuration import IntegrationConfig

    expected = preserve_confirmation_audit(
        original, IntegrationConfig.from_dict(desired).to_dict())
    expected["enabled"] = bool(desired.get("enabled"))
    expected["status"] = (original.get("status", "saved") if "revision" in actual
                          else "enabled" if expected["enabled"] else "saved")
    if "revision" in actual and (actual.get("published_version") != actual.get("version")
                                or actual.get("has_unpublished_changes")):
        raise RuntimeError("Read-back is not the published configuration; inspect snapshots.")
    version = actual.get("version")
    if type(version) is not int or version <= original["version"]:
        raise RuntimeError("Read-back version did not advance; inspect snapshots.")
    expected["version"] = version

    def canonical(value):
        result = deepcopy(value)
        options = result.get("target_options", {})
        # The API derives this list from a set. Its ordering is not semantic.
        if "pending_confirmations" in options:
            options["pending_confirmations"] = sorted(
                options["pending_confirmations"],
                key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True))
        return result

    if canonical(IntegrationConfig.from_dict(actual).to_dict()) != canonical(expected):
        raise RuntimeError("Read-back differs from normalized configuration; inspect snapshots.")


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
    if original.get("has_unpublished_changes"):
        raise RuntimeError("Task has an unpublished draft; review it before applying this repair.")
    # Never retry an uncertain write. Read the task before recovery.
    saved = request("PUT", TASK_PATH, json=desired)
    if "revision" in saved:
        snapshot("draft-saved.json", saved)
        request("POST", TASK_PATH + "/publish", json={
            "expected_version": saved["version"], "expected_revision": saved["revision"]})
    elif desired["enabled"]:
        request("POST", TASK_PATH + "/status", json={
            "status": "enabled", "expected_version": saved["version"]})
    actual = request("GET", TASK_PATH)
    snapshot("after.json", actual)
    verify_applied_configuration(original, desired, actual)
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
