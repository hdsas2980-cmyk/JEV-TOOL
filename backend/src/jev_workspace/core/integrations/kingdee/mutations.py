"""Resolve NX identity against the bound Kingdee object before any reverse action."""
from __future__ import annotations

import json
import re
from decimal import Decimal

from ..trigger_guard import LIFECYCLE, OPERATION_OPTIONS
from .client import KingdeeClientError
from . import entry_links
from .group_binding import task_group_field
from .inspection import KingdeeInspection, _identifier
from .save_policy import apply_save_options, omit_unchanged_head_references
from .target_query import read_target_document
from ...services.kingdee import KingdeeRequestError


def _reject(code, field, reason, action, **context):
    raise KingdeeRequestError(f"{reason}。{action}。未执行金蝶写入。", code=code,
                              details={"stage": "target_identity", "field": field, "action": action, **context})


def _id(value, field):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, Decimal) and value.is_finite() and value == value.to_integral_value():
        value = int(value)
    text = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,19}", text):
        _reject("invalid_source_identity", field, f"{field} 不是有效内码", "请填写单个正整数，未绑定时留空")
    return str(int(text)) if int(text) else None


def _bind_entries(identity, metadata, observed, model):
    path = identity.get("path")
    if not path:
        return False
    key = path.removeprefix("Model.")
    entity = next((e for e in metadata["Entrys"] if e.get("Key") == key), {})
    pk = entity.get("EntryPkFieldName")
    ids = identity.get("entries", [])
    rows = model.get(key)
    if not pk or not isinstance(rows, list) or len(ids) != len(rows):
        _reject("entry_metadata_invalid", path, f"{path} 的分录主键或行数与报文不一致", "请核对目标明细集合与来源明细表")
    try:
        _identifier(pk)
    except ValueError:
        _reject("entry_metadata_invalid", path, f"{path} 的目标分录主键无效", "请重新读取目标字段目录")
    owned = {e["entry_id"] for e in observed.get("kingdee_entry_ids", []) if e["entity"] == key}
    if owned and not identity.get("entry_field"):
        _reject("entry_field_missing", "kdEntryID", f"{path} 已有分录，但来源明细缺少 kdEntryID 列", "请核对第二步的明细表和分录内码字段")
    previous = {}
    if key == 'FInStockEntry' and any(entry_links.ENTITY in row for row in rows):
        current = json.loads(observed.get('target_data_json') or '{}')
        lines = current.get(entity.get('EntryName')) or current.get(key) or []
        previous = {str(line.get(pk, line.get('Id'))): line for line in lines if isinstance(line, dict)}
    used = set()
    for index, (row, value) in enumerate(zip(rows, ids, strict=True), 1):
        field = f"{identity.get('entry_field') or 'kdEntryID'} 第 {index} 行"
        entry_id = _id(value, field)
        if not entry_id:
            continue  # An explicitly unbound row is new; never match on sequence.
        if entry_id not in owned or entry_id in used:
            reason = "重复引用" if entry_id in used else "不属于当前目标单据"
            _reject("entry_identity_mismatch", field, f"{field}={entry_id} {reason}",
                    "请按原单内码查询并核对分录绑定", kingdee_fid=observed["kingdee_fid"], entry_id=entry_id, row=index)
        used.add(entry_id)
        row[pk] = int(entry_id)
        if key == 'FInStockEntry' and entry_links.ENTITY in row:
            try:
                entry_links.keep_existing_link(row, previous.get(entry_id), entry_id)
            except ValueError as exc:
                _reject('entry_link_mismatch', field, str(exc), '请核对采购订单分录与当前入库分录', row=index)
    return bool(rows and owned - used)


