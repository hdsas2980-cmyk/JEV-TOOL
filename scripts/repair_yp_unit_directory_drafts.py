"""Repair the known YP UNITTABLE schema change on an isolated SQLite snapshot.

Read-only NX evidence is required; only the reviewed task drafts are changed.
Never run --apply against a live runtime database.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from copy import deepcopy
from pathlib import Path

from jev_workspace.core.kingdee.source_reader import SqlServerReader

SOURCE = "yp-review-20261031"
TARGETS = {
    "material": {"Model.SubHeadEntity.FBaseUnitId.FNumber", "Model.SubHeadEntity1.FStoreUnitID.FNumber", "Model.SubHeadEntity5.FMinIssueUnitId.FNumber"},
    "purchase_order": {"Model.FPOOrderEntry[].FStockUnitID.FNumber"},
    "purchase_return": {"Model.FPURMRBENTRY[].FBASEUNITID.FNumber"},
    "other_out_stock": {"Model.FEntity[].FBaseUnitId.FNumber"},
    "unit": {"Model.SubHeadEntity.FDestUnitId.FNumber"},
}


def verify_directory(profile):
    reader = SqlServerReader()
    required = {"unitid", "baseid", "kdcode", "kdcode2"}
    columns = {row["name"].casefold() for row in reader.columns(profile, "dbo", "UNITTABLE")}
    if "unitid2" in columns or not required <= columns:
        raise ValueError("NX UNITTABLE schema differs from the reviewed BaseID contract")
    with reader.connection(profile) as connection, connection.cursor() as cursor:
        cursor.execute("""
            SELECT COUNT(*) AS directory_rows,
               COUNT(DISTINCT u.UnitID) AS distinct_ids,
               SUM(CASE WHEN u.UnitID <> u.BaseID THEN 1 ELSE 0 END) AS distinct_roles,
               SUM(CASE WHEN b.UnitID IS NULL OR u.kdCode2 IS NULL OR b.kdCode IS NULL
                        OR u.kdCode2 <> b.kdCode THEN 1 ELSE 0 END) AS bad_base
            FROM dbo.UNITTABLE u LEFT JOIN dbo.UNITTABLE b ON b.UnitID=u.BaseID
        """)
        result = cursor.fetchone()
    if not result["distinct_roles"] or result["bad_base"] or result["directory_rows"] != result["distinct_ids"]:
        raise ValueError("BaseID uniqueness, coverage or independent target-FID evidence failed")
    return result


def repair_draft(record, database):
    new = deepcopy(record)
    release = new.get("_release") or {}
    draft = release.get("draft") or {k: v for k, v in new.items() if k != "_release"}
    kind = draft.get("target_type")
    if (kind not in TARGETS or draft.get("id") != f"{SOURCE}-{kind}" or
            draft.get("source_id") != SOURCE or draft.get("source_database") != database):
        return new, []
    # Detach fallback from nested published mappings as well.
    draft = deepcopy(draft)
    aliases = {(e.get("alias") or e["name"]).casefold() for e in draft.get("source_entities", [])
               if e.get("kind") == "table" and e.get("schema", "dbo").casefold() == "dbo" and e["name"].casefold() == "unittable"}
    changed = []
    for row in draft.get("mappings", []):
        node = row.get("expression") or {}
        field = str(node.get("value") or "")
        alias, _, column = field.partition(".")
        if (row["target"].casefold() in {v.casefold() for v in TARGETS[kind]} and
                node.get("kind") == "field" and alias.casefold() in aliases and column.casefold() == "unitid2"):
            node["value"] = f"{alias}.BaseID"
            changed.append(row["target"])
    if changed:
        release.update(schema=1, revision=int(release.get("revision", new.get("version", 1))) + 1, draft=draft)
        new["_release"] = release
    return new, changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    path = args.database.resolve(strict=True)
    if args.apply and not (path.name == "candidate-input.sqlite.db" and path.parent.name.startswith("unit-schema-review-")):
        parser.error("--apply requires an isolated unit-schema-review-*/candidate-input.sqlite.db snapshot")
    with sqlite3.connect(path.as_uri() + ("?mode=rw" if args.apply else "?mode=ro"), uri=True) as db:
        profile = json.loads(db.execute("SELECT value_json FROM kingdee_settings WHERE name=?", ("source:" + SOURCE,)).fetchone()[0])
        evidence = verify_directory(profile)
        report = {}
        if args.apply:
            db.execute("BEGIN IMMEDIATE")
        for key, payload in db.execute("SELECT name,value_json FROM kingdee_settings WHERE name LIKE 'integration-config:%'").fetchall():
            new, changed = repair_draft(json.loads(payload), profile["database"])
            if changed:
                report[key.split(":", 1)[1]] = changed
                if args.apply:
                    db.execute("UPDATE kingdee_settings SET value_json=? WHERE name=?", (json.dumps(new, ensure_ascii=False), key))
        print(json.dumps({"applied": args.apply, "source_evidence": evidence, "changes": report}, ensure_ascii=False))


if __name__ == "__main__":
    main()
