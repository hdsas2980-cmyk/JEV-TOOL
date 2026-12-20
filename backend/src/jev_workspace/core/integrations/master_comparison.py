"""Read-back checks shared by initial delivery and offline diagnostics."""

import re
from collections import Counter
from decimal import Decimal, InvalidOperation


def _lookup(obj, name):
    if not isinstance(obj, dict):
        raise ValueError("Expected object")  # noqa: TRY004 - malformed target evidence stays unverified
    keys = [k for k in obj if k.casefold() == name.casefold()]
    if len(keys) != 1:
        raise ValueError("Missing or ambiguous property: " + name)
    return obj[keys[0]]


def _reference_number(value):
    if not isinstance(value, dict):
        raise ValueError("Reference did not return an object")  # noqa: TRY004 - evidence validation
    keys = [k for k in value if k.casefold() in {"number", "fnumber"}]
    if len(keys) != 1:
        raise ValueError("Reference number missing or ambiguous")
    return value[keys[0]]


def _canonical(value):
    if value is None:
        return ("null", "")
    if isinstance(value, bool):
        return ("bool", str(value))
    if isinstance(value, (int, float, Decimal)):
        number = Decimal(str(value))
        if not number.is_finite():
            raise ValueError("Nonfinite number")
        return ("number", str(number.normalize()))
    if isinstance(value, str):
        return ("text", value)
    raise ValueError("Complex value requires explicit acceptance rule")


def _normalize_actual(expected, actual):
    if isinstance(expected, bool):
        return actual
    if isinstance(expected, (int, float, Decimal)) and isinstance(actual, str):
        try:
            return Decimal(actual)
        except InvalidOperation:
            return actual
    # Date-only source intentionally has no time. Do not truncate datetime expectations.
    if (
        isinstance(expected, str)
        and re.fullmatch(r"\d{4}-\d{2}-\d{2}", expected)
        and isinstance(actual, str)
        and re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]00:00:00(?:\.0+)?", actual)
    ):
        return actual[:10]
    return actual