def prepare_operation(config, client, form_id, operation, identity, data):
    field = identity.get("field") or "kdCode"
    fid = _id(identity.get("fid"), field)
    group = config.target_type == "material_group"
    if operation in LIFECYCLE:
        if group:
            _reject("group_lifecycle_not_applicable", "operation", "存货组是分组目录，没有提交、撤销提交、审核或反审核流程",
                    "请使用 save 保存分组或 delete 删除分组，不会操作同内码物料")
        if not fid:
            reason = "为空或零" if identity.get("field") else "列不存在"
            _reject("source_identity_missing", field, f"{field} {reason}，无法定位金蝶原单",
                    f"请先保存并将 kingdee_fid 回填至 NX 主表 {field}，再执行单步动作")
        # No Save model, detail IDs, guessed transition or implicit reverse action.
        # Only the bound FID is sent. Kingdee owns the transition and permissions.
        data["Ids"] = fid
        return {"operation": operation, "fid": fid}
    save_only = operation == "save" or (operation in {"auto", "update"} and config.target_actions == ["Save"])
    if (operation == "save" or (operation == "auto" and identity)) and not identity.get("field"):
        _reject("source_identity_missing", field, "来源主表没有 kdCode 列，无法判断新增或更新",
                "请核对来源结构；仅新增的来源可显式使用 insert")
    if operation == "save" and not fid:
        return {"operation": "save"}
    if operation == "auto":
        operation = "update" if fid else "insert"
    if operation == "insert":
        if fid:
            _reject("source_already_bound", field, f"{field}={fid} 已绑定原单", "请使用 auto 或 update 修改原单")
        return {"operation": operation}
    if operation not in {"update", "delete", "save"}:
        _reject("invalid_operation", "operation", "操作类型不受支持", f"请使用 {OPERATION_OPTIONS}")
    if not fid:
        reason = "为空或零" if identity.get("field") else "列不存在"
        _reject("source_identity_missing", field, f"{field} {reason}，无法定位要修改或删除的原单",
                "请核对 NX 主表的金蝶内码，不要使用上级内码或单号代替")
    api = KingdeeInspection(client)
    try:
        group_field = task_group_field(config) if group else None
    except ValueError as exc:
        _reject("group_field_invalid", "GroupFieldKey", str(exc), "请核对第四步分组字段映射")
    if group and not group_field and operation == "delete":
        _reject("group_field_missing", "GroupFieldKey", "分组删除需要明确所属分组字段", "请在第四步指定目标分组字段")
    try:
        metadata = None if group else api.business_info(form_id)
        observed = read_target_document(api, form_id, config.target_type, target_id=fid,
                                        group_field_key=group_field, metadata=metadata)
    except (ValueError, KingdeeClientError, KeyError, TypeError) as exc:
        code = getattr(exc, "code", "target_metadata_invalid")
        reason = {"kingdee_auth_failed": "目标登录失败", "kingdee_network_error": "网络中断或请求超时",
                  "kingdee_view_failed": "金蝶查看原单失败", "kingdee_inspection_failed": "元数据读取失败",
                  "kingdee_invalid_response": "返回结构无法解析", "kingdee_identity_mismatch": "查询返回的身份发生变化",
                  "target_metadata_invalid": "目标元数据结构不匹配"}.get(code, code)
        _reject(code, field, f"读取金蝶 {form_id} 内码 {fid} 失败：{reason}，不能认定原单不存在",
                "请使用该任务和 target_id 查询原单，核对账套、查看权限和连接", kingdee_fid=fid)
    if not observed.get("kingdee_document_exists") or observed.get("kingdee_fid") != fid:
        _reject("target_not_found", field, f"当前账套 {form_id} 未找到 {field}={fid} 的原单",
                "请核对 NX 内码与目标账套，不会转为新增", kingdee_fid=fid)
    mutation = {"operation": operation, "fid": fid, "number": observed.get("kingdee_bill_no"),
                "unaudit": not save_only and not group and observed.get("kingdee_document_status") == "C"}
    if group:
        mutation["group_field"] = group_field
        data.update(GroupFieldKey=group_field, GroupPkId=int(fid))
    elif operation == "delete":
        if observed.get("kingdee_document_status") == "B":
            mutation["withdraw"] = True
        data["Ids"] = fid
    else:
        model = data.get("Model")
        if not isinstance(model, dict):
            _reject("target_model_missing", "Model", "更新报文缺少 Model", "请核对第四步目标字段")
        model[_identifier(metadata["PkFieldName"])] = int(fid)
        partial = _bind_entries(identity, metadata, observed, model)
        apply_save_options(data, config.target_options.get("action_options") or {},
                           updating=True, entry_path=identity.get("path") or "")
        if partial and not data["IsDeleteEntry"]:
            omit_unchanged_head_references(model, metadata, observed)
    return mutation
