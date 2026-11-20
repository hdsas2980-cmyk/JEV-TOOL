"""Rule-based, review-first extraction from generic OCR lines.

The parser deliberately prefers missing values and warnings to speculative text.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date

from jev_workspace.core.domain.models import CardSide, FieldValue, OcrLine
from jev_workspace.core.idcard.address_text import (
    ADDRESS_LABEL,
    address_fragment,
    clean_address,
)
from jev_workspace.core.idcard.validators import validate_cn_id_number
from jev_workspace.core.vision.text_layout import ordered_rows

_SPACE = re.compile(r"\s+")
_ID_CANDIDATE = re.compile(r"(?<!\d)(?:\d[\s-]*){17}[0-9Xx](?![0-9A-Za-z])")
_DATE = re.compile(r"(\d{4})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})\s*日?")
_VALIDITY = re.compile(
    r"(\d{4})\s*[.年/-]\s*(\d{1,2})\s*[.月/-]\s*(\d{1,2})\s*(?:日)?\s*[-至]\s*"
    r"(\d{4})\s*[.年/-]\s*(\d{1,2})\s*[.月/-]\s*(\d{1,2})\s*(?:日)?"
)
_LONG_VALIDITY = re.compile(
    r"(\d{4})\s*[.年/-]\s*(\d{1,2})\s*[.月/-]\s*(\d{1,2})\s*(?:日)?\s*[-至]\s*长期"
)
_LABELS = re.compile(r"姓名|性别|民族|出生|住址|佳址|公民.{0,3}号码|签发机关|有效期限")
# Exact vocabulary validates ethnicity; it never substitutes a similar-looking word.
ETHNICITIES = frozenset(
    [
        "汉",
        "蒙古",
        "回",
        "藏",
        "维吾尔",
        "苗",
        "彝",
        "壮",
        "布依",
        "朝鲜",
        "满",
        "侗",
        "瑶",
        "白",
        "土家",
        "哈尼",
        "哈萨克",
        "傣",
        "黎",
        "傈僳",
        "佤",
        "畲",
        "高山",
        "拉祜",
        "水",
        "东乡",
        "纳西",
        "景颇",
        "柯尔克孜",
        "土",
        "达斡尔",
        "仫佬",
        "羌",
        "布朗",
        "撒拉",
        "毛南",
        "仡佬",
        "锡伯",
        "阿昌",
        "普米",
        "塔吉克",
        "怒",
        "乌孜别克",
        "俄罗斯",
        "鄂温克",
        "德昂",
        "保安",
        "裕固",
        "京",
        "塔塔尔",
        "独龙",
        "鄂伦春",
        "赫哲",
        "门巴",
        "珞巴",
        "基诺",
    ]
)


def _compact(value: str) -> str:
    return _SPACE.sub("", value).replace("：", ":").strip()


def _field(value: str | None, confidence: float | None = None, **kwargs: object) -> FieldValue:
    return FieldValue(value=value, confidence=confidence, **kwargs)


def classify_side(lines: Iterable[OcrLine]) -> CardSide:
    joined = "".join(_compact(line.text) for line in lines)
    back_points = sum(token in joined for token in ("签发机关", "有效期限", "居民身份证"))
    front_points = sum(
        token in joined for token in ("姓名", "性别", "民族", "住址", "公民身份号码")
    )
    if back_points >= 2 and back_points > front_points:
        return CardSide.BACK
    if front_points >= 2:
        return CardSide.FRONT
    return CardSide.UNKNOWN


def _inline_or_next(
    lines: list[OcrLine], labels: tuple[str, ...]
) -> tuple[str | None, float | None]:
    for index, line in enumerate(lines):
        compact = _compact(line.text)
        for label in labels:
            if label not in compact:
                continue
            tail = compact.split(label, 1)[1].lstrip(":")
            # OCR can put gender and ethnicity in one row. Do not carry the next label.
            tail = _LABELS.split(tail, maxsplit=1)[0]
            if tail:
                return tail, line.confidence
            if not line.box and index + 1 < len(lines):
                candidate = _compact(lines[index + 1].text)
                if candidate and not _LABELS.search(candidate):
                    return candidate, lines[index + 1].confidence
    return None, None


def _find_id(lines: list[OcrLine]) -> tuple[str | None, float | None]:
    for line in lines:
        match = _ID_CANDIDATE.search(line.text)
        if match:
            return match.group(0), line.confidence
    return None, None


def _format_date(year: str, month: str, day: str) -> str | None:
    try:
        return date(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return None


def _find_birth(lines: list[OcrLine]) -> tuple[str | None, float | None]:
    for line in lines:
        match = _DATE.search(line.text)
        if match:
            return _format_date(*match.groups()), line.confidence
    return None, None


def _extract_address(lines: list[OcrLine]) -> tuple[str | None, float | None]:
    for index, line in enumerate(lines):
        compact = _compact(line.text)
        if not ADDRESS_LABEL.match(compact):
            continue
        first, stopped = address_fragment(compact)
        fragments = [first]
        confidences = [line.confidence]
        if stopped:
            return first or None, line.confidence
        for candidate in lines[index + 1 : index + 5]:
            candidate_text = _compact(candidate.text)
            if not candidate_text:
                break
            if any(label in candidate_text for label in ("姓名", "性别", "民族", "出生")):
                break
            # Security marks outside the address block are not address continuations.
            if re.fullmatch(r"[A-Za-z]+", candidate_text):
                continue
            if line.box and candidate.box:
                left = min(p[0] for p in line.box)
                right = max(p[0] for p in line.box)
                candidate_left = min(p[0] for p in candidate.box)
                height = max(p[1] for p in line.box) - min(p[1] for p in line.box)
                if candidate_left > right + height * 2 or candidate_left < left - height * 2:
                    continue
            fragment, stopped = address_fragment(candidate_text)
            if fragment:
                fragments.append(fragment)
                confidences.append(candidate.confidence)
            if stopped:
                break
        value = "".join(fragment for fragment in fragments if fragment)
        if value:
            return value, sum(confidences) / len(confidences)
    return None, None


def _front_fields(lines: list[OcrLine]) -> dict[str, FieldValue]:
    name, name_score = _inline_or_next(lines, ("姓名",))
    gender, gender_score = _inline_or_next(lines, ("性别",))
    ethnicity, ethnicity_score = _inline_or_next(lines, ("民族",))
    address, address_score = _extract_address(lines)
    id_number, id_score = _find_id(lines)
    validation = validate_cn_id_number(id_number)
    birth, birth_score = _find_birth(lines)
    normalized_gender = {"男": "male", "女": "female"}.get((gender or "").replace(" ", ""), gender)
    # A checksum-valid identity number is the authoritative source for the
    # two fields encoded in it.  OCR text for gender/date is easily damaged
    # by glare, background and character segmentation, so do not let a
    # contradictory OCR token leak into the API result. Keep a warning
    # below so callers can still review the source disagreement.
    derived_warnings: dict[str, tuple[str, ...]] = {"gender": (), "birth_date": ()}
    if validation.valid:
        expected_birth = validation.birth_date.isoformat()
        if birth and birth != expected_birth:
            derived_warnings["birth_date"] = ("birth_date_id_conflict",)
        birth, birth_score = expected_birth, id_score
        expected_gender = validation.gender
        if normalized_gender and normalized_gender != expected_gender:
            derived_warnings["gender"] = ("gender_id_conflict",)
        normalized_gender, gender_score = expected_gender, id_score
    return {
        "name": _field(name, name_score),
        "gender": _field(normalized_gender, gender_score, valid=validation.valid, warnings=derived_warnings["gender"]),
        "ethnicity": _field(ethnicity, ethnicity_score),
        "birth_date": _field(birth, birth_score, valid=validation.valid, warnings=derived_warnings["birth_date"]),
        "address": _field(address, address_score),
        "id_number": _field(
            validation.normalized or id_number,
            id_score,
            valid=validation.valid,
            warnings=validation.warnings,
        ),
    }


def merge_front_fallback(
    fields: dict[str, FieldValue], values: dict[str, str], confidences: dict[str, float]
) -> dict[str, FieldValue]:
    """Use layout fallback for missing or structurally implausible full-image fields."""
    merged = dict(fields)
    for name, value in values.items():
        current = merged.get(name)
        if (
            current is None
            or not current.value
            or not is_plausible_front_value(name, current.value)
        ):
            merged[name] = _field(
                clean_address(value) if name == "address" else value, confidences.get(name)
            )
    return merged


def merge_back_fallback(
    fields: dict[str, FieldValue], authority: str | None, confidence: float | None
) -> dict[str, FieldValue]:
    """Fill a missing issuing authority from the standard back-card layout."""
    if not authority or (fields.get("issuing_authority") and fields["issuing_authority"].value):
        return fields
    merged = dict(fields)
    merged["issuing_authority"] = _field(authority, confidence)
    return merged


def is_plausible_front_value(name: str, value: str) -> bool:
    compact = _compact(value)
    if name == "name":
        chinese = re.sub(r"[^\u3400-\u9fff·]", "", compact)
        return 2 <= len(chinese) <= 8 and chinese == compact and not _LABELS.search(compact)
    if name == "gender":
        return compact in {"male", "female", "男", "女"}
    if name == "ethnicity":
        return compact in ETHNICITIES
    if name == "address":
        return clean_address(compact) == compact and len(compact) >= 4
    return bool(compact)


def _back_fields(lines: list[OcrLine]) -> dict[str, FieldValue]:
    authority, authority_score = _inline_or_next(lines, ("签发机关",))
    valid_from: str | None = None
    valid_to: str | None = None
    validity_score: float | None = None
    for line in lines:
        # Lost punctuation is recoverable only for an unambiguous fixed-width MMDD.
        text = re.sub(r"(\d{4})[.年/-](\d{2})(\d{2})(?!\d)", r"\1.\2.\3", line.text)
        long_match = _LONG_VALIDITY.search(text)
        if long_match:
            valid_from = _format_date(*long_match.groups())
            valid_to = "长期"
            validity_score = line.confidence
            break
        if "有效期限" not in _compact(text) and not _VALIDITY.search(text):
            continue
        match = _VALIDITY.search(text)
        if match:
            valid_from = _format_date(*match.groups()[:3])
            valid_to = _format_date(*match.groups()[3:])
            validity_score = line.confidence
            break
    return {
        "issuing_authority": _field(authority, authority_score),
        "valid_from": _field(valid_from, validity_score),
        "valid_to": _field(valid_to, validity_score),
    }


def parse_fields(
    lines: list[OcrLine], side: CardSide | None = None
) -> tuple[CardSide, dict[str, FieldValue]]:
    lines = ordered_rows(lines)
    inferred_side = side if side and side != CardSide.UNKNOWN else classify_side(lines)
    if inferred_side == CardSide.FRONT:
        return inferred_side, _front_fields(lines)
    if inferred_side == CardSide.BACK:
        return inferred_side, _back_fields(lines)
    return CardSide.UNKNOWN, {}
