import importlib.util
import sqlite3
from contextlib import closing
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "packaging" / "backup_restore_drill.py"


def load_module():
    spec = importlib.util.spec_from_file_location("jev_backup_restore_drill", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_database_summary_detects_logical_changes(tmp_path):
    module = load_module()
    database = tmp_path / "test.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE items(id INTEGER PRIMARY KEY, value TEXT)")
        connection.execute("INSERT INTO items(value) VALUES ('first')")
    before = module.database_summary(database)
    assert before["quick_check"] == "ok"
    assert before["tables"] == {"items": 1}
    with sqlite3.connect(database) as connection:
        connection.execute("INSERT INTO items(value) VALUES ('second')")
    after = module.database_summary(database)
    assert after["tables"] == {"items": 2}
    assert after["logical_sha256"] != before["logical_sha256"]


def test_immutable_database_summary_does_not_create_wal_sidecars(tmp_path):
    module = load_module()
    database = tmp_path / "test.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE items(id INTEGER PRIMARY KEY, value TEXT)")
        connection.execute("INSERT INTO items(value) VALUES ('first')")
        connection.commit()

    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{database}{suffix}")
        if sidecar.exists():
            sidecar.unlink()

    summary = module.database_summary(database, immutable=True)

    assert summary["quick_check"] == "ok"
    assert summary["tables"] == {"items": 1}
    assert not Path(f"{database}-wal").exists()
    assert not Path(f"{database}-shm").exists()


def test_immutable_snapshot_does_not_create_source_sidecars(tmp_path):
    module = load_module()
    database = tmp_path / "source.db"
    snapshot = tmp_path / "snapshot.db"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE items(id INTEGER PRIMARY KEY, value TEXT)")
        connection.execute("INSERT INTO items(value) VALUES ('first')")
        connection.commit()

    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{database}{suffix}")
        if sidecar.exists():
            sidecar.unlink()

    module.create_immutable_snapshot(database, snapshot)

    assert module.database_summary(snapshot) == module.database_summary(database, immutable=True)
    assert not Path(f"{database}-wal").exists()
    assert not Path(f"{database}-shm").exists()
