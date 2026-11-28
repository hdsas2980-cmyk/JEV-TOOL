"""Verify candidate contents and latest runtime data without mutating either."""
import argparse
import hashlib
import json
import sqlite3
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source, bundle = args.source.resolve(), args.bundle.resolve()
    report = {"bundle": str(bundle), "source": str(source), "databases": {}}
    for name in ("sqlite.db", "cache.db"):
        with sqlite3.connect((source / name).as_uri() + "?mode=ro", uri=True) as left, sqlite3.connect((bundle / name).as_uri() + "?mode=ro", uri=True) as right:
            assert left.execute("PRAGMA integrity_check").fetchone()[0] == right.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            query = "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            tables = [row[0] for row in left.execute(query)]
            assert tables == [row[0] for row in right.execute(query)]
            counts = {}
            for table in tables:
                sql = 'SELECT * FROM "' + table + '"'
                a = sorted(left.execute(sql).fetchall(), key=repr)
                b = sorted(right.execute(sql).fetchall(), key=repr)
                assert a == b, (name, table)
                counts[table] = len(a)
            report["databases"][name] = {"integrity": "ok", "all_tables_equal": True, "row_counts": counts}
            if name == "sqlite.db":
                tasks = [json.loads(row[0]) for row in right.execute("SELECT value_json FROM kingdee_settings WHERE name LIKE 'integration-config:%' ORDER BY name")]
                report["tasks"] = [{"id": t["id"], "version": t["version"], "enabled": t["enabled"],
                                    "revision": t.get("_release", {}).get("revision"),
                                    "has_draft": t.get("_release", {}).get("draft") is not None} for t in tasks]
                assert len(tasks) == 12
                assert right.execute("SELECT COUNT(*) FROM kingdee_outbox WHERE outbox_id LIKE 'qa-recovery-%'").fetchone()[0] == 0
                assert right.execute("SELECT COUNT(*) FROM kingdee_settings WHERE name LIKE 'integration-command-release:%'").fetchone()[0] == 0
    files = json.loads((bundle / "SHA256SUMS.json").read_text(encoding="utf-8"))
    for item in files:
        data = (bundle / item["path"]).read_bytes()
        assert len(data) == item["bytes"] and hashlib.sha256(data).hexdigest() == item["sha256"], item["path"]
    identity = json.loads((bundle / "BUILD-IDENTITY.json").read_text(encoding="utf-8"))
    report.update(hashes_verified=len(files), source_hash=identity["source"]["source_hash"], release_id=identity["release_id"],
                  task_configuration_preserved=json.loads((bundle / "DELIVERY-STATE.json").read_text(encoding="utf-8"))["task_configuration_preserved"])
    report["launch_files_present"] = all((bundle / name).is_file() for name in ("Runtime/jev-runtime.exe", "Jev.Launcher.exe", "GUI/Jev.Launcher.dll"))
    report["single_user_entry"] = not any((bundle / name).exists() for name in ("jev-workspace.exe", "JEV.vbs", "GUI/Jev.Launcher.exe"))
    assert report["launch_files_present"] and report["task_configuration_preserved"]
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"release_id": report["release_id"], "hashes_verified": len(files), "tasks_preserved": len(report["tasks"]),
                      "all_tables_equal": True, "launch_files_present": True}, ensure_ascii=False))


if __name__ == "__main__":
    main()
