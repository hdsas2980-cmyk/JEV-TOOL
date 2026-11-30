"""G6-3 access policy and single-instance application rate limits."""
from __future__ import annotations

import json
import threading

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_gateway import credential, endpoint, online
from test_gateway import gateway as _gateway_fixture
from test_release_store import bundle

from jev_workspace.gateway.access import AccessController
from jev_workspace.gateway.models import AccessPolicyInput
from jev_workspace.gateway.sql import GatewayError
from jev_workspace.gateway.storage import GatewayStore
from jev_workspace.releases.controller import ReleaseController
from jev_workspace.releases.store import ReleaseError, ReleaseStore, atomic_json, digest


@pytest.fixture
def gateway_client(tmp_path):
    yield from _gateway_fixture.__wrapped__(tmp_path)


@pytest.fixture
def release_catalog(tmp_path):
    store = ReleaseStore(tmp_path / "store")
    candidate = bundle(tmp_path)
    store.register(candidate, "r1")
    return store, candidate


def test_policy_networks_are_canonical_and_empty_enabled_policy_is_rejected():
    value = AccessPolicyInput(
        enabled=True,
        allow_cidrs=["192.0.2.8/24", "192.0.2.0/24", "2001:db8::1/64"],
        deny_cidrs=["192.0.2.9"],
    )
    assert value.allow_cidrs == ["192.0.2.0/24", "2001:db8::/64"]
    assert value.deny_cidrs == ["192.0.2.9/32"]
    with pytest.raises(ValidationError):
        AccessPolicyInput(enabled=True)
    with pytest.raises(ValidationError):
        AccessPolicyInput(enabled=True, allow_cidrs=["not-an-address"])


def test_direct_peer_policy_denies_first_and_ignores_forwarded_headers(gateway_client):
    gateway = gateway_client
    online(gateway, endpoint(gateway, private=False))
    saved = gateway.put(
        "/v1/gateway/access-policy",
        json={
            "enabled": True,
            "allow_cidrs": ["192.0.2.0/24"],
            "deny_cidrs": ["192.0.2.9/32"],
            "version": 0,
        },
    )
    assert saved.status_code == 200, saved.text
    allowed = TestClient(gateway.app, client=("192.0.2.8", 1234))
    denied = TestClient(gateway.app, client=("192.0.2.9", 1234))
    outside = TestClient(gateway.app, client=("198.51.100.2", 1234))
    try:
        response = allowed.get(
            "/g/acceptance/warehouses?active=1",
            headers={"Authorization":gateway.headers["Authorization"], "Forwarded": "for=198.51.100.2", "X-Forwarded-For": "198.51.100.2"},
        )
        assert response.status_code == 200
        assert denied.get("/g/acceptance/warehouses?active=1").status_code == 403
        assert outside.get("/g/acceptance/warehouses?active=1").status_code == 403
        logs = gateway.app.state.gateway_host.service().store.query_logs(scope="http")
        assert {row["code"] for row in logs["items"]} >= {"ok", "ip_denied"}
        assert {row["client_ip"] for row in logs["items"]} == {
            "192.0.2.8", "192.0.2.9", "198.51.100.2"
        }
    finally:
        allowed.close()
        denied.close()
        outside.close()


def test_policy_version_conflict_and_default_off(gateway_client):
    gateway = gateway_client
    workspace = gateway.get("/v1/gateway/workspace").json()
    assert workspace["access_policy"] == {
        "id": "access-policy",
        "enabled": False,
        "allow_cidrs": [],
        "deny_cidrs": [],
        "version": 0,
        "updated_at": "",
    }
    saved = gateway.put(
        "/v1/gateway/access-policy",
        json={"enabled": True, "deny_cidrs": ["203.0.113.0/24"], "version": 0},
    ).json()
    stale = gateway.put(
        "/v1/gateway/access-policy",
        json={"enabled": False, "version": 0},
    )
    assert saved["version"] == 1
    assert stale.status_code == 409


def test_application_rate_limit_returns_retry_after_and_counts_valid_failures(gateway_client):
    gateway = gateway_client
    online(gateway, endpoint(gateway))
    app = gateway.post(
        "/v1/gateway/config/apps",
        json={
            "password": "GatewayPasswordForTest1!", "name": "受限调用方",
            "groups": ["default"],
            "rate_limit_per_minute": 60,
            "rate_limit_burst": 2,
        },
    ).json()
    token=gateway.post("/v1/auth/login",json={"username":app["username"],"password":"GatewayPasswordForTest1!"}).json()["access_token"]
    headers = {"Authorization": "Bearer " + token}
    assert gateway.get("/g/acceptance/warehouses?active=1", headers=headers).status_code == 200
    assert gateway.get("/g/acceptance/warehouses", headers=headers).status_code == 422
    limited = gateway.get("/g/acceptance/warehouses?active=1", headers=headers)
    assert limited.status_code == 429
    assert limited.json()["code"] == "rate_limited"
    assert int(limited.headers["Retry-After"]) >= 1
    logs = gateway.get("/v1/gateway/logs", params={"scope": "http"}).json()["items"]
    assert [row["status"] for row in logs[:3]] == [429, 422, 200]


