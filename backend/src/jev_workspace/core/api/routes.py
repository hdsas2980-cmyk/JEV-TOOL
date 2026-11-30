"""HTTP routes. Sensitive image bytes never leave request memory."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from jev_workspace.core.api.auth import (
    has_valid_access_token,
    invalid_access_token_response,
)
from jev_workspace.core.api.schemas import (
    ErrorResponse,
    RecognitionResponse,
    to_response,
)
from jev_workspace.core.domain.errors import RecognitionError, UnsupportedImageError
from jev_workspace.core.domain.models import CardSide
from jev_workspace.core.services.recognition import RecognitionService
from jev_workspace.core.vision.image_io import MAX_UPLOAD_BYTES

router = APIRouter(prefix="/v1/id-cards", tags=["id-cards"])
auth_router = APIRouter(prefix="/v1/auth", tags=["auth"])
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def get_service(request: Request) -> RecognitionService:
    return request.app.state.recognition_service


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
    if not has_valid_access_token(request):
        return invalid_access_token_response("请携带有效Bearer JWT。")
    is_nx_request = True
    if image.content_type and not image.content_type.startswith("image/"):
        raise UnsupportedImageError("上传内容不是图片。")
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


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "authenticity": "not_verified"}


def recognition_error_response(_: Request, error: RecognitionError) -> JSONResponse:
    return JSONResponse(
        status_code=error.status_code,
        content={"error": error.code, "message": error.message, "details": error.details},
        headers={"Cache-Control": "no-store"},
    )
