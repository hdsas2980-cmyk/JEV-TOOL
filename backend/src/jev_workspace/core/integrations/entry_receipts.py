"""Freeze source-row correspondence before Save; no array-position joins."""

from __future__ import annotations

import re

# Only entities where the standard Save return protocol has been observed.
FORMS = {
    "PUR_PurchaseOrder": ("FPOOrderEntry", "FSeq", None),
    "STK_InStock": ("FInStockEntry", "FSEQ", "FTHIRDENTRYID"),
}


def positive(value):
    text = str(value)
    if not re.fullmatch("[1-9][0-9]{0,18}", text) or int(text) > 9223372036854775807:
        raise ValueError("目标内码或行号不是有效正整数。")
    return text


def field(row, key, default=None):
    if not isinstance(row, dict):
        raise ValueError("分录结构不完整。")  # noqa: TRY004 - protocol failure
    hits = [v for k, v in row.items() if k.casefold() == key.casefold()]
    if len(hits) > 1:
        raise ValueError("同名字段不唯一。")
    return hits[0] if hits else default


def material(row):
    value = field(field(row, "FMaterialId"), "FNumber")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("必须有可交叉核对的物料编码。")
    return value


def prepare_entries(form_id, identity, data):
    if form_id not in FORMS:
        raise ValueError("该单型尚未验证多账套分录回执，不执行投递。")
    entity, seq, external = FORMS[form_id]
    keys = identity.get("source_keys") or []
    ids = identity.get("entries") or []
    rows = data.get("Model", {}).get(entity)
    if (
        not str(data["Model"].get("FBillNo") or "").strip()
        or identity.get("path") != "Model." + entity
        or identity.get("children")
        or not isinstance(rows, list)
        or not keys
        or not identity.get("entry_field")
        or len(keys) != len(rows)
        or len(ids) != len(rows)
        or len(set(keys)) != len(keys)
    ):
        raise ValueError("需要唯一来源行键、kdEntryID 列及完整的一对一明细集合。")
    planned, used = [], set()
    for n, (row, key, old) in enumerate(zip(rows, keys, ids, strict=True), 1):
        if (
            not isinstance(key, str)
            or not key.strip()
            or len(key) > 128
            or key.strip() != key
        ):
            raise ValueError("来源行键无效。")
        number = positive(field(row, seq, n))
        if number in used or int(number) > 2147483647:
            raise ValueError("行号重复或超出范围。")
        used.add(number)
        if field(row, seq) is None:
            row[seq] = int(number)
        if external:
            if field(row, external, key) != key:
                raise ValueError("第三方行键与来源明细不一致。")
            if not any(k.casefold() == external.casefold() for k in row):
                row[external] = key
        previous = positive(old) if old not in (None, 0, "", "0") else None
        if previous != (
            positive(field(row, "FEntryID")) if field(row, "FEntryID") else None
        ):
            raise ValueError("出站分录内码与来源旧值不一致。")
        planned.append(
            {"key": key, "seq": number, "old": previous, "material": material(row)}
        )
    fields = [
        "FID",
        "FBillNo",
        entity + ".FEntryID",
        entity + "." + seq,
        entity + ".FMaterialId",
    ]
    if external:
        fields.append(entity + "." + external)
    data["NeedReturnFields"] = list(
        dict.fromkeys([*data.get("NeedReturnFields", []), *fields])
    )
    return {"form": form_id, "bill_no": data["Model"].get("FBillNo"), "lines": planned}


def verify_entries(plan, fid, response):
    entity, seq, external = FORMS[plan["form"]]
    body = field(response, "Result", response)
    returned = field(body, "NeedReturnData")
    if not isinstance(returned, list) or len(returned) != 1:
        raise ValueError("保存成功但未返回唯一回执。")
    head = returned[0]
    if (
        field(head, "Exception")
        or positive(field(head, "FID")) != positive(fid)
        or (plan["bill_no"] and str(field(head, "FBillNo")) != str(plan["bill_no"]))
    ):
        raise ValueError("保存回执含异常或单头不匹配。")
    rows = field(head, entity)
    pending = {p["key" if external else "seq"]: p for p in plan["lines"]}
    if not isinstance(rows, list) or len(rows) != len(pending) or not pending:
        raise ValueError("返回分录与出站集合不一致。")
    matched, used = {}, set()
    for row in rows:
        token = field(row, external) if external else positive(field(row, seq))
        source = pending.pop(token, None) if isinstance(token, str) else None
        eid = positive(field(row, "FEntryID"))
        if (
            not source
            or eid in used
            or source["material"] != material(row)
            or (source["old"] and source["old"] != eid)
        ):
            raise ValueError("分录来源、物料或原内码校验失败。")
        matched[source["key"]] = eid
        used.add(eid)
    return [
        {
            "entity": entity,
            "source_entry_key": p["key"],
            "entry_id": matched[p["key"]],
            "index": n,
        }
        for n, p in enumerate(plan["lines"])
    ]
