"""Lossless, target-owned observations of Kingdee business metadata.

This module does not import the historical JEV field catalogue. QueryBusinessInfo
is a form observation, NOT a Save/GroupSave request schema. In particular a form's
MustInput/visibility/lock flags cannot establish an API requirement or permission.
Transport projection and operation validation must consume these observations
explicitly; unknown information is never filled from a local field whitelist.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
from typing import Any

SCHEMA_VERSION = 1
_IDENTIFIER = re.compile(r"[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_\u4e00-\u9fff]*\Z")
_ENTITY_TYPES = {"headentity", "subheadentity", "entryentity", "subentryentity"}
_REPEATED = {"entryentity", "subentryentity"}
# A database storage type is only a hint, not a target API type declaration.
_STORAGE_HINTS = {
    34: "binary",
    35: "text",
    36: "text",
    40: "date",
    41: "time",
    42: "datetime",
    43: "datetime",
    48: "integer",
    52: "integer",
    56: "integer",
    58: "datetime",
    59: "decimal",
    60: "decimal",
    61: "datetime",
    62: "decimal",
    99: "text",
    104: "boolean",
    106: "decimal",
    108: "decimal",
    122: "decimal",
    127: "integer",
    165: "binary",
    167: "text",
    173: "binary",
    175: "text",
    231: "text",
    239: "text",
}


def metadata_bool(value: Any) -> bool | None:
    """Tri-state parsing: missing/unrecognized is unknown, never truthy-by-string."""
    if isinstance(value, bool):
        return value
    if type(value) in (int, float) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in {"1", "true", "yes", "y"}:
            return True
        if normalized in {"0", "false", "no", "n"}:
            return False
    return None


def metadata_label(value: Any, fallback: str) -> str:
    if isinstance(value, list):
        valid = [row for row in value if isinstance(row, dict) and row.get("Value")]
        preferred = next((row for row in valid if str(row.get("Key")) == "2052"), None)
        return str((preferred or (valid[0] if valid else {})).get("Value") or fallback)
    return str(value or fallback)


def _key(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _integer(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
        return number if str(value).strip() == str(number) else None
    except (TypeError, ValueError):
        return None


def _enums(remote: dict) -> list[dict]:
    """Keep invalid/unknown entries as evidence; a consumer may filter explicitly."""
    rows = remote.get("Extends")
    if not isinstance(rows, list):
        return []
    return [
        {
            "value": deepcopy(row["Value"]),
            "label": metadata_label(row.get("Caption"), str(row["Value"])),
            "invalid": metadata_bool(row.get("Invalid")),
            "raw": deepcopy(row),
        }
        for row in rows
        if isinstance(row, dict) and "Value" in row
    ]


def classify_requirement(remote: dict, operation_rule: dict | None = None) -> dict:
    """Separate form advice from an independently acquired target operation rule.

    The operation rule is an internal normalized target definition, not a task
    option. A supplied rule must carry its acquisition source. An unevaluated
    conditional rule is evidence to display, never an unconditional hard gate.
    """
    form_required = metadata_bool(remote.get("MustInput"))
    rule = deepcopy(operation_rule) if operation_rule is not None else None
    if rule is not None and (not isinstance(rule, dict) or not rule.get("source")):
        raise ValueError("目标操作约束缺少来源依据；不能升级为接口必填规则。")
    api_required = metadata_bool(rule.get("required")) if rule else None
    condition = rule.get("condition") if rule else None
    has_condition = condition not in (None, "", False, {}, [])
    if api_required is True:
        level = "conditional_required" if has_condition else "interface_required"
        reason = (
            "目标操作定义声明条件必填，条件满足时才适用。"
            if has_condition
            else "目标操作定义声明无条件必填。"
        )
    elif form_required is True:
        level, reason = "business_required", "目标业务字段必录；是否需要显式传入取决于当前业务、实体及目标默认规则。"
        condition = {"kind":"target_business_validation", "entity_participation":True}
    elif rule and metadata_bool(rule.get("recommended")) is True:
        level, reason = "recommended", "目标操作建议配置。"
    elif api_required is False:
        level, reason = "optional", "目标操作定义声明可选。"
    else:
        level, reason = "unknown", "接口约束尚待目标操作定义核对。"
    return {
        "level": level,
        "api_required": api_required,
        "form_required": form_required,
        "hard_required": level == "interface_required",
        "source": rule["source"] if rule else "Kingdee.QueryBusinessInfo.MustInput",
        "reason": reason,
        "conditional_rule": deepcopy(condition),
        "operation_evidence": rule,
        # ConditionType is intentionally NOT interpreted as a predicate.
        "raw_condition_type": deepcopy(remote.get("ConditionType")),
    }


def _digest_value(value: Any) -> Any:
    # The read-only client preserves JSON decimals. Type-tag the whole tree so
    # exact decimals are hashable without rounding or colliding with strings /
    # user-defined dictionaries that happen to contain a decimal marker.
    if isinstance(value, dict):
        return [
            "object",
            [[key, _digest_value(item)] for key, item in sorted(value.items())],
        ]
    if isinstance(value, list):
        return ["array", [_digest_value(item) for item in value]]
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("目标元数据含非有限数字，不能生成有效观测摘要。")
        return ["decimal", str(value)]
    return [type(value).__name__, value]


def normalize_business_info(metadata: dict) -> dict:
    """Account for every field occurrence, including malformed/unsupported ones.

    The caller owns account/binding provenance; this pure function never reads a
    task-supplied snapshot, guesses an account, connects or performs target writes.
    Entity keys/parents, not field names or one special business object, determine
    paths. Observations with ambiguous paths remain visible but non-projectable.
    """
    if not isinstance(metadata, dict) or not isinstance(metadata.get("Entrys"), list):
        raise ValueError("目标元数据缺少实体列表；不能把无效响应当作空字段目录。")  # noqa: TRY004 - malformed target payload, not a caller type error
    raw_entities = metadata["Entrys"]
    if any(
        not isinstance(entity, dict) or not isinstance(entity.get("Fields"), list)
        for entity in raw_entities
    ):
        raise ValueError("目标元数据实体/字段列表结构无效；未返回截断目录。")
    keys = [_key(entity.get("Key")) for entity in raw_entities]
    counts = Counter(key.casefold() for key in keys)
    index = {
        key.casefold(): i
        for i, key in enumerate(keys)
        if key and counts[key.casefold()] == 1
    }
    entities: list[dict] = []
    for i, entity in enumerate(raw_entities):
        key = keys[i]
        entities.append(
            {
                "observation_id": f"entity:{i}",
                "key": key,
                "label": metadata_label(entity.get("Name"), key),
                "entity_type": _key(entity.get("EntityType")),
                "parent_key": _key(entity.get("ParentKey")),
                "primary_key": {
                    "key": deepcopy(entity.get("EntryPkFieldName")),
                    "type": deepcopy(entity.get("PkFieldType")),
                },
                "property_name": deepcopy(entity.get("EntryName")),
                "sequence_key": deepcopy(entity.get("SeqFieldKey")),
                "path": None,
                "collection_paths": [],
                "issues": [],
                "raw": deepcopy({k: v for k, v in entity.items() if k != "Fields"}),
            }
        )

    done: set[int] = set()

    def resolve(i: int, visiting: frozenset[int] = frozenset()) -> None:
        if i in done:
            return
        record = entities[i]
        if i in visiting:
            record["issues"].append("entity_parent_cycle")
            return
        key, kind, parent = (
            keys[i],
            record["entity_type"].casefold(),
            record["parent_key"],
        )
        if not _IDENTIFIER.fullmatch(key):
            record["issues"].append("invalid_entity_key")
        if counts[key.casefold()] != 1:
            record["issues"].append("ambiguous_entity_key")
        if kind not in _ENTITY_TYPES:
            record["issues"].append("unknown_entity_type")
        # Never flatten an orphaned subentry into a separate root array. The
        # same branch would have no parent to verify during View/update.
        if kind == "subentryentity" and not parent:
            record["issues"].append("missing_subentry_parent")
        base, collections = "Model", []
        if parent:
            parent_index = index.get(parent.casefold())
            if parent_index is None:
                record["issues"].append("missing_or_ambiguous_parent")
            else:
                resolve(parent_index, visiting | {i})
                parent_record = entities[parent_index]
                if kind == "subentryentity" and parent_record["entity_type"].casefold() not in _REPEATED:
                    record["issues"].append("invalid_subentry_parent")
                if parent_record["path"] is None:
                    record["issues"].append("unresolved_parent_path")
                else:
                    base = parent_record["path"]
                    collections = list(parent_record["collection_paths"])
            if kind == "headentity":
                record["issues"].append("head_entity_has_parent")
        if not record["issues"]:
            path = (
                "Model"
                if kind == "headentity"
                else f"{base}.{key}" + ("[]" if kind in _REPEATED else "")
            )
            record.update(
                path=path,
                collection_paths=collections + ([path] if kind in _REPEATED else []),
            )
        done.add(i)

    for i in range(len(entities)):
        resolve(i)
    fields: list[dict] = []
    for i, entity in enumerate(raw_entities):
        record = entities[i]
        for j, raw in enumerate(entity["Fields"]):
            remote = raw if isinstance(raw, dict) else {}
            key = _key(remote.get("Key"))
            issues = list(record["issues"])
            if not isinstance(raw, dict):
                issues.append("invalid_field_record")
            if not _IDENTIFIER.fullmatch(key):
                issues.append("invalid_field_key")
            declared_entity = _key(remote.get("EntityKey"))
            if (
                declared_entity
                and declared_entity.casefold() != record["key"].casefold()
            ):
                issues.append("field_entity_mismatch")
            reference_form = _key(remote.get("LookUpObjectFormId"))
            reference_id = remote.get("LookUpObjectID")
            enums = _enums(remote)
            storage_type = _integer(remote.get("FieldType"))
            path = f"{record['path']}.{key}" if record["path"] and not issues else None
            fields.append(
                {
                    "observation_id": f"entity:{i}/field:{j}",
                    "entity": record["key"],
                    "key": key,
                    "label": metadata_label(remote.get("Name"), key or "未命名字段"),
                    "path": path,
                    "entity_path": record["path"],
                    "scope": "detail" if record["collection_paths"] else "header",
                    "collection_paths": list(record["collection_paths"]),
                    "shape": "reference"
                    if reference_form or reference_id
                    else "enum"
                    if enums
                    else "unresolved",
                    "reference": {
                        "form_id": reference_form or None,
                        "object_id": deepcopy(reference_id),
                    },
                    "enums": enums,
                    "type_evidence": {
                        "field_type": deepcopy(remote.get("FieldType")),
                        "element_type": deepcopy(remote.get("ElementType")),
                        "storage_hint": _STORAGE_HINTS.get(storage_type),
                        "api_type": None,
                        "status": "operation_definition_required",
                    },
                    "requirement": classify_requirement(remote),
                    "ui": {
                        name: metadata_bool(remote.get(remote_name))
                        for name, remote_name in (
                            ("new_visible", "IsNewVisible"),
                            ("edit_visible", "IsEditVisible"),
                            ("view_visible", "IsViewVisible"),
                            ("new_locked", "IsNewLock"),
                            ("edit_locked", "IsEditLock"),
                        )
                    },
                    "api_writable": None,
                    "default_evidence": {
                        "declared": "DefValue" in remote,
                        "value": deepcopy(remote.get("DefValue")),
                        "api_omission_allowed": None,
                    },
                    "issues": issues,
                    "raw": deepcopy(raw),
                }
            )
    path_counts = Counter(field["path"].casefold() for field in fields if field["path"])
    for field in fields:
        if field["path"] and path_counts[field["path"].casefold()] > 1:
            field["issues"].append("ambiguous_field_path")
        field["projectable_identity"] = bool(field["path"] and not field["issues"])
    digest = sha256(
        json.dumps(
            _digest_value(metadata),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    return {
        "schema_version": SCHEMA_VERSION,
        "source": "Kingdee.QueryBusinessInfo",
        "form_id": metadata.get("Id"),
        "metadata_digest": digest,
        "form_properties": deepcopy(
            {key: value for key, value in metadata.items() if key != "Entrys"}
        ),
        "entities": entities,
        "fields": fields,
        "operations": deepcopy(metadata.get("Operations", [])),
        "coverage": {
            "raw_field_count": sum(len(entity["Fields"]) for entity in raw_entities),
            "observed_field_count": len(fields),
            "projectable_identity_count": sum(
                field["projectable_identity"] for field in fields
            ),
            "unresolved_identity_count": sum(
                not field["projectable_identity"] for field in fields
            ),
        },
        "operation_schema_status": "not_provided_by_QueryBusinessInfo",
    }
