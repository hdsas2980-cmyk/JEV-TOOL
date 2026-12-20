"""Gateway-only management and execution routes."""
import asyncio
import ipaddress
import json
import logging
import re
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import parse_qsl, quote

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import ValidationError
from starlette.requests import ClientDisconnect

from jev_workspace.core.domain.errors import RecognitionError
from jev_workspace.security import require_admin

from .business import POLICIES, actor_for, admit, body_limit, register, validate_body
from .host import GatewayHost
from .models import (
    AccessPolicyInput,
    AppInput,
    AppPasswordInput,
    EndpointInput,
    GroupInput,
    ImportInput,
    ImportMappingInput,
    ParseInput,
    PreviewInput,
    SourceInput,
    StateInput,
    VersionInput,
)
from .sql import GatewayError, compile_endpoint_sql

logger = logging.getLogger(__name__)


class IsolatedRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        business = POLICIES.get(self.name)
        async def isolated(request):
            response, status, code = None, 503, "gateway_unavailable"
            started = time.monotonic()
            audit = None
            if business or request.url.path.startswith("/g/"):
                try:
                    client_ip = str(ipaddress.ip_address(request.client.host)) if request.client else ""
                except ValueError:
                    client_ip = ""  # Test transports / non-IP peers, never trust Forwarded headers.
                audit_path = business["path"] if business else request.url.path
                audit = {"endpoint": audit_path.removeprefix("/g/")[:160], "caller": "unverified",
                         "trace_id": uuid.uuid4().hex, "method": request.method, "client_ip": client_ip, "row_count": 0}
                request.state.gateway_audit = audit
            try:
                if audit is not None:
                    request.app.state.gateway_host.service().check_client_ip(audit["client_ip"])
                if len(request.scope.get("query_string", b"")) > 512_000:
                    raise GatewayError("请求超过网关512KB上限。", 413, "request_limit")
                limit = 512_000
                if business:
                    actor = actor_for(request)
                    if audit is not None:
                        audit["caller"] = actor.username
                    await request.app.state.gateway_host.run(lambda service: admit(service, actor, business, path_params=request.path_params))
                    limit = body_limit(request, business)
                handler_started = False
                async def dispatch():
                    nonlocal handler_started
                    if request.method in {"POST", "PUT", "PATCH"} or business:
                        chunks, size = [], 0
                        async for chunk in request.stream():
                            size += len(chunk)
                            if size > limit:
                                raise GatewayError("请求超过当前接口大小上限。" if business else "请求超过网关 512KB 上限。", 413, "request_limit")
                            chunks.append(chunk)
                        request._body = b"".join(chunks)
                        if business:
                            validate_body(request._body, request, business)
                    handler_started = True
                    return await handler(request)
                response = (await request.app.state.gateway_host.run_business(dispatch, preserve_on_cancel=lambda: handler_started)
                            if business else await dispatch())
                status, code = response.status_code, "ok" if response.status_code < 400 else "module_error" if business else "ok"
            except GatewayError as error:
                status, code = error.status, error.code
                headers = {"Retry-After": str(error.retry_after)} if error.retry_after else {}
                if status == 401:
                    headers["WWW-Authenticate"] = "Bearer"
                response = JSONResponse({"detail": error.message, "code": error.code}, status_code=status, headers=headers)
            except (ValidationError, RequestValidationError) as error:
                status, code = 422, "validation_error"
                fields = [".".join(map(str, x["loc"])) for x in error.errors()]
                if business and business["id"] in {"integration.execute", "integration.command"}:
                    # Show the invalid parameter, never the caller's raw body or validation input.
                    from jev_workspace.core.integrations.trigger_guard import OPERATION_OPTIONS
                    action = ("请使用 task_id + record_id 或 task_id + business_no，定位值使用非空字符串；"
                              "组织任务在 JSON 传 org_code 或主数据 org_codes（2–5 个不同组织），不能混用；"
                              f"operation 只能是 {OPERATION_OPTIONS}。" if business["method"] == "POST" else
                              "请传 batch_id（可加 org_code）、command_id，或 task_id 配合 target_id、target_number 中的一个。")
                    message = f"集成接口请求参数不正确：{'、'.join(fields)}。{action}"
                    response = JSONResponse({"error": "invalid_parameters", "message": message, "detail": message,
                                             "fields": fields, "action": action,
                                             "details": {"stage": "request", "new_dispatch_started": False}}, status_code=422)
                else:
                    response = JSONResponse({"detail": "网关配置字段不正确。", "fields": fields}, status_code=422)
            except asyncio.CancelledError:
                status, code = 499, "client_cancelled"
                raise
            except ClientDisconnect:
                status, code = 400, "request_disconnected"
                response = JSONResponse({"detail": "请求传输已中断，未完成本次读取。", "code": code}, status_code=status)
            except RecognitionError as error:
                status, code = error.status_code, error.code
                response = await request.app.exception_handlers[RecognitionError](request, error)
            except HTTPException as error:
                status, code = error.status_code, "http_error"
                if not business:
                    raise
                response = JSONResponse({"detail": error.detail}, status_code=status, headers=error.headers)
            except Exception:  # noqa: BLE001 - isolate every unexpected gateway failure
                logger.warning("Gateway request failed; inspect operation status before retrying")
                response = JSONResponse({"detail": "网关操作暂不可用；其他模块不受影响。如为写入请核查结果，勿直接重试。", "code": "gateway_unavailable"}, status_code=503)
            finally:
                if business and response is not None:
                    response.headers["Cache-Control"] = "no-store"
                    response.headers["Pragma"] = "no-cache"
                    if not request.url.path.startswith("/g/"):
                        replacement = business["path"]
                        for key, value in request.path_params.items():
                            replacement = replacement.replace("{" + key + "}", quote(str(value), safe=""))
                        response.headers["X-JEV-Deprecated"] = "true"
                        response.headers["X-JEV-Replacement"] = replacement
                        response.headers["Link"] = f'<{replacement}>; rel="successor-version"'
                if audit is not None:
                    entry = dict(audit, status=status, code=code, duration_ms=round((time.monotonic()-started)*1000))
                    await request.app.state.gateway_host.record_http(entry)
                    if response is not None:
                        response.headers["X-JEV-Trace"] = audit["trace_id"]
            return response
        return isolated


