"""Deterministic mapping: columns, constants and explicit code crosswalks only."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from jev_workspace.core.kingdee.source_reader import identifier

ENTITIES = {
    "material_group": ("物料分组", "BD_MATERIAL"),
    "material": ("物料列表", "BD_MATERIAL"),
    "purchase_order": ("采购订单", "PUR_PurchaseOrder"),
    "purchase_in_stock": ("采购入库", "STK_InStock"),
}


def stable_json(value) -> str:
    def encode(item):
        if isinstance(item, (datetime, date)):
            return item.isoformat()
        if isinstance(item, Decimal):
            return str(item)
        if isinstance(item, bytes):
            return item.hex()
        raise ValueError("来源包含不支持的数据类型，请调整映射字段。")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=encode, allow_nan=False)


def fingerprint(value) -> str:
    return hashlib.sha256(stable_json(value).encode("utf-8")).hexdigest()


def validate_mapping(config: dict) -> dict:
    config = json.loads(stable_json(config))
    if config.get("entity") not in ENTITIES:
        raise ValueError("映射实体仅支持物料分组、物料、采购订单、采购入库。")
    for name in ("id", "source_id"):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", config.get(name, "")):
            raise ValueError(f"{name} 必须是 1~64 位字母、数字、下划线或短横线。")
    for section in ("header", "detail"):
        spec = config.get(section)
        if section == "detail" and not spec:
            continue
        if not isinstance(spec, dict):
            raise ValueError("必须配置来源主表。")  # noqa: TRY004 - user configuration error
        for field in ("schema", "table", "key"):
            identifier(spec.get(field, ""))
        if spec.get("order"):
            identifier(spec["order"])
        if section == "detail" and not spec.get("order"):
            raise ValueError("明细必须配置唯一排序字段，确保映射快照顺序稳定。")
    for name in ("version_column", "number_column"):
        if config.get(name):
            identifier(config[name])
    if not config.get("version_column"):
        raise ValueError("必须配置来源变更检测字段（行版本/修改时间/版本号），禁止静默覆盖历史任务。")
    rules = config.get("rules")
    if not isinstance(rules, list) or not 1 <= len(rules) <= 150:
        raise ValueError("需要配置 1~150 条字段映射。")
    targets = []
    for rule in rules:
        path = rule.get("target", "")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\[\])?(?:\.[A-Za-z][A-Za-z0-9_]*(?:\[\])?)*", path):
            raise ValueError("目标路径无效；例如 Model.FSupplierId.FNumber 或 Model.FPOOrderEntry[].FQty。")
        if path.count("[]") > 1 or path.endswith("[]"):
            raise ValueError("当前只支持一个明细数组层级。")
        if any(part.replace("[]", "").lower() in {
            "fdocumentstatus", "isautosubmitandaudit", "isautosubmit", "isautoaudit",
        } for part in path.split(".")):
            raise ValueError("字段映射不可绕过工作台审批策略。")
        if "[]" in path and not config.get("detail"):
            raise ValueError("明细目标必须配置来源明细表。")
        scope = rule.get("scope", "header")
        if scope not in {"header", "detail", "constant"}:
            raise ValueError("取值方式必须为 header/detail/constant。")
        if scope == "detail" and "[]" not in path:
            raise ValueError("明细来源只能写入明细数组目标。")
        if scope != "constant":
            identifier(rule.get("column", ""))
        if rule.get("type", "text") not in {"text", "decimal", "integer", "date", "boolean"}:
            raise ValueError("字段类型只支持 text/decimal/integer/date/boolean。")
        if not isinstance(rule.get("lookup", {}), dict):
            raise ValueError("编码对照必须是来源编码到目标系统编码的对象。")  # noqa: TRY004
        if any(isinstance(value, (dict, list)) or value is None or str(value).strip() == ""
               for value in rule.get("lookup", {}).values()):
            raise ValueError("编码对照的目标必须是非空单值。")
        targets.append(path)
    normalized = [path.replace("[]", "") for path in targets]
    if len(set(normalized)) != len(normalized) or any(
        b.startswith(a + ".") for a in normalized for b in normalized if a != b
    ):
        raise ValueError("目标字段重复或父子路径冲突。")
    arrays = {path.split("[]")[0] for path in targets if "[]" in path}
    if len(arrays) > 1 or (config.get("detail") and not arrays):
        raise ValueError("主从映射必须且只能对应一个明细数组。")
    if config["entity"] != "material_group" and not all(p.startswith("Model.") for p in targets):
        raise ValueError("保存字段必须位于 Model 下；操作开关不属于来源字段映射。")
    if config["entity"] == "material_group" and not set(targets) <= {
        "GroupFieldKey", "GroupPkId", "FParentId", "FNumber", "FName", "FDescription",
    }:
        raise ValueError("分组使用 GroupSave 字段，不使用 Model。")
    if config["entity"] in {"purchase_order", "purchase_in_stock"} and not config.get("detail"):
        raise ValueError("供应链映射必须提供明细，禁止生成空明细单据。")
    push = config.get("push") or {}
    if config["entity"] == "purchase_in_stock":
        identifier(push.get("source_fid_column", ""))
        if not str(push.get("target_bill_type_id", "")).strip() or not str(push.get("target_org_id", "")).isdigit():
            raise ValueError("采购入库需配置来源目标系统订单 FID 字段、下推目标单据类型和组织内码。")
        if int(push["target_org_id"]) < 1:
            raise ValueError("下推组织内码必须为正整数。")
    elif push:
        raise ValueError("仅采购入库支持来源下推配置。")
    config["revision"] = fingerprint({k: v for k, v in config.items() if k != "revision"})
    return config


def source_fields(config: dict) -> dict[str, list[str]]:
    result = {"header": {config["header"]["key"], config["version_column"]}, "detail": set()}
    if config.get("number_column"):
        result["header"].add(config["number_column"])
    if config.get("push"):
        result["header"].add(config["push"]["source_fid_column"])
    if config.get("detail"):
        result["detail"].update((config["detail"]["key"], config["detail"]["order"]))
    for rule in config["rules"]:
        scope = rule.get("scope", "header")
        if scope != "constant":
            result[scope].add(rule["column"])
    return {key: sorted(value) for key, value in result.items()}


def _value(rule: dict, header: dict, detail: dict):
    scope = rule.get("scope", "header")
    if scope == "constant":
        value = rule.get("value")
    else:
        row = header if scope == "header" else detail
        if rule["column"] not in row:
            raise ValueError(f"来源字段不存在：{rule['column']}")
        value = row[rule["column"]]
    if value is None or str(value).strip() == "":
        if rule.get("required", True):
            raise ValueError(f"必填目标 {rule['target']} 缺少来源值。")
        return None
    lookup = rule.get("lookup") or {}
    if lookup:
        if str(value) not in lookup:
            raise ValueError(f"目标 {rule['target']} 缺少编码对照，禁止原值静默透传。")
        value = lookup[str(value)]
    kind = rule.get("type", "text")
    try:
        if kind in {"decimal", "integer"}:
            if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
                raise ValueError
            number = Decimal(str(value))
            if not number.is_finite() or (kind == "integer" and number != number.to_integral_value()):
                raise ValueError
            return int(number) if kind == "integer" else str(number)
        if kind == "date":
            if isinstance(value, datetime):
                return value.date().isoformat()
            if not isinstance(value, date):
                raise ValueError
            return value.isoformat()
        if kind == "boolean":
            if isinstance(value, bool):
                return value
            if isinstance(value, (int, float)) and value in {0, 1}:
                return bool(value)
            raise ValueError
        return str(value).strip()
    except (ValueError, InvalidOperation):
        raise ValueError(f"目标 {rule['target']} 的 {kind} 类型转换失败。") from None


def _set(target: dict, path: str, value):
    parts = path.split(".")
    for part in parts[:-1]:
        existing = target.setdefault(part, {})
        if not isinstance(existing, dict):
            raise ValueError("目标字段路径冲突。")  # noqa: TRY004
        target = existing
    target[parts[-1]] = value


def map_record(config: dict, header: dict, details: list[dict]) -> dict:
    if config.get("detail"):
        if any(row.get(config["detail"]["order"]) is None for row in details):
            raise ValueError("明细唯一行排序字段不能为空。")
        keys = [stable_json(row[config["detail"]["order"]]) for row in details]
        if len(keys) != len(set(keys)):
            raise ValueError("明细排序字段不唯一，请选择明细行唯一键。")
    payload = {}
    for rule in config["rules"]:
        if "[]" not in rule["target"]:
            value = _value(rule, header, {})
            if value is not None:
                _set(payload, rule["target"], value)
    array_rules = [rule for rule in config["rules"] if "[]" in rule["target"]]
    if array_rules:
        rows = []
        for detail in details:
            row = {}
            for rule in array_rules:
                value = _value(rule, header, detail)
                if value is not None:
                    _set(row, rule["target"].split("[].", 1)[1], value)
            rows.append(row)
        _set(payload, array_rules[0]["target"].split("[]", 1)[0], rows)
    if config["entity"] != "material_group":
        payload.update({"NumberSearch": "true", "ValidateFlag": "true"})
    return payload
