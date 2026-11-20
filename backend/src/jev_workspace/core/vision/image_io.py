"""Defensive in-memory decoding for uploaded images."""

from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

from jev_workspace.core.domain.errors import (
    ImageLimitError,
    UnreadableImageError,
    UnsupportedImageError,
)

MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_IMAGE_PIXELS = 24_000_000
MIN_WIDTH = 240
MIN_HEIGHT = 160
SUPPORTED_FORMATS = {"JPEG", "PNG", "WEBP"}


def decode_image(payload: bytes) -> Image.Image:
    """Decode an image without writing its source bytes to disk."""
    if not payload:
        raise UnreadableImageError("未收到图片内容。")
    if len(payload) > MAX_UPLOAD_BYTES:
        raise ImageLimitError("图片超过 12 MB 限制。", details={"max_bytes": MAX_UPLOAD_BYTES})
    try:
        with Image.open(BytesIO(payload)) as opened:
            image_format = opened.format
            if image_format not in SUPPORTED_FORMATS:
                raise UnsupportedImageError("只支持 JPEG、PNG 或 WebP 图片。")
            opened.verify()
        with Image.open(BytesIO(payload)) as opened:
            if opened.width * opened.height > MAX_IMAGE_PIXELS:
                raise ImageLimitError(
                    "图片像素总数超过限制。", details={"max_pixels": MAX_IMAGE_PIXELS}
                )
            if opened.width < MIN_WIDTH or opened.height < MIN_HEIGHT:
                raise ImageLimitError(
                    "图片分辨率过低，请重新拍摄或上传更清晰的图片。",
                    details={"min_width": MIN_WIDTH, "min_height": MIN_HEIGHT},
                )
            return ImageOps.exif_transpose(opened).convert("RGB")
    except (UnidentifiedImageError, OSError) as error:
        raise UnreadableImageError("图片无法解码，请上传有效的图像文件。") from error