def install(app, settings):
    host = GatewayHost(settings)
    app.state.gateway_host = host
    router = APIRouter(prefix="/v1/gateway", tags=["gateway"], route_class=IsolatedRoute)
    public = APIRouter(prefix="/g", tags=["gateway-call"], route_class=IsolatedRoute)

    @router.get("/status")
    async def status(request: Request):
        require_admin(request)
        if not host.settings.gateway_enabled:
            return {"enabled": False, "ready": False, "message": "网关已隔离关闭", "isolated": True}
        await host.run(lambda service: service.store.list("groups"))
        return {"enabled": True, "ready": True, "isolated": True}

    @router.get("/actions")
    async def module_actions(request: Request):
        from jev_workspace.security import require_management_session

        from .actions import CATALOG
        current = require_management_session(request, roles=("admin", "collection"))
        return {"enabled": host.settings.gateway_enabled,
                "items": [item for item in CATALOG if current.role == "admin" or item["module"] in {"collection", "dingtalk"}],
                "rate_limit_per_minute": 60, "rate_limit_burst": 10}

    @router.get("/workspace")
    async def workspace(request: Request):
        require_admin(request)
        return await host.run(lambda service: service.bootstrap())

    @router.post("/config/{kind}")
    async def create_config(request: Request, kind: str, payload: dict):
        require_admin(request)
        return await host.run(lambda service: save(service, kind, payload))

    @router.put("/config/{kind}/{key}")
    async def update_config(request: Request, kind: str, key: str, payload: dict):
        require_admin(request)
        return await host.run(lambda service: save(service, kind, payload, key))

    def save(service, kind, payload, key=None):
        if kind == "sources":
            return service.save_source(SourceInput.model_validate(payload), key)
        if kind == "endpoints":
            return service.save_endpoint(EndpointInput.model_validate(payload), key)
        if kind == "apps":
            return service.save_app(AppInput.model_validate(payload), key)
        if kind == "groups":
            model = GroupInput.model_validate(payload)
            return service.store.save(kind, model.model_dump(exclude={"version"}), key, model.version)
        raise GatewayError("配置类型不存在。", 404)

    @router.delete("/config/{kind}/{key}")
    async def delete_config(request: Request, kind: str, key: str, version: int = Query(ge=1)):
        require_admin(request)
        if kind not in {"sources", "endpoints", "groups", "apps"}:
            raise GatewayError("配置类型不存在。", 404)
        await host.run(lambda service: service.store.delete(kind, key, version))
        return {"deleted": True}

    @router.post("/endpoints/{key}/state")
    async def change_state(request: Request, key: str, payload: StateInput):
        require_admin(request)
        return await host.run(lambda service: service.toggle(key, payload))

    @router.post("/sources/test-draft")
    async def test_source_draft(request: Request, payload: SourceInput, source_id: str | None = Query(default=None, max_length=64)):
        require_admin(request)
        return await host.run(lambda service: service.test_source_draft(payload, source_id))

    @router.post("/sources/{key}/test")
    async def test_source(request: Request, key: str):
        require_admin(request)
        return await host.run(lambda service: service.runner.test(service.store.get("sources", key)))

    @router.get("/sources/{key}/catalog")
    async def catalog(request: Request, key: str, table: str | None = Query(default=None, max_length=260), q: str = Query(default="", max_length=128)):
        require_admin(request)
        items = await host.run(lambda service: service.runner.catalog(service.store.get("sources", key), table, q))
        return {"items": items if table else items[:300], "truncated": not table and len(items) > 300}

    @router.post("/sql/parse")
    async def parse(request: Request, payload: ParseInput):
        require_admin(request)
        def action(service):
            names = {item.parameter for item in payload.conditions}
            plan = compile_endpoint_sql(
                payload.sql,
                mode=payload.mode,
                multiple_queries=payload.multiple_queries,
                conditions=[item.model_dump() for item in payload.conditions],
                active_names=names,
            )
            return {"names": plan.names, "statements": plan.statements, "message": "仅解析，未访问业务数据库。"}
        return await host.run(action)

    @router.post("/sql/execute")
    async def execute(request: Request, payload: PreviewInput):
        require_admin(request)
        return await host.run(lambda service: service.preview(payload))

    @router.post("/apps/{key}/rotate")
    async def rotate(request: Request, key: str, payload: AppPasswordInput):
        require_admin(request)
        return await host.run(lambda service: service.rotate_app(key, payload.version, payload.password, payload.confirmation))

    @router.post("/alerts/{key}/acknowledge")
    async def acknowledge_alert(request: Request, key: str, payload: VersionInput):
        require_admin(request)
        return await host.run(lambda service: service.acknowledge_alert(key, payload.version))

    @router.put("/access-policy")
    async def save_access_policy(request: Request, payload: AccessPolicyInput):
        require_admin(request)
        return await host.run(lambda service: service.save_access_policy(payload))

    @router.get("/logs")
    async def logs(request: Request, query: str = Query(default="", max_length=160),
                   status: Literal["", "success", "client", "server"] = "", caller: str = Query(default="", max_length=80),
                   scope: Literal["", "http", "preview", "execution", "legacy"] = "",
                   client_ip: str = Query(default="", max_length=64),
                   start: datetime | None = None, end: datetime | None = None,
                   page: int = Query(default=1, ge=1, le=100000), size: int = Query(default=20, ge=1, le=100)):
        require_admin(request)
        if any(value is not None and value.tzinfo is None for value in (start, end)):
            raise GatewayError("日志时间必须携带时区。", 422)
        if start and end and start > end:
            raise GatewayError("开始时间不能晚于结束时间。", 422)
        # Storage timestamps have second resolution; a fractional lower bound rounds up.
        def utc(value, lower=False):
            if not value:
                return None
            value = value.astimezone(UTC)
            if lower and value.microsecond:
                value += timedelta(seconds=1)
            return value.replace(microsecond=0).isoformat(timespec="seconds")
        result = await host.run(lambda service: service.store.query_logs(query=query.strip(), status=status, caller=caller,
            start=utc(start, True), end=utc(end), page=page, size=size, scope=scope, client_ip=client_ip))
        return result | {"audit": host.audit_metrics()}

    @router.get("/export")
    async def export(request: Request):
        require_admin(request)
        return await host.run(lambda service: service.export_config())

    @router.post("/import/preview")
    async def preview_import(request: Request, payload: ImportMappingInput):
        require_admin(request)
        return await host.run(lambda service: service.preflight_import(payload))

    @router.post("/import/commit")
    async def commit_import(request: Request, payload: ImportMappingInput):
        require_admin(request)
        return await host.run(lambda service: service.commit_import(payload))

    @router.post("/import")
    async def import_config(request: Request, payload: ImportInput):
        require_admin(request)
        return await host.run(lambda service: service.import_config(payload))

    async def invoke(request: Request, path: str):
        from jev_workspace.security import assert_same_origin, request_session
        assert_same_origin(request)
        current, token = request_session(request)
        if current is None:
            raise GatewayError("请携带有效Bearer JWT。", 401, "unauthorized")
        if len(path) > 150:
            raise GatewayError("接口路径无效。", 404)
        if len(request.headers.getlist("authorization")) > 1:
            raise GatewayError("Authorization 不能重复。", 401)
        if request.method == "GET":
            keys = list(request.query_params.keys())
            if any(len(request.query_params.getlist(k)) != 1 for k in keys):
                raise GatewayError("请求参数不能重复。", 422)
            values = dict(request.query_params)
        elif request.method == "POST":
            if request.query_params or len(request.headers.getlist("content-type")) != 1:
                raise GatewayError("POST 不混用 Query 参数，且须提供唯一 Content-Type。", 422)
            content_type = request.headers["content-type"].split(";")[0].strip().lower()
            charset = re.search(r"charset\s*=\s*[\"']?([^;\"'\s]+)", request.headers["content-type"], re.IGNORECASE)
            if charset and charset.group(1).lower() not in {"utf-8", "utf8"}:
                raise GatewayError("请求只接受UTF-8编码。", 415, "unsupported_media_type")
            request_format = {"application/json": "json", "application/x-www-form-urlencoded": "form"}.get(content_type)
            if request_format is None:
                raise GatewayError("仅支持 JSON 或 URL编码表单，不接受文件上传。", 415, "unsupported_media_type")
            try:
                if request_format == "form":
                    raw = (await request.body()).decode("utf-8", errors="strict")
                    if re.search(r"%(?![0-9A-Fa-f]{2})", raw):
                        raise ValueError()
                    fields = parse_qsl(raw, keep_blank_values=True, strict_parsing=True, encoding="utf-8", errors="strict", max_num_fields=50)
                    values = {}
                    for key, value in fields:
                        if key in values or not key:
                            raise ValueError()
                        values[key] = value
                else:
                    def unique_pairs(pairs):
                        value = {}
                        for key, item in pairs:
                            if key in value:
                                raise ValueError()
                            value[key] = item
                        return value
                    values = json.loads(await request.body(), object_pairs_hook=unique_pairs)
                if not isinstance(values, dict) or len(values) > 50:
                    raise ValueError()
            except (ValueError, TypeError, UnicodeError, RecursionError):
                raise GatewayError("请求参数格式不正确；须为UTF-8，参数名不能重复。", 422, "invalid_parameters") from None
        else:
            raise GatewayError("不支持的 HTTP 方法。", 405)
        from .actions import PREFIX
        from .actions import invoke as invoke_action
        if path.startswith(PREFIX):
            result = await host.run(lambda service: invoke_action(request.app, service, current, path,
                request.method, values, request_format if request.method == "POST" else "query",
                getattr(request.state, "gateway_audit", None),
                session_valid=lambda: request.app.state.auth.get(token) == current),
                # A verified full-membership preview can span several department chains.
                # Let the bounded provider budget finish before the only token response expires.
                timeout=70 if path == "modules/dingtalk/batch/preview" else 12)
            run = result.get("run") if isinstance(result, dict) else None
            adapter = run.get("adapter") if isinstance(run, dict) else None
            kind = adapter.get("id") if isinstance(adapter, dict) else None
            if isinstance(kind, str) and kind:
                request.state.business_source_kind = kind
            return result
        return await host.run(lambda service: service.invoke(path, request.method, values, request.headers.get("authorization", ""),
            request_format=request_format if request.method == "POST" else "query", audit=getattr(request.state, "gateway_audit", None)))

    register(public)
    compatibility = APIRouter(tags=["gateway-compatibility"], route_class=IsolatedRoute)
    register(compatibility, legacy=True)
    # One operation per supported verb: multi-method routes otherwise share an
    # operationId. Unsupported verbs still use the same auth/405 boundary, but
    # are not advertised as executable API operations.
    for method in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
        public.add_api_route("/{path:path}", invoke, methods=[method],
                             name="gateway_invoke_" + method.lower(),
                             include_in_schema=method in {"GET", "POST"})
    app.include_router(router)
    app.include_router(public)
    app.include_router(compatibility)
