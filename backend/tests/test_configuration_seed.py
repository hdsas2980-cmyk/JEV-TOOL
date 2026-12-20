import importlib.util
import json
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest
from test_release_store import bundle

from jev_workspace.releases.controller import ReleaseController
from jev_workspace.releases.seed import snapshot, write_seed
from jev_workspace.releases.store import (
    ReleaseError,
    ReleaseStore,
    atomic_json,
    digest,
    immutable,
)

SPEC = importlib.util.spec_from_file_location("public_database", Path(__file__).parents[1] / "packaging/public_database.py")
PUBLIC = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PUBLIC)


def database(path):
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE kingdee_settings(name TEXT PRIMARY KEY,value_json TEXT)")
        db.execute("CREATE TABLE integration_runs(run_id TEXT)")
        db.execute("INSERT INTO integration_runs VALUES ('PRIVATE-BUSINESS-HISTORY')")
        db.execute("INSERT INTO kingdee_settings VALUES (?,?)", ("source:s1", json.dumps({
            "id": "s1", "host": "10.20.30.40", "username": "privateuser", "password_encrypted": "ENCRYPTED-PRIVATE-CREDENTIAL",
            "database": "PRIVATE_DB", "note": "server:10.20.30.40", "nested": {"app_secret": "PRIVATE-SECRET"}, "nx_token_sync": {"enabled": True, "key_field": "FId", "key_value": "PRIVATE-NX-ROW"}})))
        db.execute("INSERT INTO kingdee_settings VALUES (?,?)", ("integration-config:t1", json.dumps({
            "id": "t1", "version": 3, "enabled": True, "schedule": "every hour", "source_id": "s1",
            "source_database": "PRIVATE_DB", "target_account": "PRIVATE-ACCOUNT",
            "mappings": [{"target": "Model.FName", "expression": {"kind": "field", "value": "Name"}}],
            "_release": {"published": True, "draft": {"password": "PRIVATE-SECRET", "enabled": True}},
            "target_options": {"external_interface_observation": {"business_no": "PRIVATE-BUSINESS-HISTORY"}}})))
        db.execute("INSERT INTO kingdee_settings VALUES (?,?)", ("nx-token-sync-status:s1", json.dumps({"status": "ready", "last_error": "PRIVATE-NX-ERROR"})))
        db.execute("INSERT INTO kingdee_settings VALUES (?,?)", ("collection-workspace-v1", json.dumps({
            "applications": {"a1": {"id": "a1", "app_key": "PRIVATE-APP", "protected_secret": "PRIVATE-SECRET"}},
            "checkpoints": {"edit1": {"editor": {"values": {"name": "unfinished", "user_ids": ["private-person"]}}}}})))


def seeded_bundle(tmp_path, name="r1"):
    root = bundle(tmp_path, name)
    database(root / "sqlite.db")
    write_seed(root)
    build = json.loads((root / "BUILD-IDENTITY.json").read_text())
    build["capabilities"] = ["configuration_seed_v1"]
    atomic_json(root / "BUILD-IDENTITY.json", build)
    sums(root)
    return root


def sums(root):
    atomic_json(root / "SHA256SUMS.json", [{"path": p.relative_to(root).as_posix(), "bytes": p.stat().st_size, "sha256": digest(p)}
        for p in root.rglob("*") if p.is_file() and p.name != "SHA256SUMS.json"])


def test_public_database_preserves_configuration_without_secrets_or_history(tmp_path):
    source = tmp_path / "private.db"
    database(source)
    before = source.read_bytes()
    target = tmp_path / "public.db"
    report = PUBLIC.export_public(source, target)
    assert source.read_bytes() == before
    assert report["configuration_counts"]["collection_checkpoints"] == 1
    raw = target.read_bytes()
    for secret in (b"PRIVATE", b"private-person", b"privateuser", b"10.20.30.40", b"PRIVATE-NX-ROW", b"PRIVATE-NX-ERROR"):
        assert secret not in raw
    with sqlite3.connect(target) as db:
        assert db.execute("SELECT count(*) FROM integration_runs").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM kingdee_settings WHERE name LIKE 'nx-token-sync-status:%'").fetchone()[0] == 0
        nx = json.loads(db.execute("SELECT value_json FROM kingdee_settings WHERE name='source:s1'").fetchone()[0])
        assert nx["nx_token_sync"]["enabled"] is False and nx["nx_token_sync"]["key_value"] == ""
        task = json.loads(db.execute("SELECT value_json FROM kingdee_settings WHERE name='integration-config:t1'").fetchone()[0])
        assert task["mappings"][0]["target"] == "Model.FName"
        assert task["enabled"] is False and task["_release"]["published"] is False
        assert task["source_database"] == "RECONFIGURE"