def test_invalid_credentials_never_allocate_rate_bucket(gateway_client):
    gateway = gateway_client
    online(gateway, endpoint(gateway))
    app = credential(gateway)
    service = gateway.app.state.gateway_host.service()
    before = len(service.access.buckets)
    for index in range(20):
        response = gateway.get(
            "/g/acceptance/warehouses?active=1",
            headers={"Authorization": f"Bearer random-{index}.invalid"},
        )
        assert response.status_code == 401
    assert len(service.access.buckets) == before
    assert app["credential"] not in str(service.access.buckets)


def test_rate_limiter_is_atomic_bounded_and_resets_with_new_process_state():
    now = [100.0]
    controller = AccessController(clock=lambda: now[0], capacity=4)
    app = {"id": "atomic", "rate_limit_per_minute": 60, "rate_limit_burst": 5}
    results = []

    def call():
        try:
            controller.check_rate(app)
            results.append("ok")
        except GatewayError as error:
            results.append(error.code)

    threads = [threading.Thread(target=call) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count("ok") == 5
    assert results.count("rate_limited") == 5

    for index in range(10):
        controller.check_rate({
            "id": f"app-{index}", "rate_limit_per_minute": 1, "rate_limit_burst": 1
        })
    assert len(controller.buckets) == 4

    restarted = AccessController(clock=lambda: now[0], capacity=4)
    for _ in range(5):
        restarted.check_rate(app)
    with pytest.raises(GatewayError) as limited:
        restarted.check_rate(app)
    assert limited.value.code == "rate_limited"


@pytest.mark.parametrize("configured", ["policy", "rate_limit"])
def test_access_capability_guard_blocks_old_release(release_catalog, tmp_path, monkeypatch, configured):
    controller = ReleaseController(release_catalog[0].root)
    candidate = bundle(tmp_path, "access")
    metadata = json.loads((candidate / "BUILD-IDENTITY.json").read_text())
    metadata["capabilities"] = ["gateway_access_policy"]
    atomic_json(candidate / "BUILD-IDENTITY.json", metadata)
    atomic_json(candidate / "SHA256SUMS.json", [
        {"path": path.relative_to(candidate).as_posix(), "bytes": path.stat().st_size, "sha256": digest(path)}
        for path in candidate.rglob("*") if path.is_file() and path.name != "SHA256SUMS.json"
    ])
    controller.store.register(candidate, "access")
    profile = controller.create_profile("access", "access", 18884)
    store = GatewayStore(controller.data(profile) / "gateway/gateway.sqlite3")
    if configured == "policy":
        store.save_named("settings", "access-policy", {
            "enabled": False, "allow_cidrs": ["192.0.2.0/24"], "deny_cidrs": []
        }, expected_version=0)
    else:
        store.save("apps", {"name": "limited", "groups": ["default"],
            "rate_limit_per_minute": 60, "rate_limit_burst": 10})
    controller.validate_data_compatibility(profile, controller.store.manifest("access"))
    monkeypatch.setattr(controller, "require_stopped", lambda value: None)
    before = (controller.profile_dir("access") / "profile.json").read_bytes()
    with pytest.raises(ReleaseError, match="gateway_access_policy"):
        controller.select("access", "r1", 1)
    assert (controller.profile_dir("access") / "profile.json").read_bytes() == before
    profile.update(release_id="r1", content_hash=controller.store.manifest("r1")["content_hash"])
    controller.save(profile)
    with pytest.raises(ReleaseError, match="gateway_access_policy"):
        controller.start("access", 1)


def test_default_access_settings_do_not_require_new_capability(release_catalog):
    controller = ReleaseController(release_catalog[0].root)
    profile = controller.create_profile("default-access", "r1", 18884)
    store = GatewayStore(controller.data(profile) / "gateway/gateway.sqlite3")
    store.save_named("settings", "access-policy", {
        "enabled": False, "allow_cidrs": [], "deny_cidrs": []
    }, expected_version=0)
    store.save("apps", {"name": "unlimited", "groups": ["default"],
        "rate_limit_per_minute": 0, "rate_limit_burst": 10})
    controller.validate_data_compatibility(profile, controller.store.manifest("r1"))


def test_gateway_export_excludes_access_policy_and_app_credentials(gateway_client):
    gateway = gateway_client
    online(gateway, endpoint(gateway, private=False))
    gateway.put("/v1/gateway/access-policy", json={
        "enabled": True, "deny_cidrs": ["203.0.113.0/24"], "version": 0
    })
    app = gateway.post("/v1/gateway/config/apps", json={
        "password": "GatewayPasswordForTest1!", "name": "export-secret", "groups": ["default"],
        "rate_limit_per_minute": 60, "rate_limit_burst": 10
    }).json()
    exported = gateway.get("/v1/gateway/export").json()
    serialized = json.dumps(exported, ensure_ascii=False)
    assert set(exported) == {"format", "endpoints", "note"}
    assert "访问策略由JEV完整数据库备份覆盖" in exported["note"]
    assert "password_hash" not in serialized and "GatewayPasswordForTest1!" not in serialized
    assert "203.0.113.0/24" not in serialized
