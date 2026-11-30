import hashlib
import os
import sqlite3
import subprocess
import sys
import time

import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient

from jev_workspace.app import create_app
from jev_workspace.cli import import_database
from jev_workspace.config import Settings
from jev_workspace.runtime import service_guard
from jev_workspace.security import COOKIE_NAME


def test_factory_has_no_side_effects(tmp_path):
    create_app(Settings(root=tmp_path))
    assert list(tmp_path.iterdir()) == []
    assert "jev_workspace.core.app.main" not in sys.modules


def test_management_requires_login_and_key_exchange_is_retired(client):
    assert client.get("/v1/workspace/status").json()["ready"]
    assert client.get("/v1/workspace/session").json()=={"authenticated":False}
    assert client.get("/v1/integration/tasks",headers={"JEV-API-KEY":"retired"}).status_code==401
    assert client.post("/v1/auth/tokens").status_code==410
    token=client.post("/v1/auth/login",json={"username":"admin","password":PASSWORD}).json()["access_token"]
    assert client.get("/v1/integration/tasks",headers={"Authorization":"Bearer "+token}).status_code==200
    clock=client.get("/v1/auth/token-clock",headers={"Authorization":"Bearer "+token})
    assert clock.status_code==200 and clock.json()["ttl_seconds"]==1800
    assert token not in clock.text


def test_cookie_csrf_and_logout(admin):
    session = admin.get("/v1/workspace/session").json()
    assert session["authenticated"] and session["csrf_token"]
    assert admin.post("/v1/workspace/logout", headers={"X-JEV-CSRF": ""}).status_code == 403
    assert admin.post("/v1/workspace/logout", headers={"Origin": "http://evil.invalid"}).status_code == 403
    assert admin.post("/v1/workspace/logout").status_code == 200
    assert admin.get("/v1/integration/tasks").status_code == 401


def test_login_cookie_flags_and_safe_validation(client):
    secret = "must-not-be-in-error"
    bad = client.post("/v1/workspace/login", json={"username": "admin", "password": {"secret": secret}})
    assert bad.status_code == 422 and secret not in bad.text
    assert client.post("/v1/workspace/login", json={"username": "admin", "password": PASSWORD}, headers={"Origin": "http://evil.invalid"}).status_code == 403
    r = client.post("/v1/workspace/login", json={"username": "admin", "password": PASSWORD})
    flags = r.headers["set-cookie"]
    assert "HttpOnly" in flags and "SameSite=strict" in flags and "Max-Age=1800" in flags
    assert admin_cookie(r) != r.json()["csrf_token"]


def admin_cookie(response):
    return response.cookies.get(COOKIE_NAME)


def test_login_rate_limit(client):
    for _ in range(5):
        assert client.post("/v1/workspace/login", json={"username": "admin", "password": "wrong"}).status_code == 401
    assert client.post("/v1/workspace/login", json={"username": "admin", "password": PASSWORD}).status_code == 429


def test_task_roundtrip_and_version_conflicts(admin, config):
    assert admin.get("/v1/integration/tasks").json() == {"items": [], "total": 0}
    created = admin.put("/v1/integration/tasks/api-roundtrip", json=config)
    assert created.status_code == 200, created.text
    saved = created.json()
    assert saved["version"] == 1 and not saved["enabled"] and saved["status"] == "saved"
    assert admin.get("/v1/integration/tasks/api-roundtrip").json() == saved
    changed = saved | {"remark": "new remark"}
    updated = admin.put("/v1/integration/tasks/api-roundtrip", json=changed)
    assert updated.status_code == 200 and updated.json()["version"] == 1 and updated.json()["revision"] == 2
    stale = admin.put("/v1/integration/tasks/api-roundtrip", json=saved)
    assert stale.status_code == 409
    assert admin.get("/v1/integration/tasks/api-roundtrip").json()["remark"] == "new remark"
    assert admin.post("/v1/integration/tasks/api-roundtrip/status", json={"status": "enabled", "expected_version": 1}).status_code == 409


