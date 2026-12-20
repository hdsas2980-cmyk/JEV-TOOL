"""Desktop data management: a copied external root is never a migration source."""

import hashlib
import json
from unittest.mock import Mock

import pytest

from jev_workspace import data_management as dm
from jev_workspace import mssql_core_migration as prep
from jev_workspace import storage_external as sql
from jev_workspace.desktop_control import dispatch
from jev_workspace.settings_api import read_config


def active(root, engine="mssql"):
    env = root / "jev.env"
    env.write_text(
        f"JEV_STORAGE_ENGINE={engine}\nJEV_STORAGE_TARGET={engine}\n"
        "JEV_STORAGE_DATABASE=JEV\nJEV_STORAGE_HOST=127.0.0.1\n"
        "JEV_STORAGE_USERNAME=test\nJEV_STORAGE_PASSWORD=hidden-fixture\n",
        encoding="utf8",
    )
    identity = (
        ["server", "JEV", 7, "created", 84]
        if engine == "mssql"
        else ["instance", "JEV", "8.0", 90]
    )
    record = {
        "format": "jev-external-migration-v1",
        "engine": engine,
        "database": "JEV",
        "database_identity": identity,
        "tables": {
            name: {"rows": 0, "digest": "a" * 64, "matches": True}
            for name in dm.CURRENT_CREATE_ORDER
        },
    }
    path = root / ".jev-external-migration.json"
    path.write_text(json.dumps(record), encoding="utf8")
    return env, path, record


def forbidden(*args, **kwargs):
    pytest.fail("unexpected database or migration operation")


@pytest.mark.parametrize("engine", ["mssql", "mysql"])
def test_external_status_and_forward_actions_never_touch_local_copy_or_network(
    tmp_path, monkeypatch, engine
):
    env, _, _ = active(tmp_path, engine)
    before = env.read_bytes()
    (tmp_path / "sqlite.db").write_bytes(b"damaged local copy")
    for fn in ("open_read", "_backup", "migrate"):
        monkeypatch.setattr(dm, fn, forbidden)
    monkeypatch.setattr(sql, "connect_external", forbidden)
    monkeypatch.setattr(prep, "probe", forbidden)
    monkeypatch.setattr(prep, "check_collection", forbidden)
    status = dispatch(tmp_path, "data-status")
    assert (
        status["external_rollback_available"]
        and not status["external_switch_available"]
    )
    assert (
        not status["portability"]["external_switch_available"]
        and not status["core_import_available"]
    )
    report = dispatch(tmp_path, "data-preflight")
    assert not report["ready_for_external_migration"] and "无需" in report["message"]
    assert "专用核心库" not in str(report)
    assert dispatch(tmp_path, "data-migrate")["blocked"]
    request = {"expected_revision": hashlib.sha256(before).hexdigest(), "confirm": True}
    assert dispatch(tmp_path, "data-external-migrate", request)["blocked"]
    request["existing_identity"] = ["fixture", "JEV", 5, "created", "collation"]
    assert dispatch(tmp_path, "data-external-migrate", request)["blocked"]
    assert before == env.read_bytes()


@pytest.mark.parametrize(
    "fault",
    [
        "absent",
        "broken",
        "wrong-root",
        "database",
        "engine",
        "identity",
        "tables",
        "fingerprint",
        "negative",
        "false-match",
    ],
)
def test_invalid_record_no_rollback_or_live_probe(tmp_path, monkeypatch, fault):
    env, path, record = active(tmp_path)
    before = env.read_bytes()
    row = next(iter(record["tables"].values()))
    if fault == "absent":
        path.unlink()
    elif fault == "broken":
        path.write_bytes(b"{")
    else:
        if fault == "wrong-root":
            record = []
        if fault == "database":
            record["database"] = "wrong"
        if fault == "engine":
            record["engine"] = "mysql"
        if fault == "identity":
            record.pop("database_identity")
        if fault == "tables":
            record["tables"].popitem()
        if fault == "fingerprint":
            row["digest"] = "wrong"
        if fault == "negative":
            row["rows"] = -1
        if fault == "false-match":
            row["matches"] = False
        path.write_text(json.dumps(record), encoding="utf8")
    monkeypatch.setattr(sql, "connect_external", forbidden)
    monkeypatch.setattr(dm, "_external_backup", forbidden)
    status = dispatch(tmp_path, "data-status")
    assert not status["external_rollback_available"] and status["rollback_issue"]
    assert dispatch(tmp_path, "data-external-rollback")["blocked"]
    assert not dispatch(tmp_path, "data-test")["connected"]
    assert env.read_bytes() == before


