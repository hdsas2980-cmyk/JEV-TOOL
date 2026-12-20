"""Typed, side-effect-free interpreter. No eval, SQL, network or scripts."""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from jev_workspace.core.integrations.configuration import ExpressionNode
from jev_workspace.core.integrations.expression import (
    ExpressionTypeError,
    validate_expression,
)
from jev_workspace.core.integrations.expression_catalog import DATE_FORMATS, DATE_UNITS


def number(value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ExpressionTypeError("必须为数字，禁止隐式字符串转数字。")
    result = Decimal(str(value))
    if not result.is_finite():
        raise ExpressionTypeError("数字必须为有限值。")
    return result


def boolean(value: Any) -> bool:
    if not isinstance(value, bool):
        raise ExpressionTypeError("判断条件必须为布尔值，不能用空值、数字或字符串代替。")
    return value


def text(value: Any) -> str:
    if not isinstance(value, str):
        raise ExpressionTypeError("文本函数必须使用文本参数。")
    return value


def org_contains(source: Any, organization: Any) -> bool:
    if source is None or organization is None:
        return False
    wanted = text(organization).strip()
    if not wanted or "," in wanted or "，" in wanted:
        return False
    return any(part.strip() == wanted for part in text(source).replace("，", ",").split(","))


def date_value(value: Any) -> date:
    if not isinstance(value, date):
        raise ExpressionTypeError("必须为日期；文本请显式使用日期('YYYY-MM-DD')。")
    return value


def evaluate(node: ExpressionNode, fields: dict[str, Any], variables: dict[str, Any]) -> Any:
    validate_expression(node)

    def run(item: ExpressionNode) -> Any:
        if item.kind == "constant":
            return item.value
        if item.kind in {"field", "variable"}:
            source = fields if item.kind == "field" else variables
            if item.value not in source:
                raise ExpressionTypeError(f"未找到{'字段' if item.kind == 'field' else '变量'}：{item.value}")
            return source[item.value]
        if item.kind == "target_parameter":
            key = f"__target_parameter__:{item.value}"
            if key not in variables:
                raise ExpressionTypeError(f"当前目标绑定无法解析参数引用：{item.value}")
            return variables[key]
        name = item.value
        if name == "条件取值":
            return run(item.args[1 if boolean(run(item.args[0])) else 2])
        if name == "空值取代":
            for child in item.args:
                value = run(child)
                if value is not None:
                    return value
            return None
        if name in {"and", "or", "并且", "或者"}:
            values = (boolean(run(child)) for child in item.args)
            return all(values) if name in {"and", "并且"} else any(values)
        if name in {"not", "非"}:
            return not boolean(run(item.args[0]))
        if name in {"当前日期", "当前日期时间"}:
            if name not in variables:
                raise ExpressionTypeError(f"未找到变量：{name}")
            return variables[name]
        args = [run(child) for child in item.args]
        if item.kind == "comparison":
            a, b = args
            if a is None or b is None:
                if name in {"eq", "ne"}:
                    equal = a is None and b is None
                    return equal if name == "eq" else not equal
                raise ExpressionTypeError("空值不能参与大小或包含比较，请先判断空值。")
            if name in {"contains", "not_contains"}:
                result = text(b) in text(a)
                return result if name == "contains" else not result
            if isinstance(a, (int, float, Decimal)) and not isinstance(a, bool):
                a, b = number(a), number(b)
            elif type(a) is not type(b):
                raise ExpressionTypeError("比较双方类型必须一致，禁止隐式转换。")
            if name == "eq":
                return a == b
            if name == "ne":
                return a != b
            if name == "gt":
                return a > b
            if name == "lt":
                return a < b
            if name == "ge":
                return a >= b
            return a <= b
        if name in {"add", "sub", "mul", "div"}:
            a, b = map(number, args)
            if name == "add":
                return a + b
            if name == "sub":
                return a - b
            if name == "mul":
                return a * b
            if not b:
                raise ExpressionTypeError("除数不能为零。")
            return a / b
        if name in {"取负", "绝对值", "取整"}:
            value = number(args[0])
            return -value if name == "取负" else abs(value) if name == "绝对值" else int(value)
        if name == "四舍五入":
            value, places = map(number, args)
            if places != int(places) or not -12 <= places <= 12:
                raise ExpressionTypeError("四舍五入位数必须是 -12~12 的整数。")
            return value.quantize(Decimal(1).scaleb(-int(places)), rounding=ROUND_HALF_UP)
        if name in {"目标单位编码", "金蝶单位编码"}:
            from jev_workspace.core.integrations.kingdee.unit_resolution import (
                UnitSnapshot,
            )
            snapshot = variables.get("_kingdee_unit_snapshot")
            if not isinstance(snapshot, UnitSnapshot):
                raise ExpressionTypeError("未载入当前账套单位目录；禁止脱离目标连接计算单位。")
            return snapshot.resolve(*(text(value) for value in args))
        if name == "组织包含":
            return org_contains(*args)
        if name == "去空格":
            return text(args[0]).strip()
        if name == "拼接":
            return "".join(text(value) for value in args)
        if name == "日期":
            value = args[0]
            if isinstance(value, datetime):
                return value.date()
            if isinstance(value, date):
                return value
            value = text(value)
            if len(value) != 10 or value[4] != "-" or value[7] != "-":
                raise ExpressionTypeError("日期文本必须为 YYYY-MM-DD。")
            return date.fromisoformat(value)
        if name == "日期格式化":
            value, pattern = date_value(args[0]), text(args[1])
            formats = DATE_FORMATS
            if pattern not in formats:
                raise ExpressionTypeError("日期格式仅支持 YYYY-MM-DD、YYYYMMDD、YYYY-MM-DD HH:mm:ss。")
            if "HH" in pattern and not isinstance(value, datetime):
                raise ExpressionTypeError("日期不包含时间，不能格式化为日期时间。")
            return value.strftime(formats[pattern])
        if name == "日期加减":
            value, amount, unit = date_value(args[0]), number(args[1]), text(args[2])
            unit = DATE_UNITS.get(unit, unit)
            if amount != int(amount) or abs(amount) > 100000:
                raise ExpressionTypeError("日期增量必须为绝对值不超过 100000 的整数。")
            if unit in {"年", "月"}:
                index = value.year * 12 + value.month - 1 + int(amount) * (12 if unit == "年" else 1)
                year, month = divmod(index, 12)
                month += 1
                return value.replace(year=year, month=month, day=min(value.day, calendar.monthrange(year, month)[1]))
            if unit not in {"天", "小时", "分钟", "秒"}:
                raise ExpressionTypeError("日期单位不在支持范围内。")
            if unit != "天" and not isinstance(value, datetime):
                raise ExpressionTypeError("小时、分钟、秒加减需要日期时间值。")
            return value + timedelta(seconds=int(amount) * {"天": 86400, "小时": 3600, "分钟": 60, "秒": 1}[unit])
        if name == "日期间隔":
            start, end, unit = date_value(args[0]), date_value(args[1]), text(args[2])
            unit = DATE_UNITS.get(unit, unit)
            if type(start) is not type(end) or unit not in {"天", "小时", "分钟", "秒"}:
                raise ExpressionTypeError("日期间隔要求相同日期类型，单位为天、小时、分钟或秒。")
            seconds = Decimal(str((end - start).total_seconds()))
            return int((seconds / {"天": 86400, "小时": 3600, "分钟": 60, "秒": 1}[unit]).to_integral_value(rounding=ROUND_DOWN))
        raise ExpressionTypeError(f"函数尚未实现：{name}")

    try:
        return run(node)
    except ExpressionTypeError:
        raise
    except (ValueError, TypeError, OverflowError, InvalidOperation) as error:
        raise ExpressionTypeError("表达式计算失败，请检查日期、数值范围和参数类型。") from error
