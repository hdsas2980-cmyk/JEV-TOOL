"""Typed, fail-closed resolution for JEV and target-owned parameter references."""

from __future__ import annotations

import json
from typing import Any

# These are JEV-owned defaults exposed by the existing controlled parameter
# catalog. Keeping the identity separate from the value makes them references,
# not user-authored literals.
JEV_GLOBAL_PARAMETER_VALUES = {
    "kingdee.stock_status_code": "KCZT01_SYS",
    "kingdee.settle_currency_code": "PRE001",
    "kingdee.round_type_code": "1",
    "kingdee.barcode_type_default": "0",
    "kingdee.barcode_type_auxiliary": "1",
    "kingdee.over_control_mode_min_issue": "1",
    "kingdee.over_control_mode_allow": "2",
    "kingdee.over_control_mode_loss": "4",
    "kingdee.over_control_mode_forbid": "3",
}


def _selected_organization(config) -> str:
    value = (config.target_options.get("business_parameters", {})
             .get("target", {}).get("organization_code", ""))
    if not str(value or "").strip():
        raise ValueError("目标组织参数尚未从当前账套目录选择；不能使用旧账套值。")
    return str(value)


def _match_catalog_item(catalog: dict[str, Any], kind: str, path: str, label: str) -> str:
    rows = catalog.get("enum_parameters" if kind == "target.enum" else "reference_parameters", [])
    params = [item for item in rows if str(item.get("path", "")).casefold() == path.casefold()]
    if len(params) != 1:
        raise ValueError(f"当前目标目录无法唯一确认参数字段：{path}")
    matches = [item for item in params[0].get("values", [])
               if str(item.get("label", item.get("value", ""))).strip() == label]
    if len(matches) != 1:
        raise ValueError(f"当前目标目录中参数项“{label}”缺失或不唯一：{path}")
    value = matches[0].get("value")
    if value is None or str(value) == "":
        raise ValueError(f"当前目标参数没有可提交的 Value：{path} / {label}")
    return str(value)


def _require_bound_catalog(field_catalog: dict[str, Any] | None, config) -> dict[str, Any]:
    if not isinstance(field_catalog, dict):
        raise ValueError("当前目标元数据未读取，不能解析参数引用。")
    if (field_catalog.get("profile_id") != config.target_profile_id
            or field_catalog.get("account_id") != config.target_account
            or field_catalog.get("source") != "Kingdee.QueryBusinessInfo"):
        raise ValueError("目标参数目录与当前目标连接/账套不一致，拒绝使用旧目录。")
    return field_catalog


DEFAULT_ORG = "target.organization:default"


def _default_organization(config, organizations):
    selected = config.target_options.get("business_parameters", {}).get("target", {}).get("organization_code")
    if str(selected or "").strip():
        return _selected_organization(config)
    if not organizations or len(organizations) != 1 or not organizations[0].get("number"):
        raise ValueError("当前账套没有唯一可用的默认组织，请在任务中选择目标组织，或核对连接用户组织权限。")
    return str(organizations[0]["number"])


def resolve_target_parameter(key: str, config, field_catalog: dict[str, Any] | None, organizations=None) -> str:
    if key.startswith("jev:"):
        name = key[4:]
        if name not in JEV_GLOBAL_PARAMETER_VALUES:
            raise ValueError(f"JEV全局参数身份不存在：{name}")
        return JEV_GLOBAL_PARAMETER_VALUES[name]
    if key == DEFAULT_ORG:
        number = _default_organization(config, organizations)
    elif key == "target.organization:selected":
        number = _selected_organization(config)
    elif key.startswith("target.organization:number:"):
        number = key[len("target.organization:number:"):]
    else:
        number = None
    if number is not None:
        if organizations is None:
            raise ValueError("当前目标账套组织目录未读取，不能解析组织参数引用。")
        matches = [item for item in organizations if str(item.get("number") or "") == number]
        if len(matches) != 1:
            raise ValueError(f"当前目标账套组织编码 {number} 缺失或不唯一，拒绝使用旧账套值。")
        return str(matches[0]["number"])
    if key.startswith("target.bill_type:"):
        field_catalog = _require_bound_catalog(field_catalog, config)
        try:
            form_id, label = json.loads(key[len("target.bill_type:"):])
        except (TypeError, ValueError, json.JSONDecodeError) as error:
            raise ValueError("目标单据类型引用身份损坏。") from error
        if form_id != field_catalog.get("form_id"):
            raise ValueError("目标单据类型引用与当前表单不一致。")
        matches = [item for item in field_catalog.get("bill_types", []) or [] if str(item.get("label", "")).strip() == label]
        if len(matches) != 1:
            raise ValueError(f"当前目标账套单据类型“{label}”缺失或不唯一。")
        value = matches[0].get("value")
        if value is None or not str(value).strip():
            raise ValueError(f"当前目标账套单据类型“{label}”没有可提交编码。")
        return str(value)
    prefix = next((p for p in ("target.enum:", "target.reference:") if key.startswith(p)), None)
    if not prefix:
        raise ValueError("目标参数引用格式无效。")
    field_catalog = _require_bound_catalog(field_catalog, config)
    try:
        path, label = json.loads(key[len(prefix):])
    except (TypeError, ValueError, json.JSONDecodeError) as error:
        raise ValueError("目标参数引用身份损坏。") from error
    if not isinstance(path, str) or not isinstance(label, str):
        raise ValueError("目标参数引用身份无效。")
    return _match_catalog_item(field_catalog, prefix[:-1], path, label)