@pytest.mark.parametrize("engine", ["mssql", "mysql"])
def test_active_test_and_save_check_identity_but_backup_policy_is_independent(
    tmp_path, monkeypatch, engine
):
    env, _, record = active(tmp_path, engine)
    before = env.read_bytes()
    db = Mock()
    monkeypatch.setattr(sql, "connect_external", lambda cfg: db)
    monkeypatch.setattr(
        sql, "verify_target_schema", lambda *args: {"contract_ok": True}
    )
    monkeypatch.setattr(prep, "_existing_core", lambda db: {"usable": True})
    monkeypatch.setattr(sql, "core_identity", lambda *args: ["other"])
    payload = {
        "expected_revision": hashlib.sha256(before).hexdigest(),
        "values": {"JEV_STORAGE_PASSWORD": "new-fixture"},
    }
    result = dispatch(tmp_path, "data-test", payload)
    assert not result["connected"] and "身份" in result["message"]
    denied = dispatch(tmp_path, "save-settings", payload)
    assert (
        denied["blocked"]
        and "fixture" not in str(denied)
        and env.read_bytes() == before
    )
    assert db.close.call_count == 2
    monkeypatch.setattr(sql, "core_identity", lambda *args: record["database_identity"])
    assert (
        dispatch(tmp_path, "data-test", payload)["contract_ok"]
        and env.read_bytes() == before
    )
    saved = dispatch(tmp_path, "save-settings", payload)
    assert (
        "new-fixture" not in str(saved)
        and read_config(env)[1]["JEV_STORAGE_PASSWORD"] == "new-fixture"
    )
    monkeypatch.setattr(sql, "connect_external", forbidden)
    edit = {
        "expected_revision": saved["revision"],
        "values": {"JEV_STORAGE_TARGET": "sqlite"},
    }
    assert dispatch(tmp_path, "save-settings", edit)["blocked"]
    edit["values"] = {"JEV_BACKUP_ENABLED": "true"}
    assert dispatch(tmp_path, "save-settings", edit)["updated_keys"] == [
        "JEV_BACKUP_ENABLED"
    ]


@pytest.mark.parametrize("code", [18456, 916, 20009])
def test_active_driver_errors_never_fall_back_or_leak(tmp_path, monkeypatch, code):
    active(tmp_path)
    fail = Mock(side_effect=OSError(code, "hidden-fixture"))
    monkeypatch.setattr(sql, "connect_external", fail)
    result = dispatch(tmp_path, "data-test")
    assert (
        not result["connected"]
        and "[SQL-" in result["message"]
        and "fixture" not in str(result)
    )
    assert (
        fail.call_count == 1 and fail.call_args.args[0]["JEV_STORAGE_DATABASE"] == "JEV"
    )


@pytest.mark.parametrize(
    "payload", [b"null", b"[]", b"{", b'{"format":"jev-backup-v1","files":[{}]}']
)
def test_corrupt_backup_reports_failure_without_disabling_management(tmp_path, payload):
    active(tmp_path)
    bid = "20261220T020000Z-a1234567"
    folder = tmp_path / "backups" / bid
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_bytes(payload)
    status = dispatch(tmp_path, "data-status")
    assert status["backups"][0]["id"] == bid
    result = dispatch(tmp_path, "data-verify", {"id": bid})
    assert result["blocked"] and "备份" in result["message"]


def test_corrupt_local_source_never_probes_target(tmp_path, monkeypatch):
    (tmp_path / "jev.env").write_text("JEV_STORAGE_TARGET=mssql\n", encoding="utf8")
    (tmp_path / "sqlite.db").write_bytes(b"broken sqlite")
    monkeypatch.setattr(sql, "connect_external", forbidden)
    assert dispatch(tmp_path, "data-status")["layout"] == "unreadable"
    result = dispatch(tmp_path, "data-preflight")
    assert (
        not result["ready_for_external_migration"]
        and "无法读取" in result["blockers"][0]["message"]
    )


@pytest.mark.parametrize("occupied", [False, True])
def test_mysql_preflight_never_returns_ready_on_failure_or_occupied(
    tmp_path, monkeypatch, occupied
):
    dm.migrate(tmp_path)
    env, _, _ = active(tmp_path, "mysql")
    env.write_text(env.read_text().replace("ENGINE=mysql", "ENGINE=sqlite"))
    db = Mock()
    monkeypatch.setattr(
        sql,
        "connect_external",
        Mock(
            return_value=db, side_effect=None if occupied else OSError("private-error")
        ),
    )
    monkeypatch.setattr(sql, "target_tables", lambda *a: {"existing"})
    report = dispatch(tmp_path, "data-preflight")
    assert not report["ready_for_external_migration"] and "private-error" not in str(
        report
    )
    if occupied:
        db.close.assert_called_once()


@pytest.mark.parametrize("fault", ["none", "missing", "core", "cache", "new"])
def test_local_connection_checks_files_without_initializing(tmp_path, fault):
    (tmp_path / "jev.env").write_text("JEV_STORAGE_TARGET=sqlite\n", encoding="utf8")
    if fault != "new":
        dm.migrate(tmp_path)
    if fault == "missing":
        (tmp_path / "cache.db").unlink()
    if fault in {"core", "cache"}:
        (tmp_path / ("sqlite.db" if fault == "core" else "cache.db")).write_bytes(
            b"corrupt"
        )
    before = {p.name: dm.digest(p) for p in tmp_path.glob("*.db")}
    result = dispatch(tmp_path, "data-test")
    assert result["connected"] is (fault == "none"), result
    if fault in {"missing", "cache"}:
        assert "cache.db" in result["message"]
    assert before == {p.name: dm.digest(p) for p in tmp_path.glob("*.db")}


