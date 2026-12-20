"""Route-level collection authorization with synthetic config, never source I/O."""
import time
from copy import deepcopy

import pytest
from conftest import PASSWORD as ADMIN_PASSWORD
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from jev_workspace.collection.api import router
from jev_workspace.collection.authorization import CLASSIFIED, require_collection
from jev_workspace.collection.principals import Principals
from jev_workspace.collection.resources import Resources
from jev_workspace.collection.service import RUNS_KEY
from jev_workspace.security import Session

PASSWORD = "SyntheticRouteAa1!"
ADMIN = Session("unused", time.time() + 1800, "admin", "admin")


def grants(permission, kind, *ids):
    return {"permission": permission, "kind": kind, "ids": list(ids)}


@pytest.fixture
def domain(client):
    store = client.app.state.kingdee_service.store
    resources = Resources(store)
    for n in ("a", "b"):
        resources.save_resource(resources.read()["revision"], "applications", "app-" + n,
                                {"name": "Private application " + n, "app_key": "key-" + n, "app_secret": "SyntheticSecret"})
        resources.save_resource(resources.read()["revision"], "targets", "target-" + n,
                                {"name": "Private target " + n, "engine": "sqlite"})
    tasks = []
    for n in ("a", "b"):
        definition = {"name": "Private task " + n, "source": {"kind": "dingtalk.attendance", "application_ref": "app-" + n},
                      "execution": {"lifecycle": "finite", "invocation": "manual"},
                      "sink": {"connection_ref": "target-" + n, "table": "DingDingAttendanceRecordTable"}}
        item = resources.save(resources.read()["revision"], definition)["item"]
        resources.publish(resources.read()["revision"], item["id"])
        tasks.append(item["id"])
    store.put_setting(RUNS_KEY, [{"id": "run-" + n, "task_id": task, "status": "completed", "message": "private"}
                                for n, task in zip(("a", "b"), tasks)])
    principals = Principals(store)
    client.app.state.auth.collection_accounts = lambda: principals
    return client, resources, principals, tasks


def account(domain, rights=(), identifier="operator"):
    client, _, principals, _ = domain
    principals.save(principals.read()["revision"], identifier,
                    {"name": identifier, "enabled": True, "password": PASSWORD,
                     "password_confirmation": PASSWORD, "grants": list(rights)}, ADMIN, create=True)
    token, _ = client.app.state.auth.login("collection:" + identifier, PASSWORD, identifier)
    return {"Authorization": "Bearer " + token}


def test_every_collection_route_has_explicit_classification():
    names = {route.name for route in router.routes}
    assert names <= CLASSIFIED, names - CLASSIFIED


def test_lists_filter_tasks_runs_resources_and_schedule_metadata(domain):
    client, _resources, _, tasks = domain
    headers = account(domain, [grants("read", "tasks", tasks[0]), grants("read", "applications", "app-a")])
    service = client.app.state.collection_service
    service._schedule_errors = {tasks[0]: "visible-error", tasks[1]: "hidden-error"}
    result = client.get("/v1/collection/tasks", headers=headers).json()
    assert [v["id"] for v in result["items"]] == [tasks[0]]
    assert result["schedule"]["errors"] == {tasks[0]: "visible-error"}
    result = client.get("/v1/collection/resources", headers=headers).json()
    assert [v["id"] for v in result["applications"]] == ["app-a"]
    assert result["targets"] == []
    assert "protected_secret" not in str(result) and "key-b" not in str(result)
    assert [v["id"] for v in client.get("/v1/collection/runs", headers=headers).json()["items"]] == ["run-a"]
    no_rights = account(domain, identifier="empty")
    for path, key in (("tasks", "items"), ("runs", "items"), ("resources", "applications")):
        assert client.get("/v1/collection/" + path, headers=no_rights).json()[key] == []


