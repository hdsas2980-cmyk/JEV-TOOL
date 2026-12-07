"""Immutable configuration seed: first installation only, never an upgrade merge."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from ..db_drivers import sqlite_connect
from .store import ReleaseError, atomic_json, digest, no_links, read_json


def check_database(path):
    path = no_links(path)
    if not path.is_file():
        raise ReleaseError("缺少配置 sqlite.db；禁止以空库替代。")
    try:
        with closing(sqlite_connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ReleaseError("配置数据库完整性检查失败。")
            count = db.execute("SELECT count(*) FROM kingdee_settings").fetchone()[0]
            if count < 1:
                raise ReleaseError("配置数据库为空；禁止发布空配置。")
            return count
    except sqlite3.Error as exc:
        raise ReleaseError("配置数据库无效或缺少配置结构。") from exc


def snapshot(source, destination):
    check_database(source)
    destination = no_links(destination)
    if destination.exists():
        raise ReleaseError("数据库目标已存在；禁止覆盖。")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite_connect(Path(source).resolve().as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite_connect(destination)) as dst:
            src.backup(dst)
    check_database(destination)


def write_seed(bundle):
    bundle = Path(bundle)
    target = bundle / "initial-data/sqlite.db"
    snapshot(bundle / "sqlite.db", target)
    with closing(sqlite_connect(target)) as db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
            raise ReleaseError("初装配置库未能固化；禁止发布依赖WAL的种子。")
    atomic_json(target.parent / "manifest.json", {
        "format": "jev-configuration-seed-v1", "sha256": digest(target),
        "settings_count": check_database(target), "policy": "first_install_only"})


def validate_seed(bundle):
    bundle = Path(bundle)
    meta = read_json(bundle / "initial-data/manifest.json", 65536)
    source = bundle / "initial-data/sqlite.db"
    if (meta.get("format") != "jev-configuration-seed-v1"
            or meta.get("policy") != "first_install_only"
            or digest(source) != meta.get("sha256")
            or check_database(source) != meta.get("settings_count")):
        raise ReleaseError("初装配置库校验失败，禁止静默生成空库。")
    return source


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    write_seed(parser.parse_args().bundle)
