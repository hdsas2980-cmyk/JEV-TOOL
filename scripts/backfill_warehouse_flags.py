"""Explicit, backup-first warehouse switch upgrade. No source/target writes.

Run only on a stopped candidate. Dry-run is the default. QueryBusinessInfo is
read-only; all catalog values must match the saved account. Existing mappings,
filters, actions and enabled states are preserved. Applying requires an exact
expected task version and stores a verified full SQLite backup first.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from jev_workspace.core.integrations.targets import TargetProfiles
from jev_workspace.core.integrations.warehouse_flags import (
    WAREHOUSE_TASK_SETTING,
    upgrade_warehouse_flags,
)
from jev_workspace.core.persistence import json_dumps
from jev_workspace.runtime import service_guard
from jev_workspace.target_catalog import refresh_target_catalog


class ReadStore:
    def __init__(self, connection):
        self.connection = connection

    def setting(self, name):
        row = self.connection.execute(
            "SELECT value_json FROM kingdee_settings WHERE name=?", (name,)
        ).fetchone()
        return json.loads(row[0]) if row else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--expected-version", type=int, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()
    if args.apply and not args.backup:
        parser.error("--apply requires --backup")
    database = args.database.resolve(strict=True)
    guard = service_guard(database.parent) if args.apply else None
    if guard is not None and not guard.acquire():
        raise ValueError("Candidate is running; stop it before upgrading")
    connection = None
    try:
        connection = sqlite3.connect(database.as_uri() + ("?mode=rw" if args.apply else "?mode=ro"), uri=True)
        if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Source database integrity check failed")
        raw = connection.execute("SELECT value_json FROM kingdee_settings WHERE name=?", (WAREHOUSE_TASK_SETTING,)).fetchone()
        if not raw:
            raise ValueError("Warehouse task not found")
        original = json.loads(raw[0])
        if original["version"] != args.expected_version:
            raise ValueError("Task changed; reload latest version before applying")
        catalog = refresh_target_catalog(TargetProfiles(ReadStore(connection)), original)
        upgraded = upgrade_warehouse_flags(original, catalog)
        changed = upgraded != original
        if args.apply and changed:
            backup = args.backup.resolve()
            if backup.exists() or backup == database:
                raise ValueError("Backup must be a new, distinct path")
            backup.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(backup) as target:
                connection.backup(target)
                if target.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("Backup integrity check failed")
            with connection:
                result = connection.execute("UPDATE kingdee_settings SET value_json=? WHERE name=? AND value_json=?", (json_dumps(upgraded), WAREHOUSE_TASK_SETTING, raw[0]))
                if result.rowcount != 1:
                    raise ValueError("Concurrent task change; upgrade not applied")
            if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Updated database integrity check failed")
        print(json.dumps({"mode": "applied" if args.apply and changed else "dry_run" if not args.apply else "unchanged", "changed": changed, "task_id": original["id"], "version_before": original["version"], "version_after": upgraded["version"], "enabled": upgraded.get("enabled"), "added_fields": upgraded.get("target_options", {}).get("warehouse_flags_contract", {}).get("added_fields", []), "target_written": False}, ensure_ascii=False, indent=2))
    finally:
        if connection is not None:
            connection.close()
        if guard is not None:
            guard.release()


if __name__ == "__main__":
    main()