@pytest.mark.parametrize("path,method", [
    ("/applications/item?identifier=app-a", "put"), ("/targets/item?identifier=target-a", "put"), ("/databases/item?identifier=db", "put"),
    ("/resources/item?kind=applications&identifier=app-a", "delete"), ("/applications/test?identifier=app-a", "post"), ("/targets/test?identifier=target-a", "post"),
    ("/targets/ddl?identifier=target-a", "get"), ("/targets/initialize?identifier=target-a", "post"),
    ("/targets/table/initialize?identifier=target-a", "post"), ("/targets/table/preview?identifier=target-a", "post"),
    ("/databases/test?identifier=db", "post"), ("/databases/tables?identifier=db", "get"), ("/databases/describe?identifier=db", "post"),
     ("/runs/cancel?identifier=run-a", "post"),
    ("/resources/credentials?kind=applications&identifier=app-a", "get"), ("/resources/credentials/rotate?kind=applications&identifier=app-a", "post"),
    ("/legacy/preview", "get"), ("/legacy/import", "post"), ("/legacy/handover", "get"), ("/legacy/handover", "post"),
    ("/credential-audit", "get"), ("/principals", "get"), ("/principals", "post"),
    ("/principals/item?identifier=operator", "put"), ("/principals/archive?identifier=operator", "post"),
])
def test_no_grants_denies_before_resource_validation_or_side_effect(domain, path, method):
    client, resources, principals, _ = domain
    headers = account(domain)
    before = deepcopy(resources.read()), deepcopy(principals.read())
    response = client.request(method, "/v1/collection" + path, headers=headers, **({} if method == "get" else {"json": {}}))
    assert response.status_code == 403, response.text
    assert (resources.read(), principals.read()) == before


def test_unclassified_future_handler_is_denied_by_default(domain):
    client, _, _, _ = domain; headers = account(domain)
    extra = APIRouter(dependencies=[Depends(require_collection)])
    @extra.get("/v1/collection/future-operation")
    def future_operation():
        pytest.fail("unclassified handler executed")
    isolated = FastAPI(); isolated.state = client.app.state; isolated.include_router(extra)
    with TestClient(isolated) as probe:
        assert probe.get("/v1/collection/future-operation", headers=headers).status_code == 403


def test_publish_and_run_require_source_and_target_use_in_addition_to_task_grant(domain, monkeypatch):
    client, resources, _principals, tasks = domain
    task = tasks[0]
    rights = [grants("task.publish", "tasks", task), grants("task.execute", "tasks", task)]
    headers = account(domain, rights)
    def unexpected(*args, **kwargs):
        pytest.fail("unauthorized execution reached service")
    monkeypatch.setattr(client.app.state.collection_service, "publish", unexpected)
    monkeypatch.setattr(client.app.state.collection_service, "start", unexpected)
    for tail, body in (("publish", {"expected_revision": resources.read()["revision"]}), ("run", {"version": 1})):
        response = client.post(f"/v1/collection/tasks/{tail}?identifier={task}", json=body, headers=headers)
        assert response.status_code == 403
    assert client.post(f"/v1/collection/tasks/run?identifier={tasks[1]}", json={"version": 1}, headers=headers).status_code == 403


def test_authorized_publisher_passes_only_its_specific_references(domain, monkeypatch):
    client, resources, _, tasks = domain
    headers = account(domain, [grants("task.publish", "tasks", tasks[0]),
                              grants("source.use", "applications", "app-a"), grants("target.use", "targets", "target-a")])
    calls = []
    monkeypatch.setattr(client.app.state.collection_service, "publish", lambda revision, identifier, **kwargs: calls.append(identifier) or {"ok": True})
    response = client.post(f"/v1/collection/tasks/publish?identifier={tasks[0]}", headers=headers, json={"expected_revision": resources.read()["revision"]})
    assert response.status_code == 200, response.text
    assert calls == [tasks[0]]
    assert client.post(f"/v1/collection/tasks/run?identifier={tasks[0]}", headers=headers, json={"version": 1}).status_code == 403


def test_create_requires_explicit_all_task_edit_and_cannot_bind_hidden_source(domain):
    client, resources, _, tasks = domain
    definition = resources.read()["tasks"][tasks[0]]["draft"]
    headers = account(domain, [grants("task.edit", "tasks", tasks[0]), grants("source.use", "applications", "app-a"), grants("target.use", "targets", "target-a")])
    response = client.post("/v1/collection/tasks", headers=headers, json={"expected_revision": resources.read()["revision"], "definition": definition})
    assert response.status_code == 403
    broad = account(domain, [grants("task.edit", "tasks", "*"), grants("source.use", "applications", "app-a"), grants("target.use", "targets", "target-a")], "editor")
    bad = definition | {"source": {"kind": "dingtalk.attendance", "application_ref": "app-b"}}
    response = client.post("/v1/collection/tasks", headers=broad, json={"expected_revision": resources.read()["revision"], "definition": bad})
    assert response.status_code == 403
    response = client.post("/v1/collection/tasks", headers=broad, json={"expected_revision": resources.read()["revision"], "definition": definition})
    assert response.status_code == 201, response.text


