import os

import pytest
from fastapi.testclient import TestClient

from jev_workspace.app import create_app
from jev_workspace.config import Settings

PASSWORD = "IsolatedWorkspacePassword!"


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    # No real secrets, source credentials, collectors or schedule can leak into API tests.
    for key in list(os.environ):
        if key.startswith(("JEV_", "DINGTALK_", "NX_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("JEV_ADMIN_PASSWORD", PASSWORD)
    monkeypatch.setenv("JEV_ATTENDANCE_SCHEDULER_ENABLED", "false")


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(root=tmp_path))


@pytest.fixture
def client(app):
    with TestClient(app) as value:
        yield value


@pytest.fixture
def admin(client):
    response = client.post("/v1/workspace/login", json={"username": "admin", "password": PASSWORD})
    assert response.status_code == 200
    client.headers["X-JEV-CSRF"] = response.json()["csrf_token"]
    return client


@pytest.fixture
def config():
    # Independent test data only; never a seeded production/demo task.
    return {"id": "api-roundtrip", "name": "API roundtrip", "target_system": "kingdee",
            "target_type": "supplier", "source_id": "readonly", "source_database": "YP",
            "target_account": "test-account", "source_entities": [
                {"kind": "table", "schema": "dbo", "name": "Supplier", "alias": "s", "key": "RecordID"}],
            "mappings": [{"target": "Model.FNumber", "expression": {"kind": "field", "value": "s.code"}}],
            "target_options": {"shared_context": {"constants": {}, "variables": {}}}}
