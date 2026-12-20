"""Real ASGI admission/decoding with synthetic business services, never Kingdee writes."""
# ruff: noqa: F811 - imported pytest fixture is injected by parameter name
import asyncio
import base64
import json

import pytest
from test_gateway import credential, gateway  # noqa: F401

from jev_workspace.core.domain.errors import OcrBusyError
from jev_workspace.core.domain.models import (
    CardSide,
    ImageQuality,
    RecognitionResult,
    RecognitionStatus,
)
from jev_workspace.core.services.kingdee import KingdeeRequestError
from jev_workspace.core.vision.image_io import MAX_UPLOAD_BYTES
from jev_workspace.gateway.sql import GatewayError
from jev_workspace.security import Session

EXECUTE = "/g/modules/integration/executions"
COMMAND = "/g/modules/integration/commands"
OCR = "/g/modules/ocr/id-cards/recognitions"


@pytest.fixture
def business(gateway, monkeypatch):
    calls = []
    def trigger(task, *, selector):
        calls.append(("integration", task, selector))
        return {"status": "saved", "command_id": "original-command", "source_record_id": selector["record_id"],
                "trigger_task_id": task, "kingdee_status_verified": False}
    def query(command):
        calls.append(("query", command))
        return {"status": "unknown", "command_id": command}
    def recognize(payload, *, requested_side, recognition_kind=None):
        calls.append(("ocr", len(payload), requested_side))
        return RecognitionResult("synthetic-request", RecognitionStatus.NEEDS_REVIEW, CardSide(requested_side),
            {}, ImageQuality(0.5, 10, 10))
    monkeypatch.setattr(gateway.app.state.kingdee_service, "trigger_task", trigger)
    gateway.app.state.kingdee_service.query_command = query
    monkeypatch.setattr(gateway.app.state.kingdee_service, "query_command", query)
    monkeypatch.setattr(gateway.app.state.recognition_service, "recognize", recognize)
    return gateway, calls


def test_static_routes_reuse_business_callable_and_schema(gateway):
    from fastapi import APIRouter

    from jev_workspace.core.api.integration_trigger import (
        execute_external_task_fixed,
        get_command,
    )
    from jev_workspace.core.api.nx_recognition import recognize_for_nx
    from jev_workspace.gateway.business import register
    router = APIRouter(prefix="/g")
    register(router)
    routes = {route.path: route for route in router.routes}
    for path, endpoint in [(EXECUTE, execute_external_task_fixed), (COMMAND, get_command), (OCR, recognize_for_nx)]:
        assert routes[path].endpoint is endpoint
    paths = gateway.app.openapi()["paths"]
    assert paths[OCR]["post"]["requestBody"] == paths["/v1/nx/id-cards/recognitions"]["post"]["requestBody"]
    assert set(paths[EXECUTE]) == {"post"}
    assert set(paths[COMMAND]) == {"get"}
    catalog = gateway.get("/v1/gateway/actions").json()["items"]
    assert {item["module"] for item in catalog} == {"collection", "integration", "ocr", "dingtalk"}
    fields = {"command_id", "task_id", "target_id", "target_number", "batch_id", "org_code"}
    command_action = next(item for item in catalog if item["path"] == COMMAND)
    assert set(command_action["query"]) == fields
    for path in (COMMAND, "/v1/nx/integration/commands"):
        assert {param["name"] for param in paths[path]["get"]["parameters"]} == fields


