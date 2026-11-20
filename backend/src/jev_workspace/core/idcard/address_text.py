"""Shared OCR address boundaries for full-image, region and exported values."""

from __future__ import annotations

import re

ADDRESS_LABEL = re.compile(r"^(?:住址|佳址|地址)[:：]?")
NUMBER_LABEL = re.compile(r"(?:公民[\u3400-\u9fff]{0,3}号[码玛]|身份号[码玛]|身份证号[码玛]?)")
NUMBER = re.compile(r"(?<!\d)(?:\d[\s-]*){17}[0-9Xx](?!\d)")


def compact(text: str) -> str:
    return re.sub(r"\s+", "", text).replace("：", ":")


def address_fragment(text: str) -> tuple[str, bool]:
    """Remove explicit labels and stop before ID labels/numbers, not arbitrary prose."""
    value = compact(text)
    value = ADDRESS_LABEL.sub("", value).lstrip(":")
    boundaries = [
        match.start() for pattern in (NUMBER_LABEL, NUMBER) if (match := pattern.search(value))
    ]
    if boundaries:
        return value[: min(boundaries)].rstrip(":,，;；"), True
    return value, False


def clean_address(text: str | None) -> str | None:
    return address_fragment(text)[0] or None if text else None
