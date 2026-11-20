"""Layout fallback for the issuing-authority line on card backs."""

from __future__ import annotations

import re

from jev_workspace.core.domain.models import OcrLine

_CHINESE = re.compile(r"[\u3400-\u9fff]")
_DATE_INTERVAL = re.compile(r"\d{4}\s*[.年/-]\s*\d{1,2}.*[-至].*\d{4}")
_LABEL_OR_TITLE = ("中华", "人民", "居民", "身份证", "签发", "机关", "有效", "期限")


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text).replace("：", ":")


def _coordinates(line: OcrLine) -> tuple[float, float]:
    if not line.box:
        return float("inf"), float("inf")
    return min(point[0] for point in line.box), min(point[1] for point in line.box)


def find_issuing_authority(lines: list[OcrLine]) -> tuple[str | None, float | None]:
    """Find the lower-left authority value when the blue label was OCR-misread.

    A candidate must be a Chinese-only value line located immediately above the
    validity interval. This avoids using the prominent document title as authority.
    """
    validity_lines = [line for line in lines if _DATE_INTERVAL.search(_compact(line.text))]
    if not validity_lines:
        return None, None
    _, validity_y = min((_coordinates(line) for line in validity_lines), key=lambda item: item[1])
    candidates: list[tuple[float, float, OcrLine, str]] = []
    for line in lines:
        value = _compact(line.text)
        if any(token in value for token in _LABEL_OR_TITLE):
            continue
        if not value or any(character.isdigit() for character in value):
            continue
        if len(_CHINESE.findall(value)) < 4 or len(_CHINESE.findall(value)) != len(value):
            continue
        x, y = _coordinates(line)
        if y >= validity_y or y == float("inf"):
            continue
        # Authority is the closest qualifying value line directly above validity.
        candidates.append((validity_y - y, -x, line, value))
    if not candidates:
        return None, None
    _, _, line, value = min(candidates, key=lambda item: (item[0], item[1]))
    return value, line.confidence
