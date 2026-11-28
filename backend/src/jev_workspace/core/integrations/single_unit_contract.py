"""Confirmed single-unit contract for YP materials and business documents."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from jev_workspace.core.integrations.configuration import (
    IntegrationConfig,
    require_legacy_migration,
)

MATERIAL_TASK_ID = "yp-review-20261031-material"
BUSINESS_TASK_TYPES = (
    "purchase_order",
    "purchase_in_stock",
    "purchase_return",
    "other_out_stock",
    "production_return",
)
TASK_IDS = (MATERIAL_TASK_ID,) + tuple(
    f"yp-review-20261031-{kind}" for kind in BUSINESS_TASK_TYPES
)
TASK_SETTINGS = tuple("integration-config:" + task_id for task_id in TASK_IDS)
CONTRACT_VERSION = 1

MATERIAL_UNIT_TARGETS = (
    "Model.SubHeadEntity.FBaseUnitId.FNumber",
    "Model.SubHeadEntity1.FStoreUnitID.FNumber",
    "Model.SubHeadEntity2.FSalePriceUnitId.FNumber",
    "Model.SubHeadEntity2.FSaleUnitId.FNumber",
    "Model.SubHeadEntity3.FPurchaseUnitId.FNumber",
    "Model.SubHeadEntity3.FPurchasePriceUnitId.FNumber",
    "Model.SubHeadEntity5.FMinIssueUnitId.FNumber",
)
EXPLICIT_DOCUMENT_UNIT_TARGETS = {
    "purchase_order": (
        "Model.FPOOrderEntry[].FUnitID.FNumber",
        "Model.FPOOrderEntry[].FPriceUnitId.FNumber",
        "Model.FPOOrderEntry[].FStockUnitID.FNumber",
    ),
    "purchase_in_stock": (
        "Model.FInStockEntry[].FUnitID.FNumber",
        "Model.FInStockEntry[].FPriceUnitID.FNumber",
    ),
    "purchase_return": (
        "Model.FPURMRBENTRY[].FUnitID.FNumber",
        "Model.FPURMRBENTRY[].FPRICEUNITID.FNumber",
    ),
    "other_out_stock": ("Model.FEntity[].FUnitID.FNumber",),
    "production_return": ("Model.FEntity[].FUnitID.FNumber",),
}
DERIVED_TARGETS = {
    "purchase_in_stock": (
        "Model.FInStockEntry[].FRemainInStockUnitId.FNumber",
        "Model.FInStockEntry[].FBaseUnitID.FNumber",
        "Model.FPurchaseOrgId.FNumber",
        "Model.FInStockFin.FSettleOrgId.FNumber",
    ),
    "purchase_return": (
        "Model.FPURMRBENTRY[].FCarryUnitId.FNumber",
        "Model.FPURMRBENTRY[].FBASEUNITID.FNumber",
    ),
    "other_out_stock": ("Model.FEntity[].FBaseUnitId.FNumber",),
}


def _mapping(target: str, source: str) -> dict[str, Any]:
    return {
        "target": target,
        "expression": {"kind": "field", "value": source},
        "target_type": "text",
        "required": True,
        "scope": "detail" if "[]" in target else "header",
        "use_target_default": False,
    }


def _upsert_mapping(mappings: list[dict], value: dict) -> None:
    target = value["target"].casefold()
    for index, current in enumerate(mappings):
        if str(current.get("target") or "").casefold() == target:
            mappings[index] = value
            return
    mappings.append(value)


def _remove_mappings(mappings: list[dict], targets: tuple[str, ...]) -> None:
    folded = {target.casefold() for target in targets}
    mappings[:] = [
        mapping
        for mapping in mappings
        if str(mapping.get("target") or "").casefold() not in folded
    ]


def _ensure_material_join(candidate: dict[str, Any]) -> None:
    detail = str(candidate.get("detail_entity") or "").strip()
    if not detail:
        raise ValueError("business document has no detail entity")
    entities = candidate.setdefault("source_entities", [])
    aliases = {
        str(entity.get("alias") or entity.get("name") or "").casefold()
        for entity in entities
    }
    if "materials" not in aliases:
        entities.append(
            {
                "kind": "table",
                "schema": "dbo",
                "name": "WMM",
                "alias": "materials",
                "key": "RecordID",
                "version_column": "",
            }
        )
    joins = candidate.setdefault("joins", [])
    wanted = {
        "left_entity": detail,
        "left_field": "mID",
        "join_type": "LEFT",
        "right_entity": "materials",
        "right_field": "mID",
    }
    if not any(
        all(
            str(join.get(key) or "").casefold() == str(expected).casefold()
            for key, expected in wanted.items()
        )
        for join in joins
    ):
        joins.append(wanted)


def upgrade_single_unit_task_config(value: dict[str, Any]) -> dict[str, Any]:
    """Use WMM.UnitID once and let Kingdee derive locked unit references."""
    require_legacy_migration(value)
    original = deepcopy(value)
    candidate = deepcopy(value)
    task_id = str(candidate.get("id") or "")
    target_type = str(candidate.get("target_type") or "")
    if task_id not in TASK_IDS:
        raise ValueError("single-unit upgrade only accepts confirmed YP tasks")
    if task_id == MATERIAL_TASK_ID:
        if target_type != "material":
            raise ValueError("material task target type changed")
        entities = candidate.get("source_entities") or []
        if not entities or str(entities[0].get("name") or "").casefold() != "wmm":
            raise ValueError("material task root source is not WMM")
        source = "WMM.UnitID"
        targets = MATERIAL_UNIT_TARGETS
    else:
        expected = task_id.removeprefix("yp-review-20261031-")
        if target_type != expected or target_type not in BUSINESS_TASK_TYPES:
            raise ValueError("business task target type changed")
        _ensure_material_join(candidate)
        source = "materials.UnitID"
        targets = EXPLICIT_DOCUMENT_UNIT_TARGETS[target_type]

    mappings = candidate.setdefault("mappings", [])
    _remove_mappings(mappings, DERIVED_TARGETS.get(target_type, ()))
    for target in targets:
        _upsert_mapping(mappings, _mapping(target, source))

    candidate["enabled"] = False
    if candidate.get("status") == "enabled":
        candidate["status"] = "saved"
    options = candidate.setdefault("target_options", {})
    options.pop("target_metadata_review", None)
    options["single_unit_contract"] = {
        "version": CONTRACT_VERSION,
        "source_field": "WMM.UnitID",
        "explicit_target_fields": list(targets),
        "derived_target_fields": list(DERIVED_TARGETS.get(target_type, ())),
        "save_delete_verified_on": "2026-11-20",
        "target_metadata_refresh_required": True,
        "target_written": False,
    }
    note = (
        "2026-11-20：来源只保留 WMM.UnitID 一个目标单位编码；业务分录按 mID 关联 WMM，"
        "仅提交目标可编辑单位字段，锁定/隐藏单位由目标 Save 自动派生。"
    )
    remarks = [line for line in str(candidate.get("remark") or "").splitlines() if line]
    if note not in remarks:
        candidate["remark"] = "\n".join([*remarks, note])

    if candidate == original:
        return original
    candidate["version"] = int(original.get("version", 1)) + 1
    return IntegrationConfig.from_dict(candidate).to_dict()