def test_schedule_only_counts_complete_runs_of_active_core(tmp_path, monkeypatch):
    (tmp_path / "jev.env").write_text("JEV_STORAGE_TARGET=sqlite\n", encoding="utf8")
    dm.migrate(tmp_path)
    worker = dm.BackupScheduler(tmp_path, True)
    assert worker.run_once()["status"] == "success"
    previous = worker._last_automatic_backup()
    assert previous > 0
    dm.backup(tmp_path)
    assert worker._last_automatic_backup() == previous
    active(tmp_path, "mysql")
    assert worker._last_automatic_backup() == 0
    current = {"id": "current", "reason": "automatic", "engine": "mysql", "database": "JEV",
               "created_at": "2099-01-01T00:00:00Z"}
    monkeypatch.setattr(dm, "backup_history", lambda root, **kwargs: [current])
    monkeypatch.setattr(dm, "_backup_state", lambda root: {"id": "current", "status": "success"})
    assert worker._last_automatic_backup() > 0
    for change in ({"collection": True}, {"database": "different"}, {"reason": "manual"},
                   {"engine": "mssql"}, {"created_at": "2000-01-01T00:00:00Z"}):
        monkeypatch.setattr(dm, "backup_history", lambda root, change=change, **kwargs: [current | change])
        assert worker._last_automatic_backup() == 0


def test_invalid_explicit_mysql_backup_tool_never_uses_another_copy(tmp_path, monkeypatch):
    env, _, _ = active(tmp_path, "mysql")
    with env.open("a", encoding="utf8") as stream:
        stream.write("JEV_STORAGE_BACKUP_TOOL=missing/mysqldump.exe\n")
    monkeypatch.setattr(dm.shutil, "which", Mock(side_effect=AssertionError("unexpected fallback")))
    result = dispatch(tmp_path, "data-backup")
    assert result["blocked"] and "mysqldump.exe" in result["message"]
    assert not list((tmp_path / "backups").iterdir())
    state = dm.BackupScheduler(tmp_path, True).run_once()
    assert state["status"] == "failed" and "mysqldump.exe" in state["message"]
    assert "hidden-fixture" not in str(state)


def test_backup_history_uses_record_not_active_engine(tmp_path):
    (tmp_path / "jev.env").write_text("JEV_STORAGE_TARGET=sqlite\n", encoding="utf8")
    dm.migrate(tmp_path)
    original = dispatch(tmp_path, "data-backup")["id"]
    active(tmp_path)
    folder = tmp_path / "backups" / "20261220T020000Z-a1234567"
    folder.mkdir()
    item = {
        "format": "jev-backup-v2-external",
        "engine": "mssql",
        "created_at": "2026-12-20T02:00:00Z",
        "reason": "manual-collection",
        "files": [{"path": "database.bak", "bytes": 15}],
    }
    path = folder / "manifest.json"
    path.write_text(json.dumps(item), encoding="utf8")
    report = dispatch(tmp_path, "data-status")
    assert "当前 SQL Server" in report["backup_issue"]
    rows = {row["id"]: row for row in report["backups"]}
    assert rows[original]["engine"] == "sqlite" and not rows[original]["collection"]
    assert rows[folder.name]["engine"] == "mssql" and rows[folder.name]["collection"]
    item.update(reason="manual", database="JEV")
    path.write_text(json.dumps(item), encoding="utf8")
    assert not dispatch(tmp_path, "data-status")["backup_issue"]
    item["created_at"] = "bad time"
    path.write_text(json.dumps(item), encoding="utf8")
    rows = {row["id"]: row for row in dm.backup_history(tmp_path)}
    assert "created_at" not in rows[folder.name] and rows[original]["created_at"]


def test_sql_backup_login_failure_keeps_diagnostic_without_password(
    tmp_path, monkeypatch
):
    active(tmp_path)
    monkeypatch.setattr(
        sql, "connect_external", Mock(side_effect=RuntimeError(18456, "private-value"))
    )
    result = dispatch(tmp_path, "data-backup")
    assert (
        result["blocked"]
        and "SQL-LOGIN" in result["message"]
        and "private-value" not in str(result)
    )
    assert not list((tmp_path / "backups").iterdir())


def test_mysql_migration_verifies_local_backup_before_any_target_connection(
    tmp_path, monkeypatch
):
    dm.migrate(tmp_path)
    env, _, _ = active(tmp_path, "mysql")
    env.write_text(env.read_text().replace("ENGINE=mysql", "ENGINE=sqlite"))
    before = env.read_bytes()
    monkeypatch.setattr(sql, "connect_external", forbidden)
    monkeypatch.setattr(
        dm, "verify_backup", Mock(side_effect=dm.DataError("备份文件指纹不符。"))
    )
    result = dispatch(
        tmp_path,
        "data-external-migrate",
        {
            "expected_revision": hashlib.sha256(before).hexdigest(),
            "confirm": True,
        },
    )
    assert result["blocked"] and "指纹" in result["message"]
    assert env.read_bytes() == before