@pytest.mark.parametrize("transport", ["json", "query"])
def test_integration_alias_preserves_legacy_response_and_business_identity(business, transport):
    client, calls = business
    payload = {"task_id": "published-task", "record_id": "business-id"}
    kwargs = {"json" if transport == "json" else "params": payload}
    old = client.post("/v1/nx/integration/external-executions", **kwargs)
    new = client.post(EXECUTE, **kwargs)
    assert old.status_code == new.status_code == 200
    assert old.json() == new.json()
    assert new.json()["command_id"] == "original-command"
    assert new.json()["contract_version"] == 2
    assert "responseJson" not in new.json()
    assert calls == [("integration", "published-task", {"record_id": "business-id"}), ("query", "original-command"),
                    ("integration", "published-task", {"record_id": "business-id"}), ("query", "original-command")]
    assert new.headers["X-JEV-Trace"] and new.headers["Cache-Control"] == "no-store"
    log = client.app.state.gateway_host.service().store.logs()[0]
    assert log["endpoint"] == EXECUTE.removeprefix("/g/") and log["caller"] == "admin"
    assert log["status"] == 200 and "business-id" not in json.dumps(log)


def test_trigger_response_includes_verified_target_writeback_fields(business, monkeypatch):
    client, calls = business
    def trigger(task, *, selector):
        calls.append(("integration", task, selector))
        return {"status": "audited", "command_id": "cmd-1", "outbox_id": "cmd-1",
                "trigger_task_id": task, "source_record_id": selector["record_id"],
                "kingdee_fid": "1066873", "kingdee_bill_no": "SUP-1"}
    def verify(command):
        calls.append(("query", command))
        return {"kingdee_fid": "1066873", "kingdee_bill_no": "SUP-1",
                "kingdee_document_status": "C", "kingdee_document_status_name": "已审核",
                "kingdee_status_verified": True, "kingdee_document_exists": True,
                "kingdee_query_status": "verified", "kingdee_entry_ids": [],
                "kingdee_subentry_ids": [{"entity": "Tax", "entry_id": "22", "index": 0,
                                          "parents": [{"entity": "Lines", "entry_id": "11", "index": 0}]}]}
    monkeypatch.setattr(client.app.state.kingdee_service, "trigger_task", trigger)
    monkeypatch.setattr(client.app.state.kingdee_service, "query_command", verify)
    response = client.post(EXECUTE, json={"task_id": "task-a", "record_id": "nx-row-1"})
    assert response.status_code == 200
    body = response.json()
    assert body["contract_version"] == 2
    assert body["record_id"] == "nx-row-1"
    assert body["kingdee_fid"] == "1066873"
    assert body["kingdee_subentry_ids"][0]["parents"][0]["entry_id"] == "11"
    assert body["kingdee_document_status"] == "C"
    assert body["kingdee_status_verified"] is True
    assert "responseJson" not in body
    assert not any(value is None for value in body.values())


def test_gateway_command_lookup_rejects_record_id_without_misrouting(business):
    client, calls = business
    removed = client.get(COMMAND, params={"task_id": "published-task", "record_id": "source-row"})
    assert removed.status_code == 422
    assert removed.json()["error"] == "invalid_command_lookup"
    assert "RecordID 不用于此查询接口" in removed.json()["message"]
    assert not calls

    history = client.get(COMMAND, params={"command_id": "original-command"})
    assert history.status_code == 200
    assert history.json()["lookup_mode"] == "command_id"
    assert calls == [("query", "original-command")]


