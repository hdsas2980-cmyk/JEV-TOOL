"""Backfill the confirmed single WMM.UnitID contract into YP tasks.

Dry-run is the default. Applying requires an explicit SQLite backup.
No source database or Kingdee write endpoint is contacted.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from jev_workspace.core.integrations.single_unit_contract import (
    TASK_SETTINGS,
    upgrade_single_unit_task_config,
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
        tasks = []
        for setting in TASK_SETTINGS:
            row = connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE name=?", (setting,)
            ).fetchone()
            if row is None:
                raise ValueError(f"required task is missing: {setting}")
            original_json = str(row[0])
            original = json.loads(original_json)
            upgraded = upgrade_single_unit_task_config(original)
            tasks.append(
                {
                    "setting": setting,
                    "original_json": original_json,
                    "original": original,
                    "upgraded": upgraded,
                    "changed": upgraded != original,
                }
            )
        changed = any(task["changed"] for task in tasks)
        if args.apply and changed:
            backup_database(connection, args.backup.resolve())
            with connection:
                for task in tasks:
                    if not task["changed"]:
                        continue
                    cursor = connection.execute(
                        "UPDATE kingdee_settings SET value_json=? WHERE name=? AND value_json=?",
                        (
                            json_dumps(task["upgraded"]),
                            task["setting"],
                            task["original_json"],
                        ),
                    )
                    if cursor.rowcount != 1:
                        raise ValueError(
                            f"task changed concurrently; no migration applied: {task['setting']}"
                        )
            if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("database quick_check failed after migration")
        print(
            json.dumps(
                {
                    "database": str(args.database.resolve()),
                    "mode": (
                        "applied" if args.apply and changed else "unchanged" if args.apply else "dry_run"
                    ),
                    "changed": changed,
                    "tasks": [
                        {
                            "task": task["setting"],
                            "changed": task["changed"],
                            "version_before": task["original"].get("version"),
                            "version_after": task["upgraded"].get("version"),
                            "enabled": task["upgraded"].get("enabled"),
                        }
                        for task in tasks
                    ],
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
