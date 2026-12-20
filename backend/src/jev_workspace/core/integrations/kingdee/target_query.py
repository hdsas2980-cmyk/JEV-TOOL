"""Exact, task-bound target reads independent of source records and delivery history."""
from __future__ import annotations

import json
from decimal import Decimal

from jev_workspace.core.integrations.kingdee.client import KingdeeClientError
from jev_workspace.core.integrations.kingdee.inspection import _identifier


def _value(value):
    if (not isinstance(value, str) or not value.strip() or len(value) > 128
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError("目标定位值必须为非空字符串，最多128字符且不能含控制字符。")
    return value


def _identity(value):
    if type(value) not in (int, str) or not str(value).strip():
        raise KingdeeClientError("kingdee_invalid_response", "目标返回的身份字段无效。")
    return str(value)


def _decimal_string(value):
    # Financial decimals must never make a binary-float round trip in NX JSON.
    if isinstance(value, Decimal) and value.is_finite():
        return str(value)
    raise ValueError("目标返回了不支持的数值类型。")


def _entry_identities(metadata, model):
    """Keep NX's root sequence stable. Trace children only through declared parents."""
    from collections import Counter, defaultdict

    entries = [e for e in metadata.get("Entrys", []) if isinstance(e, dict)
               and isinstance(e.get("Key"), str) and e["Key"]]
    counts = Counter(e["Key"].casefold() for e in entries)
    branches = defaultdict(list)
    heads = {e["Key"].casefold() for e in entries if str(e.get("EntityType")).casefold() == "headentity"}
    for entity in entries:
        kind = str(entity.get("EntityType", "")).strip().casefold()
        pk = entity.get("EntryPkFieldName")
        if (kind in {"headentity", "subheadentity"} or not isinstance(pk, str) or not pk
                or counts[entity["Key"].casefold()] != 1):
            continue
        parent = entity.get("ParentKey") or ""
        if not isinstance(parent, str) or (kind == "subentryentity" and not parent):
            continue
        owner = parent.casefold()
        if owner in heads:
            if kind == "subentryentity" or counts[owner] != 1:
                continue
            owner = ""
        branches[owner].append(entity)
    roots, children = [], []

    def collect(owner, parents):
        for entity in branches[parents[-1]["entity"].casefold() if parents else ""]:
            key, pk = entity["Key"], entity["EntryPkFieldName"]
            name = entity.get("EntryName") or key
            rows = owner.get(name, owner.get(key)) if isinstance(name, str) else None
            if not isinstance(rows, list):
                continue
            for index, row in enumerate(rows):
                if not isinstance(row, dict):
                    continue
                identity = row.get(pk, row.get("Id"))
                if type(identity) not in (str, int) or str(identity).strip() in {"", "0"}:
                    continue
                item = {"entity": key, "entry_id": str(identity), "index": index}
                if parents:
                    children.append({**item, "parents": parents})
                else:
                    roots.append(item)
                collect(row, [*parents, item])

    collect(model, [])
    result = {"kingdee_entry_ids": roots}
    if children:
        result["kingdee_subentry_ids"] = children
    return result


def _data_json(model):
    return json.dumps(model, ensure_ascii=False, separators=(",", ":"),
                      default=_decimal_string, allow_nan=False)


def _missing(data_format):
    return {"kingdee_query_status": "not_found", "kingdee_document_exists": False,
            "kingdee_status_verified": False, "target_data_json": None,
            "target_data_format": data_format}


def _group(api, form_id, group_field_key, *, target_id, target_number):
    matches = []
    for row in api.group_records(form_id, "" if group_field_key == "" else _identifier(group_field_key)):
        fields = {str(k).casefold(): v for k, v in row.items()}
        if len(fields) != len(row) or not fields.get("fnumber"):
            raise KingdeeClientError("kingdee_invalid_response", "目标分组目录编码缺失或字段冲突。")
        fid = _identity(fields.get("fid"))
        number = _identity(fields["fnumber"])
        if (fid == target_id if target_id is not None else number.casefold() == target_number.casefold()):
            matches.append((fid, number, row))
    if len(matches) > 1:
        raise KingdeeClientError("target_identity_ambiguous", "目标编码不唯一；请使用 target_id 精确查询。")
    if not matches:
        return _missing("kingdee_group")
    fid, number, row = matches[0]
    # A group is not a material document, even if their numeric IDs coincide.
    return {"kingdee_fid": fid, "kingdee_bill_no": number,
            "kingdee_query_status": "found", "kingdee_document_exists": True,
            "kingdee_status_verified": False, "target_data_json": _data_json(row),
            "target_data_format": "kingdee_group"}


def read_target_document(api, form_id, document_type, *, target_id=None, target_number=None, group_field_key=None, metadata=None):
    """Read one exact object, including View's business model and detail entities.

    No caller SQL, field expressions, arbitrary FormId, task execution, source
    connection, full-table bill scan, writeback or delivery-history mutation.
    Metadata, identity resolution and View are observations, not a transaction.
    The model identity is rechecked; live status is taken from that same model.
    """
    if (target_id is None) == (target_number is None):
        raise ValueError("目标内码和编码必须二选一。")
    wanted = _value(target_id if target_id is not None else target_number)
    _identifier(form_id)
    if document_type == "material_group":
        return _group(api, form_id, group_field_key, target_id=target_id, target_number=target_number)

    metadata = metadata if metadata is not None else api.business_info(form_id)
    pk = _identifier(metadata.get("PkFieldName"))
    heads = [entry for entry in metadata["Entrys"] if entry.get("EntityType") == "HeadEntity"]
    if len(heads) != 1:
        raise ValueError("目标对象头实体不唯一，无法读取。")
    catalog = {_identifier(f["Key"]).casefold(): f for f in heads[0]["Fields"]}
    if len(catalog) != len(heads[0]["Fields"]):
        raise ValueError("目标字段目录重复。")
    code = catalog.get("fbillno") or catalog.get("fnumber")
    if target_number is not None and not code:
        raise ValueError("目标元数据没有单据编号或编码字段，请使用 target_id。")
    selected = list(dict.fromkeys([pk] + ([code["Key"]] if code else [])))
    field = pk if target_id is not None else code["Key"]
    escaped = wanted.replace("'", "''")
    rows = api._request("ExecuteBillQuery", {
        "FormId": form_id, "FieldKeys": ",".join(selected),
        "FilterString": f"{field} = '{escaped}'", "OrderString": "",
        "TopRowCount": 2, "StartRow": 0, "Limit": 2,
    })
    if (not isinstance(rows, list) or len(rows) > 2 or any(
            not isinstance(row, list) or len(row) != len(selected)
            or any(type(cell) not in (int, str) for cell in row) for row in rows)):
        raise KingdeeClientError("kingdee_invalid_response", "目标定位查询返回结构无效。")
    if len(rows) > 1:
        raise KingdeeClientError("target_identity_ambiguous", "目标编码不唯一；请使用 target_id 精确查询。")
    if not rows:
        return _missing("kingdee_view")
    item = dict(zip(selected, rows[0], strict=True))
    fid = _identity(item[pk])
    actual = _identity(item[field])
    if (actual != wanted if target_id is not None else actual.casefold() != wanted.casefold()):
        raise KingdeeClientError("kingdee_identity_mismatch", "目标定位结果与请求不一致。")

    response = api._request("View", {
        "formid": form_id,
        "data": {"CreateOrgId": 0, "Id": fid, "IsSortBySeq": True},
    })
    result = response.get("Result") if isinstance(response, dict) else None
    status = result.get("ResponseStatus") if isinstance(result, dict) else None
    model = result.get("Result") if isinstance(result, dict) else None
    if not isinstance(status, dict) or status.get("IsSuccess") is not True:
        from ..delivery_receipt import operation_text
        raise KingdeeClientError("kingdee_view_failed", operation_text(response, failed=True) or "目标查看失败，不能据此判定目标不存在。")
    if not isinstance(model, dict) or _identity(model.get("Id")) != fid:
        raise KingdeeClientError("kingdee_identity_mismatch", "目标查看返回的模型或内码不一致。")
    if code:
        number = _identity(model.get(code.get("PropertyName", code["Key"])))
        if number != str(item[code["Key"]]):
            raise KingdeeClientError("kingdee_identity_mismatch", "目标编码在查询期间变化，请重新读取。")
    else:
        number = None
    state_field = catalog.get("fdocumentstatus")
    forbid = catalog.get("fforbidstatus")
    raw = model.get(state_field.get("PropertyName", state_field["Key"])) if state_field else None
    if raw is not None and type(raw) not in (str, int):
        raise KingdeeClientError("kingdee_invalid_response", "目标状态字段类型无效。")
    raw = str(raw).strip() if raw is not None else None
    label = next((str(e["Caption"]) for e in (state_field.get("Extends") or [])
                  if isinstance(e, dict) and str(e.get("Value")) == raw
                  and e.get("Caption") is not None), None) if state_field else None
    forbid_value = model.get(forbid.get("PropertyName", forbid["Key"])) if forbid else None
    if forbid_value is not None and type(forbid_value) not in (str, int):
        raise KingdeeClientError("kingdee_invalid_response", "目标禁用状态字段类型无效。")
    return {"kingdee_fid": fid, "kingdee_bill_no": number,
            "kingdee_query_status": "verified" if raw else "status_unavailable",
            "kingdee_document_exists": True, "kingdee_status_verified": bool(raw),
            "kingdee_document_status": raw, "kingdee_document_status_name": label,
            "kingdee_forbid_status": forbid_value,
            **_entry_identities(metadata, model), "target_data_json": _data_json(model),
            "target_data_format": "kingdee_view"}


def read_group_command(api, form_id, target_id, original_data):
    """Resolve a recorded GroupSave without consulting the task's current config.

    An omitted group uses the target default at write time. Never interpret a
    changed current default as proof that the original object has been deleted.
    Search all target-declared groups and require both recorded ID and code.
    Absence/ambiguity stays unknown and retains authorized manual recovery.
    """
    data = original_data if isinstance(original_data, dict) else {}
    key = data.get("GroupFieldKey")
    if key not in (None, ""):
        return read_target_document(api, form_id, "material_group", target_id=target_id,
                                    group_field_key=key)
    number = data.get("FNumber")
    if not isinstance(number, str) or not number.strip():
        raise ValueError("原命令缺少分组定位信息，无法确认目标状态。")
    from .field_projection import group_parameter_hints
    groups = group_parameter_hints(api.business_info(form_id))["grouping_fields"]
    matches = []
    for field in groups:
        observed = read_target_document(api, form_id, "material_group", target_id=target_id,
                                        group_field_key=field["key"])
        if observed["kingdee_document_exists"] and observed["kingdee_bill_no"].casefold() == number.casefold():
            matches.append(observed)
    if len(matches) != 1:
        raise ValueError("原命令采用目标默认分组，当前无法唯一核对原记录；请人工核对，禁止自动重投。")
    return matches[0]
