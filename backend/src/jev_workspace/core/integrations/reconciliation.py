"""Pure read-only reconciliation. A candidate is NEVER permission to dispatch."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, localcontext


@dataclass(frozen=True)
class CompareField:
    name: str
    kind: str = "text"
    tolerance: Decimal = Decimal(0)

    def __post_init__(self):
        if not self.name or self.kind not in {"text", "decimal", "date", "exact"}:
            raise ValueError("比较字段名称或类型无效。")
        if not isinstance(self.tolerance, Decimal) or not self.tolerance.is_finite() or self.tolerance < 0:
            raise ValueError("比较容差必须为非负有限Decimal。")
        if self.kind != "decimal" and self.tolerance:
            raise ValueError("只有数值字段允许容差。")


def _value(value, field):
    if value is None:
        return None
    if field.kind == "text":
        if not isinstance(value, str):
            raise ValueError("文本比较不自动转换编码类型。")
        return value  # preserve whitespace, case and leading zeros
    if field.kind == "decimal":
        if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
            raise ValueError("数值类型无效。")
        try:
            result = Decimal(str(value))
        except InvalidOperation:
            raise ValueError("数值格式无效。") from None
        if not result.is_finite():
            raise ValueError("非有限数值不能参与对账。")
        return result
    if field.kind == "date":
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if not isinstance(value, str):
            raise ValueError("日期类型无效。")
        # Explicit date-only policy; callers choose exact for timestamps.
        return datetime.fromisoformat(value).date()
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(",", ":"))


def _decimal_equal(left, right, tolerance):
    if left == right:
        return True
    if not tolerance:
        return False  # exact decimal equality must not depend on arithmetic context
    precision = max(left.adjusted(), right.adjusted(), tolerance.adjusted()) - min(
        left.as_tuple().exponent, right.as_tuple().exponent, tolerance.as_tuple().exponent) + 2
    if precision > 10000 or any(abs(v.adjusted()) > 10000 for v in (left, right, tolerance)):
        raise ValueError("数值跨度超出安全比较范围。")
    with localcontext() as context:
        context.prec = max(precision, 28)
        return abs(left - right) <= tolerance


def reconcile(source, target, *, keys, fields, source_complete, target_complete,
              confirmed=False, update_fields=(), baseline=None,
              status_field="status", editable_states=("A", "D")):
    """Compare canonical rows, including organization in keys when applicable.

    Source/target projections and match keys MUST be confirmed before this can
    produce candidates. Missing target rows never authorize deletion. Baseline
    is the last observed target projection, not an assumed source version.
    Even update_candidate requires target-ID resolution and a fresh concurrency
    check immediately before a separately authorized write.
    """
    if source_complete is not True or target_complete is not True:
        raise ValueError("不能使用截断/失败的扫描做全量差异结论。")
    if not keys or len(set(keys)) != len(keys) or not fields:
        raise ValueError("必须显式指定唯一匹配键和比较字段。")
    if len({f.name for f in fields}) != len(fields):
        raise ValueError("比较字段不能重复。")
    if not set(update_fields) <= {f.name for f in fields} or set(update_fields) & set(keys):
        raise ValueError("更新白名单必须来自比较字段且不能修改身份键。")
    if type(confirmed) is not bool:
        raise ValueError("匹配规则确认标记必须是布尔值。")
    indexes, invalid = [], []
    for side, rows in (("source", source), ("target", target), ("baseline", baseline or [])):
        index = defaultdict(list)
        for number, row in enumerate(rows):
            try:
                key = tuple(row[k] for k in keys)
                if any(not isinstance(v, str) or not v.strip() for v in key):
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                invalid.append({"classification": "invalid_key", "side": side, "row": number})
                continue
            index[key].append(row)
        indexes.append(index)
    src, dst, old = indexes
    results = list(invalid)
    for key in sorted(set(src) | set(dst)):
        a, b, previous = src.get(key, []), dst.get(key, []), old.get(key, [])
        result = {"key": list(key), "dispatch_allowed": False}
        if len(a) > 1 or len(b) > 1 or len(previous) > 1:
            result.update(classification="duplicate_key", source_count=len(a), target_count=len(b))
        elif not a:
            result["classification"] = "target_only"  # never delete or disable automatically
        elif not b:
            # Invalid source data must not become an insert candidate.
            try:
                for field in fields:
                    _value(a[0][field.name], field)
                result["classification"] = "source_only" if confirmed else "unconfirmed_source_only"
            except (KeyError, ValueError, TypeError, OverflowError):
                result["classification"] = "invalid_value"
        else:
            differences, conflicts = [], []
            try:
                for field in fields:
                    av, bv = _value(a[0][field.name], field), _value(b[0][field.name], field)
                    equal = av == bv
                    if av is not None and bv is not None and field.kind == "decimal":
                        equal = _decimal_equal(av, bv, field.tolerance)
                    if not equal:
                        differences.append({"field": field.name, "source": a[0][field.name],
                                            "target": b[0][field.name]})
                        if previous and _value(previous[0][field.name], field) != bv:
                            conflicts.append(field.name)
                if not differences:
                    category = "equal" if confirmed else "unconfirmed_equal"
                elif not confirmed:
                    category = "unconfirmed_difference"
                elif status_field and b[0].get(status_field) not in editable_states:
                    category = "status_conflict"
                elif conflicts:
                    category = "concurrent_conflict"
                elif any(d["field"] not in update_fields for d in differences):
                    category = "protected_difference"
                elif not previous:
                    category = "review_update"  # no trusted baseline
                else:
                    category = "update_candidate"
                result.update(classification=category, differences=differences, conflicts=conflicts)
            except (KeyError, ValueError, TypeError, OverflowError):
                result["classification"] = "invalid_value"
        results.append(result)
    return {"mode": "readonly_reconciliation", "confirmed_policy": confirmed,
            "dispatch_allowed": False, "target_written": False,
            "source_count": len(source), "target_count": len(target),
            "summary": dict(sorted(Counter(r["classification"] for r in results).items())),
            "rows": results, "snapshot_guarantee": "independent_reads_not_frozen"}
