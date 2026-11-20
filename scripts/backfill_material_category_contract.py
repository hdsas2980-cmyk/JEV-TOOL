"""Backfill the confirmed YP material-category variable contract.

Dry-run is the default. Applying a change requires an explicit SQLite backup.
No source database or Kingdee write endpoint is contacted by this migration.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from jev_workspace.core.integrations.material_category import (
    MATERIAL_TASK_SETTING,
    upgrade_material_category_task_config,
)
from jev_workspace.core.persistence import json_dumps


def backup_database(connection: sqlite3.Connection, destination: Path) -> None:
    if destination.exists():
        raise ValueError(f"backup already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    target = sqlite3.connect(destination)
    try:
        connection.backup(target)
        if target.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("backup quick_check failed")
    finally:
        target.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()
    if args.apply and args.backup is None:
        parser.error("--apply requires --backup")

    connection = sqlite3.connect(args.database)
    try:
        if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("database quick_check failed before migration")
        row = connection.execute(
            "SELECT value_json FROM kingdee_settings WHERE name=?",
            (MATERIAL_TASK_SETTING,),
        ).fetchone()
        if row is None:
            raise ValueError(f"required task is missing: {MATERIAL_TASK_SETTING}")
        original_json = str(row[0])
        original = json.loads(original_json)
        upgraded = upgrade_material_category_task_config(original)
        changed = upgraded != original

        if args.apply and changed:
            backup_database(connection, args.backup.resolve())
            with connection:
                cursor = connection.execute(
                    "UPDATE kingdee_settings SET value_json=? WHERE name=? AND value_json=?",
                    (json_dumps(upgraded), MATERIAL_TASK_SETTING, original_json),
                )
                if cursor.rowcount != 1:
                    raise ValueError("task changed concurrently; no migration applied")
            if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("database quick_check failed after migration")

        print(
            json.dumps(
                {
                    "database": str(args.database.resolve()),
                    "mode": (
                        "applied"
                        if args.apply and changed
                        else "unchanged"
                        if args.apply
                        else "dry_run"
                    ),
                    "changed": changed,
                    "task": MATERIAL_TASK_SETTING,
                    "version_before": original.get("version"),
                    "version_after": upgraded.get("version"),
                    "enabled": upgraded.get("enabled"),
                    "status": upgraded.get("status"),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
