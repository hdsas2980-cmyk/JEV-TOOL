"""Explicit parent/entry identities and read-only whole-document comparison.

No matching by material number, row position, or display name is inferred here.
Malformed/duplicate/empty details cannot turn a header match into an equal bill.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from jev_workspace.core.integrations.reconciliation import reconcile


def _storage_key(row, name):
    value = row[name]
    if type(value) not in (str, int) or not str(value).strip():
        raise ValueError("父/分录内码缺失或类型无效。")
    return str(value)


def assemble_documents(headers, details, *, header_key, detail_parent_key, detail_key,
                       details_field="lines", empty_detail_values=(), payload_fields=(),
                       require_details=True):
    """Preserve rows, report integrity defects, never silently fix relations.

    Empty entries from an outer query may be declared as placeholders. A
    placeholder with actual business values, mixed placeholder/real rows, or a
    mandatory bill with no lines is still an error. Raw input stays untouched.
    """
    if empty_detail_values and not payload_fields:
        raise ValueError("空分录占位符必须同时声明需要检查的业务字段。")
    by_header, by_detail, issues = defaultdict(list), defaultdict(list), []
    for number, row in enumerate(headers):
        try:
            if details_field in row:
                raise ValueError("明细输出字段与头字段冲突。")
            by_header[_storage_key(row, header_key)].append(row)
        except (KeyError, TypeError, ValueError):
            issues.append({"code": "invalid_header", "row": number})
    for key, rows in by_header.items():
        if len(rows) != 1:
            issues.append({"code": "duplicate_header", "key": key, "count": len(rows)})
    identities, placeholders = set(), Counter()
    for number, row in enumerate(details):
        try:
            parent = _storage_key(row, detail_parent_key)
            if parent not in by_header:
                issues.append({"code": "orphan_detail", "row": number, "parent": parent})
                continue
            if row[detail_key] is not None and type(row[detail_key]) not in (str, int):
                raise TypeError("分录内码只能是字符串或整数，不能是布尔值/小数。")
            if row[detail_key] in empty_detail_values:
                placeholders[parent] += 1
                if any(name not in row or row[name] not in (None, "", 0) for name in payload_fields):
                    issues.append({"code": "placeholder_has_values", "parent": parent, "row": number})
                continue
            entry = _storage_key(row, detail_key)
            if (parent, entry) in identities:
                issues.append({"code": "duplicate_detail", "parent": parent, "entry": entry})
            identities.add((parent, entry))
            by_detail[parent].append(dict(row))  # retain duplicates as evidence, never first-wins
        except (KeyError, TypeError, ValueError):
            issues.append({"code": "invalid_detail", "row": number})
    documents = []
    for key, rows in by_header.items():
        lines = by_detail.get(key, [])
        if placeholders[key] > 1 or (placeholders[key] and lines):
            issues.append({"code": "mixed_or_duplicate_placeholder", "parent": key})
        if require_details and not lines:
            issues.append({"code": "header_without_details", "parent": key})
        if len(rows) == 1:
            documents.append({**rows[0], details_field: lines})
    return {"documents": documents, "reconciliation_ready": not issues,
            "issues": issues, "issue_counts": dict(Counter(i["code"] for i in issues)),
            "header_count": len(headers), "detail_row_count": len(details),
            "entry_count": sum(len(rows) for rows in by_detail.values()),
            "placeholder_count": sum(placeholders.values()), "dispatch_allowed": False}


def _matching_index(rows, keys):
    index = defaultdict(list)
    for row in rows:
        try:
            key = tuple(row[k] for k in keys)
            if all(isinstance(k, str) and k.strip() for k in key):
                index[key].append(row)
        except (KeyError, TypeError):
            continue  # reconcile already reports these invalid parent keys
    return index


def reconcile_documents(source, target, *, keys, fields, detail_keys, detail_fields,
                        source_complete, target_complete, confirmed=False,
                        details_field="lines", require_details=True, **header_policy):
    """Compare the entire selected header+detail projection with explicit keys.

    Header-only update candidates may be reported; detail additions, removals or
    edits are review-only because source-entry -> Kingdee-entry mapping and merge
    semantics must be separately approved. Row order is not a business identity.
    """
    if not detail_keys or not detail_fields:
        raise ValueError("必须明确明细匹配键和比较字段，不能用行号猜测。")
    if details_field in {f.name for f in fields}:
        raise ValueError("明细不能同时作为普通头字段比较。")
    result = reconcile(source, target, keys=keys, fields=fields,
                       source_complete=source_complete, target_complete=target_complete,
                       confirmed=confirmed, **header_policy)
    src, dst = _matching_index(source, keys), _matching_index(target, keys)
    for item in result["rows"]:
        if "key" not in item or item["classification"] == "duplicate_key":
            continue
        key = tuple(item["key"])
        left, right = src.get(key, []), dst.get(key, [])
        invalid = []
        for side, rows in (("source", left), ("target", right)):
            if not rows:
                continue
            lines = rows[0].get(details_field)
            if not isinstance(lines, list) or (require_details and not lines):
                invalid.append({"side": side, "reason": "missing_or_empty_details"})
                continue
            validation = reconcile(lines, [], keys=detail_keys, fields=detail_fields,
                                   source_complete=True, target_complete=True, confirmed=False)
            defects = {k: v for k, v in validation["summary"].items()
                       if k in {"duplicate_key", "invalid_key", "invalid_value"}}
            if defects:
                invalid.append({"side": side, "reason": "invalid_detail_rows", "counts": defects})
        if invalid:
            item.update(header_classification=item["classification"],
                        classification="invalid_details", detail_issues=invalid)
            continue
        if not left or not right:
            continue
        detail = reconcile(left[0][details_field], right[0][details_field],
                           keys=detail_keys, fields=detail_fields, source_complete=True,
                           target_complete=True, confirmed=confirmed, status_field="")
        item["detail_comparison"] = detail
        if any(k not in {"equal", "unconfirmed_equal"} for k in detail["summary"]):
            item["header_classification"] = item["classification"]
            if item["classification"] in {"invalid_value", "status_conflict", "concurrent_conflict",
                                          "protected_difference"}:
                continue
            status_field = header_policy.get("status_field", "status")
            editable = header_policy.get("editable_states", ("A", "D"))
            if not confirmed:
                item["classification"] = "unconfirmed_detail_difference"
            elif status_field and right[0].get(status_field) not in editable:
                item["classification"] = "status_conflict"
            else:
                item["classification"] = "detail_difference"
    result["summary"] = dict(sorted(Counter(i["classification"] for i in result["rows"]).items()))
    result["mode"] = "readonly_document_reconciliation"
    result["detail_merge_allowed"] = False
    return result
