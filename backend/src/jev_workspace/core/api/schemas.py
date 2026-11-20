"""Public API schemas and privacy projection."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from jev_workspace.core.domain.models import REQUIRED_FIELDS_BY_SIDE, RecognitionResult
from jev_workspace.core.idcard.privacy import mask_id_number, redact_ocr_text


class FieldResponse(BaseModel):
    value: str | None
    confidence: float | None = None
    valid: bool | None = None
    warnings: list[str] = Field(default_factory=list)


class ImageQualityResponse(BaseModel):
    score: float
    width: int
    height: int
    warnings: list[str]


class OcrLineResponse(BaseModel):
    text: str
    confidence: float


class RecognitionResponse(BaseModel):
    request_id: str
    status: str
    side: str
    authenticity: str
    review_required: bool
    sensitive_data_revealed: bool
    fields: dict[str, FieldResponse]
    image_quality: ImageQualityResponse
    raw_ocr_lines: list[OcrLineResponse]
    warnings: list[str]
    processing: dict[str, Any]
    completion: dict[str, Any]


class ErrorResponse(BaseModel):
    error: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class NxTokenResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int


class NxTokenClockResponse(BaseModel):
    """Timing metadata for an already issued token; never includes the token itself."""

    valid: bool = True
    token_type: str = "Bearer"
    server_timestamp: int
    issued_timestamp: int
    expires_timestamp: int
    expires_in: int
    ttl_seconds: int


class NxBootstrapKeyResponse(BaseModel):
    api_key: str
    key_type: str = "bootstrap"
    persistent: bool = True
    warning: str


def to_response(
    result: RecognitionResult,
    *,
    reveal_sensitive: bool = False,
    include_raw_ocr: bool = True,
) -> RecognitionResponse:
    fields: dict[str, FieldResponse] = {}
    for name, field in result.fields.items():
        value = field.value
        if name == "id_number" and not reveal_sensitive:
            value = mask_id_number(value)
        fields[name] = FieldResponse(
            value=value,
            confidence=field.confidence,
            valid=field.valid,
            warnings=list(field.warnings),
        )
    return RecognitionResponse(
        request_id=result.request_id,
        status=result.status.value,
        side=result.side.value,
        authenticity=result.authenticity,
        review_required=result.review_required,
        sensitive_data_revealed=reveal_sensitive,
        fields=fields,
        image_quality=ImageQualityResponse(
            score=result.image_quality.score,
            width=result.image_quality.width,
            height=result.image_quality.height,
            warnings=list(result.image_quality.warnings),
        ),
        raw_ocr_lines=(
            [
                OcrLineResponse(text=redact_ocr_text(line.text), confidence=line.confidence)
                for line in result.raw_ocr_lines
            ]
            if include_raw_ocr
            else []
        ),
        warnings=result.warnings,
        processing=result.processing,
        completion=_completion(result),
    )


def _completion(result: RecognitionResult) -> dict[str, Any]:
    required = REQUIRED_FIELDS_BY_SIDE.get(result.side, ())
    missing = [
        name for name in required if not result.fields.get(name) or not result.fields[name].value
    ]
    id_field = result.fields.get("id_number")
    return {
        "required_fields": list(required),
        "missing_fields": missing,
        "complete": bool(required) and not missing,
        "eligible_for_nx": bool(required)
        and not missing
        and (id_field is None or id_field.valid is not False)
        and all(result.fields[name].valid is not False for name in required if name in result.fields)
        and not result.warnings,
    }
