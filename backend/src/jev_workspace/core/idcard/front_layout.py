"""Layout-aware helpers for Chinese resident ID-card front images.

These helpers use the standard front-card field zones as a conservative OCR fallback.
They never hard-code a person's values and only fill a field when OCR returns a
plausible value for that zone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from PIL import Image, ImageEnhance, ImageOps

from jev_workspace.core.domain.models import OcrLine
from jev_workspace.core.idcard.address_text import address_fragment
from jev_workspace.core.idcard.validators import validate_cn_id_number
from jev_workspace.core.vision.ocr_engine import OcrEngine

_CHINESE_ONLY = re.compile(r"[^\u3400-\u9fff·]", re.UNICODE)
_ADDRESS_LABELS = ("姓名", "性别", "民族", "出生", "住址", "公民身份号码")


@dataclass(frozen=True)
class FrontLayoutFallback:
    values: dict[str, str]
    confidences: dict[str, float]


def _crop(image: Image.Image, bounds: tuple[float, float, float, float]) -> Image.Image:
    left, top, right, bottom = bounds
    return image.crop(
        (
            round(image.width * left),
            round(image.height * top),
            round(image.width * right),
            round(image.height * bottom),
        )
    )


def _enhance(image: Image.Image) -> Image.Image:
    grayscale = ImageOps.grayscale(image)
    contrast = ImageEnhance.Contrast(grayscale).enhance(1.7)
    return contrast.resize((contrast.width * 2, contrast.height * 2), Image.Resampling.LANCZOS)


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text).replace("：", ":")


def _strip_label(text: str, labels: tuple[str, ...]) -> str:
    value = _compact(text)
    for label in labels:
        if label in value:
            value = value.split(label, 1)[1]
            break
    value = re.split(r"姓名|性别|民族|出生|住址|公民身份号码", value, maxsplit=1)[0]
    return value.lstrip(":")


def _clean_name(text: str) -> str | None:
    value = _CHINESE_ONLY.sub("", _strip_label(text, ("姓名",)))
    return value if 2 <= len(value) <= 8 else None


def _clean_ethnicity(text: str) -> str | None:
    value = _CHINESE_ONLY.sub("", _strip_label(text, ("民族",)))
    return value if 1 <= len(value) <= 5 else None


def _extract_profile(lines: list[OcrLine]) -> tuple[dict[str, str], dict[str, float]]:
    values: dict[str, str] = {}
    confidences: dict[str, float] = {}
    for line in lines:
        text = _compact(line.text)
        if "姓名" in text and "name" not in values:
            name = _clean_name(text)
            if name:
                values["name"] = name
                confidences["name"] = line.confidence
        if "性别" in text and "gender" not in values:
            if "男" in text:
                values["gender"] = "male"
                confidences["gender"] = line.confidence
            elif "女" in text:
                values["gender"] = "female"
                confidences["gender"] = line.confidence
        # Some mobile photos split the blue label and the black value into separate OCR
        # lines. This ROI is restricted to the profile rows, so a short gender marker is
        # a safer fallback here than treating it as arbitrary body text.
        if "gender" not in values:
            if "男" in text:
                values["gender"] = "male"
                confidences["gender"] = line.confidence
            elif "女" in text:
                values["gender"] = "female"
                confidences["gender"] = line.confidence
        if "民族" in text and "ethnicity" not in values:
            ethnicity = _clean_ethnicity(text)
            if ethnicity:
                values["ethnicity"] = ethnicity
                confidences["ethnicity"] = line.confidence
    if "name" not in values:
        # On blurred cards, OCR can preserve the black name text while losing the nearby
        # blue "姓名" label. Within the top profile ROI, choose only a short, label-free,
        # digit-free Chinese candidate; later rows are excluded by their known labels.
        candidates: list[tuple[float, OcrLine, str]] = []
        for line in lines:
            text = _compact(line.text)
            if any(label in text for label in ("姓名", "性别", "民族", "出生", "住址")):
                continue
            if "男" in text or "女" in text or any(character.isdigit() for character in text):
                continue
            candidate = _CHINESE_ONLY.sub("", text)
            if not 2 <= len(candidate) <= 5 or candidate != text:
                continue
            top = min((point[1] for point in line.box), default=float("inf"))
            candidates.append((top, line, candidate))
        if candidates:
            _, line, candidate = min(candidates, key=lambda item: item[0])
            values["name"] = candidate
            confidences["name"] = line.confidence
    return values, confidences


def _is_address_line(text: str) -> bool:
    value = _compact(text)
    if not value or any(label in value for label in _ADDRESS_LABELS):
        return False
    if validate_cn_id_number(value).valid:
        return False
    chinese_count = len(_CHINESE_ONLY.sub("", value))
    return chinese_count >= 4


def _extract_address(lines: list[OcrLine]) -> tuple[str | None, float | None]:
    candidates = []
    for line in lines:
        fragment, stopped = address_fragment(line.text)
        if _is_address_line(fragment) or (candidates and re.fullmatch(r"[\u3400-\u9fff\d号附-]{1,20}", fragment)):
            candidates.append(OcrLine(fragment, line.confidence, line.box))
        if stopped:
            break
    if not candidates:
        return None, None
    value = "".join(_compact(line.text) for line in candidates)
    confidence = sum(line.confidence for line in candidates) / len(candidates)
    return value, confidence


def reuse_front_lines(lines: list[OcrLine]) -> FrontLayoutFallback:
    """Reuse positioned full-image OCR before paying for any region inference."""
    birth = [line for line in lines if line.box and "出生" in line.text]
    identifiers = [line for line in lines if line.box and address_fragment(line.text)[1]]
    if not birth or not identifiers:
        return FrontLayoutFallback({}, {})
    birth_top = min(point[1] for line in birth for point in line.box)
    birth_bottom = max(point[1] for line in birth for point in line.box)
    id_top = min(point[1] for line in identifiers for point in line.box)
    profile = [line for line in lines if line.box and max(p[1] for p in line.box) < birth_top]
    values, confidences = _extract_profile(profile)
    address_lines = sorted(
        [
            line
            for line in lines
            if line.box
            and min(p[1] for p in line.box) > birth_bottom
            and max(p[1] for p in line.box) < id_top
        ],
        key=lambda line: min(p[1] for p in line.box),
    )
    address, confidence = _extract_address(address_lines)
    # Boundaries alone are not enough: require an explicit administrative suffix.
    if address and re.match(r"^[\u3400-\u9fff]{2,20}?(?:省|市|自治区|自治州|县|区)", address):
        values["address"], confidences["address"] = address, confidence
    return FrontLayoutFallback(values, confidences)


def recognize_front_layout(
    image: Image.Image,
    engine: OcrEngine,
    *,
    required_fields: set[str] | None = None,
) -> FrontLayoutFallback:
    """Read only required zones, keeping profile and address text spatially isolated."""
    if required_fields is not None and not required_fields.intersection(
        {"name", "gender", "ethnicity", "address"}
    ):
        return FrontLayoutFallback(values={}, confidences={})

    values: dict[str, str] = {}
    confidences: dict[str, float] = {}

    if required_fields is None or required_fields.intersection({"name", "gender", "ethnicity"}):
        lines = engine.recognize(_enhance(_crop(image, (0.06, 0.06, 0.62, 0.43))))
        profile_values, profile_confidences = _extract_profile(lines)
        values.update(profile_values)
        confidences.update(profile_confidences)
    if required_fields is None or "address" in required_fields:
        lines = engine.recognize(_enhance(_crop(image, (0.06, 0.32, 0.68, 0.70))))
        address, address_confidence = _extract_address(lines)
        if address and address_confidence is not None:
            values["address"] = address
            confidences["address"] = address_confidence

    return FrontLayoutFallback(values=values, confidences=confidences)
