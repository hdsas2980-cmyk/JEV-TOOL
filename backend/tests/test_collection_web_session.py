"""Normal runtime login/session integration for synthetic collection principals."""
import pytest

from jev_workspace.collection.principals import Principals
from jev_workspace.security import COOKIE_NAME, Session
from conftest import PASSWORD

COLLECTOR_PASSWORD = "SyntheticWebAa1!"


def create(client, name="reader", enabled=True):
    authority = Principals(client.app.state.kingdee_service.store)
    authority.save(authority.read()["revision"], name,
                   {"name": "Reader", "enabled": enabled, "grants": [], "password": COLLECTOR_PASSWORD,
                    "password_confirmation": COLLECTOR_PASSWORD}, Session("", 0), create=True)
    return authority


def test_collection_login_uses_runtime_authority_cookie_refresh_and_logout(client):
    create(client)
    response = client.post("/v1/auth/login", json={"username": "collection:reader", "password": COLLECTOR_PASSWORD})
    assert response.status_code == 200, response.text
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "samesite=strict" in response.headers["set-cookie"].lower()
    body = response.json(); assert body["role"] == "collection"
    assert client.get("/v1/workspace/session").json()["username"] == "collection:reader"
    assert client.get("/v1/collection/permissions").json()["grants"] == []
    for route in ("/v1/workspace/settings", "/v1/integration/tasks", "/v1/workspace/ocr/status", "/v1/collection/principals"):
        assert client.get(route).status_code == 403
    assert client.post("/v1/workspace/logout").status_code == 403
    assert client.post("/v1/workspace/logout", headers={"X-JEV-CSRF": body["csrf_token"]}).status_code == 200
    assert not client.get("/v1/workspace/session").json()["authenticated"]
    assert client.app.state.auth.get(body["access_token"]) is None


def test_collection_login_replaces_previous_admin_cookie_not_role_overlay(client):
    old = client.post("/v1/auth/login", json={"username": "admin", "password": PASSWORD}).json()
    create(client)
    new = client.post("/v1/auth/login", json={"username": "collection:reader", "password": COLLECTOR_PASSWORD}).json()
    assert client.app.state.auth.get(old["access_token"]) is None
    assert client.cookies.get(COOKIE_NAME) == new["access_token"]
    assert client.get("/v1/workspace/settings").status_code == 403


def test_account_permission_revision_invalidates_restored_browser_session(client):
    authority = create(client)
    client.post("/v1/auth/login", json={"username": "collection:reader", "password": COLLECTOR_PASSWORD})
    authority.save(1, "reader", {"name": "Reader", "enabled": True, "grants": []}, Session("", 0))
    assert not client.get("/v1/workspace/session").json()["authenticated"]
    assert client.get("/v1/collection/tasks").status_code == 401


@pytest.mark.parametrize("enabled", [False, True])
def test_no_cross_origin_login_or_session_cookie_write(client, enabled):
    create(client, enabled=enabled)
    response = client.post("/v1/auth/login", json={"username": "collection:reader", "password": COLLECTOR_PASSWORD}, headers={"Origin": "http://untrusted.invalid"})
    assert response.status_code == 403
    assert "set-cookie" not in response.headers
    response = client.post("/v1/auth/login", json={"username": "collection:reader", "password": COLLECTOR_PASSWORD})
    assert response.status_code == (200 if enabled else 401)
