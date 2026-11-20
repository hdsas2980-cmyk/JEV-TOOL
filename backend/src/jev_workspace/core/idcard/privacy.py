"""Privacy projections for active responses. Never use these functions for logs alone."""

from __future__ import annotations

import re

_ID_PATTERN = re.compile(r"(?<![0-9A-Z])\d{17}[0-9Xx](?![0-9A-Z])")


def mask_id_number(value: str | None) -> str | None:
    """Keep the first three and last four characters of an 18-digit ID number."""
    if not value:
        return value
    compact = re.sub(r"\s+", "", value).upper()
    if len(compact) <= 7:
        return "*" * len(compact)
    return f"{compact[:3]}{'*' * (len(compact) - 7)}{compact[-4:]}"


def redact_ocr_text(value: str) -> str:
    """Remove complete ID numbers before OCR text crosses an API boundary."""
    return _ID_PATTERN.sub(lambda match: mask_id_number(match.group(0)) or "", value)