def compare_saved_model(metadata, payload, target_model, *, locale=None):
    """Compare submitted fields via live EntryName/PropertyName, including row identity.

    Compare detail row multisets (all submitted fields together), not independent
    column sets: swapped units/quantities between materials MUST fail. Defaults
    omitted from the request are not claimed verified. Unsupported fields block
    complete acceptance but do not invent a business mismatch.
    """
    entries = metadata.get("Entrys", [])
    heads = [e for e in entries if e.get("EntityType") == "HeadEntity"]
    if len(heads) != 1 or not isinstance(payload.get("Model"), dict):
        return {
            "status": "unverified",
            "checks": [],
            "unsupported": ["head/model missing"],
        }
    checks, unsupported, normalizations = [], [], []
    head = heads[0]
    entry_map = {
        e["Key"].casefold(): e for e in entries if isinstance(e.get("Key"), str)
    }
    if len(entry_map) != len(entries):
        return {
            "status": "unverified",
            "checks": [],
            "unsupported": ["ambiguous entity metadata"],
        }

    def row_signature(entity, sent, actual):
        fs = entity.get("Fields", [])
        fields = {f["Key"].casefold(): f for f in fs}
        if len(fields) != len(fs):
            raise ValueError("Ambiguous field metadata")
        before, after = [], []
        for key, value in sorted(sent.items()):
            field = fields.get(key.casefold())
            if not field or not field.get("PropertyName"):
                raise ValueError("No target property metadata: " + key)
            observed = _lookup(actual, field["PropertyName"])
            if (
                (isinstance(value, str) or value is None)
                and field.get("ElementType") == 36
                and isinstance(observed, list)
            ):
                localized = [
                    x
                    for x in observed
                    if isinstance(x, dict) and x.get("Key") == locale
                ]
                if (
                    locale is None
                    or len(localized) != 1
                    or not isinstance(localized[0].get("Value"), str)
                ):
                    raise ValueError(
                        "Localized text requires a unique configured language"
                    )
                observed = localized[0]["Value"]
            if isinstance(value, dict):
                if set(value) != {"FNumber"} or not field.get("LookUpObjectFormId"):
                    raise ValueError("Unsupported structured field: " + key)
                value, observed = value["FNumber"], _reference_number(observed)
            # The bound target returns nullable text as a blank/one-space value.
            # Restrict this to null requests and target-declared nvarchar text;
            # never equate numeric zero, references or nonblank defaults to null.
            if (
                value is None
                and field.get("FieldType") == 231
                and field.get("ElementType") in (1, 6, 36)
                and isinstance(observed, str)
                and observed in ("", " ")
            ):
                normalizations.append(
                    {
                        "entity": entity["Key"],
                        "field": key,
                        "rule": "null_text_to_target_blank",
                        "observed": observed,
                    }
                )
                observed = None
            before.append((key, _canonical(value)))
            after.append((key, _canonical(_normalize_actual(value, observed))))
        return tuple(before), tuple(after)

    model = payload["Model"]
    header = {
        k: v
        for k, v in model.items()
        if k.casefold() not in entry_map or entry_map[k.casefold()] is head
    }
    for key, value in header.items():
        try:
            expected, actual = row_signature(head, {key: value}, target_model)
            checks.append(
                {
                    "path": "Model." + key,
                    "expected": expected,
                    "actual": actual,
                    "passed": expected == actual,
                }
            )
        except ValueError as error:
            unsupported.append({"path": "Model." + key, "reason": str(error)})
    for key, value in model.items():
        entity = entry_map.get(key.casefold())
        if entity is None or entity is head:
            continue
        path = "Model." + key
        try:
            returned = _lookup(target_model, entity["EntryName"])
            sent_rows = value if isinstance(value, list) else [value]
            actual_rows = returned if isinstance(returned, list) else [returned]
            if not sent_rows or any(
                not isinstance(x, dict) for x in sent_rows + actual_rows
            ):
                raise ValueError("Empty or malformed entity")
            # A heterogeneous list needs explicit per-row identity rules; do not guess.
            if any(set(row) != set(sent_rows[0]) for row in sent_rows):
                raise ValueError("Heterogeneous rows need explicit identity")
            expected = []
            for row in sent_rows:
                signature = []
                for field, val in sorted(row.items()):
                    signature.append(
                        (
                            field,
                            _canonical(
                                val["FNumber"]
                                if isinstance(val, dict) and set(val) == {"FNumber"}
                                else val
                            ),
                        )
                    )
                expected.append(tuple(signature))
            actual = [
                row_signature(entity, sent_rows[0], row)[1] for row in actual_rows
            ]
            checks.append(
                {
                    "path": path,
                    "expected_rows": len(sent_rows),
                    "actual_rows": len(actual_rows),
                    "fields_per_row": len(sent_rows[0]),
                    "passed": Counter(expected) == Counter(actual),
                    "expected": expected,
                    "actual": actual,
                }
            )
        except (ValueError, KeyError) as error:
            unsupported.append({"path": path, "reason": str(error)})
    status = (
        "mismatch"
        if any(not c["passed"] for c in checks)
        else "unverified"
        if unsupported or not checks
        else "verified"
    )
    return {
        "status": status,
        "checks": checks,
        "unsupported": unsupported,
        "normalizations": normalizations,
        "scope": "submitted_fields_only_not_omitted_defaults",
    }


