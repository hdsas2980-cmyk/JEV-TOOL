"""Enable reviewed YP tasks for user-driven tests of newly entered records.

Dry-run is the default. Applying requires an explicit SQLite backup. The
script performs offline configuration gates only and never reads YP or calls a
Kingdee operation.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from jev_workspace.configuration_review import (
    dependency_review,
    trigger_configuration_review,
)
from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.new_data_testing import (
    TASK_SETTINGS,
    activate_new_data_testing,
)
from jev_workspace.core.integrations.preview import validate_target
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


def review(value: dict) -> None:
    issues = dependency_review(value)["issues"]
    if issues:
        raise ValueError("dependency review failed: " + "; ".join(item["message"] for item in issues))
    trigger_issues = trigger_configuration_review(value)
    if trigger_issues:
        raise ValueError("trigger review failed: " + "; ".join(trigger_issues))
    validate_target(IntegrationConfig.from_dict(value))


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
            raise ValueError("database quick_check failed before activation")
        tasks = []
        for setting in TASK_SETTINGS:
            row = connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE name=?", (setting,)
            ).fetchone()
            if row is None:
                raise ValueError(f"required production task is missing: {setting}")
            original_json = str(row[0])
            original = json.loads(original_json)
            review(original)
            activated = activate_new_data_testing(original)
            tasks.append(
                {
                    "setting": setting,
                    "original_json": original_json,
                    "original": original,
                    "activated": activated,
                    "changed": activated != original,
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
                        (json_dumps(task["activated"]), task["setting"], task["original_json"]),
                    )
                    if cursor.rowcount != 1:
                        raise ValueError(
                            f"task changed concurrently; activation not applied: {task['setting']}"
                        )
            if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("database quick_check failed after activation")
        print(
            json.dumps(
                {
                    "database": str(args.database.resolve()),
                    "mode": "applied" if args.apply and changed else "unchanged" if args.apply else "dry_run",
                    "changed": changed,
                    "historical_import_validation": "excluded_by_user_scope",
                    "tasks": [
                        {
                            "task": task["setting"],
                            "changed": task["changed"],
                            "version_before": task["original"].get("version"),
                            "version_after": task["activated"].get("version"),
                            "enabled": task["activated"].get("enabled"),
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
