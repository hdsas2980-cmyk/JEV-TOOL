"""Old external URLs share admission; Web administration is an independent plane."""
# ruff: noqa: F811 - imported pytest fixture is injected by parameter name
import json
from dataclasses import replace

import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient
from test_gateway import gateway  # noqa: F401
from test_gateway_business import business  # noqa: F401

from jev_workspace.app import create_app
from jev_workspace.config import Settings
from jev_workspace.gateway.business import CATALOG
from jev_workspace.public_contracts import LEGACY_BUSINESS_PATHS


def legacy(item):
    return LEGACY_BUSINESS_PATHS[item["id"]].replace("{run_id}", "isolated-run")


@pytest.mark.parametrize("item", CATALOG, ids=lambda item: item["id"])
def test_all_external_aliases_are_gateway_routes_and_require_bearer(business, item):
    client, calls = business
    from fastapi import APIRouter

    from jev_workspace.gateway.api import IsolatedRoute
    from jev_workspace.gateway.business import register
    aliases = APIRouter(route_class=IsolatedRoute)
    public = APIRouter(prefix="/g", route_class=IsolatedRoute)
    register(aliases, legacy=True)
    register(public)
    route = next(route for route in aliases.routes if route.path == LEGACY_BUSINESS_PATHS[item["id"]])
    assert isinstance(route, IsolatedRoute) and route.deprecated
    canonical = next(route for route in public.routes if route.path == item["path"])
    assert route.endpoint is canonical.endpoint
    # A logged-in browser cookie alone cannot activate the external compatibility API.
    client.headers.pop("Authorization")
    response = client.request(item["method"], legacy(item))
    assert response.status_code == 401
    assert response.headers["X-JEV-Trace"]
    assert response.headers["X-JEV-Deprecated"] == "true"
    assert response.headers["X-JEV-Replacement"] == item["path"].replace("{run_id}", "isolated-run")
    assert response.headers["Cache-Control"] == "no-store"
    assert not calls


@pytest.mark.parametrize("item", CATALOG, ids=lambda item: item["id"])
def test_all_aliases_share_ip_policy_and_fail_closed_without_body_execution(business, item):
    client, calls = business
    host = client.app.state.gateway_host
    service = host.service()
    service._access_policy = {"enabled": True, "version": 1, "allow_cidrs": ["127.0.0.1/32"], "deny_cidrs": []}
    response = client.request(item["method"], legacy(item), headers={"X-Forwarded-For": "127.0.0.1"})
    assert response.status_code == 403
    service._access_policy["enabled"] = False
    host.settings = replace(host.settings, gateway_enabled=False)
    response = client.request(item["method"], legacy(item))
    assert response.status_code == 503 and response.json()["code"] == "gateway_disabled"
    assert client.get("/v1/workspace/ocr/status").status_code == 200
    assert client.get("/v1/workspace/settings").status_code == 410
    assert not calls


def test_new_and_old_calls_share_the_same_rate_bucket_and_canonical_audit(business):
    client, calls = business
    service = client.app.state.gateway_host.service()
    service.access.clock = lambda: 1.0
    paths = ["/v1/nx/integration/commands", "/g/modules/integration/commands"]
    for n in range(10):
        response = client.get(paths[n % 2], params={"command_id": "original-command"})
        assert response.status_code == 200
        assert bool(response.headers.get("X-JEV-Deprecated")) == (n % 2 == 0)
    assert client.get(paths[0], params={"command_id": "original-command"}).status_code == 429
    assert client.get(paths[1], params={"command_id": "original-command"}).status_code == 429
    assert len(calls) == 10
    logs = service.store.logs()
    assert len(logs) == 12
    assert {row["endpoint"] for row in logs} == {"modules/integration/commands"}
    assert "original-command" not in json.dumps(logs)


def test_run_lookup_alias_reuses_readonly_contract_and_dynamic_conflict(business):
    client, calls = business
    store = client.app.state.kingdee_service.store
    value = {"run_id": "isolated-run", "config_id": "isolated-task", "started_at": "2026-12-03T00:00:00Z"}
    store.put_integration_run(value)
    expected = store.integration_run("isolated-run")
    old = client.get("/v1/integrations/runs/isolated-run")
    new = client.get("/g/modules/integration/runs/isolated-run")
    assert old.status_code == new.status_code == 200
    assert old.json() == new.json() == expected
    assert client.get("/v1/integrations/runs/missing").status_code == 404
    assert client.post("/g/modules/integration/runs/isolated-run", json={}).status_code == 405
    service = client.app.state.gateway_host.service()
    service.store.save("endpoints", {"name": "old", "path": "modules/integration/runs/isolated-run", "method": "GET", "enabled": True, "source_id": "old", "sql": "SELECT 1"})
    assert client.get("/v1/integrations/runs/isolated-run").status_code == 409
    assert not calls


@pytest.mark.parametrize("options,code", [
    ({"params": [("task_id", "t"), ("task_id", "other"), ("record_id", "r")]}, 422),
    ({"content": '{"task_id":"t","task_id":"other","record_id":"r"}', "headers": {"Content-Type": "application/json"}}, 422),
    ({"json": {"task_id": "t", "record_id": "r"}, "headers": {"Content-Encoding": "gzip"}}, 415),
    ({"content": b"x" * 512001, "headers": {"Content-Type": "application/json"}}, 413),
])
def test_legacy_body_rejection_cannot_reach_business(business, options, code):
    client, calls = business
    result = client.post("/v1/nx/integration/external-executions", **options)
    assert result.status_code == code and result.headers["X-JEV-Trace"]
    assert not calls


def test_optional_gateway_load_failure_cannot_restore_unprotected_legacy_routes(tmp_path, monkeypatch):
    from jev_workspace.gateway import api
    def unavailable(*args):
        raise ImportError("synthetic gateway failure")
    monkeypatch.setattr(api, "install", unavailable)
    app = create_app(Settings(root=tmp_path, gateway_enabled=True))
    with TestClient(app) as client:
        login = client.post("/v1/auth/login", json={"username": "admin", "password": PASSWORD})
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        for item in CATALOG:
            response = client.request(item["method"], legacy(item))
            assert response.status_code == 503 and response.json()["code"] == "gateway_unavailable"
        assert client.get("/v1/workspace/status").status_code == 200
        assert client.get("/v1/workspace/ocr/templates").status_code == 200
        assert client.get("/v1/workspace/settings").status_code == 410


def test_database_gateway_setting_wins_after_restart_without_env_reenable(tmp_path):
    settings = Settings(root=tmp_path, gateway_enabled=True)
    app = create_app(settings)
    with TestClient(app) as client:
        login = client.post("/v1/auth/login", json={"username": "admin", "password": PASSWORD})
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        from jev_workspace.module_settings import module_view, save_modules
        from jev_workspace.settings_api import SettingsUpdate
        view = module_view(app.state.kingdee_service.store)
        result = save_modules(app.state.kingdee_service.store, SettingsUpdate(expected_revision=view["revision"], values={"JEV_GATEWAY_ENABLED":"false"}), config_file=settings.config_file)
        assert result["restart_required"]
        assert client.get("/v1/ocr/status").status_code == 200
    # An enabled startup seed cannot silently override the saved database choice.
    with TestClient(create_app(settings)) as client:
        login = client.post("/v1/auth/login", json={"username": "admin", "password": PASSWORD})
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        for path in ("/v1/ocr/status", "/g/modules/ocr/status"):
            response = client.get(path)
            assert response.status_code == 503 and response.json()["code"] == "gateway_disabled"
        assert client.get("/v1/workspace/ocr/status").status_code == 200