def test_deleted_connection_recovery_archive_is_private_history_and_not_public(tmp_path):
    source = tmp_path / "private.db"
    database(source)
    archive_name = "integration-deleted-connection:source:old:archive1"
    with sqlite3.connect(source) as db:
        db.execute("INSERT INTO kingdee_settings VALUES (?,?)", (archive_name, json.dumps({
            "deleted_at": "2026-12-10T00:00:00Z",
            "config": {"id": "old", "password_encrypted": "ARCHIVED-CONNECTION-CREDENTIAL"},
        })))
    before = source.read_bytes()
    target = tmp_path / "public.db"
    report = PUBLIC.export_public(source, target)
    raw = target.read_bytes()
    assert source.read_bytes() == before
    for secret in (b"ARCHIVED-CONNECTION-CREDENTIAL", b"archive1"):
        assert secret not in raw
    with sqlite3.connect(target) as db:
        assert db.execute("SELECT count(*) FROM kingdee_settings WHERE name LIKE 'integration-deleted-connection:%'").fetchone()[0] == 0
    assert report["history_rows"] == 0


@pytest.mark.parametrize("name", ["integration-command-release:old-command", "integration-deleted-config:old-task:archive1"])
def test_retired_command_and_deleted_task_records_are_private(tmp_path, name):
    source, target = tmp_path / "private.db", tmp_path / "public.db"
    database(source)
    with sqlite3.connect(source) as db:
        db.execute("INSERT INTO kingdee_settings VALUES (?,?)", (name, json.dumps({"internal_note": "PRIVATE-ARCHIVED-RECORD"})))
    before = source.read_bytes()
    report = PUBLIC.export_public(source, target)
    assert source.read_bytes() == before
    assert b"PRIVATE-ARCHIVED-RECORD" not in target.read_bytes()
    with sqlite3.connect(target) as db:
        assert db.execute("SELECT 1 FROM kingdee_settings WHERE name=?", (name,)).fetchone() is None
    assert report["configuration_counts"]["integration-config"] == 1


def test_export_observes_committed_wal(tmp_path):
    source = tmp_path / "wal.db"
    database(source)
    with sqlite3.connect(source) as active:
        active.execute("PRAGMA journal_mode=WAL")
        active.execute("INSERT INTO kingdee_settings VALUES ('source:s2','{}')")
        active.commit()
        report = PUBLIC.export_public(source, tmp_path / "public.db")
        assert report["configuration_counts"]["source"] == 2
        assert active.execute("SELECT count(*) FROM integration_runs").fetchone()[0] == 1


@pytest.mark.parametrize("kind", ["missing", "invalid", "empty", "unknown_table", "unknown_namespace"])
def test_fail_closed_on_unreviewed_or_empty_database(tmp_path, kind):
    source = tmp_path / "source.db"
    if kind == "invalid": source.write_text("not sqlite")
    if kind in {"empty", "unknown_table", "unknown_namespace"}:
        database(source)
        with sqlite3.connect(source) as db:
            if kind == "empty": db.execute("DELETE FROM kingdee_settings")
            if kind == "unknown_table": db.execute("CREATE TABLE private_new_data(secret TEXT)")
            if kind == "unknown_namespace": db.execute("INSERT INTO kingdee_settings VALUES ('private-new-config','{}')")
    with pytest.raises(ReleaseError): PUBLIC.export_public(source, tmp_path / "public.db")


def test_seed_allowlist_is_exact():
    assert immutable("initial-data/sqlite.db") and immutable("initial-data/manifest.json")
    for name in ("sqlite.db", "initial-data/cache.db", "initial-data/private.json", "frontend/sqlite.db"):
        assert not immutable(name)


