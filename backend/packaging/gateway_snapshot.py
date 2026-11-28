"""Snapshot only explicitly selected gateway metadata; never copy sandbox files."""
from __future__ import annotations
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from jev_workspace.cli import import_database


def snapshot_gateway(source: Path, destination: Path):
    # The same online SQLite backup primitive as task/attendance snapshots.
    import_database(source, destination)
    try:
        with closing(sqlite3.connect(destination)) as db:
            rows = db.execute("SELECT kind,payload FROM gateway_objects ORDER BY kind,id").fetchall()
            if any(kind == "sources" and json.loads(payload).get("driver") == "sqlite" for kind, payload in rows):
                raise ValueError("拒绝将开发SQLite数据源带入升级候选；请明确使用正式网关配置库。")
            counts = {kind: sum(1 for k, _ in rows if k == kind) for kind in {k for k, _ in rows}}
            log_count = db.execute("SELECT COUNT(*) FROM gateway_logs").fetchone()[0]
        return {"preserved": True, "objects": counts, "audit_records": log_count,
                "sandbox_copied": False, "credential_rotation": False, "dpapi_context": "same_windows_user_and_machine"}
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--destination', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(snapshot_gateway(args.source.resolve(), args.destination.resolve()), ensure_ascii=False))