def test_checkpoint_ownership_and_partial_references_are_checked(domain):
    client, resources, _, _ = domain
    rights = [grants("task.edit", "tasks", "*"), grants("source.use", "applications", "app-a")]
    first = account(domain, rights)
    second = account(domain, rights, "other")
    editor = {"kind": "dingtalk.attendance", "values": {"name": "private draft", "application_ref": "app-a"}}
    response = client.post("/v1/collection/checkpoints", headers=first, json={"expected_revision": resources.read()["revision"], "editor": editor})
    assert response.status_code == 201, response.text
    checkpoint = response.json()["item"]; identifier = checkpoint["id"]
    assert checkpoint["owner"] == "collection:operator"
    assert [v["id"] for v in client.get("/v1/collection/tasks", headers=first).json()["checkpoints"]] == [identifier]
    assert client.get("/v1/collection/tasks", headers=second).json()["checkpoints"] == []
    for method in ("put", "delete"):
        body = {"expected_revision": resources.read()["revision"]} | ({"editor": editor} if method == "put" else {})
        assert client.request(method, "/v1/collection/checkpoints/item?identifier=" + identifier, headers=second, json=body).status_code == 403
    bad = editor | {"values": {"application_ref": "app-b"}}
    assert client.put("/v1/collection/checkpoints/item?identifier=" + identifier, headers=first, json={"expected_revision": resources.read()["revision"], "editor": bad}).status_code == 403
    legacy = resources.save_checkpoint(resources.read()["revision"], editor)["item"]
    assert client.request("delete", "/v1/collection/checkpoints/item?identifier=" + legacy["id"], headers=first, json={"expected_revision": resources.read()["revision"]}).status_code == 403


def test_ddl_requires_explicit_ddl_and_target_use(domain, monkeypatch):
    client, resources, _, _ = domain
    headers = account(domain, [grants("target.ddl", "targets", "target-a")])
    before = resources.read()
    target_file = client.app.state.settings.root / "JEV_SC.db"
    before_bytes = target_file.read_bytes() if target_file.exists() else None
    response = client.post("/v1/collection/targets/initialize?identifier=target-a", headers=headers, json={"expected_revision": before["revision"], "confirm": True})
    assert response.status_code == 403
    assert resources.read() == before
    assert (target_file.read_bytes() if target_file.exists() else None) == before_bytes


def test_source_manager_cannot_leak_unreadable_tasks_through_rotation_preview(domain):
    client, _, _, tasks = domain
    headers = account(domain, [grants("source.manage", "applications", "app-a")])
    response = client.get("/v1/collection/resources/credentials?kind=applications&identifier=app-a", headers=headers)
    assert response.status_code == 403
    assert tasks[0] not in response.text and "Private task" not in response.text


