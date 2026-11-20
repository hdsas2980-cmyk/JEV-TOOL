"""Task-scoped constants and variables shared by filters and target mappings."""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from jev_workspace.core.integrations.configuration import ExpressionNode
from jev_workspace.core.integrations.evaluation import evaluate
from jev_workspace.core.integrations.expression import parse_expression

_PREFIX = "任务."
_ALLOWED_TYPES = {"text", "decimal", "integer", "date", "datetime", "boolean"}


def _name(value: str) -> str:
    value = str(value or "").strip()
    if not value or value.startswith(_PREFIX) or any(ch in value for ch in "()'\"=<>+-*/ ,"):
        raise ValueError("共享名称必须是简单名称，不能包含表达式符号。")
    return value


def _coerce_constant(value: Any, value_type: str, name: str) -> Any:
    if value_type == "text":
        return str(value)
    if value_type == "integer":
        try:
            result = int(value)
        except (TypeError, ValueError) as error:
            raise ValueError(f"共享常量 {name} 必须是整数。") from error
        if isinstance(value, float) and result != value:
            raise ValueError(f"共享常量 {name} 必须是整数。")
        return result
    if value_type == "decimal":
        try:
            result = Decimal(str(value))
        except (InvalidOperation, ValueError) as error:
            raise ValueError(f"共享常量 {name} 必须是数字。") from error
        if not result.is_finite():
            raise ValueError(f"共享常量 {name} 必须是有限数字。")
        return result
    if value_type == "boolean":
        if isinstance(value, bool):
            return value
        if str(value).strip().lower() in {"true", "1", "是"}:
            return True
        if str(value).strip().lower() in {"false", "0", "否"}:
            return False
        raise ValueError(f"共享常量 {name} 必须是布尔值。")
    if value_type == "date":
        try:
            return value if isinstance(value, date) and not isinstance(value, datetime) else date.fromisoformat(str(value))
        except ValueError as error:
            raise ValueError(f"共享常量 {name} 必须使用 YYYY-MM-DD。") from error
    if value_type == "datetime":
        try:
            return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
        except ValueError as error:
            raise ValueError(f"共享常量 {name} 必须是 ISO 日期时间。") from error
    return value


def _serialise_constant(value: Any, value_type: str, name: str) -> Any:
    value = _coerce_constant(value, value_type, name)
    if value_type == "decimal":
        return str(value)
    if value_type == "date":
        return value.isoformat()
    if value_type == "datetime":
        return value.isoformat()
    return value


def normalise_shared_context(value: Any) -> dict[str, dict[str, dict[str, Any]]]:
    if not isinstance(value, dict):
        return {"constants": {}, "variables": {}}
    result = {"constants": {}, "variables": {}}
    for kind in ("constants", "variables"):
        rows = value.get(kind, {})
        if not isinstance(rows, dict):
            continue
        for raw_name, raw in rows.items():
            name = _name(raw_name)
            item = raw if isinstance(raw, dict) else {"value": raw}
            value_type = str(item.get("type", "text"))
            if value_type not in _ALLOWED_TYPES:
                raise ValueError(f"共享{kind} {name} 的类型不受支持。")
            if kind == "constants":
                raw_value = item.get("value", "")
                result[kind][name] = {"type": value_type, "value": _serialise_constant(raw_value, value_type, name)}
            else:
                expression = str(item.get("expression", "")).strip()
                if not expression:
                    raise ValueError(f"共享变量 {name} 的表达式不能为空。")
                result[kind][name] = {"type": value_type, "expression": expression}
    shared_variable_types(result)
    known = set(shared_variable_types(result))
    for name, item in result["variables"].items():
        node = parse_expression(item["expression"], variable_types=shared_variable_types(result))
        unknown = {ref for ref in _referenced_variables(node) if ref not in known}
        if unknown:
            raise ValueError(f"共享变量 {name} 引用了未定义变量：{', '.join(sorted(unknown))}。")
    return result


def shared_variable_types(context: dict[str, Any] | None) -> dict[str, str]:
    context = context if isinstance(context, dict) else {}
    result = {}
    for kind in ("constants", "variables"):
        rows = context.get(kind, {})
        if not isinstance(rows, dict):
            continue
        for name, item in rows.items():
            result[f"{_PREFIX}{name}"] = str(item.get("type", "text")) if isinstance(item, dict) else "text"
    return result


def shared_catalog(context: dict[str, Any] | None) -> list[tuple[str, str, str]]:
    context = normalise_shared_context(context)
    return [
        (f"{_PREFIX}{name}", f"共享常量 · {name}", str(item.get("value", "")))
        for name, item in context["constants"].items()
    ] + [
        (f"{_PREFIX}{name}", f"共享变量 · {name}", str(item.get("expression", "")))
        for name, item in context["variables"].items()
    ]


def evaluate_shared_context(context: dict[str, Any] | None, fields: dict[str, Any], variables: dict[str, Any]) -> dict[str, Any]:
    context = normalise_shared_context(context)
    result = dict(variables)
    for name, item in context["constants"].items():
        result[f"{_PREFIX}{name}"] = _coerce_constant(item.get("value"), item.get("type", "text"), name)
    pending = {f"{_PREFIX}{name}": item for name, item in context["variables"].items()}
    resolving: set[str] = set()

    def resolve(key: str) -> Any:
        if key in result:
            return result[key]
        if key not in pending:
            raise ValueError(f"未找到共享变量：{key}")
        if key in resolving:
            raise ValueError(f"共享变量存在循环引用：{key}")
        resolving.add(key)
        node = parse_expression(pending[key]["expression"], variable_types=shared_variable_types(context))
        values = dict(result)
        for ref in _referenced_variables(node):
            if ref in pending:
                values[ref] = resolve(ref)
        result[key] = evaluate(node, fields, values)
        resolving.remove(key)
        return result[key]

    for key in pending:
        resolve(key)
    return result


def _referenced_variables(node: ExpressionNode) -> set[str]:
    result = set()
    if node.kind == "variable" and str(node.value).startswith(_PREFIX):
        result.add(str(node.value))
    for child in node.args:
        result.update(_referenced_variables(child))
    return result


def display_shared_context(context: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    return deepcopy(normalise_shared_context(context))
