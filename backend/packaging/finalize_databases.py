"""Checkpoint closed candidate databases using SQLite itself; never unlink WAL data."""
from contextlib import closing
from pathlib import Path
import argparse
import sqlite3


def finalize(root):
    root = Path(root).resolve(strict=True)
    result = []
    for path in sorted(root.rglob("*")):
        if path.suffix not in {".db", ".sqlite3"} or not path.is_file():
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError("Database leaves the candidate boundary")
        with closing(sqlite3.connect(path, timeout=2)) as db:
            checkpoint = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if checkpoint[0]:
                raise ValueError("Database still in use; refusing delivery")
            if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
                raise ValueError("Cannot finalize delivery journal")
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("Database integrity failed")
        if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm")):
            raise ValueError("Database runtime sidecars remain")
        result.append(str(path.relative_to(root)))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    print(finalize(parser.parse_args().bundle))
