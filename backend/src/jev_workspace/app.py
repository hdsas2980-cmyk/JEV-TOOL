"""Side-effect-free ASGI factory for the new, same-origin Web workbench."""
from __future__ import annotations

import logging
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from jev_workspace.core.api.attendance import attendance_router
from jev_workspace.core.api.integration_trigger import trigger_router
from jev_workspace.core.api.integrations import integration_router
from jev_workspace.core.api.nx_recognition import nx_recognition_router
from jev_workspace.core.api.routes import auth_router
from jev_workspace.core.domain.errors import RecognitionError

from .dashboard import CallMetrics, business_module, router as dashboard_router
from .config import Settings
from .management import ActivityLog
from .management import router as management_router
from .public_errors import public_error
from .runtime import lifespan
from .security import COOKIE_NAME, assert_same_origin, require_admin
from .settings_api import router as settings_router
from .version import __version__

logger = logging.getLogger(__name__)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=256)


class FrontendFiles(StaticFiles):
    """Never expose dotfiles or source/configuration outside the frontend root."""
    async def get_response(self, path, scope):
        if any(part.startswith(".") for part in Path(path).parts):
            raise HTTPException(404, "文件不存在。")
        return await super().get_response(path, scope)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_environment()
    app = FastAPI(title="JEV工作台", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.ready = False
    app.state.activity_log = ActivityLog()
    app.state.call_metrics = CallMetrics()

    @app.middleware("http")
    async def response_policy(request: Request, call_next):
        started = time.monotonic()
        try:
            response = await call_next(request)
        except Exception as error:  # noqa: BLE001 - final HTTP boundary sanitizes all unexpected errors
            # Do not log exception text/locals: upstream errors may contain credentials.
            logger.error("请求失败: %s", type(error).__name__)
            response = JSONResponse(status_code=500, content={"detail": "服务内部错误，请检查本机服务状态。"})
        app.state.call_metrics.record(business_module(request.url.path, request.method),
                                      response.status_code, (time.monotonic() - started) * 1000)
        response.headers.update({"Cache-Control": "no-store", "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        # Pydantic's default output includes input, which could be a password or token.
        return JSONResponse(status_code=422, content={"detail": "请求字段或格式不正确，请按接口说明检查。",
            "fields": [".".join(map(str, item["loc"])) for item in error.errors()]})

    @app.exception_handler(ValueError)
    async def invalid_value(request, error):
        # Domain errors are not all safe for disclosure (SQL drivers can include secrets).
        message = str(error)
        conflict = any(text in message for text in ("配置版本已", "禁止覆盖较新版本", "其他窗口", "并发"))
        return JSONResponse(status_code=409 if conflict else 400,
            content={"detail": "配置版本已改变，请重新载入。" if conflict else public_error(error)})

    @app.exception_handler(RecognitionError)
    async def recognition_error(request, error):
        return JSONResponse(status_code=error.status_code, content={"error": error.code,
            "detail": error.message, "message": error.message, "details": error.details})

    @app.get("/v1/workspace/status")
    def status():
        return {"product": "JEV工作台", "version": __version__, "ready": app.state.ready,
                "deployment": "single_machine", "deployment_profile": settings.deployment_profile,
                "printing_available": False,
                "printing_embedded": False, "printing_mode": "external_program"}

    @app.get("/v1/workspace/session")
    def session(request: Request, response: Response):
        assert_same_origin(request)
        auth = getattr(app.state, "admin_sessions", None)
        current = auth.get(request.cookies.get(COOKIE_NAME, "")) if auth else None
        settings = app.state.settings
        peer = request.client.host if request.client else ""
        local_host = request.url.hostname in {"127.0.0.1", "::1", "localhost"}
        if (current is None and auth and settings.is_development and settings.dev_auto_login
                and (peer in {"127.0.0.1", "::1", "localhost"} or local_host)):
            token, current = auth.dev_login()
            response.set_cookie(COOKIE_NAME, token, max_age=settings.session_seconds,
                                httponly=True, secure=settings.secure_cookie, samesite="strict", path="/")
        if current is None:
            return {"authenticated": False}
        return {"authenticated": True, "csrf_token": current.csrf}

    @app.post("/v1/workspace/login")
    def login(request: Request, response: Response, payload: LoginRequest):
        assert_same_origin(request)
        auth = getattr(app.state, "admin_sessions", None)
        if auth is None:
            raise HTTPException(503, "管理服务尚未就绪。")
        token, current = auth.login(payload.password, request.client.host if request.client else "unknown")
        # Login rotates a currently held session rather than leaking an unused session slot.
        auth.logout(request.cookies.get(COOKIE_NAME, ""))
        response.set_cookie(COOKIE_NAME, token, max_age=settings.session_seconds,
                            httponly=True, secure=settings.secure_cookie, samesite="strict", path="/")
        return {"authenticated": True, "csrf_token": current.csrf}

    @app.post("/v1/workspace/logout")
    def logout(request: Request, response: Response):
        require_admin(request)
        app.state.admin_sessions.logout(request.cookies.get(COOKIE_NAME, ""))
        response.delete_cookie(COOKIE_NAME, path="/", secure=settings.secure_cookie,
                               httponly=True, samesite="strict")
        return {"authenticated": False}

    @app.get("/v1/auth/bootstrap-key")
    def no_key_export():
        raise HTTPException(404, "接口不存在。")

    app.include_router(dashboard_router)
    app.include_router(management_router)
    app.include_router(settings_router)
    # Keep the installed NX contracts; no old UI/review or raw Kingdee write routes.
    for router in (auth_router, nx_recognition_router, attendance_router, integration_router, trigger_router):
        app.include_router(router)

    # Optional gateway imports/registration must never prevent core app startup.
    try:
        from .gateway.api import install as install_gateway
        install_gateway(app, settings)
    except Exception:
        logger.warning("Gateway module could not load; core application remains available")
        @app.api_route("/v1/gateway/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
        @app.api_route("/g/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
        async def gateway_unavailable(path: str):
            return JSONResponse(status_code=503, content={"detail": "网关模块加载失败；其他模块仍可使用。", "code": "gateway_unavailable"})

    # Explicit API miss prevents an HTML fallback disguising an absent backend route.
    @app.api_route("/v1/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
    def missing_api(path: str):
        raise HTTPException(404, "接口不存在。")

    if settings.frontend.is_dir():
        app.mount("/", FrontendFiles(directory=settings.frontend, html=True, follow_symlink=False), name="frontend")
    return app
