"""HTTP routes. Sensitive image bytes never leave request memory."""

from __future__ import annotations

import os
import secrets
from typing import Literal

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from jev_workspace.core.api.auth import (
    has_valid_query_access_token,
    invalid_access_token_response,
    presented_access_token,
)
from jev_workspace.core.api.schemas import (
    ErrorResponse,
    NxBootstrapKeyResponse,
    NxTokenClockResponse,
    NxTokenResponse,
    RecognitionResponse,
    to_response,
)
from jev_workspace.core.deployment.environment import service_api_key
from jev_workspace.core.domain.errors import RecognitionError, UnsupportedImageError
from jev_workspace.core.domain.models import CardSide
from jev_workspace.core.services.recognition import RecognitionService
from jev_workspace.core.vision.image_io import MAX_UPLOAD_BYTES

router = APIRouter(prefix="/v1/id-cards", tags=["id-cards"])
auth_router = APIRouter(prefix="/v1/auth", tags=["auth"])
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def get_service(request: Request) -> RecognitionService:
    return request.app.state.recognition_service


def is_authorized_nx_request(
    client_host: str, provided_api_key: str, configured_api_key: str
) -> bool:
    """Permit local review or an API-key-authenticated Nx server-to-server request."""
    if client_host in _LOOPBACK_HOSTS:
        return True
    return bool(configured_api_key) and secrets.compare_digest(provided_api_key, configured_api_key)


def nx_api_key_response() -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={
            "error": "invalid_api_key",
            "message": "Nx 调用需要有效的 JEV-API-KEY。",
            "details": {},
        },
        headers={"Cache-Control": "no-store", "WWW-Authenticate": "ApiKey"},
    )


def local_key_export_disabled_response() -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={
            "error": "local_key_export_disabled",
            "message": "长期 Key 导出接口默认关闭，仅允许显式开启后从本机访问。",
            "details": {},
        },
        headers={"Cache-Control": "no-store"},
    )


def local_key_export_enabled() -> bool:
    return os.getenv("JEV_ENABLE_LOCAL_KEY_EXPORT", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


@router.post(
    "/recognitions",
    response_model=RecognitionResponse,
    responses={
        400: {"model": ErrorResponse},
        415: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def recognize_id_card(
    request: Request,
    image: UploadFile = File(...),  # noqa: B008 - FastAPI dependency declaration
    requested_side: Literal["auto", "front", "back"] = Form("auto"),
    reveal_sensitive: bool = Form(False),
) -> JSONResponse:
    client_host = request.client.host if request.client else ""
    configured_api_key = service_api_key()
    provided_api_key = request.headers.get("JEV-API-KEY", "")
    is_nx_request = client_host not in _LOOPBACK_HOSTS
    if not is_authorized_nx_request(client_host, provided_api_key, configured_api_key):
        return nx_api_key_response()
    if image.content_type and not image.content_type.startswith("image/"):
        raise UnsupportedImageError("上传内容不是图片。")
    if reveal_sensitive and is_nx_request and not configured_api_key:
        return JSONResponse(
            status_code=403,
            content={
                "error": "sensitive_reveal_forbidden",
                "message": "完整号码仅允许本机人工复核。",
                "details": {},
            },
            headers={"Cache-Control": "no-store"},
        )
    service = get_service(request)
    side = CardSide.UNKNOWN if requested_side == "auto" else CardSide(requested_side)
    try:
        result = await run_in_threadpool(
            service.recognize, await image.read(MAX_UPLOAD_BYTES + 1), requested_side=side
        )
    finally:
        await image.close()
    return JSONResponse(
        content=to_response(
            result,
            reveal_sensitive=reveal_sensitive,
            include_raw_ocr=not is_nx_request,
        ).model_dump(mode="json"),
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


@auth_router.post(
    "/tokens",
    response_model=NxTokenResponse,
    responses={
        401: {"model": ErrorResponse},
    },
)
async def issue_access_token(request: Request) -> JSONResponse:
    """Exchange the service bootstrap key for the shared short-lived access token."""
    configured_api_key = service_api_key()
    provided_api_key = request.headers.get("JEV-API-KEY", "")
    if not configured_api_key or not secrets.compare_digest(provided_api_key, configured_api_key):
        return nx_api_key_response()

    token = request.app.state.access_tokens.issue()
    return JSONResponse(
        content=NxTokenResponse(
            access_token=token.value,
            expires_in=token.expires_in,
        ).model_dump(mode="json"),
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


@auth_router.get(
    "/token-clock",
    response_model=NxTokenClockResponse,
    responses={401: {"model": ErrorResponse}},
)
async def read_token_clock(
    request: Request,
    access_token: str | None = Query(default=None, description="已签发的短期 token"),
) -> JSONResponse:
    """Return the server clock and remaining lifetime for an existing token.

    NX can use this endpoint to refresh only when the token is absent or near
    expiry instead of requesting a new token for every business event.
    """
    if not has_valid_query_access_token(request):
        return invalid_access_token_response("获取 token 时钟需要有效的 access_token 查询参数；支持查询参数或 Authorization: Bearer 请求头。")
    raw_token = presented_access_token(request) or access_token or ""
    clock = request.app.state.access_tokens.token_clock(raw_token)
    if clock is None:
        return invalid_access_token_response("token 已失效，请重新获取。")
    return JSONResponse(
        content=NxTokenClockResponse(
            server_timestamp=int(clock.server_at),
            issued_timestamp=int(clock.issued_at),
            expires_timestamp=int(clock.expires_at),
            expires_in=clock.remaining_seconds,
            ttl_seconds=clock.ttl_seconds,
        ).model_dump(mode="json"),
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


@auth_router.get(
    "/bootstrap-key",
    response_model=NxBootstrapKeyResponse,
    responses={403: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
async def export_local_bootstrap_key(request: Request) -> JSONResponse:
    """Development-only local export; never expose a long-term key remotely."""
    client_host = request.client.host if request.client else ""
    if not local_key_export_enabled() or client_host not in _LOOPBACK_HOSTS:
        return local_key_export_disabled_response()

    api_key = service_api_key()
    if not api_key:
        return JSONResponse(
            status_code=503,
            content={
                "error": "api_key_not_configured",
                "message": "服务尚未配置 JEV_API_KEY。",
                "details": {},
            },
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(
        content=NxBootstrapKeyResponse(
            api_key=api_key,
            warning="仅用于本机开发/外部调试工具；生产环境请将长期 Key 配置在 Nx 后端密钥库。",
        ).model_dump(mode="json"),
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "authenticity": "not_verified"}


def recognition_error_response(_: Request, error: RecognitionError) -> JSONResponse:
    return JSONResponse(
        status_code=error.status_code,
        content={"error": error.code, "message": error.message, "details": error.details},
        headers={"Cache-Control": "no-store"},
    )