def test_execution_metadata_uses_shared_config_and_safe_fields(admin, config, monkeypatch):
    from jev_workspace.management import service

    # All data is isolated; names are local metadata, never remote probes.
    integration = service(type("Request", (), {"app": admin.app})())
    monkeypatch.setattr(integration.sources, "sources", lambda: [{
        "id": "readonly", "name": "YP source", "password_encrypted": "do-not-return-secret",
        "username": "private-user", "sql": "private-query",
    }])
    monkeypatch.setattr(integration.targets, "list", lambda: [{
        "id": "kd-test", "name": "Kingdee test", "password_encrypted": "do-not-return-secret",
        "username": "private-user",
    }])
    config["target_profile_id"] = "kd-test"
    config["target_options"]["business_parameters"] = {"target": {"form_id": "CUSTOM_FORM"}}
    config["target_options"]["route_review"] = {"form_id": "LEGACY_FORM"}
    admin.app.state.kingdee_service.configurations.save(dict(config, status="saved"))
    saved = admin.put("/v1/integration/tasks/api-roundtrip", json=config).json()
    response = admin.get("/v1/integration/execution/tasks")
    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["source"] == {"id": "readonly", "name": "YP source", "database": "YP", "connection_available": True}
    assert item["source_entities"] == [{"kind": "table", "schema": "dbo", "name": "Supplier", "alias": "s", "key": "RecordID"}]
    assert item["target"] == {"id": "kd-test", "name": "Kingdee test", "system": "kingdee", "type": "supplier", "account": "test-account", "connection_available": True, "form_id": "CUSTOM_FORM"}
    assert item["target_actions"] == ["Save"]
    assert item["version"] == saved["version"]
    for forbidden in ("do-not-return-secret", "private-user", "private-query", "mappings", "target_options", "password_encrypted"):
        assert forbidden not in response.text
    assert admin.get("/v1/integration/tasks/api-roundtrip").json() == saved
    updated = admin.put("/v1/integration/tasks/api-roundtrip", json=saved | {"name": "Updated in integration"}).json()
    item = admin.get("/v1/integration/execution/tasks").json()["items"][0]
    assert (item["name"], item["version"]) == (saved["name"], saved["version"])
    assert updated["has_unpublished_changes"] and updated["name"] != item["name"]


def test_execution_metadata_missing_connections_and_default_form(admin, config):
    admin.app.state.kingdee_service.configurations.save(dict(config, status="saved"))
    assert admin.put("/v1/integration/tasks/api-roundtrip", json=config).status_code == 200
    item = admin.get("/v1/integration/execution/tasks").json()["items"][0]
    assert item["source"]["id"] == "readonly"
    assert item["source"]["connection_available"] is False
    assert item["target"]["connection_available"] is False
    assert item["target"]["form_id"] == "BD_SUPPLIER"


def test_execution_projection_and_versioned_evidence(admin, config):
    admin.app.state.kingdee_service.configurations.save(dict(config, status="saved"))
    created = admin.put("/v1/integration/tasks/api-roundtrip", json=config)
    assert created.status_code == 200
    version = created.json()["version"]
    tasks = admin.get("/v1/integration/execution/tasks")
    assert tasks.status_code == 200
    assert tasks.json()["items"][0]["id"] == "api-roundtrip"
    records = admin.get("/v1/integration/execution/tasks/api-roundtrip/records")
    assert records.status_code == 200 and records.json()["items"] == []
    query = admin.get("/v1/integration/execution/tasks/api-roundtrip/query", params={"record_id": "missing"})
    assert query.status_code == 200 and query.json()["found"] is False
    evidence = admin.post(
        "/v1/integration/execution/tasks/api-roundtrip/evidence",
        json={"task_version": version, "kind": "issue", "title": "联调入口可追踪", "detail": "验证记录已进入同一任务库。"},
    )
    assert evidence.status_code == 200, evidence.text
    assert evidence.json()["task_version"] == version
    assert admin.get("/v1/integration/execution/evidence", params={"task_id": "api-roundtrip"}).json()["items"]
    stale = admin.post(
        "/v1/integration/execution/tasks/api-roundtrip/evidence",
        json={"task_version": version + 1, "kind": "issue", "title": "旧版本", "detail": "不应写入"},
    )
    assert stale.status_code == 409


