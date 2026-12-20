"""Synthetic legacy profiles and real temporary SQLite snapshots; no production I/O."""
import base64
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from jev_workspace import data_management, module_settings
from jev_workspace.collection.activity import CollectionBusy, activity
from jev_workspace.collection.legacy import LegacyImport
from jev_workspace.collection.repository import KEY, CollectionConflict
from jev_workspace.collection_store import CollectionStore
from jev_workspace.core.kingdee.source_reader import protect_secret
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.settings_api import MODULE_SPECS, SettingsUpdate


@pytest.fixture
def legacy(tmp_path):
    (tmp_path / "jev.env").write_text("JEV_COLLECTION_ENGINE=sqlite\nJEV_HOST=127.0.0.1\n", encoding="utf-8")
    (tmp_path / ".auth").mkdir()
    (tmp_path / ".auth/identity.json").write_text('{"synthetic_identity":"TEST_ONLY"}', encoding="utf-8")
    store = KingdeeStore(tmp_path / "sqlite.db")
    values = {key: spec["default"] for key, spec in MODULE_SPECS.items()}
    values.update(JEV_DINGTALK_APP_KEY="synthetic-app", JEV_DINGTALK_APP_SECRET="SECRET_TEST_ONLY",
                  JEV_ATTENDANCE_SCHEDULER_ENABLED="true")
    store.put_setting(module_settings.RECORD, {"format": 1, "values": module_settings._encode(values)})
    CollectionStore(tmp_path, {"JEV_COLLECTION_ENGINE": "sqlite"}).initialize()
    try:
        yield LegacyImport(store, tmp_path)
    finally:
        store.close()


def change(legacy, key, value):
    record = legacy.store.setting(module_settings.RECORD)
    record["values"].update(module_settings._encode({key: value}))
    legacy.store.put_setting(module_settings.RECORD, record)


def run(legacy, preview=None, confirm=True):
    preview = preview or legacy.preview()
    return legacy.import_draft(preview["expected_revision"], preview["fingerprint"], confirm)


def test_preview_is_redacted_and_read_only(legacy):
    before = legacy.store.setting(module_settings.RECORD)
    result = legacy.preview()
    assert result["can_import"] and result["legacy_schedule_configured"]
    assert "SECRET_TEST_ONLY" not in str(result) and "synthetic-app" not in str(result)
    assert result["task"]["source"]["window"] == "lookback"
    assert result["target"]["table"] == "DingDingAttendanceRecordTable"
    assert not (legacy.root / "backups").exists()
    assert legacy.store.setting(KEY) is None
    assert legacy.store.setting(module_settings.RECORD) == before


def test_import_is_atomic_unpublished_and_paired_with_real_backup(legacy):
    original_env = (legacy.root / "jev.env").read_bytes()
    original_record = legacy.store.setting(module_settings.RECORD)
    original_identity = (legacy.root / ".auth/identity.json").read_bytes()
    original_rows = (legacy.root / "JEV_SC.db").read_bytes()
    result = run(legacy)
    assert result["revision"] == 1
    assert not result["item"]["published"] and not result["item"]["ownership_transferred"]
    state = legacy.read()
    assert len(state["tasks"]) == len(state["applications"]) == len(state["targets"]) == 1
    task = state["tasks"][result["item"]["task_id"]]
    assert not task["releases"] and task["schedule_enabled"] is False
    assert "SECRET_TEST_ONLY" not in str(state)
    assert (legacy.root / "jev.env").read_bytes() == original_env
    assert (legacy.root / ".auth/identity.json").read_bytes() == original_identity
    assert legacy.store.setting(module_settings.RECORD) == original_record
    assert (legacy.root / "JEV_SC.db").read_bytes() == original_rows
    backup_id = result["item"]["backup"]["id"]
    assert data_management.verify_backup(legacy.root, backup_id)["verified"]
    directory = legacy.root / "backups" / backup_id
    pair = json.loads((directory / "collection-pair.json").read_text("utf-8"))
    encrypted = (directory / pair["configuration_file"]).read_text("ascii")
    assert "SECRET_TEST_ONLY" not in encrypted
    config = json.loads(protect_secret(encrypted, decrypt=True))
    assert base64.b64decode(config["jev.env"]) == original_env
    assert base64.b64decode(config[".auth/identity.json"]) == original_identity
    from contextlib import closing
    with closing(data_management.open_read(directory / "sqlite.db")) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert not legacy.preview()["can_import"]
    with pytest.raises(CollectionConflict, match="已导入"):
        run(legacy)


@pytest.mark.parametrize(("key", "value"), [
    ("JEV_DINGTALK_BASE_URL", "https://invalid.example"),
    ("JEV_DINGTALK_ACCESS_TOKEN", "TEST_TOKEN"),
    ("JEV_DINGTALK_APP_SECRET", ""),
    ("JEV_DINGTALK_APP_KEY", " synthetic-app "),
    ("JEV_DINGTALK_QPS_INTERVAL_SECONDS", "NaN"),
    ("JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS", "604801"),
])
def test_unsupported_legacy_semantics_are_blocked_not_silently_changed(legacy, key, value):
    change(legacy, key, value)
    assert not legacy.preview()["can_import"]
    with pytest.raises(ValueError):
        run(legacy)
    assert legacy.store.setting(KEY) is None
    assert not (legacy.root / "backups").exists()


