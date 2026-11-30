"""Account discovery is read-only and must not require an account before selection."""
from types import SimpleNamespace

import pytest


def directory_client(monkeypatch, admin):
    calls = []

    class Client:
        def __init__(self, *, connection):
            self.connection = connection
            calls.append(("connect", connection))

        def discover_data_centers(self):
            calls.append(("directory",))
            return [SimpleNamespace(account_id="opaque-account-id", name="Acceptance account", number="001")]

        def login(self):
            calls.append(("login", self.connection.account_id))

    targets = admin.app.state.kingdee_service.targets
    monkeypatch.setattr(targets, "_client", Client)
    return targets, calls


def test_directory_only_requires_endpoint_and_does_not_create_profiles(admin, monkeypatch):
    targets, calls = directory_client(monkeypatch, admin)
    before = targets.list()
    response = admin.post("/v1/integration/targets/discover-accounts", json={"base_url": "http://directory.invalid/K3Cloud", "system": "kingdee"})
    assert response.status_code == 200
    assert response.json() == {"items": [{"account_id": "opaque-account-id", "name": "Acceptance account", "number": "001"}]}
    connection = calls[0][1]
    assert connection.account_id == connection.username == connection.password == ""
    assert [c[0] for c in calls] == ["connect", "directory"]
    assert targets.list() == before


def test_directory_never_forwards_extra_credentials(admin, monkeypatch):
    _, calls = directory_client(monkeypatch, admin)
    response = admin.post("/v1/integration/targets/discover-accounts", json={
        "base_url": "http://directory.invalid/K3Cloud", "username": "unused-user",
        "password": "unused-secret", "account_id": "not-needed"})
    assert response.status_code == 200
    assert calls[0][1].username == calls[0][1].password == calls[0][1].account_id == ""


@pytest.mark.parametrize("base_url", ["", "not-a-url", "http://user:secret@directory.invalid/K3Cloud"])
def test_invalid_endpoint_is_rejected_before_transport(admin, monkeypatch, base_url):
    _, calls = directory_client(monkeypatch, admin)
    response = admin.post("/v1/integration/targets/discover-accounts", json={"base_url": base_url})
    assert response.status_code >= 400
    assert calls == []


def test_directory_authentication_and_csrf_are_still_required(client, admin):
    assert admin.post("/v1/integration/targets/discover-accounts", json={}, headers={"X-JEV-CSRF": ""}).status_code == 403
    admin.post("/v1/workspace/logout")
    assert client.post("/v1/integration/targets/discover-accounts", json={}).status_code == 401


def test_discovered_id_roundtrips_and_saved_binding_remains_immutable(admin, monkeypatch):
    targets, calls = directory_client(monkeypatch, admin)
    item = admin.post("/v1/integration/targets/discover-accounts", json={"base_url": "http://directory.invalid/K3Cloud"}).json()["items"][0]
    config = {"id": "directory-test", "name": "Test connection", "system": "kingdee", "base_url": "http://directory.invalid/K3Cloud", "account_id": item["account_id"], "username": "synthetic-user"}
    tested = admin.post("/v1/integration/targets/test", json={"config": config, "password": "synthetic-test-only"})
    assert tested.status_code == 200
    assert tested.json()["target_written"] is False
    assert targets.list() == []
    saved = admin.put("/v1/integration/targets/directory-test", json={"config": config, "password": "synthetic-test-only"})
    assert saved.status_code == 200
    assert saved.json()["account_id"] == "opaque-account-id"
    assert saved.json()["password_saved"] is True
    assert "password_encrypted" not in saved.json()
    changed = admin.put("/v1/integration/targets/directory-test", json={"config": config | {"account_id": "different-account"}, "password": "synthetic-test-only"})
    assert changed.status_code >= 400
    assert targets.list()[0]["account_id"] == "opaque-account-id"
    assert all(call[0] in {"connect", "directory", "login"} for call in calls)
