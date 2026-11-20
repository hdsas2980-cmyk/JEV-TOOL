"""Add optional derived fields without changing original OCR completeness or scoring."""

from __future__ import annotations

from jev_workspace.core.domain.models import CardSide, FieldValue
from jev_workspace.core.idcard.address import split_address


def enrich_fields(side: CardSide, fields: dict[str, FieldValue]) -> dict[str, FieldValue]:
    enriched = dict(fields)
    if side == CardSide.FRONT:
        address = fields.get("address")
        enriched.update(split_address(address.value if address else None))
    elif side == CardSide.BACK:
        enriched.setdefault("issuing_authority", FieldValue(None))
        start, end = fields.get("valid_from"), fields.get("valid_to")
        complete = bool(start and start.value and end and end.value)
        confidences = [
            item.confidence for item in (start, end) if item and item.confidence is not None
        ]
        enriched["valid_period"] = FieldValue(
            f"{start.value} 至 {end.value}" if complete else None,
            confidence=min(confidences) if complete and len(confidences) == 2 else None,
            warnings=tuple(
                dict.fromkeys(warning for item in (start, end) if item for warning in item.warnings)
            )
            if complete
            else ("valid_period_incomplete",),
        )
    return enriched