def test_new_task_cannot_be_enabled_by_put(admin, config):
    payload = config | {"enabled": True, "status": "enabled"}
    assert admin.put("/v1/integration/tasks/api-roundtrip", json=payload).status_code == 409
    assert admin.get("/v1/integration/tasks").json()["total"] == 0


def test_mismatched_task_id_and_no_fake_validation(admin, config):
    assert admin.put("/v1/integration/tasks/another-id", json=config).status_code == 422
    invalid = admin.post("/v1/integration/tasks/validate", json={})
    assert invalid.status_code == 200 and not invalid.json()["valid"]
    assert invalid.json()["target_written"] is False
    assert admin.get("/v1/integration/tasks/does-not-exist").status_code == 404


def test_real_catalog_is_not_demo_or_simple_production(admin):
    result = admin.get("/v1/integration/catalog")
    assert result.status_code == 200
    payload = result.json()
    types = {x["code"]: x for x in payload["types"]}
    assert "supplier" in types and "purchase_return" in types and "production_return" in types
    assert "stock_count" not in types and "transfer" not in types
    assert types["supplier"]["fields"] and types["production_return"]["action_chains"]
    assert payload["functions"] and payload["variables"]


def test_connections_mask_and_retain_passwords(admin, app):
    source = {"id": "readonly", "server": "localhost", "port": 1433, "database": "YP", "username": "read_only"}
    secret = "never-return-this-source-password"
    first = admin.put("/v1/integration/sources/readonly", json={"config": source, "password": secret})
    assert first.status_code == 200, first.text
    assert first.json()["password_saved"] and secret not in first.text and "password_encrypted" not in first.text
    encrypted = app.state.kingdee_service.store.setting("source:readonly")["password_encrypted"]
    source["name"] = "只读来源（重命名）"
    second = admin.put("/v1/integration/sources/readonly", json={"config": source, "password": ""})
    assert second.status_code == 200 and second.json()["password_saved"]
    assert second.json()["name"] == "只读来源（重命名）"
    assert app.state.kingdee_service.store.setting("source:readonly")["password_encrypted"] == encrypted
    assert admin.get("/v1/integration/sources/readonly").json()["password_saved"]
    changed_binding = {**source, "database": "another-db"}
    rejected = admin.put("/v1/integration/sources/readonly", json={"config": changed_binding, "password": ""})
    assert rejected.status_code == 409
    assert "缺少读取版本" in rejected.json()["detail"]
    assert "password_encrypted" not in admin.get("/v1/integration/sources").text
    target = {"id": "target", "name": "Test account", "system": "kingdee", "base_url": "http://127.0.0.1/K3Cloud", "account_id": "test-account", "username": "test-user"}
    secret = "never-return-this-target-password"
    first = admin.put("/v1/integration/targets/target", json={"config": target, "password": secret})
    assert first.status_code == 200, first.text
    assert first.json()["password_saved"] and secret not in first.text
    encrypted = app.state.kingdee_service.store.setting("integration-target:target")["password_encrypted"]
    second = admin.put("/v1/integration/targets/target", json={"config": target, "password": ""})
    assert second.status_code == 200 and second.json()["password_saved"]
    assert app.state.kingdee_service.store.setting("integration-target:target")["password_encrypted"] == encrypted
    assert "password_encrypted" not in admin.get("/v1/integration/targets/target").text


def test_query_cached_attendance_without_collection(admin, app):
    service = app.state.attendance_service
    service.store.upsert_people([{"ding_userid": "cache-u1", "name": "Cache only", "active": True}])
    people = admin.get("/v1/attendance/people?limit=1").json()
    assert people["items"][0]["ding_userid"] == "cache-u1"
    assert admin.get("/v1/attendance/records").json() == {"items": [], "next_cursor": None}
    assert admin.get("/v1/attendance/overview").json()["stats"]["people"] == 1
    assert service.store.stats()["jobs"] == 0
    assert admin.get("/v1/attendance/jobs/missing").status_code == 404


