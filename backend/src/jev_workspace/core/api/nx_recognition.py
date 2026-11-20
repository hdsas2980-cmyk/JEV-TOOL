"""Nx: query or Bearer token, image + id_card_side, file or Base64, original fields."""

from __future__ import annotations

import base64
import binascii
import re
from urllib.parse import parse_qsl

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartParser
from starlette.requests import ClientDisconnect

from jev_workspace.core.api.auth import (
    NO_STORE,
    has_valid_query_access_token,
    invalid_access_token_response,
)
from jev_workspace.core.api.schemas import (
    ErrorResponse,
    RecognitionResponse,
    to_response,
)
from jev_workspace.core.domain.errors import RecognitionError, UnsupportedImageError
from jev_workspace.core.domain.models import CardSide
from jev_workspace.core.vision.image_io import MAX_UPLOAD_BYTES

nx_recognition_router = APIRouter(prefix="/v1/nx/id-cards", tags=["nx-id-cards"])
MAX_BASE64_CHARS = 4 * ((MAX_UPLOAD_BYTES + 2) // 3)
MAX_FORM_BYTES = MAX_BASE64_CHARS * 3 + 256
MAX_MULTIPART_BYTES = MAX_UPLOAD_BYTES + 64 * 1024


class NxInputError(RecognitionError):
    code = "invalid_request"
    status_code = 400


class NxBodyLimitError(RecognitionError):
    code = "image_limit_exceeded"
    status_code = 413


async def read_bounded_body(request: Request, limit: int) -> bytes:
    length = request.headers.get("content-length")
    if length is not None:
        try:
            size = int(length)
        except ValueError:
            raise NxInputError("Content-Length 格式无效。") from None
        if size < 0:
            raise NxInputError("Content-Length 格式无效。")
        if size > limit:
            raise NxBodyLimitError("图片请求超过大小限制。")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise NxBodyLimitError("图片请求超过大小限制。")
        body.extend(chunk)
    return bytes(body)


def validate_fields(pairs: list[tuple[str, object]]) -> tuple[object, CardSide]:
    data = dict(pairs)
    if len(pairs) != 2 or len(data) != 2 or set(data) != {"image", "id_card_side"}:
        raise NxInputError("Body 只包含 image 和 id_card_side 两个参数；不要使用 requested_side。")
    if not isinstance(data["id_card_side"], str) or data["id_card_side"] not in {"front", "back"}:
        raise NxInputError("id_card_side 必须为 front 或 back。")
    return data["image"], CardSide(data["id_card_side"])


def decode_base64_form(body: bytes) -> tuple[bytes, CardSide]:
    try:
        text = body.decode("ascii")
        if re.search(r"%(?![0-9a-fA-F]{2})", text):
            raise ValueError
        # Decode URL encoding once only; never silently change spaces back to '+'.
        pairs = parse_qsl(
            text,
            keep_blank_values=True,
            strict_parsing=True,
            encoding="utf-8",
            errors="strict",
            max_num_fields=2,
        )
    except (UnicodeError, ValueError):
        raise NxInputError("URL 编码表单无效，请只编码一次。") from None
    encoded, side = validate_fields(pairs)
    if not isinstance(encoded, str) or not encoded:
        raise NxInputError("image 不能为空。")
    if len(encoded) > MAX_BASE64_CHARS:
        raise NxBodyLimitError("原始图片不得超过 12 MB。")
    try:
        payload = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise NxInputError(
            "image 应为纯 Base64，不是文件路径、URL 或 data:image 前缀字符串。"
        ) from None
    if not payload or base64.b64encode(payload).decode("ascii") != encoded:
        raise NxInputError("image 必须为标准 Base64 编码。")
    if len(payload) > MAX_UPLOAD_BYTES:
        raise NxBodyLimitError("原始图片不得超过 12 MB。")
    return payload, side


async def read_multipart(body: bytes, request: Request) -> tuple[bytes, CardSide]:
    async def chunks():
        yield body

    parser = MultiPartParser(
        request.headers, chunks(), max_files=1, max_fields=1, max_part_size=256
    )
    form = None
    try:
        form = await parser.parse()
        image, side = validate_fields(list(form.multi_items()))
        if not isinstance(image, UploadFile):
            raise NxInputError("multipart 的 image 必须选择 File 文件类型。")
        if image.content_type and not image.content_type.startswith("image/"):
            raise UnsupportedImageError("上传内容不是图片。")
        payload = await image.read(MAX_UPLOAD_BYTES + 1)
        if len(payload) > MAX_UPLOAD_BYTES:
            raise NxBodyLimitError("原始图片不得超过 12 MB。")
        return payload, side
    except RecognitionError:
        raise
    except Exception:  # noqa: BLE001 - malformed multipart must not echo supplied content
        raise NxInputError("文件表单无效，请使用 form-data 并由客户端自动设置 boundary。") from None
    finally:
        if form is not None:
            await form.close()
        # Starlette tracks files before a part is complete. Also close these on parser
        # failure/cancellation, when no FormData exists yet (covered by cleanup tests).
        for temporary in parser._files_to_close_on_error:
            temporary.close()


async def read_image(request: Request) -> tuple[bytes, CardSide]:
    if request.headers.get("content-encoding", "identity").lower() != "identity":
        raise UnsupportedImageError("不支持压缩请求体。")
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type == "multipart/form-data":
        body = await read_bounded_body(request, MAX_MULTIPART_BYTES)
        return await read_multipart(body, request)
    if media_type == "application/x-www-form-urlencoded":
        body = await read_bounded_body(request, MAX_FORM_BYTES)
        return decode_base64_form(body)
    raise UnsupportedImageError(
        "请选择 multipart/form-data 文件上传或 x-www-form-urlencoded Base64 表单。"
    )


def request_schema(image_format: str) -> dict:
    return {
        "schema": {
            "type": "object",
            "required": ["image", "id_card_side"],
            "additionalProperties": False,
            "properties": {
                "image": {"type": "string", "format": image_format},
                "id_card_side": {"type": "string", "enum": ["front", "back"]},
            },
        }
    }


@nx_recognition_router.post(
    "/recognitions",
    response_model=RecognitionResponse,
    responses={
        status: {"model": ErrorResponse} for status in (400, 401, 413, 415, 422, 429, 500, 503)
    },
    openapi_extra={
        "parameters": [
            {
                "name": "access_token",
                "in": "query",
                "required": False,
                "schema": {"type": "string"},
                "description": "Short-lived token; use this query parameter OR Authorization: Bearer.",
            },
            {
                "name": "Authorization",
                "in": "header",
                "required": False,
                "schema": {"type": "string"},
                "description": "Bearer <access_token>; use this header OR query access_token.",
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": request_schema("binary"),
                "application/x-www-form-urlencoded": request_schema("byte"),
            },
        },
    },
)
async def recognize_for_nx(request: Request) -> JSONResponse:
    if not has_valid_query_access_token(request):
        return invalid_access_token_response(
            "需要有效、未过期的 access_token；可放在 Query 参数，或放在 Authorization: Bearer 请求头。"
        )
    try:
        payload, side = await read_image(request)
        result = await run_in_threadpool(
            request.app.state.recognition_service.recognize, payload, requested_side=side
        )
        return JSONResponse(
            headers=NO_STORE,
            content=to_response(result, reveal_sensitive=True, include_raw_ocr=False).model_dump(
                mode="json"
            ),
        )
    except RecognitionError:
        raise
    except ClientDisconnect:
        raise NxInputError("图片传输已中断。") from None
    except Exception:  # noqa: BLE001 - never echo query credentials or image data
        return JSONResponse(
            status_code=500,
            headers=NO_STORE,
            content={
                "error": "ocr_processing_failed",
                "message": "本地识别失败，请稍后重试。",
                "details": {},
            },
        )
