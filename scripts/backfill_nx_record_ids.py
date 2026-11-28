"""Backfill caller-owned NX RecordID values for existing integration commands.

Dry-run is the default.  Applying changes requires an explicit SQLite backup
path.  The source database is queried read-only only when a task's stable key
is not RecordID.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from jev_workspace.core.integrations.configuration import (
    IntegrationConfig,
    execution_setting,
)
from jev_workspace.core.kingdee.source_reader import SqlServerReader, identifier


def settings(connection: sqlite3.Connection) -> dict[str, dict]:
    return {
        str(row[0]): json.loads(row[1])
        for row in connection.execute("SELECT name,value_json FROM kingdee_settings")
    }


def resolve_record_id(reader: SqlServerReader, source: dict, config: IntegrationConfig, stable_key: str) -> str:
    root = config.source_entities[0]
    if root.key.casefold() == "recordid":
        return stable_key
    sql = (
        f"SELECT TOP (2) {identifier('RecordID')} AS {identifier('record_id')} "
        f"FROM {identifier(root.schema)}.{identifier(root.name)} "
        f"WHERE {identifier(root.key)}=%s"
    )
    with reader.connection(source) as database, database.cursor() as cursor:
        cursor.execute(sql, (stable_key,))
        rows = cursor.fetchall()
    if len(rows) != 1 or rows[0].get("record_id") is None:
        raise ValueError(
            f"{config.id}: stable key {stable_key!r} did not resolve to exactly one RecordID"
        )
    return str(rows[0]["record_id"])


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
    connection.row_factory = sqlite3.Row
    try:
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(kingdee_outbox)")
        }
        stored = settings(connection)
        reader = SqlServerReader()
        rows = connection.execute(
            "SELECT outbox_id,source_system,source_document_id "
            "FROM kingdee_outbox WHERE source_system LIKE 'nx-task:%' "
            + ("AND (source_record_id IS NULL OR source_record_id='') " if "source_record_id" in columns else "")
            + "ORDER BY created_at,rowid"
        ).fetchall()
        updates = []
        errors = []
        for row in rows:
            task_id = str(row["source_system"]).removeprefix("nx-task:")
            raw = execution_setting("integration-config:" + task_id, stored.get("integration-config:" + task_id))
            if raw is None:
                errors.append({"outbox_id": row["outbox_id"], "task_id": task_id, "error": "task_missing"})
                continue
            config = IntegrationConfig.from_dict(raw)
            source = stored.get("source:" + config.source_id)
            if source is None:
                errors.append({"outbox_id": row["outbox_id"], "task_id": task_id, "error": "source_missing"})
                continue
            try:
                record_id = resolve_record_id(reader, source, config, str(row["source_document_id"]))
            except Exception as error:  # noqa: BLE001 - never expose driver/credential diagnostics
                errors.append({
                    "outbox_id": row["outbox_id"],
                    "task_id": task_id,
                    "error": type(error).__name__,
                })
                continue
            updates.append({
                "outbox_id": row["outbox_id"],
                "task_id": task_id,
                "source_document_id": row["source_document_id"],
                "source_record_id": record_id,
            })

        if args.apply:
            if errors:
                raise ValueError("backfill discovery has unresolved rows; no database changes applied")
            backup_database(connection, args.backup.resolve())
            with connection:
                if "source_record_id" not in columns:
                    connection.execute("ALTER TABLE kingdee_outbox ADD COLUMN source_record_id TEXT")
                for item in updates:
                    connection.execute(
                        "UPDATE kingdee_outbox SET source_record_id=? WHERE outbox_id=? "
                        "AND (source_record_id IS NULL OR source_record_id='')",
                        (item["source_record_id"], item["outbox_id"]),
                    )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_kingdee_outbox_task_record "
                    "ON kingdee_outbox(source_system, source_record_id, created_at DESC)"
                )
            if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("database quick_check failed after backfill")

        print(json.dumps({
            "database": str(args.database.resolve()),
            "mode": "applied" if args.apply else "dry_run",
            "updates": updates,
            "errors": errors,
        }, ensure_ascii=False, indent=2))
        return 0 if not errors else 2
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