def test_async_collection_reports_real_missing_credentials(admin):
    accepted = admin.post("/v1/attendance/sync/people")
    assert accepted.status_code == 202
    job = accepted.json()
    assert job["job_id"] and job["kind"] == "people"
    for _ in range(100):
        polled = admin.get("/v1/attendance/jobs/" + job["job_id"]).json()
        if polled["status"] in {"completed", "failed"}:
            break
        time.sleep(0.01)
    assert polled["status"] == "failed"
    assert polled["error_code"] == "DingTalkConfigurationError"
    assert polled["error_message"]
    assert not polled["result"]


def test_sync_dates_and_get_dates_are_checked(admin):
    for payload in ({"work_date_from": "2026-11-03", "work_date_to": "2026-11-02"},
                    {"work_date_from": "2026-01-01", "work_date_to": "2026-11-03"}):
        assert admin.post("/v1/attendance/sync/records", json=payload).status_code == 422
    assert admin.get("/v1/attendance/records?work_date_from=2026-11-03&work_date_to=2026-11-02").status_code == 422


def test_ocr_keeps_privacy_and_rejects_non_image(admin, tmp_path):
    status = admin.get("/v1/ocr/status").json()
    assert status["persist_uploads"] is False and status["model_status"] == "lazy_load"
    template_id = admin.get("/v1/ocr/templates").json()["items"][0]["id"]
    r = admin.post("/v1/ocr/recognitions", data={"template_id": template_id}, files={"image": ("bad.txt", b"not an image", "text/plain")})
    assert r.status_code == 415 and r.json()["error"] == "unsupported_image"
    assert not list(tmp_path.glob("**/bad.txt"))
    assert admin.post("/v1/ocr/recognitions", data={"template_id": template_id}, json={"image": "bad"}).status_code == 422


def test_static_and_api_boundaries(tmp_path):
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "index.html").write_text("<h1>real shell</h1>")
    (frontend / ".private").write_text("never")
    (tmp_path / "jev.env").write_text("PRIVATE=must-not-show")
    with TestClient(create_app(Settings(root=tmp_path))) as c:
        assert c.get("/").status_code == 200
        for path in ("/jev.env", "/sqlite.db", "/admin-first-login.txt", "/.private", "/backend/src/jev_workspace/app.py", "/v1/auth/bootstrap-key"):
            assert c.get(path).status_code == 404
        r = c.get("/v1/unknown")
        assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")
        assert c.get("/").headers["cache-control"] == "no-store"
        assert c.get("/").headers["x-frame-options"] == "DENY"


def test_reopen_persists_same_domain_config(tmp_path, config):
    settings = Settings(root=tmp_path)
    for i in range(2):
        with TestClient(create_app(settings)) as c:
            c.headers["X-JEV-CSRF"] = c.post("/v1/workspace/login", json={"username": "admin", "password": PASSWORD}).json()["csrf_token"]
            if i == 0:
                assert c.put("/v1/integration/tasks/api-roundtrip", json=config).status_code == 200
            else:
                assert c.get("/v1/integration/tasks/api-roundtrip").json()["name"] == config["name"]
                assert c.app.state.kingdee_service.store.setting("integration-write-policy")["task_bound_only"] is True


def test_import_backup_no_overwrite_and_no_source_mutation(tmp_path):
    source, dest = tmp_path / "gui.db", tmp_path / "web.db"
    with sqlite3.connect(source) as c:
        c.execute("CREATE TABLE actual_rows(id INTEGER PRIMARY KEY, value TEXT)")
        c.execute("INSERT INTO actual_rows VALUES(1,'persisted')")
    digest = hashlib.sha256(source.read_bytes()).digest()
    import_database(source, dest)
    assert hashlib.sha256(source.read_bytes()).digest() == digest
    with sqlite3.connect(dest) as c:
        assert c.execute("SELECT value FROM actual_rows").fetchone()[0] == "persisted"
    with pytest.raises(FileExistsError):
        import_database(source, dest)
    assert hashlib.sha256(source.read_bytes()).digest() == digest


