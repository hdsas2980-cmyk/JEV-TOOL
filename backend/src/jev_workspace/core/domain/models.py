"""Stable domain types. These types never assert that a document is authentic."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class CardSide(StrEnum):
    FRONT = "front"
    BACK = "back"
    UNKNOWN = "unknown"


REQUIRED_FIELDS_BY_SIDE: dict[CardSide, tuple[str, ...]] = {
    CardSide.FRONT: ("name", "gender", "ethnicity", "birth_date", "address", "id_number"),
    CardSide.BACK: ("issuing_authority", "valid_from", "valid_to"),
}


class RecognitionStatus(StrEnum):
    READY_FOR_REVIEW = "ready_for_review"
    NEEDS_REVIEW = "needs_review"
    UNREADABLE = "unreadable"


@dataclass(frozen=True)
class OcrLine:
    text: str
    confidence: float
    box: tuple[tuple[float, float], ...] | None = None


@dataclass(frozen=True)
class FieldValue:
    value: str | None
    confidence: float | None = None
    valid: bool | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ImageQuality:
    score: float
    width: int
    height: int
    warnings: tuple[str, ...] = ()


@dataclass
class RecognitionResult:
    request_id: str
    status: RecognitionStatus
    side: CardSide
    fields: dict[str, FieldValue]
    image_quality: ImageQuality
    raw_ocr_lines: list[OcrLine] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    processing: dict[str, Any] = field(default_factory=dict)
    # This is intentionally fixed: OCR is never proof of authenticity or identity.
    authenticity: str = "not_verified"
    review_required: bool = True