def parameter_values_for_preview(config, field_catalog: dict[str, Any] | None, organizations=None) -> dict[str, str]:
    """Resolve all current controlled identities once per preview execution."""
    if field_catalog is not None and (
        field_catalog.get("profile_id") != config.target_profile_id
        or field_catalog.get("account_id") != config.target_account
        or field_catalog.get("source") != "Kingdee.QueryBusinessInfo"
    ):
        raise ValueError("目标参数目录与当前目标连接/账套不一致，拒绝使用旧目录。")
    values = {f"__target_parameter__:jev:{name}": value
              for name, value in JEV_GLOBAL_PARAMETER_VALUES.items()}
    org_number = str(config.target_options.get("business_parameters", {}).get("target", {}).get("organization_code", "")).strip()
    if org_number:
        if organizations is None:
            raise ValueError("当前目标账套组织目录未读取，不能解析组织参数引用。")
        matches = [item for item in organizations if str(item.get("number") or "") == org_number]
        if len(matches) != 1:
            raise ValueError(f"当前目标账套组织编码 {org_number} 缺失或不唯一，拒绝使用旧账套值。")
        values["__target_parameter__:target.organization:selected"] = org_number
    if org_number or (organizations and len(organizations) == 1 and organizations[0].get("number")):
        values["__target_parameter__:" + DEFAULT_ORG] = _default_organization(config, organizations)
    elif _uses_parameter_prefix(config, (DEFAULT_ORG,)):
        _default_organization(config, organizations)
    for item in organizations or []:
        number = str(item.get("number") or "")
        if number:
            values[f"__target_parameter__:target.organization:number:{number}"] = number
    catalog = field_catalog if isinstance(field_catalog, dict) else {}
    configured_form = str(config.target_options.get("route_review", {}).get("form_id") or "")
    if catalog.get("bill_types") and configured_form and catalog.get("form_id") != configured_form:
        raise ValueError("单据类型目录与当前目标业务对象不一致，拒绝使用旧目录。")
    for item in catalog.get("bill_types", []) or []:
        form_id, label = str(catalog.get("form_id") or ""), str(item.get("label") or "").strip()
        if form_id and label:
            key = "target.bill_type:" + json.dumps([form_id, label], ensure_ascii=False, separators=(",", ":"))
            slot = f"__target_parameter__:{key}"
            if slot in values or not str(item.get("value") or "").strip():
                raise ValueError(f"当前目标账套单据类型“{label}”编码为空或名称不唯一，请核对目标单据类型目录。")
            values[slot] = str(item["value"])
    for kind, key_name in (("target.enum", "enum_parameters"), ("target.reference", "reference_parameters")):
        for parameter in catalog.get(key_name, []) or []:
            path = str(parameter.get("path", ""))
            if not path:
                continue
            labels = set()
            for item in parameter.get("values", []) or []:
                label = str(item.get("label", item.get("value", ""))).strip()
                if not label or label in labels:
                    continue
                labels.add(label)
                key = f"{kind}:" + json.dumps([path, label], ensure_ascii=False, separators=(",", ":"))
                values[f"__target_parameter__:{key}"] = _match_catalog_item(catalog, kind, path, label)
    return values


def _uses_parameter_prefix(config, prefixes: tuple[str, ...]) -> bool:
    """Inspect only execution expressions, not editor text or omitted defaults."""
    from jev_workspace.core.integrations.configuration import IntegrationConfig
    value = config.to_dict() if isinstance(config, IntegrationConfig) else config

    if not isinstance(value, dict):
        return False

    def visit(node):
        if isinstance(node, dict):
            if node.get("kind") == "target_parameter" and str(node.get("value", "")).startswith(prefixes):
                return True
            return any(visit(child) for child in node.values())
        if isinstance(node, list):
            return any(visit(child) for child in node)
        return False

    mappings = [row.get("expression") for row in value.get("mappings", []) if not row.get("use_target_default")]
    options = value.get("target_options", {})
    return visit(mappings) or visit(value.get("filters", [])) or visit(options.get("shared_context"))


def needs_organization_directory(config) -> bool:
    """Return whether execution needs the current account's organization directory."""
    from jev_workspace.core.integrations.configuration import IntegrationConfig
    value = config.to_dict() if isinstance(config, IntegrationConfig) else config
    selected = value.get("target_options", {}).get("business_parameters", {}).get("target", {}).get("organization_code")
    return bool(selected) or _uses_parameter_prefix(config, ("target.organization:",))


def needs_target_value_directories(config) -> bool:
    """Load remote enumeration/reference catalogs only when expressions use them."""
    return _uses_parameter_prefix(config, ("target.reference:", "target.bill_type:"))