def test_first_install_uses_seed_not_hardlink_and_upgrade_preserves_data(tmp_path):
    root = tmp_path / "install/.installation"
    root.mkdir(parents=True)
    atomic_json(root / "installation.json", {"format": "jev-installation-v2"})
    ctl = ReleaseController(root)
    for name in ("r1", "r2"):
        ctl.store.register(seeded_bundle(tmp_path, name), name)
    profile = ctl.create_profile("production", "r1", port=8766)
    data = ctl.data(profile) / "sqlite.db"
    seed = ctl.store.payload("r1") / "initial-data/sqlite.db"
    original = digest(seed)
    with sqlite3.connect(data) as db:
        db.execute("INSERT INTO kingdee_settings VALUES ('source:local','{}')")
    saved = digest(data)
    assert digest(seed) == original and saved != original
    with patch.object(ctl, "require_stopped"), patch.object(ctl, "validate_data_compatibility"):
        ctl.select("production", "r2", profile["revision"])
    assert digest(data) == saved
    with pytest.raises(ReleaseError): ctl.create_profile("production", "r2", port=8766)


def test_test_only_profile_does_not_import_seed(tmp_path):
    ctl = ReleaseController(tmp_path / "store")
    ctl.store.register(seeded_bundle(tmp_path), "r1")
    profile = ctl.create_profile("test", "r1", test_only=True)
    assert not (ctl.data(profile) / "sqlite.db").exists()


@pytest.mark.parametrize("broken", ["missing", "tampered"])
def test_seed_declaration_requires_valid_seed(tmp_path, broken):
    root = seeded_bundle(tmp_path)
    seed = root / "initial-data/sqlite.db"
    if broken == "missing": seed.unlink()
    else: seed.write_bytes(b"corrupt")
    sums(root)
    with pytest.raises((ReleaseError, FileNotFoundError)):
        ReleaseStore(tmp_path / "store").register(root, "r1")


def test_existing_adjacent_database_takes_precedence(tmp_path):
    ctl = ReleaseController(tmp_path / "install/.installation")
    existing = ctl.store.root.parent / "sqlite.db"
    database(existing)
    with sqlite3.connect(existing) as db:
        db.execute("INSERT INTO kingdee_settings VALUES ('source:existing','{}')")
    ctl.store.register(seeded_bundle(tmp_path), "r1")
    with patch("jev_workspace.cli._upgrade_imported_unified_schema"):
        profile = ctl.create_profile("production", "r1", adopt_adjacent_databases=True)
    with sqlite3.connect(ctl.data(profile) / "sqlite.db") as db:
        assert db.execute("SELECT count(*) FROM kingdee_settings WHERE name='source:existing'").fetchone()[0] == 1


def test_snapshot_refuses_overwrite(tmp_path):
    source, target = tmp_path / "s.db", tmp_path / "t.db"
    database(source)
    target.write_bytes(b"existing")
    with pytest.raises(ReleaseError): snapshot(source, target)
    assert target.read_bytes() == b"existing"


def test_public_module_settings_stay_environment_strings(tmp_path):
    source = tmp_path / "private.db"
    database(source)
    with sqlite3.connect(source) as db:
        db.execute("INSERT INTO kingdee_settings VALUES (?,?)", ("workspace-module-settings-v1", json.dumps({
            "format": "jev-module-settings-v1", "values": {"JEV_GATEWAY_ALLOW_WRITES": "true", "JEV_ATTENDANCE_SCHEDULER_ENABLED": "true"}})))
    target = tmp_path / "public.db"
    PUBLIC.export_public(source, target)
    with sqlite3.connect(target) as db:
        value = json.loads(db.execute("SELECT value_json FROM kingdee_settings WHERE name='workspace-module-settings-v1'").fetchone()[0])
    assert value["values"] == {"JEV_GATEWAY_ALLOW_WRITES": "false"}


