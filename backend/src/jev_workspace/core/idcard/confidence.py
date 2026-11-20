"""Small, transparent confidence aggregation with mandatory review."""

from __future__ import annotations

from jev_workspace.core.domain.models import FieldValue, ImageQuality


def aggregate_confidence(fields: dict[str, FieldValue], image_quality: ImageQuality) -> float:
    values = [
        field.confidence
        for field in fields.values()
        if field.value and field.confidence is not None
    ]
    if not values:
        return 0.0
    field_score = sum(values) / len(values)
    validation_penalty = 0.12 if any(field.valid is False for field in fields.values()) else 0.0
    return round(
        max(
            0.0, min(1.0, (field_score * 0.72) + (image_quality.score * 0.28) - validation_penalty)
        ),
        3,
    )
