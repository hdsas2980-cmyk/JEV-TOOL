"""Synthetic SQLite -> SQLite, with a separate real SQLite checkpoint store.

Run from backend with PYTHONPATH=src. No connection/profile/path arguments.
"""
import argparse
import hashlib
import json
import platform
import sqlite3
from contextlib import closing
from math import ceil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from threading import Event
from time import perf_counter

from jev_workspace.collection.contracts import TaskDefinition
from jev_workspace.collection.database_job import ProgressStore, collect_database
from jev_workspace.collection.database_source import DatabaseReader, checkpoint_decode
from jev_workspace.collection.record_store import RecordStore
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.db_drivers import sqlite_connect


def fixture(root, count, batch, business_key=True):
    path = root / "source.db"
    with closing(sqlite_connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE Facts(id INTEGER PRIMARY KEY, changed INTEGER NOT NULL, label TEXT NOT NULL);
            CREATE INDEX Tick ON Facts(changed,id);
        """)
        db.executemany("INSERT INTO Facts VALUES (?,?,?)",
                       ((i, 100, f"样本-{i}") for i in range(1, count + 1)))
    reader = DatabaseReader({"name": "synthetic", "engine": "sqlite", "file_path": str(path)}, "")
    task = TaskDefinition.model_validate({
        "name": "isolated", "source": {
            "kind": "database.reader", "connection_ref": "local", "table": "Facts",
            "columns": ["id", "changed", "label"], "key_fields": ["id"], "batch_size": batch,
            "schema_fingerprint": reader.describe(None, "Facts")["fingerprint"],
            "mode": "incremental", "cursor_fields": ["changed", "id"], "acknowledge_polling_limits": True,
        }, "sink": {"connection_ref": "copy", "table": "Mirror", "write_mode": "upsert",
                    "table_schema": {"table": "Mirror", "columns": [
                        {"name": "Id", "source_field": "id", "type": "integer", "unique_key": business_key},
                        {"name": "Changed", "source_field": "changed", "type": "integer"},
                        {"name": "Label", "source_field": "label"},
                    ]}},
    })
    sink = RecordStore(root, {"JEV_COLLECTION_ENGINE": "sqlite"}, task.sink.table_schema)
    sink.initialize()
    return reader, task, sink


def digest(db, table):
    checksum = hashlib.sha256()
    count = 0
    for row in db.execute(f"SELECT id,changed,label FROM {table} ORDER BY id"):
        checksum.update(json.dumps(tuple(row), ensure_ascii=False, separators=(",", ":")).encode() + b"\n")
        count += 1
    return count, checksum.hexdigest()


def trial(count, batch, business_key):
    report = {}
    with TemporaryDirectory(prefix="jev-sync-") as directory:
        root = Path(directory)
        reader, task, sink = fixture(root, count, batch, business_key)
        full = task.model_copy(deep=True)
        full.source.mode, full.source.cursor_fields = "full", []
        changed = count // 10
        with closing(KingdeeStore(root / "sqlite.db", engine="sqlite")) as core:
            progress = ProgressStore(core)
            for stage, spec, inserted, updated, duplicates, after in (
                ("insert", task, count, 0, 0, [100, count]),
                ("idle", task, 0, 0, 0, [100, count]),
                ("update", task, 0, changed, 0, [101, changed * 10]),
                ("replay", full, 0, 0, count, [101, changed * 10]),
            ):
                if stage == "update":
                    with closing(sqlite_connect(root / "source.db")) as db, db:
                        db.execute("UPDATE Facts SET changed=101,label='修订-'||id WHERE id%10=0")
                with reader.connect() as db:
                    expected = digest(db, "Facts")
                start = perf_counter()
                result = collect_database("bench", spec, reader, sink, progress, cancel=Event())
                seconds = perf_counter() - start
                state = progress.read("bench")
                with closing(sink.connect()) as db, reader.connect() as source:
                    if expected[0] != count or digest(db, "Mirror") != expected or digest(source, "Facts") != expected:
                        raise RuntimeError(f"{stage}: key/value digest mismatch")
                rows = inserted + updated + duplicates
                counts = {"collected": rows, "stored": inserted, "updated": updated,
                          "duplicates": duplicates, "pages": ceil(rows / batch)}
                if result != counts or state["scan"] or checkpoint_decode(state["after"]) != after:
                    raise RuntimeError(f"{stage}: invalid counts or progress: {result}")
                report[stage] = result | {"seconds": round(seconds, 6), "after": after, "sha256": expected[1]}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=20000)
    parser.add_argument("--batch", type=int, default=500)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--legacy-key", action="store_true")
    args = parser.parse_args()
    if not (1 <= args.batch <= 1000 and 10 <= args.rows <= min(1_000_000, 9999 * args.batch) and 1 <= args.runs <= 20):
        parser.error("batch 1..1000, rows 10..min(1000000,9999*batch), runs 1..20")
    results = [trial(args.rows, args.batch, not args.legacy_key) for _ in range(args.runs)]
    summary = {}
    for name, sample in results[0].items():
        times = [run[name]["seconds"] for run in results]
        summary[name] = sample | {"seconds": times, "median_rows_s": round(sample["collected"] / median(times))}
    print(json.dumps({"python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
                      "platform": platform.system(), **vars(args), "stages": summary}, indent=2))


if __name__ == "__main__":
    main()