def test_cli_imports_main_and_attendance_databases_together(tmp_path, monkeypatch):
    from jev_workspace.cli import main

    runtime = tmp_path / "runtime"
    main_source = tmp_path / "main-source.db"
    attendance_source = tmp_path / "attendance-source.db"
    with sqlite3.connect(main_source) as connection:
        connection.execute("CREATE TABLE tasks(value TEXT)")
        connection.execute("INSERT INTO tasks VALUES('main')")
    with sqlite3.connect(attendance_source) as connection:
        connection.execute("CREATE TABLE attendance(value TEXT)")
        connection.execute("INSERT INTO attendance VALUES('cache')")
    monkeypatch.delenv("JEV_KINGDEE_DB_FILE", raising=False)
    monkeypatch.delenv("JEV_ATTENDANCE_DB_FILE", raising=False)
    main([
        "--root", str(runtime),
        "--import-database", str(main_source),
        "--import-attendance-database", str(attendance_source),
    ])
    with sqlite3.connect(runtime / "sqlite.db") as connection:
        assert connection.execute("SELECT value FROM tasks").fetchone()[0] == "main"
    with sqlite3.connect(runtime / "attendance.sqlite3") as connection:
        assert connection.execute("SELECT value FROM attendance").fetchone()[0] == "cache"


def test_single_instance_across_processes(tmp_path):
    guard = service_guard(tmp_path)
    assert guard.acquire()
    try:
        script = "from pathlib import Path;from jev_workspace.runtime import service_guard;g=service_guard(Path(" + repr(str(tmp_path)) + "));ok=g.acquire();g.release();raise SystemExit(10 if ok else 0)"
        env = os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)}
        result = subprocess.run([sys.executable, "-c", script], check=False, env=env, capture_output=True, timeout=20)
        assert result.returncode == 0, result.stderr
    finally:
        guard.release()
    again = service_guard(tmp_path)
    assert again.acquire()
    again.release()


def test_settings_no_secret_export_and_restart_semantics(admin, app):
    from jev_workspace.module_settings import RECORD, _decode
    result = admin.get("/v1/workspace/settings")
    assert result.status_code == 200
    payload = result.json()
    assert "JEV_API_KEY" not in result.text
    assert "JEV_ADMIN_PASSWORD_HASH" not in result.text
    assert payload["storage"] == "core_database"
    before = app.state.settings.config_file.read_bytes()
    first = admin.put("/v1/workspace/settings", json={"expected_revision": payload["revision"],
        "values": {"JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS": "1200", "JEV_DINGTALK_APP_SECRET": "test-secret-only-local"}})
    assert first.status_code == 200, first.text
    assert first.json()["restart_required"] is True
    assert "test-secret-only-local" not in first.text
    assert app.state.auth.lifetime == 1800
    assert app.state.settings.config_file.read_bytes() == before
    stale = admin.put("/v1/workspace/settings", json={"expected_revision": payload["revision"], "values": {"JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS": "900"}})
    assert stale.status_code == 409
    revision = first.json()["revision"]
    retained = admin.put("/v1/workspace/settings", json={"expected_revision": revision, "values": {"JEV_DINGTALK_APP_SECRET": ""}})
    assert retained.status_code == 200
    values, errors = _decode(app.state.kingdee_service.store.setting(RECORD))
    assert not errors and values["JEV_DINGTALK_APP_SECRET"] == "test-secret-only-local"
    assert values["JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS"] == "1200"
    assert app.state.settings.config_file.read_bytes() == before


def test_settings_rejects_unknown_out_of_range_and_injection(admin):
    revision = admin.get("/v1/workspace/settings").json()["revision"]
    for values in ({"JEV_TOKEN_TTL_SECONDS": "1"}, {"JEV_ADMIN_PASSWORD_HASH": "not allowed"},
                   {"JEV_DINGTALK_APP_SECRET": "bad\nJEV_HOST=evil"}, {"JEV_COOKIE_SECURE": "yes"}):
        response = admin.put("/v1/workspace/settings", json={"expected_revision": revision, "values": values})
        assert response.status_code == 422
        assert admin.get("/v1/workspace/settings").json()["revision"] == revision