def compare_saved_group(payload, model, *, queried_group_field):
    """GroupSave is an operation contract, not a BD_MATERIAL Model payload.

    Caller must query the bound owner and GroupFieldKey, then select one FID.
    Never accept invented group fields or treat a missing property as a default.
    """
    allowed = {"FNumber", "FName", "FDescription", "FParentId"}
    checks, unsupported, normalizations = [], [], []
    if (
        not isinstance(payload, dict)
        or not isinstance(model, dict)
        or not queried_group_field
        or payload.get("GroupFieldKey") != queried_group_field
        or not {"FNumber", "FName"}.issubset(payload)
    ):
        return {
            "status": "unverified",
            "checks": [],
            "unsupported": ["group query binding missing"],
        }
    for key, value in payload.items():
        if key == "GroupFieldKey":
            continue
        if key not in allowed:
            unsupported.append(key)
            continue
        try:
            actual = _lookup(model, key)
            if key == "FDescription" and value is None and actual in ("", " "):
                normalizations.append(
                    {
                        "field": key,
                        "rule": "group_null_description_to_observed_blank",
                        "actual": actual,
                    }
                )
                actual = None
            actual = _normalize_actual(value, actual)
            checks.append(
                {
                    "field": key,
                    "expected": value,
                    "actual": actual,
                    "matches": _canonical(value) == _canonical(actual),
                }
            )
        except ValueError as error:
            unsupported.append(str(error))
    return {
        "status": "unverified"
        if unsupported
        else "verified"
        if checks and all(c["matches"] for c in checks)
        else "mismatch",
        "checks": checks,
        "unsupported": unsupported,
        "normalizations": normalizations,
        "scope": "submitted_group_fields_from_bound_QueryGroupInfo",
    }


def _display_value(pair, field):
    kind, value = pair
    if kind == "null":
        return "NULL"
    if kind == "bool":
        return "是" if value == "True" else "否"
    if value == "":
        return "空字符串"
    if not value.strip():
        return f"空白字符 × {len(value)}"
    if kind == "number" and abs(Decimal(value).adjusted()) < 128:
        value = format(Decimal(value), "f")
    for option in field.get("enum_values") or []:
        if str(option.get("value")) == value and option.get("label"):
            return f"{option['label']}（{value}）"
    return value if len(value) <= 256 else value[:256] + "…（已截断）"


def display_differences(comparison, config, catalog):
    """Workbench only. Never expose whole target records, expressions or detail rows."""
    from .kingdee.catalog import target_fields

    failed = [c for c in comparison["checks"] if not c.get("passed", c.get("matches"))]
    if not failed:
        return []
    labels = {
        f.path.casefold(): f.label
        for f in target_fields(config.target_system, config.target_type)
    }
    fields = {
        f["path"].casefold(): f
        for f in (catalog or {}).get("fields", [])
        if f.get("path")
    }
    mapped = {
        m.target.casefold(): m.expression
        for m in config.mappings
        if not m.use_target_default
    }
    result = []
    for check in failed:
        path = check.get("path") or check["field"]
        key = path.casefold()
        if key not in mapped and key + ".fnumber" in mapped:
            key += ".fnumber"
        field = fields.get(key, {})
        label = field.get("label") or labels.get(key) or path.removeprefix("Model.")
        expr = mapped.get(key)
        source = "任务组装"
        if expr:
            source = {
                "field": "来源字段",
                "constant": "固定值",
                "variable": "变量",
                "target_parameter": "目标枚举参数"
                if str(expr.value).startswith("target.enum:")
                else "目标参数",
            }.get(expr.kind, "表达式")
        item = {"path": path, "label": label, "source": source}
        result.append(item)
        if "expected_rows" in check:
            item["source"] = "子表映射"
            item["note"] = "子表内容不一致，请在任务预览和金蝶中逐行核对"
        elif not expr:
            item["note"] = "非直接映射，未展示原值"
        elif re.search(
            r"password|passwd|secret|token|credential|bank|accountno|taxregister|uscc|socialcredit|idcard|phone|ftel|ffax|传真|mobile|email|address|密码|密钥|银行|证件|税号|信用代码|手机号|电话|邮箱|地址",
            path + label + str(expr.value if expr.kind == "field" else ""),
            re.IGNORECASE,
        ):
            item["note"] = "敏感字段，值已隐藏"
        else:
            if expr.kind == "field":
                item["source"] = f"来源字段 · {expr.value}"
            for side in ("actual", "expected"):
                value = check[side]
                pair = value[0][1] if "path" in check else _canonical(value)
                item[side] = _display_value(pair, field)
    return result
