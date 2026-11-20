"""Bounded NX file/base64 input and opt-in standardized document image output."""
from __future__ import annotations

import base64
import binascii
import json
from io import BytesIO

from fastapi import HTTPException, Request
from starlette.datastructures import UploadFile

from jev_workspace.core.domain.errors import ImageLimitError, UnsupportedImageError
from jev_workspace.core.vision.geometry import normalize_card_image
from jev_workspace.core.vision.image_io import MAX_UPLOAD_BYTES, decode_image

MAX_BASE64 = 4 * ((MAX_UPLOAD_BYTES + 2) // 3)


async def read_image_form(request: Request, allowed: set[str]):
    mime = request.headers.get("content-type", "").split(";", 1)[0].lower()
    if mime not in {"multipart/form-data", "application/x-www-form-urlencoded"}:
        raise HTTPException(415, "只接受文件表单或纯 Base64 表单，不读取图片URL或本地路径。")
    # Bound the complete body before Starlette parses it; also bound individual
    # decoded images. URL-encoding may expand each base64 byte to three bytes.
    chunks, total = [], 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BASE64 * 3 + 65536:
            raise ImageLimitError("图片表单超过大小限制。")
        chunks.append(chunk)
    request._body = b"".join(chunks)
    async with request.form(max_files=1, max_fields=12, max_part_size=MAX_BASE64 + 1024) as form:
        keys = list(form.keys())
        if any(len(form.getlist(key)) != 1 for key in keys) or set(keys) - allowed:
            raise HTTPException(422, "图片表单包含重复或不支持的参数。")
        image = form.get("image")
        if isinstance(image, UploadFile):
            if image.content_type and not image.content_type.startswith("image/"):
                raise UnsupportedImageError("上传内容不是图片。")
            content = await image.read(MAX_UPLOAD_BYTES + 1)
        elif isinstance(image, str):
            if len(image) > MAX_BASE64:
                raise ImageLimitError("Base64 图片超过12MB限制。")
            try:
                content = base64.b64decode(image, validate=True)
            except (ValueError, binascii.Error):
                raise HTTPException(422, "image 必须为纯 Base64，不含 data: 前缀；不要重复URL编码。") from None
        else:
            raise HTTPException(422, "缺少 image 文件或纯 Base64。")
        if not content or len(content) > MAX_UPLOAD_BYTES:
            raise ImageLimitError("图片为空或超过12MB限制。")
        values = {}
        for key in keys:
            if key == "image":
                continue
            if not isinstance(form[key], str):
                raise HTTPException(422, f"{key} 必须是文本参数。")
            values[key] = form[key]
    return content, values


def bool_parameter(values, key, default=False):
    value = values.get(key, str(default)).lower()
    if value not in {"true", "false", "1", "0"}:
        raise HTTPException(422, f"{key} 必须为 true 或 false。")
    return value in {"true", "1"}


def normalized_image(content: bytes, *, corners=None, print_mode=False):
    try:
        if corners is not None:
            corners = json.loads(corners)
            if not isinstance(corners, list) or len(corners) != 4 or any(
                not isinstance(point, list) or len(point) != 2
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in point)
                for point in corners
            ):
                raise ValueError("corners 必须是四个归一化数值坐标。")
        image, metadata = normalize_card_image(decode_image(content), corners=corners, print_mode=print_mode)
    except (ValueError, TypeError) as error:
        raise HTTPException(422, str(error)) from None
    except ImportError:
        raise HTTPException(503, "当前运行包缺少图像四角矫正依赖。") from None
    stream = BytesIO()
    image.save(stream, "JPEG", quality=93, dpi=(300, 300))
    return stream.getvalue(), {**metadata, "media_type":"image/jpeg", "encoding":"base64", "status":"normalized"}


def image_object(payload, metadata):
    return {**metadata, "data_base64":base64.b64encode(payload).decode("ascii")}