def test_missing_credentials_and_pending_confirmation_do_not_create_a_gate(admin, config):
    config["target_options"]["pending_confirmations"] = ["business gate still pending"]
    response = admin.post("/v1/integration/tasks/validate", json=config)
    body = response.json()
    assert body["valid"] is False
    assert not any("待业务确认" in error for error in body["errors"])
    target = {"id": "missing-secret", "account_id": "account", "username": "user"}
    response = admin.post("/v1/integration/targets/test", json={"config": target, "password": ""})
    assert response.status_code == 409 and "未配置密码" in response.json()["detail"]


def test_deployment_file_lock_even_if_windows_mutex_names_differ(tmp_path):
    first, second = service_guard(tmp_path), service_guard(tmp_path)
    first.name = "JevWorkspace.Test.FirstLogon"
    second.name = "JevWorkspace.Test.AnotherLogon"
    assert first.acquire()
    try:
        assert not second.acquire()
    finally:
        first.release()
        second.release()
    assert second.acquire()
    second.release()


def test_readonly_inspection_contract_is_real_and_write_free(admin, config):
    admin.app.state.kingdee_service.configurations.save(dict(config, status="saved"))
    created = admin.put("/v1/integration/tasks/api-roundtrip", json=config)
    assert created.status_code == 200
    description = admin.get("/v1/integration/tasks/api-roundtrip/inspection")
    assert description.status_code == 200
    assert description.json()["source_scope"].startswith("来源未读取")
    assert admin.post("/v1/integration/tasks/api-roundtrip/inspection", json={}).status_code == 422
    # The explicit readonly confirmation is required before any target observation.
    response = admin.post("/v1/integration/tasks/api-roundtrip/inspection", json={"confirm_readonly": True})
    assert response.status_code in {400, 409}
    assert "未" in response.json()["detail"] or "连接" in response.json()["detail"]
    assert admin.get("/v1/integration/tasks/api-roundtrip/readonly-plan").json()["state"] == "unregistered"
    assert admin.get("/v1/integration/tasks/api-roundtrip/readonly-runs").json() == {"items": []}


def test_create_task_is_persisted_disabled_and_rejects_duplicates(admin, config):
    created = admin.post("/v1/integration/tasks", json=config)
    assert created.status_code == 200, created.text
    assert created.json()["id"] == config["id"]
    assert created.json()["status"] == "saved" and created.json()["enabled"] is False
    duplicate = admin.post("/v1/integration/tasks", json=config)
    assert duplicate.status_code == 409
    enabled = admin.post("/v1/integration/tasks", json=config | {"enabled": True, "status": "enabled"})
    assert enabled.status_code == 409


def test_business_confirmation_does_not_block_saving_or_erase_gate(admin, config):
    config["target_options"]["pending_confirmations"] = ["仓库对应关系待确认"]
    created = admin.post("/v1/integration/tasks", json=config)
    assert created.status_code == 200
    saved = created.json()
    saved["name"] = "已修改名称，保持未启用"
    response = admin.put(f"/v1/integration/tasks/{saved['id']}", json=saved)
    assert response.status_code == 200
    result = response.json()
    assert not result["enabled"]
    assert result["name"] == saved["name"]
    assert result["target_options"]["pending_confirmations"] == ["仓库对应关系待确认"]
    reread = admin.get(f"/v1/integration/tasks/{saved['id']}").json()
    assert reread == result
    validation = admin.post("/v1/integration/tasks/validate", json=result)
    assert validation.json()["valid"] is False
    enabling = admin.post(f"/v1/integration/tasks/{saved['id']}/status", json={"status": "enabled", "expected_version": result["version"]})
    assert enabling.status_code in {400, 409}
    assert admin.get(f"/v1/integration/tasks/{saved['id']}").json()["enabled"] is False


