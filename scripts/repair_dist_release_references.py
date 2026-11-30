"""Repair developer-store source pointers after a verified move-only dist plan.

No payload/object/database files are changed. Preview first, then --apply;
original manifests are backed up beside the relocation plan before any write.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))
from jev_workspace.releases.store import (
    ReleaseError,
    ReleaseStore,
    atomic_json,
    digest,
    identity,
    no_links,
    read_json,
)


def repair(plan_file: Path, *, apply: bool = False):
    plan_file = no_links(plan_file)
    plan = read_json(plan_file, 40_000_000)
    completed = read_json(Path(str(plan_file) + ".applied.json"))
    if plan.get("format") != "jev-dist-relocation-v1" or not completed.get("content_hashes_verified") or not completed.get("applied"):
        raise ReleaseError("An applied, verified relocation plan is required.")
    dist = no_links(plan["dist"])
    if completed.get("dist") != str(dist) or completed.get("release_id") != plan.get("release_id"):
        raise ReleaseError("Relocation completion identity mismatch.")
    store_root = no_links(dist.parent / "release-store")
    if not store_root.is_dir():
        return {"applied": apply, "changed": 0, "reason": "No developer release store"}
    mappings = {}
    for move in plan["moves"]:
        if not move["destination"].startswith("candidates/"):
            continue
        name = move["source"]
        if not re.fullmatch(r"release-\d{8}-\d{6}", name) or move["destination"] != "candidates/" + name:
            raise ReleaseError("Invalid candidate relocation mapping.")
        old = no_links(dist / name / "jev-workspace")
        new = no_links(dist / move["destination"] / "jev-workspace")
        if old.exists() or not new.is_dir():
            raise ReleaseError("Candidate relocation not complete.")
        inventory = {row["path"]: row for row in move["inventory"] if row["kind"] == "file"}
        mappings[os.path.normcase(str(old))] = (new, inventory)
    store = ReleaseStore(store_root)
    if store.installed:
        raise ReleaseError("End-user installation metadata must not be relocated here.")
    with store.lock():
        changes = []
        for path in sorted(store.release_root.glob("*/manifest.json")):
            manifest = store.manifest(path.parent.name)
            mapping = mappings.get(os.path.normcase(manifest["source_bundle"]))
            if not mapping:
                continue
            new, inventory = mapping
            store.verify(path.parent.name)
            for row in manifest["files"]:
                expected = inventory.get("jev-workspace/" + row["path"])
                target = no_links(new / row["path"])
                if not expected or expected["sha256"] != row["sha256"] or expected["bytes"] != row["bytes"]:
                    raise ReleaseError("Relocation inventory disagrees with registered payload.")
                if not target.is_file() or target.stat().st_size != row["bytes"] or digest(target) != row["sha256"]:
                    raise ReleaseError("Relocated source content has drifted.")
            updated = copy.deepcopy(manifest)
            updated["source_bundle"] = str(new)
            if "metadata_hash" in updated:
                updated["metadata_hash"] = identity({k: v for k, v in updated.items() if k != "metadata_hash"})
            changes.append((path, path.read_bytes(), manifest, updated))
        result = {"applied": apply, "changed": len(changes), "content_changed": False,
                  "releases": [{"release_id": old["release_id"], "old_source": old["source_bundle"],
                                "new_source": new["source_bundle"], "content_hash": old["content_hash"]}
                               for _, _, old, new in changes]}
        if not apply or not changes:
            return result
        backup = no_links(plan_file.parent / "source-reference-backups")
        if backup.exists():
            raise ReleaseError("Backup exists; inspect prior progress before retrying.")
        backup.mkdir()
        # Backup every original before changing the first manifest.
        for path, raw, old, updated in changes:
            (backup / (old["release_id"] + ".json")).write_bytes(raw)
        atomic_json(backup / "plan.json", result)
        for path, raw, old, updated in changes:
            if path.read_bytes() != raw:
                raise ReleaseError("Manifest changed during relocation; stop and inspect backups.")
            atomic_json(path, updated)
            verified = store.manifest(old["release_id"])
            if verified != updated or verified["content_hash"] != old["content_hash"]:
                raise ReleaseError("Manifest read-back failed.")
            store.journal("source_relocated", release_id=old["release_id"],
                          old_source=old["source_bundle"], new_source=updated["source_bundle"],
                          content_hash=old["content_hash"])
        atomic_json(backup / "applied.json", result)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(json.dumps(repair(args.plan, apply=args.apply), ensure_ascii=False, indent=2))