def test_confirmation_and_stale_preview_precede_backup(legacy):
    preview = legacy.preview()
    with pytest.raises(ValueError, match="确认"):
        run(legacy, preview, confirm=False)
    change(legacy, "JEV_ATTENDANCE_RECORD_LOOKBACK_DAYS", "3")
    with pytest.raises(CollectionConflict, match="重新预览"):
        run(legacy, preview)
    assert not (legacy.root / "backups").exists()


def test_identity_change_invalidates_preview(legacy):
    preview = legacy.preview()
    (legacy.root / ".auth/identity.json").write_text('{}', encoding="utf-8")
    with pytest.raises(CollectionConflict):
        run(legacy, preview)


def test_failed_database_backup_does_not_create_partial_resources(legacy, monkeypatch):
    def fail(*args, **kwargs):
        raise data_management.DataError("SECRET_DRIVER_DETAILS")
    monkeypatch.setattr(data_management, "backup", fail)
    with pytest.raises(ValueError, match="配对备份失败") as error:
        run(legacy)
    assert "SECRET_DRIVER_DETAILS" not in str(error.value)
    assert legacy.store.setting(KEY) is None


def test_failed_backup_verification_prevents_import(legacy, monkeypatch):
    monkeypatch.setattr(data_management, "verify_backup", lambda *a: (_ for _ in ()).throw(ValueError("bad hash")))
    with pytest.raises(ValueError, match="配对备份失败"):
        run(legacy)
    assert legacy.store.setting(KEY) is None


def test_out_of_band_config_change_during_backup_prevents_import(legacy, monkeypatch):
    original = legacy._backup
    def backup(snapshot):
        result = original(snapshot)
        (legacy.root / "jev.env").write_text("JEV_COLLECTION_ENGINE=sqlite\n#changed\n", encoding="utf-8")
        return result
    monkeypatch.setattr(legacy, "_backup", backup)
    with pytest.raises(CollectionConflict, match="备份期间"):
        run(legacy)
    assert legacy.store.setting(KEY) is None


def test_queued_work_and_legacy_settings_are_excluded(legacy):
    with activity.work("legacy"), pytest.raises(CollectionBusy):
        run(legacy)
    record = legacy.store.setting(module_settings.RECORD)
    payload = SettingsUpdate(expected_revision=module_settings.revision(record), values={"JEV_ATTENDANCE_SCHEDULER_ENABLED": "false"})
    with activity.maintenance():
        with pytest.raises(CollectionBusy):
            module_settings.save_modules(legacy.store, payload, config_file=legacy.root / "jev.env")
        with ThreadPoolExecutor(max_workers=1) as pool, pytest.raises(CollectionBusy):
            pool.submit(legacy._commit_maintenance, 0, lambda s: None).result()
    with pytest.raises(CollectionBusy):
        legacy._commit_maintenance(0, lambda s: None)


def test_final_cas_conflict_does_not_leave_half_import(legacy, monkeypatch):
    original = legacy._backup
    def backup(snapshot):
        result = original(snapshot)
        legacy.store.put_setting(KEY, {"schema": 1, "revision": 1, "tasks": {}})
        return result
    monkeypatch.setattr(legacy, "_backup", backup)
    with pytest.raises(CollectionConflict):
        run(legacy)
    assert legacy.read() == {"schema": 1, "revision": 1, "tasks": {}}


def test_configuration_backup_can_be_restored_to_isolated_root(legacy, tmp_path):
    import shutil
    before = legacy.store.setting(module_settings.RECORD)
    result = run(legacy)
    directory = legacy.root / "backups" / result["item"]["backup"]["id"]
    restored = tmp_path / "restore-rehearsal"
    restored.mkdir()
    for name in ("sqlite.db", "JEV_SC.db"):
        shutil.copyfile(directory / name, restored / name)
    pair = json.loads((directory / "collection-pair.json").read_text("utf-8"))
    payload = json.loads(protect_secret((directory / pair["configuration_file"]).read_text("ascii"), decrypt=True))
    (restored / "jev.env").write_bytes(base64.b64decode(payload["jev.env"]))
    (restored / ".auth").mkdir()
    (restored / ".auth/identity.json").write_bytes(base64.b64decode(payload[".auth/identity.json"]))
    store = KingdeeStore(restored / "sqlite.db")
    try:
        assert store.setting(module_settings.RECORD) == before
        assert store.setting(KEY) is None
        assert CollectionStore(restored, {"JEV_COLLECTION_ENGINE": "sqlite"}).status()["ready"]
    finally:
        store.close()


