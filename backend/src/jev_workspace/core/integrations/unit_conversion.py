"""Safe upgrade for the YP non-base unit conversion task.

The unit-group task owns creation of each base unit.  The standalone unit task
therefore joins UNITGROUP for the authoritative base-unit code, excludes that
base row, and supplies the complete BD_UNIT conversion subentity.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from jev_workspace.core.integrations.configuration import IntegrationConfig

UNIT_TASK_ID = "yp-review-20261031-unit"
UNIT_TASK_SETTING = "integration-config:" + UNIT_TASK_ID
UNIT_GROUP_TASK_ID = "yp-review-20261031-unit_group"
UNIT_GROUP_TASK_SETTING = "integration-config:" + UNIT_GROUP_TASK_ID
CONTRACT_VERSION = 1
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

    groups = next(
        (
            item
            for item in entities
            if str(item.get("alias") or item.get("name") or "").casefold() == "groups"
        ),
        None,
    )
    if groups is None:
        groups = {
            "kind": "table",
            "schema": str(root_entity.get("schema") or "dbo"),
            "name": "UNITGROUP",
            "alias": "groups",
            "key": "RecordID",
            "version_column": "",
        }
        entities.append(groups)
    elif str(groups.get("name") or "").casefold() != "unitgroup":
        raise ValueError("source alias groups is already bound to another entity")

    join = {
        "left_entity": root,
        "left_field": "UnitGroupID",
        "join_type": "INNER",
        "right_entity": "groups",
        "right_field": "uGroupID",
    }
    joins = candidate.setdefault("joins", [])
    if join not in joins:
        conflicting = [
            item
            for item in joins
            if str(item.get("right_entity") or "").casefold() == "groups"
        ]
        if conflicting:
            raise ValueError("unit task already has a conflicting UNITGROUP join")
        joins.append(join)

    non_base_filter = _comparison(
        "ne", _field(f"{root}.UnitID"), _field("groups.UnitID")
    )
    filters = candidate.setdefault("filters", [])
    if non_base_filter not in filters:
        filters.append(non_base_filter)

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
            _field("groups.UnitID"),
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
            _field("groups.UnitAcc"),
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
        "source_join": f"{root}.UnitGroupID=groups.uGroupID",
        "base_unit_filter": f"{root}.UnitID<>groups.UnitID",
        "convert_type_values": {"固定": "0", "浮动": "1"},
        "unknown_convert_type": "fail_closed",
        "target_metadata_refresh_required": True,
        "target_written": False,
    }
    note = (
        "2026-11-20：补齐非基准计量单位换算契约；基准单位由计量组创建，"
        "未知换算类型失败关闭，真实金蝶写入仍未执行。"
    )
    remarks = [line for line in str(candidate.get("remark") or "").splitlines() if line]
    if note not in remarks:
        candidate["remark"] = "\n".join([*remarks, note])

    if candidate == original:
        return original
    candidate["version"] = int(original.get("version", 1)) + 1
    return IntegrationConfig.from_dict(candidate).to_dict()
