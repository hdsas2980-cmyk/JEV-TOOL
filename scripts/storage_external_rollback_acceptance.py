"""Isolated MSSQL/MySQL migration and reverse-migration acceptance.

The caller creates empty disposable databases and supplies credentials through
environment variables.  This script never prints or stores the password in its
result artifact and always removes its temporary installation roots.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from jev_workspace import data_management as dm
from jev_workspace.core.attendance.storage import AttendanceStore
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.gateway.storage import GatewayStore
from jev_workspace.settings_api import read_config
from jev_workspace.storage_external import connect_external


def _required(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise RuntimeError(f"missing acceptance input: {name}")
    return value


def _environment(engine: str, database: str, password: str) -> list[str]:
    port = "14333" if engine == "mssql" else "3306"
    result = [
        'JEV_HOST="127.0.0.1"',
        'JEV_PORT="0"',
        'JEV_DEPLOYMENT_PROFILE="development"',
        'JEV_DEV_AUTO_LOGIN="true"',
        'JEV_ADMIN_PASSWORD="acceptance-only"',
        'JEV_API_KEY="' + "x" * 40 + '"',
        'JEV_STORAGE_ENGINE="sqlite"',
        f'JEV_STORAGE_TARGET="{engine}"',
        'JEV_STORAGE_HOST="127.0.0.1"',
        f'JEV_STORAGE_PORT="{port}"',
        f'JEV_STORAGE_DATABASE="{database}"',
        'JEV_STORAGE_USERNAME="jev_acceptance"',
        f'JEV_STORAGE_PASSWORD="{password}"',
    ]
    if engine == "mysql":
        result.extend([
            r'JEV_STORAGE_TLS_CA="D:\mysql\JEV-MySQL80\tls\ca.pem"',
            r'JEV_STORAGE_BACKUP_TOOL="D:\mysql\MySQLServer8.0\mysql-8.0.44-winx64\bin\mysqldump.exe"',
        ])
    return result


def _seed(root: Path, engine: str) -> None:
    core = root / "sqlite.db"
    cache = root / "cache.db"
    kingdee = KingdeeStore(core)
    kingdee.put_setting("before", {"engine": engine})
    kingdee.close()
    gateway = GatewayStore(core)
    gateway.save("groups", {"name": "acceptance"})
    attendance = AttendanceStore(cache, job_path=core)
    attendance.upsert_people([{"ding_userid": "u-" + engine, "name": "验收"}])
    attendance.upsert_records([
        {"ding_userid": "u-" + engine, "source_record_id": "r-" + engine}
    ])
    attendance.create_job("job-" + engine, "records", {})
    attendance.close()
    with dm.sqlite_connect(core) as database:
        database.execute(
            "CREATE TABLE IF NOT EXISTS _jev_storage_layout("
            "id INTEGER PRIMARY KEY,version INTEGER NOT NULL)"
        )
        database.execute("INSERT OR REPLACE INTO _jev_storage_layout VALUES(1,1)")


def run() -> dict:
    base = Path(_required("JEV_ROLLBACK_TEST_ROOT"))
    password = _required("JEV_TEST_DB_PASSWORD")
    databases = {
        "mssql": _required("JEV_TEST_MSSQL_DB"),
        "mysql": _required("JEV_TEST_MYSQL_DB"),
    }
    results = {}
    try:
        for engine, database_name in databases.items():
            root = base / engine
            root.mkdir(parents=True)
            (root / "jev.env").write_text(
                "\n".join(_environment(engine, database_name, password)) + "\n",
                encoding="utf-8",
            )
            _seed(root, engine)
            migrated = dm.migrate_to_external(root)
            automatic = dm.BackupScheduler(root, True, 1).run_once()
            if automatic["status"] != "success":
                raise AssertionError("external automatic backup failed")
            automatic_verification = dm.verify_backup(root, automatic["id"])
            if automatic_verification["engine"] != engine:
                raise AssertionError("automatic backup used the inactive storage engine")
            _, saved = read_config(root / "jev.env")
            database = connect_external(saved)
            cursor = database.cursor()
            try:
                cursor.execute(
                    "INSERT INTO kingdee_settings(name,value_json) VALUES (%s,%s)",
                    (
                        "after-" + engine,
                        json.dumps(
                            {"engine": engine, "state": "new"},
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                    ),
                )
                database.commit()
            finally:
                cursor.close()
                database.close()
            rolled = dm.rollback_from_external(root)
            store = KingdeeStore(root / "sqlite.db")
            value = store.setting("after-" + engine)
            store.close()
            if value != {"engine": engine, "state": "new"}:
                raise AssertionError("new external write was not preserved")
            if read_config(root / "jev.env")[1]["JEV_STORAGE_ENGINE"] != "sqlite":
                raise AssertionError("runtime engine was not switched to sqlite")
            manifest = json.loads(
                (root / ".jev-external-rollback.json").read_text("utf-8")
            )
            if rolled["mode"] != "reverse-migration" or not all(
                row["matches_external"] for row in manifest["tables"].values()
            ):
                raise AssertionError("rollback verification did not close")
            results[engine] = {
                "migrated_tables": migrated["tables"],
                "rollback_mode": rolled["mode"],
                "rollback_tables": rolled["tables"],
                "rows": rolled["rows"],
                "automatic_backup_engine": automatic_verification["engine"],
                "automatic_backup_verified": automatic_verification["verified"],
                "external_backup_created": bool(rolled["external_backup"]["id"]),
                "new_external_write_preserved": True,
            }
        return {"format": "jev-external-rollback-acceptance-v1", "engines": results}
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    output = run()
    artifact = Path(_required("JEV_ROLLBACK_ARTIFACT"))
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(output, ensure_ascii=False))
