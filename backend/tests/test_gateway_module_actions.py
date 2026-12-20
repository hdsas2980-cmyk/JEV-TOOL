"""Gateway admission + module authority, no HTTP loopback or admin impersonation."""
import pytest
from test_gateway import gateway  # noqa: F401
from test_collection_service import Source, definition
from jev_workspace.collection.resources import Resources
from jev_workspace.collection_store import CollectionStore
from jev_workspace.collection.principals import Principals
from jev_workspace.security import Session


@pytest.fixture
def module(gateway, monkeypatch):
    service = gateway.app.state.collection_service
    resources = service.resources
    resources.save_resource(0, "applications", "app", {"name": "test", "app_key": Source.app_key, "app_secret": "TEST_SECRET"})
    resources.save_resource(1, "targets", "local", {"name": "local", "engine": "sqlite"})
    task = resources.save(2, definition())["item"]["id"]
    monkeypatch.setattr(Resources, "application_client", lambda *a, **k: Source())
    CollectionStore(service.root, {}).initialize()
    service.publish(3, task)
    return gateway, service, task, "/g/modules/collection/run"


def test_gateway_published_trigger_and_durable_status(module, monkeypatch):
    import jev_workspace.app as workspace_app
    calls = []
    classify = workspace_app.business_module

    def capture(path, method, source_kind=None):
        if path.startswith("/g/modules/collection/"):
            calls.append((method, source_kind))
        return classify(path, method, source_kind)

    monkeypatch.setattr(workspace_app, "business_module", capture)
    client, service, task, path = module
    catalog = client.get("/v1/gateway/actions").json()
    assert catalog["enabled"] and len([item for item in catalog["items"] if item["module"] == "collection"]) == 2
    body = {"task_id": task, "version": 1, "request_id": "gateway-request-0001"}
    first = client.post(path, json=body)
    assert first.status_code == 200, first.text
    assert first.headers["X-JEV-Trace"]
    replay = client.post(path, json=body)
    assert replay.json()["replayed"]
    assert first.json()["run"]["id"] == replay.json()["run"]["id"]
    service._pool.shutdown(wait=True)
    status = client.get("/g/modules/collection/status?run_id=" + first.json()["run"]["id"])
    assert status.status_code == 200 and status.json()["run"]["status"] == "completed"
    assert len(service.runs()) == 1
    assert calls == [(method, "dingtalk.attendance") for method in ("POST", "POST", "GET")]


@pytest.mark.parametrize("body", [
    {"version": True, "request_id": "gateway-request-0001"},
    {"version": 1, "request_id": "short"},
    {"version": 1, "request_id": "gateway-request-0001", "actor": {"role": "admin"}},
])
def test_gateway_rejects_extra_or_invalid_values(module, body):
    client, service, _, path = module
    assert client.post(path, json=body).status_code == 422
    assert not service.runs()


def test_gateway_method_format_and_disabled_admission(module):
    client, service, _, path = module
    assert client.get(path).status_code == 405
    assert client.post(path, data={"version": "1", "request_id": "gateway-request-0001"}).status_code == 415
    client.app.state.gateway_host._closed = True
    try:
        assert client.post(path, json={"version": 1, "request_id": "gateway-request-0001"}).status_code == 503
        assert not service.runs()
    finally:
        client.app.state.gateway_host._closed = False


def test_gateway_reserved_namespace_and_unknown_action(module):
    client, service, _, path = module
    response = client.post('/v1/gateway/config/endpoints', json={"name":"reserved", "path":"modules/custom", "source_id":"missing", "sql":"SELECT 1"})
    assert response.status_code == 422 and response.json()["code"] == "reserved_path"
    assert client.post('/g/modules/python/import', json={}).status_code == 404
    assert not service.runs()


def test_delegated_identity_requires_task_source_target_and_current_permissions(module):
    client, service, task, path = module
    principals = Principals(service.store)
    admin = Session("", 0, "admin", "admin")
    grants = [{"permission": p, "kind": k, "ids": [i]} for p,k,i in [
        ("task.execute","tasks",task),("read","tasks",task),("source.use","applications","app"),("target.use","targets","local")]]
    body = {"name":"operator", "enabled":True, "password":"SyntheticAa1!", "password_confirmation":"SyntheticAa1!", "grants":grants}
    principals.save(0, "operator", body, admin, create=True)
    token, _ = client.app.state.auth.login("collection:operator", "SyntheticAa1!", "test")
    headers={"Authorization":"Bearer " + token}
    request={"task_id":task,"version":1,"request_id":"gateway-request-0001"}
    response=client.post(path,json=request,headers=headers)
    assert response.status_code == 200, response.text
    service._pool.shutdown(wait=True)
    run_id=response.json()["run"]["id"]
    assert client.get('/g/modules/collection/status?run_id='+run_id,headers=headers).status_code==200
    # Revoke target permission without changing the login. Idempotency cannot bypass it.
    body["grants"]=grants[:-1]
    body.pop("password");body.pop("password_confirmation")
    principals.save(principals.read()["revision"], "operator", body, admin)
    assert client.post(path,json=request,headers=headers).status_code==401
    token, _ = client.app.state.auth.login("collection:operator", "SyntheticAa1!", "test")
    headers={"Authorization":"Bearer " + token}
    assert client.post(path,json=request,headers=headers).status_code==403
    assert len(service.runs())==1


def test_invalid_bearer_never_falls_back_to_admin_cookie(module):
    client, service, _, path = module
    response=client.post(path,json={"version":1,"request_id":"gateway-request-0001"},headers={"Authorization":"Bearer invalid"})
    assert response.status_code==401 and not service.runs()


def test_gateway_ip_policy_also_applies_to_module_actions(module):
    client, service, _, path = module
    gateway=client.app.state.gateway_host.service()
    gateway._access_policy={"enabled":True,"version":1,"allow_cidrs":["127.0.0.1/32"],"deny_cidrs":[]}
    # Test transport has no verifiable IP; forwarded headers must not bypass policy.
    response=client.post(path,json={"version":1,"request_id":"gateway-request-0001"},headers={"X-Forwarded-For":"127.0.0.1"})
    assert response.status_code==403 and response.json()["code"]=="ip_denied"
    assert not service.runs()


def test_gateway_rate_limit_applies_to_receipt_retries_without_duplicate_work(module):
    client, service, _, path = module
    body={"task_id":module[2],"version":1,"request_id":"gateway-request-0001"}
    gateway=client.app.state.gateway_host.service()
    gateway.access.clock=lambda:1.0
    for _ in range(10):
        response=client.post(path,json=body)
        assert response.status_code==200,response.text
    response=client.post(path,json=body)
    assert response.status_code==429 and response.headers["Retry-After"]
    service._pool.shutdown(wait=True)
    assert len(service.runs())==1


def test_legacy_sql_path_collision_is_visible_and_never_silently_overridden(module):
    client, service, _, path = module
    gateway=client.app.state.gateway_host.service()
    gateway.store.save("endpoints", {"name":"legacy SQL", "path":path.removeprefix("/g/"),
                                   "method":"POST", "enabled":True, "source_id":"legacy", "sql":"SELECT 1"})
    workspace=client.get('/v1/gateway/workspace').json()
    assert len(workspace['module_action_conflicts'])==1
    assert workspace['module_action_conflicts'][0]['name']=='legacy SQL'
    response=client.post(path,json={"version":1,"request_id":"gateway-request-0001"})
    assert response.status_code==409 and response.json()['code']=='module_path_conflict'
    assert not service.runs()
