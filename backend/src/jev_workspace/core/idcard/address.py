"""Offline, text-evidenced address splitting; never infer missing parent divisions."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from jev_workspace.core.domain.models import FieldValue
from jev_workspace.core.idcard.address_text import clean_address

ADDRESS_FIELDS = (
    "address_province",
    "address_prefecture",
    "address_county",
    "address_township",
    "address_village",
)
_PLACEHOLDERS = {"市辖区", "县", "省直辖县级行政区划", "自治区直辖县级行政区划"}
_PROVINCE_ALIASES = {
    "内蒙古自治区": "内蒙古",
    "广西壮族自治区": "广西",
    "宁夏回族自治区": "宁夏",
    "新疆维吾尔自治区": "新疆",
    "西藏自治区": "西藏",
}
_TOWNSHIP = re.compile(r"^([\u3400-\u9fff·]{1,24}?(?:街道办事处|街道|苏木|镇|乡))")
_VILLAGE = re.compile(
    r"^([\u3400-\u9fff·]{1,24}?(?:社区居民委员会|社区居委会|村民委员会|居民委员会|嘎查委员会|村委会|居委会|社区|嘎查|村))"
)
_LOWER_BLOCK = re.compile(r"[省市县区旗盟]|路|巷|号|栋|幢|单元|小区|花园|大厦|公寓|工业园|开发区")
_SEPARATORS = re.compile(r"^[,，;；:：]+")


@dataclass(frozen=True)
class Region:
    name: str
    province: str
    prefecture: str | None
    code: str


@lru_cache(maxsize=1)
def region_index() -> tuple[list[Region], list[Region], list[Region], list[Region]]:
    snapshot = json.loads(
        Path(__file__).with_name("data").joinpath("regions-2023.json").read_text(encoding="utf-8")
    )
    provinces, prefectures, counties, direct_towns = [], [], [], []
    for province in snapshot:
        pcode = province["code"]
        provinces.append(Region(province["name"], pcode, None, pcode))
        for prefecture in province["children"]:
            real_prefecture = prefecture["name"] not in _PLACEHOLDERS
            prefcode = prefecture["code"] if real_prefecture else None
            if real_prefecture:
                prefectures.append(Region(prefecture["name"], pcode, prefcode, prefecture["code"]))
            for area in prefecture.get("children", []):
                if area["name"] in _PLACEHOLDERS:
                    continue
                record = Region(area["name"], pcode, prefcode, area["code"])
                if len(area["code"]) == 6:
                    counties.append(record)
                elif len(area["code"]) == 9 and area["name"].endswith(("镇", "乡", "街道", "苏木")):
                    # Direct-admin cities may have township entries at the third JSON level.
                    direct_towns.append(record)
    return provinces, prefectures, counties, direct_towns


def _match(
    text: str, regions: list[Region], province: str | None = None, prefecture: str | None = None
) -> Region | None:
    matches = [
        r
        for r in regions
        if text.startswith(r.name)
        and (province is None or r.province == province)
        and (prefecture is None or r.prefecture == prefecture)
    ]
    return max(matches, key=lambda r: len(r.name)) if matches else None


def _consume(text: str, length: int) -> str:
    return _SEPARATORS.sub("", text[length:])


def _lower_part(text: str, *, village: bool, township_found: bool = False) -> str | None:
    match = (_VILLAGE if village else _TOWNSHIP).match(text)
    if not match:
        return None
    candidate = match[1]
    if not village and text[len(candidate) :].startswith(("镇", "乡")):
        # 新乡镇 / 东乡镇: 乡 inside the place name is not the final level suffix.
        candidate += text[len(candidate)]
    suffixes = (
        (
            "社区居民委员会",
            "社区居委会",
            "村民委员会",
            "居民委员会",
            "嘎查委员会",
            "村委会",
            "居委会",
            "社区",
            "嘎查",
            "村",
        )
        if village
        else ("街道办事处", "街道", "苏木", "镇", "乡")
    )
    suffix = next(s for s in suffixes if candidate.endswith(s))
    stem = candidate[: -len(suffix)]
    # A leading 市 can be part of 市桥街道; an unparsed upper-level suffix is not.
    if _LOWER_BLOCK.search(stem.removeprefix("市")):
        return None
    if village and suffix == "村" and not township_found:
        # 中关村/新村 may be a locality or residential estate, not a village division.
        return None
    if text[len(candidate) :].startswith(("路", "街", "巷", "小区", "花园", "公寓", "大厦")):
        return None
    return candidate


def split_address(address: str | None) -> dict[str, FieldValue]:
    empty = {
        key: FieldValue(None, warnings=("address_component_not_identified",))
        for key in ADDRESS_FIELDS
    }
    if not address:
        return empty
    text = clean_address(address) or ""
    if len(text) > 512:
        return {
            key: FieldValue(None, warnings=("address_too_long_to_split",)) for key in ADDRESS_FIELDS
        }
    try:
        provinces, prefectures, counties, direct_towns = region_index()
    except (OSError, ValueError, KeyError, TypeError):
        return {
            key: FieldValue(None, warnings=("address_dictionary_unavailable",))
            for key in ADDRESS_FIELDS
        }
    result = dict(empty)

    def put(key: str, value: str, evidence: str):
        result[key] = FieldValue(value, warnings=(evidence,))

    province = _match(text, provinces)
    consumed = len(province.name) if province else 0
    if province is None:
        for record in provinces:
            alias = _PROVINCE_ALIASES.get(record.name)
            if (
                alias
                and text.startswith(alias)
                and not text[len(alias) :].startswith(("路", "街", "巷"))
            ):
                province, consumed = record, len(alias)
                break
    if province:
        put("address_province", province.name, "address_name_snapshot_2023")
        text = _consume(text, consumed)
    pcode = province.code if province else None
    prefecture = _match(text, prefectures, pcode)
    if prefecture:
        put("address_prefecture", prefecture.name, "address_name_snapshot_2023")
        text = _consume(text, len(prefecture.name))
        pcode = prefecture.province  # Scope matching only; do not fill an omitted province.
    prefcode = prefecture.code if prefecture else None
    county = _match(text, counties, pcode, prefcode)
    if county:
        put("address_county", county.name, "address_name_snapshot_2023")
        if province and not prefecture:
            # Fill only a unique prefecture for an explicit province + county pair.
            # Never pick one of several same-name counties or a synthetic city tier.
            parents = {
                r.prefecture for r in counties if r.province == pcode and r.name == county.name
            }
            if len(parents) == 1:
                parent = next(
                    (r for r in prefectures if r.code in parents and r.province == pcode), None
                )
                if parent:
                    put("address_prefecture", parent.name, "address_parent_from_snapshot_2023")
        text = _consume(text, len(county.name))
    town = _match(text, direct_towns, pcode, prefcode) if prefecture else None
    township = town.name if town else _lower_part(text, village=False)
    if township:
        put("address_township", township, "address_text_rule_not_verified")
        text = _consume(text, len(township))
    village = _lower_part(text, village=True, township_found=bool(township))
    if village:
        # The final form field carries village/community AND all remaining detail.
        # text has already had OCR labels and identity-number tails removed.
        put("address_village", text, "address_text_rule_not_verified")
    return result
