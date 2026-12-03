"""Published API metadata must not advertise catch-all failure handlers."""
import warnings

from fastapi.testclient import TestClient

from jev_workspace.app import create_app
from jev_workspace.config import Settings


def assert_schema(app):
    app.openapi_schema = None
    with warnings.catch_warnings(record=True) as observed:
        warnings.simplefilter("always")
        schema = app.openapi()
    assert not [w for w in observed if "Duplicate Operation ID" in str(w.message)]
    ids = [operation["operationId"] for path in schema["paths"].values() for operation in path.values()]
    assert len(ids) == len(set(ids))
    assert "/v1/{path}" not in schema["paths"]
    return schema


def test_gateway_only_documents_supported_methods_with_unique_ids(app):
    schema = assert_schema(app)
    assert set(schema["paths"]["/g/{path}"]) == {"get", "post"}
    assert schema["paths"]["/g/{path}"]["get"]["operationId"] != schema["paths"]["/g/{path}"]["post"]["operationId"]


def test_missing_route_stays_json_404(client):
    response = client.get("/v1/no-such-contract")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")


def test_unavailable_gateway_does_not_pollute_docs_or_disable_health(tmp_path, monkeypatch):
    import jev_workspace.gateway.api as gateway
    def unavailable(*args):
        raise RuntimeError("isolated load failure")
    monkeypatch.setattr(gateway, "install", unavailable)
    app = create_app(Settings(root=tmp_path))
    schema = assert_schema(app)
    assert "/g/{path}" not in schema["paths"]
    assert "/v1/gateway/{path}" not in schema["paths"]
    with TestClient(app) as client:
        assert client.get("/g/example").status_code == 503
        assert client.get("/v1/gateway/example").status_code == 503
        assert client.get("/v1/workspace/status").status_code == 200
