"""Prepare a relocatable JEV install from a sealed build, without starting any service."""
from __future__ import annotations

import argparse
import json
import re
import shutil
from contextlib import closing
from pathlib import Path

from jev_workspace.db_drivers import sqlite_connect
from jev_workspace.releases.controller import ReleaseController, env_values
from jev_workspace.releases.seed import snapshot, validate_seed
from jev_workspace.releases.store import (
    ReleaseError,
    atomic_json,
    digest,
    no_links,
    read_json,
)

RELEASE_ID = re.compile(r"release-\d{8}-\d{6}\Z")


def bootstrap_values(values, source_db):
    """For a migrated SQLite seed, leave module ownership solely with the live record."""
    from jev_workspace.settings_api import MODULE_SPECS
    from jev_workspace.module_settings import RECORD
    if values.get('JEV_STORAGE_ENGINE', 'sqlite').lower() != 'sqlite':
        return values
    with closing(sqlite_connect(source_db.as_uri() + '?mode=ro', uri=True)) as db:
        columns = {row[1] for row in db.execute('pragma table_info(kingdee_settings)')}
        if not {'name', 'value_json'} <= columns:
            return values
        row = db.execute('select value_json from kingdee_settings where name=?', (RECORD,)).fetchone()
    if not row:
        return values
    record = json.loads(row[0])
    settings = record.get('values')
    if record.get('format') != 1 or not isinstance(settings, dict) or not settings:
        return values
    return {k: v for k, v in values.items() if k not in MODULE_SPECS or (k not in settings and v)}


def prepare(bundle: Path, root: Path, bootstrap: Path, *, public: bool, port: int, production: bool = False):
    bundle, root, bootstrap = map(no_links, (bundle, root, bootstrap))
    release_id = read_json(bundle / "BUILD-IDENTITY.json").get("release_id", "")
    if not isinstance(release_id, str) or not RELEASE_ID.fullmatch(release_id):
        raise ReleaseError("构建身份缺失或不是可交付版本号。")
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ReleaseError("安装组装根已存在内容，禁止覆盖。")
    if root == bundle or root in bundle.parents or bundle in root.parents:
        raise ReleaseError("此阶段须使用独立安装目录。")
    if not bootstrap.is_file() or not 0 < bootstrap.stat().st_size <= 15 * 1024 * 1024:
        raise ReleaseError("根入口必须是独立引导程序，不能使用桌面组件。")
    if digest(bootstrap) == digest(bundle / "Jev.Launcher.exe"):
        raise ReleaseError("根入口与内部桌面相同；拒绝交付。")
    source_db = no_links(bundle / "sqlite.db")
    if not source_db.is_file():
        raise ReleaseError("缺少配置数据库。")
    if public:
        report = read_json(bundle / "PUBLIC-DATABASE.json")
        if (report.get("format") != "jev-public-configuration-v1" or report.get("sha256") != digest(source_db)
                or report.get("history_rows") != 0 or report.get("credential_values") != 0):
            raise ReleaseError("公开配置库及种子未通过脱敏一致性检查。")
        with closing(sqlite_connect(source_db.as_uri() + "?mode=ro", uri=True)) as current, \
                closing(sqlite_connect(validate_seed(bundle).as_uri() + "?mode=ro", uri=True)) as seed:
            if list(current.iterdump()) != list(seed.iterdump()):
                raise ReleaseError("公开初装种子与公开配置数据库不一致。")
    root.mkdir(parents=True, exist_ok=True)
    control = root / ".installation"
    atomic_json(control / "installation.json", {"format": "jev-installation-v2"})
    controller = ReleaseController(control)
    with controller.store.lock():
        registered = controller.store.register(bundle, release_id, prepared_installation=True)
        payload = controller.store.payload(release_id)
        # The transport inventory describes the immutable program, never writable data.
        atomic_json(payload / "SHA256SUMS.json", registered["manifest"]["files"])
        source_env = no_links(bundle / "jev.env")
        values = env_values(source_env) if source_env.is_file() else {}
        # A runnable candidate is an installation, not an isolated QA profile.
        # Its env decides the initial deployment mode; gateway writes are independent.
        profile = controller.create_profile("production", release_id, port, test_only=False, seed_configuration=False)
        data = root / "data"
        if source_env.is_file():
            values = bootstrap_values(values, source_db)
            # Only the sealed candidate template opts into LAN listening. Public
            # auto-start and development installs stay local; never rewrite upgrades.
            local = public or values.get("JEV_DEPLOYMENT_PROFILE") != "production"
            host = "127.0.0.1" if local else values.get("JEV_HOST", "127.0.0.1")
            controller.validate_address(host, port, local)
            profile["host"] = values["JEV_HOST"] = host
            values["JEV_PORT"] = str(port)
            (data / "jev.env").write_text("# JEV 本机运行配置\n" + "".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
            profile["config_hash"] = digest(data / "jev.env")
            controller.save(profile)
            controller.validate_config(profile)
        if public:
            # Copy the audited export verbatim; do not redistribute cache or history.
            shutil.copyfile(source_db, data / "sqlite.db")
        else:
            for name in ("sqlite.db", "cache.db", "JEV_SC.db"):
                source = no_links(bundle / name)
                if source.is_file():
                    if name == "sqlite.db":
                        snapshot(source, data / name)
                    else:
                        with closing(sqlite_connect(source.as_uri() + "?mode=ro", uri=True)) as src, \
                                closing(sqlite_connect(data / name)) as dest:
                            src.backup(dest)
                            if dest.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                                raise ReleaseError(f"{name} 完整性检查失败。")
        # Do not ship setup journals containing build paths (fresh installation may create its own).
        (control / "operations.jsonl").unlink(missing_ok=True)
    (control / ".catalog.lock").unlink(missing_ok=True)
    atomic_json(control / "prepared.json", {"format": "jev-prepared-install-v1", "release_id": release_id,
                                            "scope": "public" if public else "candidate"})
    temporary_entry = root / "Jev.Launcher.exe.new"
    shutil.copyfile(bootstrap, temporary_entry)
    temporary_entry.rename(root / "Jev.Launcher.exe")
    return root


def main():
    parser = argparse.ArgumentParser()
    for name in ("bundle", "root", "bootstrap"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    parser.add_argument("--public", action="store_true")
    parser.add_argument("--production", action="store_true")
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()
    root = prepare(args.bundle, args.root, args.bootstrap, public=args.public, production=args.production, port=args.port)
    # Identity belongs to the destination Windows account, not the build host.
    if (root / 'data' / '.auth').exists():
        raise ReleaseError('可迁移安装包中不能包含本机身份目录。')
    print(json.dumps({"root": str(root), "layout": "jev-installation-v2"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
