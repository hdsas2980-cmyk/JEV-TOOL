"""Conservative validators for Chinese resident ID-number text."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

_ID_NUMBER = re.compile(r"^\d{17}[0-9X]$")
_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_CHECK_CODES = "10X98765432"


@dataclass(frozen=True)
class IdNumberValidation:
    normalized: str | None
    valid: bool
    birth_date: date | None
    gender: str | None
    warnings: tuple[str, ...] = ()


def normalize_id_number(value: str | None) -> str | None:
    """Normalize only spacing and case; never guess OCR-confused digits or letters."""
    if value is None:
        return None
    normalized = re.sub(r"[\s\-]", "", value).upper()
    return normalized or None


def validate_cn_id_number(value: str | None, *, today: date | None = None) -> IdNumberValidation:
    normalized = normalize_id_number(value)
    if not normalized:
        return IdNumberValidation(None, False, None, None, ("missing_id_number",))
    if not _ID_NUMBER.fullmatch(normalized):
        return IdNumberValidation(
            normalized, False, None, None, ("id_number_must_be_18_characters",)
        )
    if normalized[:6] == "000000":
        return IdNumberValidation(normalized, False, None, None, ("invalid_region_code_format",))
    if normalized[14:17] == "000":
        return IdNumberValidation(normalized, False, None, None, ("invalid_sequence_code",))

    today = today or date.today()
    try:
        birth = date(int(normalized[6:10]), int(normalized[10:12]), int(normalized[12:14]))
    except ValueError:
        return IdNumberValidation(normalized, False, None, None, ("invalid_birth_date",))
    if birth > today:
        return IdNumberValidation(normalized, False, birth, None, ("birth_date_in_future",))

    expected = _CHECK_CODES[
        sum(int(char) * weight for char, weight in zip(normalized[:17], _WEIGHTS)) % 11
    ]
    if normalized[-1] != expected:
        return IdNumberValidation(normalized, False, birth, None, ("invalid_checksum",))

    gender = "male" if int(normalized[16]) % 2 else "female"
    return IdNumberValidation(normalized, True, birth, gender)