@pytest.mark.parametrize("failure_code, failure_message, unknown", [
    ("kingdee_save_failed", '字段“采购员”是必填项', False),
    ("kingdee_save_failed", '单据编号重复', False),
    ("kingdee_timeout", '目标响应超时', True),
])
def test_public_dispatch_returns_target_result_and_new_call_needs_no_unlock(
    gateway, monkeypatch, failure_code, failure_message, unknown,
):
    from test_delivery_trigger_regression import configured_service

    from jev_workspace.core.integrations.kingdee.client import KingdeeClientError

    service, target = configured_service(monkeypatch)
    monkeypatch.setattr(gateway.app.state, "kingdee_service", service)
    original_save = target.save
    attempts = []

    def save(**kwargs):
        attempts.append(kwargs)
        if len(attempts) == 1:
            raise KingdeeClientError(failure_code, failure_message, unknown=unknown)
        return original_save(**kwargs)

    target.save = save
    def no_preflight(*_args):
        pytest.fail("A fresh request must not probe any prior target document")
    monkeypatch.setattr(service.targets, "command_document_status", no_preflight)
    payload = {"task_id": "task-po", "record_id": "-7"}
    try:
        rejected = gateway.post(EXECUTE, json=payload)
        assert rejected.status_code == 200 and rejected.json()["success"] is False
        body = rejected.json()
        expected_code = "duplicate_number" if "编号重复" in failure_message else failure_code
        assert body["error_code"] == expected_code and body["failed_operation"] == "save"
        assert body["delivery_status"] == ("unknown" if unknown else "failed")
        if not unknown:
            assert body["error_message"] == failure_message
        assert "manual_review_required" not in body
        assert len(attempts) == 1  # Never retry a write inside the first request.
        old = body["command_id"]
        # Historical reservations from earlier builds must not affect dispatch.
        service.store.claim_trigger("old-source-claim", "old-payload")
        service.store.bind_trigger_claim("old-source-claim", old)
        service.store.put_trigger_key("old-request-key", "old-selector", old)
        command = gateway.get(COMMAND, params={"command_id": old})
        assert command.status_code == 200 and command.json()["error_code"] == expected_code
        monkeypatch.setattr(service.targets, "command_document_status", lambda *_args: {
            "kingdee_status_verified": True, "kingdee_document_status": "B",
        })
        current = gateway.post(EXECUTE, json=payload)
        assert current.status_code == 200
        assert current.json()["command_id"] != old
        assert current.json()["kingdee_fid"] == "9001"
        assert len(attempts) == 2
        assert service.store.get(old)["error_message"] == failure_message
        assert service.store.get_trigger_key("old-request-key")["outbox_id"] == old
    finally:
        service.close()


@pytest.mark.parametrize("request_options", [
    {"json": {"task_id": "t", "record_id": "r", "ignore_lock": True}},
    {"json": {"task_id": "t", "record_id": "r"}, "params": {"task_id": "other"}},
    {"params": [("task_id", "t"), ("task_id", "other"), ("record_id", "r")]},
    {"content": '{"task_id":"t","task_id":"other","record_id":"r"}', "headers": {"Content-Type": "application/json"}},
    {"json": ["t", "r"]},
])
def test_integration_invalid_or_ambiguous_values_never_dispatch(business, request_options):
    client, calls = business
    assert client.post(EXECUTE, **request_options).status_code == 422
    assert not calls


@pytest.mark.parametrize("transport", ["multipart", "base64"])
def test_ocr_above_sql_body_limit_preserves_original_image_contract(business, transport):
    client, calls = business
    payload = b"synthetic-image" * 45000  # 630KB; do not run a real OCR engine.
    kwargs = {"files": {"image": ("test.png", payload, "image/png")}, "data": {"id_card_side": "back"}} if transport == "multipart" else {"data": {"image": base64.b64encode(payload).decode(), "id_card_side": "back"}}
    response = client.post(OCR, **kwargs)
    assert response.status_code == 200, response.text
    assert response.json()["request_id"] == "synthetic-request" and response.json()["side"] == "back"
    assert response.json()["raw_ocr_lines"] == []
    assert calls == [("ocr", len(payload), "back")]
    assert response.headers["X-JEV-Trace"]
    assert response.headers["Cache-Control"] == "no-store"
    log = client.app.state.gateway_host.service().store.logs()[0]
    assert "synthetic-image" not in json.dumps(log)


def test_ocr_original_12mb_limit_and_module_error_are_preserved(business, monkeypatch):
    client, calls = business
    response = client.post(OCR, files={"image": ("x.png", b"x" * (MAX_UPLOAD_BYTES + 1), "image/png")}, data={"id_card_side": "front"})
    assert response.status_code == 413 and response.json()["error"] == "image_limit_exceeded"
    assert response.headers["X-JEV-Trace"] and not calls
    def busy(*args, **kwargs):
        raise OcrBusyError("OCR执行名额已满。")
    monkeypatch.setattr(client.app.state.recognition_service, "recognize", busy)
    response = client.post(OCR, files={"image": ("x.png", b"x", "image/png")}, data={"id_card_side": "front"})
    assert response.status_code == 429 and response.json()["error"] == "ocr_busy"
    assert response.headers["X-JEV-Trace"]


