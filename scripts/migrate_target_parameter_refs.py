"""Draft-only, evidence-gated migration of known target directory literals.

Always dry-run first. --apply edits only a standalone SQLite database snapshot,
keeps each published contract/version unchanged, and writes converted contracts
as newer drafts. It creates a SQLite online-backup before the atomic write.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

STATIC = {"KCZT01_SYS": ("kingdee.stock_status_code", ("fstockstatusid.fnumber",)), "PRE001": ("kingdee.settle_currency_code", ("currencyid.fnumber",))}
ORG_SUFFIXES = ("orgid.fnumber", "ownerid.fnumber", "keeperid.fnumber", "owneridhead.fnumber", "settleorgid.fnumber", "requireorgid.fnumber")


def stable_identity(kind: str, path: str, label: str) -> str:
    return kind + ":" + json.dumps([path, label], ensure_ascii=False, separators=(",", ":"))


def mappings(config: dict[str, Any]):
    release = config.get("_release") or {}
    draft = release.get("draft")
    if not isinstance(draft, dict) or not draft:
        draft = {key: value for key, value in config.items() if key != "_release"}
    return draft


def convert_expression(expression: dict, mapping: dict, config: dict, task: dict):
    if not isinstance(expression, dict):
        return False, ""
    if expression.get("kind") != "constant" or expression.get("value") is None:
        return False, ""
    value, target = str(expression.get("value")), str(mapping.get("target") or "")
    if value in STATIC:
        identity, target_suffixes = STATIC[value]
        if target.casefold().endswith(target_suffixes) or (value == "PRE001" and "currid.fnumber" in target.casefold()):
            expression.update(kind="target_parameter", value="jev:" + identity)
            return True, "JEV全局参数 " + identity
    if value == "1" and target.casefold() == "model.froundtype":
        expression.update(kind="target_parameter", value="jev:kingdee.round_type_code")
        return True, "JEV全局参数 kingdee.round_type_code"
    metadata = (task.get("target_options") or {}).get("target_metadata_review") or {}
    for kind, items_key in (("target.enum", "enum_parameters"), ("target.reference", "reference_parameters")):
        params = [item for item in metadata.get(items_key, []) or []
                  if str(item.get("path", "")).casefold() == target.casefold()]
        matches = [entry for param in params for entry in param.get("values", []) or []
                   if str(entry.get("value")) == value]
        if len(matches) == 1:
            label = str(matches[0].get("label", value))
            expression.update(kind="target_parameter", value=stable_identity(kind, params[0]["path"], label))
            return True, f"{kind} {params[0]['path']} / {label}"
    if "billtypeid.fnumber" in target.casefold():
        matches = [item for item in (metadata.get("bill_types") or [])
                   if str(item.get("value")) == value]
        if len(matches) == 1 and str(metadata.get("form_id") or ""):
            label = str(matches[0].get("label") or value)
            expression.update(kind="target_parameter", value="target.bill_type:" +
                              json.dumps([metadata["form_id"], label], ensure_ascii=False, separators=(",", ":")))
            return True, f"当前账套单据类型 {metadata['form_id']} / {label}"
    if value == "100" and any(target.casefold().endswith(suffix) for suffix in ORG_SUFFIXES):
        expression.update(kind="target_parameter", value="target.organization:number:100")
        return True, "当前目标账套组织目录 Number=100（运行时重新确认存在）"
    return False, ""


def migrate_task(config: dict):
    updated = json.loads(json.dumps(config, ensure_ascii=False))
    release = updated.get("_release") or {}
    task = mappings(updated)
    changes = []
    for row in task.get("mappings", []) or []:
        changed, identity = convert_expression(row.get("expression") or {}, row, updated, task)
        if changed:
            changes.append({"target": row.get("target"), "identity": identity})
    if not changes:
        return updated, changes
    # Published payload/version/status is immutable. Keep the new contract as a
    # draft and increment only the editor revision; normal Publish owns version.
    task.update(id=updated.get("id"), version=updated.get("version", 1),
                enabled=False if not release.get("published", True) else updated.get("enabled", False),
                status="saved" if not release.get("published", True) else updated.get("status", "saved"))
    release["schema"] = 1
    release["revision"] = int(release.get("revision", updated.get("version", 1))) + 1
    release["draft"] = task
    updated["_release"] = release
    return updated, changes


def migrate_database(path: Path, *, apply: bool = False):
    uri = f"file:{path.resolve().as_posix()}?mode={'rw' if apply else 'ro'}"
    db = sqlite3.connect(uri, uri=True, timeout=30)
    db.row_factory = sqlite3.Row
    backup = None
    try:
        if apply:
            backup = path.with_name(path.name + ".before-target-parameter-migration.bak")
            if backup.exists():
                raise FileExistsError(f"backup already exists: {backup}")
            target = sqlite3.connect(backup)
            db.backup(target)
            target.close()
            db.execute("BEGIN IMMEDIATE")
        rows = db.execute("SELECT name,value_json FROM kingdee_settings WHERE name LIKE 'integration-config:%' ORDER BY name").fetchall()
        reports = []
        for row in rows:
            old = json.loads(row["value_json"])
            new, changes = migrate_task(old)
            if changes:
                reports.append({"task_id": old.get("id"), "published_version": old.get("version"),
                                "revision_before": (old.get("_release") or {}).get("revision"),
                                "revision_after": (new.get("_release") or {}).get("revision"), "changes": changes})
                if apply:
                    db.execute("UPDATE kingdee_settings SET value_json=? WHERE name=? AND value_json=?",
                               (json.dumps(new, ensure_ascii=False, separators=(",", ":")), row["name"], row["value_json"]))
                    if db.execute("SELECT changes()").fetchone()[0] != 1:
                        raise RuntimeError(f"concurrent task change: {row['name']}")
        if apply:
            db.commit()
        return reports, backup
    except Exception:
        if apply:
            db.rollback()
        raise
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--apply", action="store_true", help="apply draft-only migration and create a backup")
    args = parser.parse_args()
    reports, backup = migrate_database(args.database, apply=args.apply)
    print(json.dumps({"mode": "apply" if args.apply else "dry-run", "database": str(args.database.resolve()),
                      "database_sha256": hashlib.sha256(args.database.read_bytes()).hexdigest(),
                      "changed_task_count": len(reports), "changed_mapping_count": sum(len(r["changes"]) for r in reports),
                      "backup": str(backup) if backup else None, "tasks": reports}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