def test_external_backup_still_pairs_local_cache(legacy, monkeypatch):
    # Native backup acquisition is simulated; local SQLite snapshot and verification are real.
    from contextlib import closing
    with closing(data_management.sqlite_connect(legacy.root / "cache.db")) as db:
        db.execute("CREATE TABLE synthetic_cache (value TEXT)")
        db.execute("INSERT INTO synthetic_cache VALUES ('fixture')")
        db.commit()
    directory = legacy.root / "backups/20261201T010000Z-12345678"
    directory.mkdir(parents=True)
    native = directory / "database.sql"
    native.write_text("-- MySQL dump synthetic test only\n", encoding="utf-8")
    (directory / "manifest.json").write_text(json.dumps({"format": "jev-backup-v2-external", "engine": "mysql", "files": [
        {"path": native.name, "bytes": native.stat().st_size, "sha256": data_management.digest(native)}]}), encoding="utf-8")
    monkeypatch.setattr(data_management, "backup", lambda *a, **k: {"id": directory.name})
    result = run(legacy)
    ids = result["item"]["backup"]["database_backups"]
    assert len(ids) == 2
    for identifier in ids:
        assert data_management.verify_backup(legacy.root, identifier)["verified"]
    with closing(data_management.open_read(legacy.root / "backups" / ids[1] / "cache.db")) as db:
        assert db.execute("SELECT value FROM synthetic_cache").fetchone()[0] == "fixture"


def test_legacy_api_requires_admin_and_cookie_csrf(client, admin):
    # admin fixture shares the authenticated client; clear session through logout.
    admin.headers.pop("X-JEV-CSRF")
    body = {"expected_revision": 0, "fingerprint": "0" * 64, "confirm": True}
    assert admin.post("/v1/collection/legacy/import", json=body).status_code == 403
    client.cookies.clear()
    assert client.get("/v1/collection/legacy/preview").status_code == 401
    assert client.post("/v1/collection/legacy/import", json=body).status_code == 401


def test_legacy_api_preview_and_import_return_safe_draft(admin):
    state = admin.app.state
    importer = LegacyImport(state.kingdee_service.store, state.settings.root)
    change(importer, "JEV_DINGTALK_APP_KEY", "TEST_APP_KEY")
    change(importer, "JEV_DINGTALK_APP_SECRET", "TEST_APP_SECRET")
    preview_response = admin.get("/v1/collection/legacy/preview")
    assert preview_response.status_code == 200
    assert "TEST_APP_SECRET" not in preview_response.text
    preview = preview_response.json()
    body = {key: preview[key] for key in ("expected_revision", "fingerprint")}
    assert admin.post("/v1/collection/legacy/import", json=body).status_code == 422
    body["confirm"] = True
    imported = admin.post("/v1/collection/legacy/import", json=body)
    assert imported.status_code == 200, imported.text
    assert imported.json()["item"]["published"] is False
    assert "TEST_APP_SECRET" not in imported.text
    assert admin.post("/v1/collection/legacy/import", json=body).status_code == 409
    assert not admin.get("/v1/collection/legacy/preview").json()["can_import"]


def test_malformed_old_numeric_parameter_is_redacted(legacy):
    record = legacy.store.setting(module_settings.RECORD)
    record["values"]["JEV_DINGTALK_QPS_INTERVAL_SECONDS"] = "PRIVATE_BAD_VALUE"
    legacy.store.put_setting(module_settings.RECORD, record)
    result = legacy.preview()
    assert not result["can_import"]
    assert "PRIVATE_BAD_VALUE" not in str(result)


@pytest.mark.parametrize("key,value,field,expected", [
    ("JEV_DINGTALK_PAGE_SIZE", "25", "page_size", 25),
    ("JEV_DINGTALK_MAX_PAGES", "300", "max_pages", 300),
    ("JEV_DINGTALK_MAX_RETRY", "2", "max_retry", 2),
    ("JEV_DINGTALK_TIMEOUT_SECONDS", "20", "timeout_seconds", 20.0),
    ("JEV_DINGTALK_QPS_INTERVAL_SECONDS", "1", "qps_interval_seconds", 1.0),
    ("JEV_DINGTALK_BACKOFF_BASE_SECONDS", "3", "backoff_base_seconds", 3.0),
    ("JEV_DINGTALK_BACKOFF_MAX_SECONDS", "120", "backoff_max_seconds", 120.0),
])
def test_nondefault_request_policy_imported_without_loss(legacy, key, value, field, expected):
    change(legacy, key, value)
    preview = legacy.preview()
    assert preview["can_import"]
    assert preview["application"]["request_policy"][field] == expected
    run(legacy, preview)
    app = next(iter(legacy.read()["applications"].values()))
    assert app["request_policy"][field] == expected
    assert not next(iter(legacy.read()["tasks"].values()))["releases"]


@pytest.mark.parametrize("key,value", [
    ("JEV_DINGTALK_MAX_PAGES", "10000"), ("JEV_DINGTALK_MAX_RETRY", "20"),
    ("JEV_DINGTALK_TIMEOUT_SECONDS", "300"),
    ("JEV_DINGTALK_BACKOFF_BASE_SECONDS", "100"),
])
def test_out_of_bounds_legacy_policy_never_silently_truncated(legacy, key, value):
    change(legacy, key, value)
    assert not legacy.preview()["can_import"]
    assert legacy.store.setting(KEY) is None
    assert not (legacy.root / "backups").exists()