def test_wal_source_seed_is_standalone_and_first_install_does_not_mutate_payload(tmp_path):
    from contextlib import closing
    root = bundle(tmp_path, "wal-seed")
    database(root / "sqlite.db")
    with closing(sqlite3.connect(root / "sqlite.db")) as source:
        source.execute("PRAGMA journal_mode=WAL")
        source.execute("INSERT INTO kingdee_settings VALUES ('source:s2','{}')")
        source.commit()
        write_seed(root)
        assert source.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    seed = root / "initial-data/sqlite.db"
    with closing(sqlite3.connect(seed)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert db.execute("SELECT count(*) FROM kingdee_settings WHERE name='source:s2'").fetchone()[0] == 1
    build = json.loads((root / "BUILD-IDENTITY.json").read_text())
    build["capabilities"] = ["configuration_seed_v1"]
    atomic_json(root / "BUILD-IDENTITY.json", build)
    sums(root)
    store = tmp_path / "installed/.installation"
    atomic_json(store / "installation.json", {"format": "jev-installation-v2"})
    controller = ReleaseController(store)
    controller.store.register(root, "wal-seed")
    controller.create_profile("production", "wal-seed", 18841)
    assert controller.store.verify("wal-seed")["verified"]
    assert not list(controller.store.payload("wal-seed").rglob("*-wal"))
    assert not list(controller.store.payload("wal-seed").rglob("*-shm"))


def test_public_seed_excludes_reviewed_maintenance_history_but_keeps_latest_task_contract(tmp_path):
    source=tmp_path/'private.db';database(source)
    with sqlite3.connect(source) as db:
        raw=json.loads(db.execute("SELECT value_json FROM kingdee_settings WHERE name='integration-config:t1'").fetchone()[0])
        raw.update(version=19,filters=[{'kind':'comparison','value':'ge','args':[{'kind':'field','value':'IO.ReportStatus'},{'kind':'constant','value':1}]}],joins=[{'left_field':'UnitID','right_field':'UnitID','join_type':'LEFT'}],target_actions=['Save','Submit','Audit'])
        db.execute("UPDATE kingdee_settings SET value_json=? WHERE name='integration-config:t1'",(json.dumps(raw),))
        db.execute("INSERT INTO kingdee_settings VALUES (?,?)",('integration-maintenance:report-status',json.dumps({'backup':'PRIVATE-BACKUP','old_credentials':'PRIVATE-SECRET','results':[{'old':raw}]})))
    PUBLIC.export_public(source,tmp_path/'public.db')
    with sqlite3.connect(tmp_path/'public.db') as db:
        assert db.execute("SELECT count(*) FROM kingdee_settings WHERE name LIKE 'integration-maintenance:%'").fetchone()[0]==0
        actual=json.loads(db.execute("SELECT value_json FROM kingdee_settings WHERE name='integration-config:t1'").fetchone()[0])
        for key in ['version','filters','joins','target_actions','mappings']:assert actual[key]==raw[key]
        assert actual['_release']['published'] is False and actual['enabled'] is False
    assert b'PRIVATE-BACKUP' not in (tmp_path/'public.db').read_bytes()


def test_candidate_delivery_checks_task_contract_exactly_and_reports_paths_without_values(tmp_path):
    import os
    import subprocess
    import sys

    source = tmp_path / "source.db"
    database(source)
    candidate = tmp_path / "candidate.db"
    with sqlite3.connect(source) as src, sqlite3.connect(candidate) as dst:
        src.backup(dst)
    checker = Path(__file__).parents[1] / "packaging" / "check_configuration_delivery.py"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).parents[1] / "src")
    command = [sys.executable, str(checker), "--source", str(source), "--candidate", str(candidate)]
    preserve = [*command, "--preserve-task-configuration"]
    ok = subprocess.run(preserve, check=False, capture_output=True, text=True, env=env)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    with sqlite3.connect(candidate) as db:
        row = db.execute("SELECT value_json FROM kingdee_settings WHERE name='integration-config:t1'").fetchone()
        value = json.loads(row[0])
        value["mappings"][0]["expression"]["value"] = "CHANGED-PRIVATE-VALUE"
        db.execute("UPDATE kingdee_settings SET value_json=? WHERE name='integration-config:t1'", (json.dumps(value),))
    migration = subprocess.run(command, check=False, capture_output=True, text=True, env=env)
    assert migration.returncode == 0, migration.stdout + migration.stderr
    rejected = subprocess.run(preserve, check=False, capture_output=True, text=True, env=env)
    assert rejected.returncode != 0
    assert "integration-config:t1" in rejected.stdout
    assert "$.mappings[0].expression.value" in rejected.stdout
    assert "CHANGED-PRIVATE-VALUE" not in rejected.stdout
    with sqlite3.connect(candidate) as db:
        value["_release"] = {"draft": {"target_options": {"org_routes": [{"epoch": "2026-12"}]}}}
        db.execute("UPDATE kingdee_settings SET value_json=? WHERE name='integration-config:t1'", (json.dumps(value),))
    invalid = subprocess.run(command, check=False, capture_output=True, text=True, env=env)
    assert invalid.returncode != 0 and "Invalid data center binding" in invalid.stderr




