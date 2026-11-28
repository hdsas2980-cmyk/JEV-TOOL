"""Safe upgrade for the YP material-category mapping contract."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from jev_workspace.core.integrations.configuration import (
    IntegrationConfig,
    require_legacy_migration,
)

MATERIAL_TASK_ID = "yp-review-20261031-material"
MATERIAL_TASK_SETTING = "integration-config:" + MATERIAL_TASK_ID
MATERIAL_CATEGORY_VARIABLE = "存货类别编码"
MATERIAL_CATEGORY_VARIABLE_PATH = "任务." + MATERIAL_CATEGORY_VARIABLE
DEFAULT_MATERIAL_CATEGORY_CODE = "CHLB01_SYS"
CONTRACT_VERSION = 1


def _category_mapping() -> dict[str, Any]:
    return {
        "target": "Model.SubHeadEntity.FCategoryID.FNumber",
        "expression": {"kind": "variable", "value": MATERIAL_CATEGORY_VARIABLE_PATH},
        "target_type": "text",
        "required": True,
        "scope": "header",
        "use_target_default": False,
    }


def _upsert_mapping(mappings: list[dict], value: dict) -> None:
    target = value["target"].casefold()
    for index, current in enumerate(mappings):
        if str(current.get("target") or "").casefold() == target:
            mappings[index] = value
            return
    mappings.append(value)


def upgrade_material_category_task_config(value: dict[str, Any]) -> dict[str, Any]:
    """Replace the missing WMM.mCategory field with a controlled task variable."""
    require_legacy_migration(value)
    original = deepcopy(value)
    candidate = deepcopy(value)
    if candidate.get("id") != MATERIAL_TASK_ID or candidate.get("target_type") != "material":
        raise ValueError("material-category upgrade only accepts the confirmed YP material task")

    entities = candidate.setdefault("source_entities", [])
    if not entities or str(entities[0].get("name") or "").casefold() != "wmm":
        raise ValueError("material task root source is not WMM")

    options = candidate.setdefault("target_options", {})
    shared = options.get("shared_context")
    if not isinstance(shared, dict):
        shared = {}
        options["shared_context"] = shared
    if not isinstance(shared.get("constants"), dict):
        shared["constants"] = {}
    if not isinstance(shared.get("variables"), dict):
        shared["variables"] = {}
    variables = shared["variables"]
    variables[MATERIAL_CATEGORY_VARIABLE] = {
        "type": "text",
        "expression": repr(DEFAULT_MATERIAL_CATEGORY_CODE),
    }
    _upsert_mapping(candidate.setdefault("mappings", []), _category_mapping())

    candidate["enabled"] = False
    if candidate.get("status") == "enabled":
        candidate["status"] = "saved"
    options.pop("target_metadata_review", None)
    options["material_category_contract"] = {
        "version": CONTRACT_VERSION,
        "target_field": "Model.SubHeadEntity.FCategoryID.FNumber",
        "variable": MATERIAL_CATEGORY_VARIABLE_PATH,
        "default_code": DEFAULT_MATERIAL_CATEGORY_CODE,
        "reference_form": "BD_MATERIALCATEGORY",
        "target_metadata_refresh_required": True,
        "target_written": False,
    }
    note = (
        "2026-11-20：存货类别不再读取不存在的 WMM.mCategory；"
        "改由任务枚举变量选择当前账套 BD_MATERIALCATEGORY.FNumber，"
        "初始值使用已核对的目标默认类别 CHLB01_SYS。"
    )
    remarks = [line for line in str(candidate.get("remark") or "").splitlines() if line]
    if note not in remarks:
        candidate["remark"] = "\n".join([*remarks, note])

    if candidate == original:
        return original
    candidate["version"] = int(original.get("version", 1)) + 1
    return IntegrationConfig.from_dict(candidate).to_dict()
