"""Safe upgrade for the YP unit conversion task.

The current YP schema carries the complete unit contract on ``UNITTABLE``.
``UNITGROUP`` is a separate master-data task and must not be joined into the
unit task: doing so loses rows and makes the old ``UnitID <> groups.UnitID``
filter incorrect for rows whose ``UnitID2`` already identifies the base unit.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from jev_workspace.core.integrations.configuration import (
    IntegrationConfig,
    require_legacy_migration,
)

UNIT_TASK_ID = "yp-review-20261031-unit"
UNIT_TASK_SETTING = "integration-config:" + UNIT_TASK_ID
UNIT_GROUP_TASK_ID = "yp-review-20261031-unit_group"
UNIT_GROUP_TASK_SETTING = "integration-config:" + UNIT_GROUP_TASK_ID
CONTRACT_VERSION = 2
UNIT_GROUP_PRECISION_CONTRACT_VERSION = 1


def _field(path: str) -> dict[str, Any]:
    return {"kind": "field", "value": path}


def _constant(value: Any) -> dict[str, Any]:
    result = {"kind": "constant"}
    if value is not None:
        result["value"] = value
    return result


def _comparison(operator: str, left: dict, right: dict) -> dict[str, Any]:
    return {"kind": "comparison", "value": operator, "args": [left, right]}


def _convert_type_expression(root: str) -> dict[str, Any]:
    source = _field(f"{root}.ConverType")
    # Returning null is intentional: the mapping is required, so preview and
    # dispatch fail closed for every value other than the two confirmed labels.
    return {
        "kind": "function",
        "value": "条件取值",
        "args": [
            _comparison("eq", source, _constant("固定")),
            _constant("0"),
            {
                "kind": "function",
                "value": "条件取值",
                "args": [
                    _comparison("eq", source, _constant("浮动")),
                    _constant("1"),
                    _constant(None),
                ],
            },
        ],
    }


def _mapping(
    target: str,
    expression: dict[str, Any],
    target_type: str,
    *,
    required: bool,
) -> dict[str, Any]:
    return {
        "target": target,
        "expression": expression,
        "target_type": target_type,
        "required": required,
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


def upgrade_unit_group_task_config(value: dict[str, Any]) -> dict[str, Any]:
    """Return an idempotently upgraded, disabled unit-group configuration."""
    require_legacy_migration(value)
    original = deepcopy(value)
    candidate = deepcopy(value)
    if (
        candidate.get("id") != UNIT_GROUP_TASK_ID
        or candidate.get("target_type") != "unit_group"
    ):
        raise ValueError(
            "unit-group precision upgrade only accepts the confirmed YP unit-group task"
        )

    entities = candidate.setdefault("source_entities", [])
    if not entities:
        raise ValueError("unit-group task has no source entity")
    root_entity = entities[0]
    if str(root_entity.get("name") or "").casefold() != "unitgroup":
        raise ValueError("unit-group task root source is not UNITGROUP")
    root = str(root_entity.get("alias") or root_entity.get("name") or "")

    mappings = candidate.setdefault("mappings", [])
    _upsert_mapping(
        mappings,
        _mapping(
            "Model.FPrecision",
            _field(f"{root}.UnitAcc"),
            "integer",
            required=False,
        ),
    )

    candidate["enabled"] = False
    if candidate.get("status") == "enabled":
        candidate["status"] = "saved"
    options = candidate.setdefault("target_options", {})
    options.pop("target_metadata_review", None)
    options["unit_group_precision_contract"] = {
        "version": UNIT_GROUP_PRECISION_CONTRACT_VERSION,
        "source_field": f"{root}.UnitAcc",
        "target_field": "Model.FPrecision",
        "target_metadata_refresh_required": True,
        "target_written": False,
    }
    note = (
        "2026-11-20：计量组基准单位精度取 UNITGROUP.UnitAcc；"
        "配置变更后保持停用，刷新目标目录并复核后再启用。"
    )
    remarks = [line for line in str(candidate.get("remark") or "").splitlines() if line]
    if note not in remarks:
        candidate["remark"] = "\n".join([*remarks, note])

    if candidate == original:
        return original
    candidate["version"] = int(original.get("version", 1)) + 1
    return IntegrationConfig.from_dict(candidate).to_dict()


def upgrade_unit_task_config(value: dict[str, Any]) -> dict[str, Any]:
    """Return an idempotently upgraded, disabled unit task configuration."""
    require_legacy_migration(value)
    original = deepcopy(value)
    candidate = deepcopy(value)
    if candidate.get("id") != UNIT_TASK_ID or candidate.get("target_type") != "unit":
        raise ValueError("unit conversion upgrade only accepts the confirmed YP unit task")

    entities = candidate.setdefault("source_entities", [])
    if not entities:
        raise ValueError("unit task has no source entity")
    root_entity = entities[0]
    if str(root_entity.get("name") or "").casefold() != "unittable":
        raise ValueError("unit task root source is not UNITTABLE")
    root = str(root_entity.get("alias") or root_entity.get("name") or "")

    # The unit task is intentionally one-table.  Remove the historical
    # UNITGROUP entity, all joins, and the invalid UnitID<>groups.UnitID guard.
    # Keep only filters that do not reference the retired groups alias.
    candidate["source_entities"] = [root_entity]
    candidate["joins"] = []

    def references_groups(node: Any) -> bool:
        if isinstance(node, dict):
            if node.get("kind") == "field" and str(node.get("value") or "").casefold().startswith("groups."):
                return True
            return any(references_groups(item) for item in node.values())
        if isinstance(node, list):
            return any(references_groups(item) for item in node)
        return False

    candidate["filters"] = [
        item for item in candidate.get("filters", []) if not references_groups(item)
    ]

    mappings = candidate.setdefault("mappings", [])
    required_mappings = (
        _mapping(
            "Model.SubHeadEntity.FConvertType",
            _convert_type_expression(root),
            "text",
            required=True,
        ),
        _mapping(
            "Model.SubHeadEntity.FCurrentUnitId.FNumber",
            _field(f"{root}.UnitID"),
            "text",
            required=True,
        ),
        _mapping(
            "Model.SubHeadEntity.FDestUnitId.FNumber",
            _field(f"{root}.UnitID2"),
            "text",
            required=True,
        ),
        _mapping(
            "Model.SubHeadEntity.FConvertDenominator",
            _field(f"{root}.convertD"),
            "decimal",
            required=True,
        ),
        _mapping(
            "Model.SubHeadEntity.FConvertNumerator",
            _field(f"{root}.convertN"),
            "decimal",
            required=True,
        ),
        _mapping(
            "Model.FPrecision",
            _field(f"{root}.UnitAcc"),
            "integer",
            required=False,
        ),
        _mapping(
            "Model.FIsBaseUnit",
            _constant(False),
            "boolean",
            required=False,
        ),
    )
    for item in required_mappings:
        _upsert_mapping(mappings, item)

    candidate["enabled"] = False
    if candidate.get("status") == "enabled":
        candidate["status"] = "saved"
    options = candidate.setdefault("target_options", {})
    # The saved review predates this contract and would hide the new paths in
    # the editor until a live account refresh replaces it.
    options.pop("target_metadata_review", None)
    options["unit_conversion_contract"] = {
        "version": CONTRACT_VERSION,
        "source_table": root,
        "base_unit_source_field": f"{root}.UnitID2",
        "precision_source_field": f"{root}.UnitAcc",
        "convert_type_values": {"固定": "0", "浮动": "1"},
        "unknown_convert_type": "fail_closed",
        "target_metadata_refresh_required": True,
        "target_written": False,
    }
    note = (
        "2026-11-21：按已补齐的 YP UNITTABLE 字段修正单位任务；"
        "目标基准单位取 UnitID2、精度取 UnitAcc，不再联接 UNITGROUP，"
        "移除错误的 UnitID<>groups.UnitID 过滤；未知换算类型失败关闭，"
        "真实金蝶写入仍未执行。"
    )
    remarks = [line for line in str(candidate.get("remark") or "").splitlines() if line]
    if note not in remarks:
        candidate["remark"] = "\n".join([*remarks, note])

    if candidate == original:
        return original
    candidate["version"] = int(original.get("version", 1)) + 1
    return IntegrationConfig.from_dict(candidate).to_dict()