@pytest.mark.parametrize("path", [EXECUTE, OCR])
def test_missing_invalid_query_cookie_or_sql_identity_never_grants_business_access(business, path):
    client, calls = business
    token = client.headers["Authorization"]
    sql = credential(client)
    for headers, params, expected in [({"Authorization": ""}, {}, 401),
        ({"Authorization": "Bearer invalid"}, {}, 401),
        ({"Authorization": token}, {"access_token": "forbidden"}, 401),
        ({"Authorization": "Bearer " + sql["credential"]}, {}, 403)]:
        response = client.post(path, json={}, headers=headers, params=params)
        assert response.status_code == expected, response.text
        assert response.headers["X-JEV-Trace"]
    assert not calls


def test_collection_role_cannot_invoke_other_modules_and_catalog_is_filtered(business, monkeypatch):
    client, calls = business
    monkeypatch.setattr(client.app.state.auth, "get", lambda token: Session("", 9999999999, "operator", "collection"))
    for path in (EXECUTE, OCR):
        assert client.post(path, json={}).status_code == 403
    assert {item["module"] for item in client.get("/v1/gateway/actions").json()["items"]} == {"collection", "dingtalk"}
    assert not calls


def test_ip_disabled_collision_rate_and_capacity_are_shared(business):
    client, calls = business
    host = client.app.state.gateway_host
    service = host.service()
    service._access_policy = {"enabled": True, "version": 1, "allow_cidrs": ["127.0.0.1/32"], "deny_cidrs": []}
    assert client.get(COMMAND, params={"command_id": "c"}, headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 403
    service._access_policy["enabled"] = False
    host._closed = True
    try:
        assert client.get(COMMAND, params={"command_id": "c"}).status_code == 503
    finally:
        host._closed = False
    for _ in range(4):
        assert host._slots.acquire(blocking=False)
    try:
        assert client.get(COMMAND, params={"command_id": "c"}).status_code == 429
    finally:
        for _ in range(4):
            host._slots.release()
    service.store.save("endpoints", {"name": "old", "path": EXECUTE.removeprefix("/g/"), "method": "POST", "enabled": True, "source_id": "old", "sql": "SELECT 1"})
    assert client.post(EXECUTE, json={"task_id": "t", "record_id": "r"}).status_code == 409
    assert not calls
    service.access.clock = lambda: 1.0
    for _ in range(10):
        assert client.get(COMMAND, params={"command_id": "c"}).status_code == 200
    assert client.get(COMMAND, params={"command_id": "c"}).status_code == 429
    assert len(calls) == 10


def test_wrong_method_and_unsupported_format_fail_before_business(business):
    client, calls = business
    assert client.get(EXECUTE).status_code == 405
    assert client.put(OCR, json={}).status_code == 405
    assert client.post(OCR, json={}).status_code == 415
    assert client.post(EXECUTE, data={"task_id": "t", "record_id": "r"}).status_code == 415
    assert client.post(EXECUTE, content=b"x" * 512001, headers={"Content-Type": "application/json"}).status_code == 413
    assert not calls


def test_business_slot_survives_http_waiter_cancellation(gateway):
    async def scenario():
        host = gateway.app.state.gateway_host
        entered, release = asyncio.Event(), asyncio.Event()
        async def action():
            entered.set()
            await release.wait()
            return "finished"
        waiter = asyncio.create_task(host.run_business(action))
        await entered.wait()
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        held = []
        try:
            for _ in range(3):
                assert host._slots.acquire(blocking=False)
                held.append(True)
            with pytest.raises(GatewayError) as denied:
                await host.run_business(action)
            assert denied.value.status == 429
            release.set()
            for _ in range(10):
                await asyncio.sleep(0)
            assert host._slots.acquire(blocking=False)
            held.append(True)
        finally:
            release.set()
            for _ in held:
                host._slots.release()
    asyncio.run(scenario())



def test_template_ocr_and_normalization_share_original_handlers_and_response_formats(business):
    from test_ocr_images import CORNERS, photo
    client, calls = business
    templates = client.get("/g/modules/ocr/templates")
    assert templates.status_code == 200
    template = next(row["id"] for row in templates.json()["items"] if row["kind"] == "identity")
    state = client.get("/g/modules/ocr/status")
    assert state.status_code == 200 and "/g/modules/ocr/recognitions" in state.json()["call_flow"][2]
    form = {"template_id": template, "requested_side": "front", "reveal_sensitive": "false"}
    synthetic = b"synthetic" * 70000
    for path in ("/v1/ocr/recognitions", "/g/modules/ocr/recognitions"):
        response = client.post(path, data=form, files={"image": ("sample.png", synthetic, "image/png")})
        assert response.status_code == 200, response.text
        assert response.json()["processing"]["template_kind"] == "identity"
        assert response.json()["sensitive_data_revealed"] is False
    assert calls == [("ocr", len(synthetic), "front")] * 2
    image = photo() + b"\0" * 600000  # Valid JPEG with padding, above SQL's cap.
    form = {"template_id": template, "corners": CORNERS, "output_type": "binary"}
    old = client.post("/v1/ocr/images/normalize", data=form, files={"image": ("sample.jpg", image, "image/jpeg")})
    new = client.post("/g/modules/ocr/images/normalize", data=form, files={"image": ("sample.jpg", image, "image/jpeg")})
    assert old.status_code == new.status_code == 200
    assert old.content == new.content
    assert new.headers["content-type"] == "image/jpeg" and new.headers["X-JEV-Trace"]
    assert new.headers["cache-control"] == "no-store"
    assert len(calls) == 2  # crop-only never invokes OCR


@pytest.mark.parametrize("path,method", [("/g/modules/ocr/status", "GET"), ("/g/modules/ocr/templates", "GET"),
    ("/g/modules/ocr/recognitions", "POST"), ("/g/modules/ocr/images/normalize", "POST")])
def test_template_gateway_preserves_admin_only_authority(business, path, method):
    client, calls = business
    app = credential(client)
    response = client.request(method, path, headers={"Authorization": "Bearer " + app["credential"]})
    assert response.status_code == 403 and response.headers["X-JEV-Trace"]
    assert not calls


def test_statistics_attribute_gateway_business_calls_to_the_business_not_sql():
    from jev_workspace.dashboard import business_module
    assert business_module(OCR, "POST") == "ocr"
    assert business_module(EXECUTE, "POST") == "integration"
    assert business_module("/g/modules/collection/tasks/t/runs", "POST") == "gateway"
    assert business_module("/g/modules/collection/run", "POST", "dingtalk.attendance") == "dingtalk"
    assert business_module("/g/modules/collection/status", "GET", "database.reader") == "sync"
    assert business_module("/g/modules/dingtalk/organization", "POST") == "dingtalk"
    assert business_module("/g/customer-query", "GET") == "gateway"


def test_stream_admission_auth_limit_disconnect_and_no_payload_audit(business):
    from starlette.requests import Request

    from jev_workspace.core.api.integration_trigger import execute_external_task_fixed
    from jev_workspace.gateway.api import IsolatedRoute
    client, calls = business
    route = IsolatedRoute(EXECUTE, execute_external_task_fixed, methods=["POST"], name="module_integration_execute")
    async def invoke(messages, token):
        consumed = []
        scope = {"type": "http", "http_version": "1.1", "method": "POST", "scheme": "http", "path": EXECUTE,
                 "raw_path": EXECUTE.encode(), "query_string": b"", "headers": [(b"authorization", token.encode()), (b"content-type", b"application/json")],
                 "server": ("testserver", 80), "client": ("127.0.0.1", 1234), "app": client.app}
        async def receive():
            consumed.append(True)
            return messages.pop(0) if messages else {"type": "http.disconnect"}
        result = await route.get_route_handler()(Request(scope, receive))
        return result, len(consumed)
    response, consumed = asyncio.run(invoke([], "Bearer invalid"))
    assert response.status_code == 401 and consumed == 0
    response, _ = asyncio.run(invoke([{"type": "http.request", "body": b"x" * 300000, "more_body": True},
                                     {"type": "http.request", "body": b"x" * 300000, "more_body": False}], client.headers["Authorization"]))
    assert response.status_code == 413
    response, _ = asyncio.run(invoke([{"type": "http.disconnect"}], client.headers["Authorization"]))
    assert response.status_code == 400 and json.loads(response.body)["code"] == "request_disconnected"
    assert not calls


def test_legacy_business_routes_fail_closed_but_management_survives_gateway_disabled(business):
    client, calls = business
    host = client.app.state.gateway_host
    host._closed = True
    try:
        assert client.post(EXECUTE, json={"task_id": "t", "record_id": "r"}).status_code == 503
        assert client.post("/v1/nx/integration/external-executions", json={"task_id": "t", "record_id": "r"}).status_code == 503
        assert client.get("/v1/ocr/status").status_code == 503
        assert client.get("/v1/workspace/ocr/status").status_code == 200
    finally:
        host._closed = False
    assert not calls


def test_business_upload_capacity_is_reserved_before_buffering_body(business):
    from starlette.requests import Request

    from jev_workspace.core.api.integration_trigger import execute_external_task_fixed
    from jev_workspace.gateway.api import IsolatedRoute
    client, calls = business
    route = IsolatedRoute(EXECUTE, execute_external_task_fixed, methods=["POST"], name="module_integration_execute")
    async def scenario():
        entered, release = asyncio.Event(), asyncio.Event()
        reads = 0
        async def receive():
            nonlocal reads
            reads += 1
            entered.set()
            await release.wait()
            return {"type": "http.request", "body": b'{"task_id":"t","record_id":"r"}', "more_body": False}
        def request():
            return Request({"type": "http", "http_version": "1.1", "method": "POST", "scheme": "http", "path": EXECUTE,
                "raw_path": EXECUTE.encode(), "query_string": b"", "headers": [(b"authorization", client.headers["Authorization"].encode()), (b"content-type", b"application/json")],
                "server": ("testserver", 80), "client": ("127.0.0.1", 1234), "app": client.app}, receive)
        host = client.app.state.gateway_host
        from contextlib import AsyncExitStack
        async def call_route():
            current = request()
            async with AsyncExitStack() as stack:
                for key in ("fastapi_middleware_astack", "fastapi_inner_astack", "fastapi_function_astack"):
                    current.scope[key] = stack
                return await route.get_route_handler()(current)
        task = asyncio.create_task(call_route())
        await entered.wait()
        held = 0
        try:
            for _ in range(3):
                assert host._slots.acquire(blocking=False)
                held += 1
            denied = await route.get_route_handler()(request())
            assert denied.status_code == 429 and reads == 1
            assert len(host._business_tasks) == 1 and not calls
        finally:
            for _ in range(held):
                host._slots.release()
            release.set()
            response = await task
            assert response.status_code == 200
        await asyncio.sleep(0)
        assert not host._business_tasks
    asyncio.run(scenario())
    assert calls == [("integration", "t", {"record_id": "r"}), ("query", "original-command")]


def test_cancelled_incomplete_body_is_not_preserved_as_business_work(gateway):
    async def scenario():
        host = gateway.app.state.gateway_host
        entered, cancelled = asyncio.Event(), asyncio.Event()
        async def incomplete_body():
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        waiter = asyncio.create_task(host.run_business(incomplete_body, preserve_on_cancel=lambda: False))
        await entered.wait()
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        await asyncio.wait_for(cancelled.wait(), 5)
        await asyncio.sleep(0)
        assert not host._business_tasks
    asyncio.run(scenario())


def test_shutdown_drains_started_business_before_closing_host(gateway):
    async def scenario():
        host = gateway.app.state.gateway_host
        entered, release = asyncio.Event(), asyncio.Event()
        async def business_work():
            entered.set()
            await release.wait()
            return "committed"
        waiter = asyncio.create_task(host.run_business(business_work))
        await entered.wait()
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        shutdown = asyncio.create_task(host.aclose())
        await asyncio.sleep(0)
        assert host._closed and not shutdown.done()
        with pytest.raises(GatewayError) as refused:
            await host.run_business(business_work)
        assert refused.value.code == "gateway_disabled"
        release.set()
        await asyncio.wait_for(shutdown, 5)
        assert not host._business_tasks
    asyncio.run(scenario())


def test_visual_fixture_uses_current_authoritative_action_catalog():
    from pathlib import Path

    from jev_workspace.gateway.actions import CATALOG
    fixture = Path(__file__).parents[2] / "frontend/tests/fixtures/gateway-business-actions.json"
    assert json.loads(fixture.read_text(encoding="utf-8")) == list(CATALOG)

@pytest.mark.parametrize("transport", ["json", "query"])
def test_explicit_business_number_reaches_service_without_becoming_record_id(business, monkeypatch, transport):
    client, calls = business
    def trigger(task, *, selector):
        calls.append((task, selector))
        return {"status":"saved", "trigger_task_id":task, "command_id":"business-command"}
    monkeypatch.setattr(client.app.state.kingdee_service, "trigger_task", trigger)
    payload = {"task_id":"t", "business_no":"CGDD000003"}
    response = client.post(EXECUTE, **({"json":payload} if transport == "json" else {"params":payload}))
    assert response.status_code == 200, response.text
    assert calls == [("t", {"business_no":"CGDD000003"}), ("query", "business-command")]
    assert "record_id" not in response.json()


@pytest.mark.parametrize("payload", [
    {"task_id":"t"},
    {"task_id":"t","record_id":"r","business_no":"B"},
    {"task_id":"t","business_no":" "},
    {"task_id":"t","business_no":"B\n"},
    {"task_id":" ","record_id":"r"},
    {"task_id":"t","business_no":12},
    {"task_id":"t","business_no":True},
])
def test_external_selector_invalid_json_never_dispatches(business,payload):
    client,calls=business
    assert client.post(EXECUTE,json=payload).status_code == 422
    assert calls == []


@pytest.mark.parametrize("query", [
    [("task_id","t")],
    [("task_id","t"),("record_id","r"),("business_no","B")],
    [("task_id","t"),("business_no"," ")],
    [("task_id","t"),("business_no","B\n")],
    [("task_id","t"),("business_no","B"),("business_no","B2")],
])
def test_external_selector_invalid_query_never_dispatches(business,query):
    client,calls=business
    assert client.post(EXECUTE,params=query).status_code == 422
    assert calls == []


def test_business_selector_rejection_preserves_parameter_name(business,monkeypatch):
    client,_=business
    def reject(*args,**kwargs):
        raise KingdeeRequestError("当前任务只允许record_id")
    monkeypatch.setattr(client.app.state.kingdee_service,"trigger_task",reject)
    response=client.post(EXECUTE,json={"task_id":"t","business_no":"B"})
    assert response.status_code == 200 and response.json()["success"] is False
    details=response.json()["details"]
    assert details["business_no"] == "B"
    assert "source_record_id" not in details

@pytest.mark.parametrize('status,reason,code,http', [
    ('saved', '', None, 200),
    ('failed', 'FNumber为01.01.02的编码重复\r\n', 'duplicate_number', 200),
    ('failed', '上级分组不存在', 'kingdee_group_save_failed', 200),
    ('unknown', '编码重复', 'timeout', 200),
])
def test_gateway_material_group_delivery(business, monkeypatch, status, reason, code, http):
    client, calls = business
    def trigger(task, *, selector):
        calls.append(('write', task, selector))
        return {'status':status, 'trigger_task_id':task, 'source_record_id':selector['record_id'],
                'document_type':'material_group', 'command_id':'cmd-1',
                'kingdee_fid':'7' if status == 'saved' else None,
                'kingdee_save_status':'success' if status == 'saved' else status,
                'error_code':'kingdee_group_save_failed' if status == 'failed' else code,
                'error_message':reason}
    monkeypatch.setattr(client.app.state.kingdee_service, 'trigger_task', trigger)
    response = client.post(EXECUTE, json={'task_id':'group', 'record_id':'123'})
    assert response.status_code == http
    body = response.json()
    assert body['delivery_status'] == status and body.get('error_code') == code
    assert not {'kingdee_status_verified', 'kingdee_query_status', 'kingdee_document_status',
                'nx_writeback_persisted', 'kingdee_status_checked_at'} & body.keys()
    assert calls == [('write', 'group', {'record_id':'123'})] + ([('query', 'cmd-1')] if status == 'saved' else [])
    if status == 'saved':
        assert body['kingdee_fid'] == '7' and body['message'] == '新增成功。'
    else:
        assert 'kingdee_fid' not in body
        assert (reason.strip() in body['message']) if status == 'failed' else ('未确认' in body['message'])


def test_unconfirmed_target_read_does_not_claim_found_or_missing(business, monkeypatch):
    client, _ = business
    monkeypatch.setattr(client.app.state.kingdee_service, 'query_target',
                        lambda *args, **kwargs: {'kingdee_document_exists': None})
    response = client.get(COMMAND, params={'task_id': 'group', 'target_number': 'G01'})
    assert response.status_code == 502
    assert response.json()['error'] == 'target_query_failed'
    assert 'nx_writeback_persisted' not in response.json()['details']


@pytest.mark.parametrize('transport', ['json','params'])
@pytest.mark.parametrize('selector', ['business_no','record_id'])
def test_mutation_request_never_downgrades_to_insert(business, monkeypatch, transport, selector):
    client, calls = business
    def trigger(task, *, selector, operation):
        calls.append((task, selector, operation))
        return {'status':'completed', 'command_id':'del', 'response':{'mutation':{'operation':operation}}}
    monkeypatch.setattr(client.app.state.kingdee_service, 'trigger_task', trigger)
    payload = {'task_id':'task', selector:'r', 'operation':'delete'}
    response = client.post(EXECUTE, **{transport:payload})
    assert response.status_code == 200 and response.json()['delivery_status'] == 'deleted'
    assert calls == [('task',{selector:'r'},'delete'), ('query','del')]
    for bad in ['', 'drop', 'delete,insert']:
        invalid = client.post(EXECUTE, **{transport:{**payload, 'operation':bad}})
        assert invalid.status_code == 422 and 'operation' in invalid.json()['message']
        assert '网关配置' not in invalid.text
    assert client.post(EXECUTE, json=payload, params={'operation':'insert'}).status_code == 422
    assert len(calls) == 2


def test_gateway_current_data_resubmission(gateway, monkeypatch):
    from test_org_delivery import routed
    from test_org_fanout import mock_views
    isolated = routed.__wrapped__(monkeypatch)
    service, targets = next(isolated)
    try:
        mock_views(monkeypatch, targets)
        monkeypatch.setattr(gateway.app.state, "kingdee_service", service)
        targets["02"].case = "failed"
        body = {"task_id":"org-supplier", "record_id":"7", "org_codes":["01","02"]}
        result=gateway.post(EXECUTE,json=body)
        assert result.status_code==200 and result.json()["success"] is False
        assert result.json()["delivery_status"]=="partial_success"
        targets["02"].case="ok"
        assert gateway.post(EXECUTE,json=body).json()["success"] is True
        assert [len(x.calls) for x in targets.values()]==[1,2]
        assert gateway.get(COMMAND,params={"batch_id":"test-0007","task_id":"wrong"}).status_code==422
        assert gateway.get(COMMAND,params={"batch_id":"test-0007","org_code":["02","02"]}).status_code==422
    finally:
        isolated.close()