def test_admin_provisioning_csrf_cas_and_no_automatic_privileges(domain):
    client, _, principals, _ = domain
    response = client.post("/v1/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
    csrf = {"X-JEV-CSRF": response.json()["csrf_token"]}
    body = {"expected_revision": 0, "id": "new-user", "definition": {"name": "new-user", "password": PASSWORD, "password_confirmation": PASSWORD}}
    assert client.post("/v1/collection/principals", json=body).status_code == 403
    response = client.post("/v1/collection/principals", json=body, headers=csrf)
    assert response.status_code == 201, response.text
    assert not response.json()["item"]["enabled"]
    assert response.json()["item"]["grants"] == []
    assert PASSWORD not in response.text and "password_hash" not in response.text
    assert client.post("/v1/collection/principals", json=body, headers=csrf).status_code == 409
    assert client.post("/v1/collection/principals/archive?identifier=new-user", json={"expected_revision": 1}, headers=csrf).status_code == 422
    assert client.post("/v1/collection/principals/archive?identifier=new-user", json={"expected_revision": 1, "confirm": True}, headers=csrf).status_code == 200
    assert principals.account("collection:new-user") is None


def test_cookie_auth_uses_same_origin_csrf_and_header_never_falls_back(domain):
    client, _, _, _ = domain; headers = account(domain, [grants("source.manage", "applications", "app-new")])
    token = headers["Authorization"].split(" ", 1)[1]
    from jev_workspace.security import COOKIE_NAME
    client.cookies.set(COOKIE_NAME, token)
    assert client.get("/v1/collection/permissions").status_code == 200
    assert client.get("/v1/collection/permissions", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert client.get("/v1/collection/permissions", headers={"Origin": "http://evil.invalid"}).status_code == 403
    response = client.put("/v1/collection/applications/item?identifier=app-new", json={})
    assert response.status_code == 403 and "CSRF" in response.text


def test_admin_audit_archive_csrf_confirmation_and_stale_preview(domain):
    client, _, principals, _ = domain
    account(domain)
    login = client.post('/v1/auth/login', json={'username':'admin','password':ADMIN_PASSWORD})
    csrf = {'X-JEV-CSRF':login.json()['csrf_token']}
    preview = client.get('/v1/collection/principal-audit/preview').json()
    body = {'expected_revision':preview['revision'],'fingerprint':preview['fingerprint'],'confirm':True}
    route = '/v1/collection/principal-audit/archive'
    assert client.post(route,json=body).status_code == 403
    assert client.post(route,json=body|{'confirm':False},headers=csrf).status_code == 422
    assert client.post(route,json=body|{'confirm':1},headers=csrf).status_code == 422
    result = client.post(route,json=body,headers=csrf)
    assert result.status_code == 200, result.text
    assert client.post(route,json=body,headers=csrf).status_code == 409
    page = client.get('/v1/collection/principal-audit',params={'archive_id':result.json()['archive_id']})
    assert page.status_code == 200 and page.json()['integrity_verified']
    assert 'password_hash' not in page.text and PASSWORD not in page.text
    for params in ({'offset':-1},{'offset':10001},{'archive_id':'../sqlite.db'}):
        assert client.get('/v1/collection/principal-audit',params=params).status_code == 422


@pytest.mark.parametrize('route,method', [('principal-audit','get'),('principal-audit/preview','get'),('principal-audit/archive','post')])
def test_audit_routes_reject_collection_and_anonymous(domain, route, method):
    client, _, _, _ = domain
    assert getattr(client,method)('/v1/collection/'+route).status_code == 401
    headers = account(domain)
    assert getattr(client,method)('/v1/collection/'+route,headers=headers).status_code == 403


def test_retirement_is_owner_only_before_metadata_is_read(domain):
    client, _, _, _ = domain
    headers = account(domain)
    for method in ('get', 'post'):
        response = getattr(client, method)('/v1/collection/maintenance/retired-mqtt', headers=headers)
        assert response.status_code == 403


def test_target_backups_require_admin_not_merely_target_usage(domain):
    client, _, _, _ = domain
    headers=account(domain)
    for method in ("get", "post"):
        assert getattr(client,method)("/v1/collection/targets/backup?identifier=target-a",headers=headers).status_code==403


def test_personnel_discovery_uses_application_grant_not_admin_proxy(domain, monkeypatch):
    from jev_workspace.collection import api
    client, resources, _, _ = domain
    calls = []
    monkeypatch.setattr(api, "discover", lambda repository, body: calls.append(body.application_ref) or {"items": []})
    headers = account(domain, [grants("source.use", "applications", "app-a")])
    body = {"expected_revision": resources.read()["revision"], "application_ref": "app-b", "confirm": True}
    assert client.post("/v1/collection/people/dingtalk", headers=headers, json=body).status_code == 403
    assert not calls
    assert client.post("/v1/collection/people/dingtalk", headers=headers, json=body | {"application_ref": "app-a"}).status_code == 200
    assert calls == ["app-a"]


def test_domain_filters_narrow_but_do_not_grant_access(domain):
    client, resources, _, tasks = domain
    rights = [grants('read','tasks',tasks[0]),grants('read','applications','app-a'),grants('read','targets','target-a')]
    headers = account(domain, rights)
    before = deepcopy(resources.read())
    def read(path):
        response=client.get('/v1/collection/'+path,headers=headers)
        assert response.status_code==200
        return response.json()
    assert read('permissions')['domains']==['dingtalk']
    assert read('tasks?domain=sync')['items']==[]
    assert [item['id'] for item in read('tasks?domain=dingtalk')['items']]==tasks[:1]
    assert [item['id'] for item in read('resources?domain=dingtalk')['applications']]==['app-a']
    other = read('resources?domain=sync')
    assert other['applications']==[] and [t['id'] for t in other['targets']]==['target-a']
    for query in ['domain=bad','domain=dingtalk&domain=sync']:
        assert client.get('/v1/collection/tasks?'+query,headers=headers).status_code==422
    assert before==resources.read()


def test_run_projection_uses_adapter_or_exact_release_and_never_guesses(domain):
    client, _, _, tasks = domain
    headers=account(domain,[grants('read','tasks',tasks[0])])
    client.app.state.kingdee_service.store.put_setting(RUNS_KEY, [
        {'id':'old','task_id':tasks[0],'version':1,'status':'completed'},
        {'id':'new','task_id':tasks[0],'version':2,'status':'completed','adapter':{'id':'database.reader'}},
        {'id':'missing','task_id':tasks[0],'version':3,'status':'completed'},
        {'id':'unauthorized','task_id':tasks[1],'version':1,'status':'completed'}])
    for name, expected in [('sync','new'),('dingtalk','old')]:
        page=client.get('/v1/collection/runs?domain='+name,headers=headers).json()
        assert [item['id'] for item in page['items']]==[expected]
