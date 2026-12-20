"""Read-only Kingdee inspection. No document operation or SQL endpoint is exposed."""
from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy

from jev_workspace.core.integrations.kingdee.client import KingdeeClientError

# Task-only adapters backed by the 2026-12-15 form snapshots and Save examples.
# A directory pilot alone cannot register an editor type or a raw write.
OBSERVED_TASK_OBJECTS = {
    "customer": ("BD_Customer", "客户"),
    "purchase_requisition": ("PUR_Requisition", "采购申请单"),
}
OBSERVED_TASK_FORMS = {code: item[0] for code, item in OBSERVED_TASK_OBJECTS.items()}

# Confirmed by QueryBusinessInfo on the deployed account; groups belong to material.
OBJECTS = {
    **OBSERVED_TASK_OBJECTS,
    "department": ("BD_Department", "部门"),
    "warehouse": ("BD_STOCK", "仓库"),
    "unit_group": ("BD_UNITGROUP", "计量组"),
    "unit": ("BD_UNIT", "计量单位"),
    'supplier': ('BD_SUPPLIER', '供应商'),
    'purchase_return': ('PUR_MRB', '采购退货'),
    'transfer': ('STK_TransferDirect', '直接调拨'),
    'stock_count': ('STK_StockCountInput', '盘点作业'),
    'production_return': ('PRD_ReturnMtrl', '生产退料（待确认）'),
    "material_group": ("BD_MATERIAL", "物料组"),
    "material": ("BD_MATERIAL", "物料"),
    "purchase_order": ("PUR_PurchaseOrder", "采购订单"),
    "purchase_in_stock": ("STK_InStock", "采购入库"),
    "other_out_stock": ("STK_MisDelivery", "其他出库"),
    "sales_order": ("SAL_SaleOrder", "销售订单"),
    "production_in_stock": ("SP_InStock", "简单生产入库"),
    "sales_out_stock": ("SAL_OUTSTOCK", "销售出库"),
    "stock_gain": ("STK_StockCountGain", "盘盈单"),
    "stock_loss": ("STK_StockCountLoss", "盘亏单"),
}
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")


def _identifier(value):
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError("目标系统对象/字段必须是独立标识符，不能包含SQL或表达式。")
    return value


_delivery_forms = ContextVar("kingdee_delivery_forms", default=None)


@contextmanager
def delivery_form_scope():
    """Reuse validated form definitions only during one POST and its immediate readback."""
    token = _delivery_forms.set({})
    try:
        yield
    finally:
        _delivery_forms.reset(token)


class KingdeeInspection:
    """All results are observations, not write authorization or snapshot guarantees."""

    def __init__(self, client):
        self.client = client

    def _request(self, method, data):
        if method not in {"QueryBusinessInfo", "QueryGroupInfo", "ExecuteBillQuery", "View"}:
            raise ValueError("仅允许只读元数据、分组、列表和单据查看。")
        if not self.client._session_id:
            self.client.login()
        def request():
            return self.client._post(
                "/Kingdee.BOS.WebApi.ServicesStub.DynamicFormService."
                + method + ".common.kdsvc",
                data if method == "View" else {"data": data}, self.client._session_id,
                allow_list=method == "ExecuteBillQuery", max_response_bytes=8_388_608,
                no_redirects=True, preserve_decimals=True,
            )
        try:
            return request()
        except KingdeeClientError as error:
            if error.code != "kingdee_auth_failed":
                raise
            self.client.login()
            return request()

    @staticmethod
    def _data(response):
        result = response.get("Result") if isinstance(response, dict) else None
        status = result.get("ResponseStatus") if isinstance(result, dict) else None
        if not isinstance(status, dict) or status.get("IsSuccess") is not True:
            # Server diagnostics can contain business records or credentials.
            raise KingdeeClientError("kingdee_inspection_failed", "目标系统只读查询失败；未将错误当作空目录。")
        if "NeedReturnData" not in result:
            raise KingdeeClientError("kingdee_invalid_response", "目标系统只读响应缺少数据。")
        return result["NeedReturnData"]

    def business_info(self, form_id):
        form_id = _identifier(form_id)
        forms = _delivery_forms.get()
        key = (id(self.client), form_id)
        if forms is not None and key in forms:
            client, session, snapshot = forms[key]
            if client is self.client and session == client._session_id:
                return deepcopy(snapshot)
        data = self._data(self._request("QueryBusinessInfo", {"FormId": form_id}))
        if (not isinstance(data, dict) or str(data.get("Id", "")).casefold() != form_id.casefold()
                or not isinstance(data.get("Entrys"), list) or not data["Entrys"]):
            raise KingdeeClientError("kingdee_invalid_response", "目标系统元数据对象或实体结构不匹配。")
        for entity in data["Entrys"]:
            if not isinstance(entity, dict) or not isinstance(entity.get("Fields"), list):
                raise KingdeeClientError("kingdee_invalid_response", "目标系统实体缺少字段目录。")
        if forms is not None:
            forms[key] = (self.client, self.client._session_id, deepcopy(data))
        return data

    def material_groups(self):
        # Legacy inspection callers retain their explicit historical directory.
        return self.group_records("BD_MATERIAL", "FMaterialGroup")

    def group_records(self, form_id, group_field_key):
        """Read the directory selected by the operation, never guess its field."""
        form_id = _identifier(form_id)
        group_field_key = "" if group_field_key == "" else _identifier(group_field_key)
        rows = self._data(self._request("QueryGroupInfo", {
            "FormId": form_id, "GroupFieldKey": group_field_key,
        }))
        if not isinstance(rows, list) or any(not isinstance(r, dict) or not r.get("FID") for r in rows):
            raise KingdeeClientError("kingdee_invalid_response", "目标系统分组响应结构无效。")
        if len({str(r["FID"]) for r in rows}) != len(rows):
            raise KingdeeClientError("kingdee_invalid_response", "目标系统分组返回重复内码。")
        return rows

    def exact_code_exists(self, form_id: str, field: str, code: str) -> bool:
        """Bounded exact-code preflight. Query failures never mean no match."""
        _identifier(form_id)
        _identifier(field)
        if not isinstance(code, str) or not code.strip() or len(code) > 128 or any(ord(c) < 32 for c in code):
            raise ValueError("目标业务编码不能为空、超长或包含控制字符。")
        escaped = code.replace("'", "''")
        rows = self._request("ExecuteBillQuery", {
            "FormId": form_id, "FieldKeys": field,
            "FilterString": f"{field} = '{escaped}'", "OrderString": "",
            "TopRowCount": 1, "StartRow": 0, "Limit": 1,
        })
        if not isinstance(rows, list) or any(not isinstance(r, list) or len(r) != 1 for r in rows):
            raise KingdeeClientError("kingdee_invalid_response", "目标编码查重失败，禁止写入。")
        return bool(rows)

    def document_status(self, form_id: str, fid: str) -> dict:
        """One live exact-PK read. Enum labels come from this account's metadata."""
        form_id = _identifier(form_id)
        if not isinstance(fid, str) or not fid.strip() or len(fid) > 128 or any(ord(c) < 32 for c in fid):
            raise ValueError("目标系统内码格式无效。")
        metadata = self.business_info(form_id)
        pk = _identifier(metadata.get("PkFieldName"))
        heads = [entry for entry in metadata["Entrys"] if entry.get("EntityType") == "HeadEntity"]
        if len(heads) != 1:
            raise ValueError("目标对象头实体不唯一，无法核实状态。")
        catalog = {field["Key"].casefold(): field for field in heads[0]["Fields"]}
        if len(catalog) != len(heads[0]["Fields"]):
            raise ValueError("目标字段目录重复。")
        status = catalog.get("fdocumentstatus")
        forbid = catalog.get("fforbidstatus")
        code = catalog.get("fbillno") or catalog.get("fnumber")
        selected = [pk] + [_identifier(field["Key"]) for field in (code, status, forbid) if field]
        selected = list(dict.fromkeys(selected))
        escaped = fid.replace("'", "''")
        rows = self._request("ExecuteBillQuery", {
            "FormId": form_id, "FieldKeys": ",".join(selected),
            "FilterString": f"{pk} = '{escaped}'", "OrderString": "", "TopRowCount": 2,
            "StartRow": 0, "Limit": 2,
        })
        if (not isinstance(rows, list) or len(rows) > 1 or any(
                not isinstance(row, list) or len(row) != len(selected)
                or any(isinstance(cell, (dict, list, bool)) for cell in row) for row in rows)):
            raise KingdeeClientError("kingdee_invalid_response", "目标内码查询失败、重复或返回结构错误。")
        if not rows:
            return {"kingdee_query_status": "not_found", "kingdee_status_verified": False,
                    "kingdee_document_exists": False}
        item = dict(zip(selected, rows[0], strict=True))
        if str(item[pk]) != fid:
            raise KingdeeClientError("kingdee_identity_mismatch", "目标返回的内码与命令不一致。")
        raw = item.get(status["Key"]) if status else None
        raw = str(raw).strip() if raw is not None else None
        label = next((str(enum["Caption"]) for enum in (status.get("Extends") or [])
                      if isinstance(enum, dict) and str(enum.get("Value")) == raw
                      and enum.get("Caption") is not None), None) if status else None
        verified = bool(raw)
        result = {"kingdee_query_status": "verified" if verified else "status_unavailable",
                  "kingdee_status_verified": verified, "kingdee_document_exists": True,
                  "kingdee_document_status": raw, "kingdee_document_status_name": label,
                  "kingdee_forbid_status": item.get(forbid["Key"]) if forbid else None}
        if code and item.get(code["Key"]) is not None:
            result["kingdee_bill_no"] = str(item[code["Key"]])
        return result

    def rows(self, form_id, fields, *, identity, nullable_identity=(), page_size=500, max_rows=100000):
        """Read every page with deterministic PK ordering. Fail, never silently truncate.

        Pass an explicit tuple of header/entry keys for detail rows. Nullable entry
        keys are accepted ONLY when explicitly declared, to retain empty-header
        placeholders for integrity checks. No detail is deduplicated. These reads
        are not an account-wide transaction snapshot.
        """
        _identifier(form_id)
        identities = (identity,) if isinstance(identity, str) else identity
        if not isinstance(fields, (list, tuple)) or not fields:
            raise ValueError("查询字段必须唯一且包含目标内码。")
        for name in fields:
            _identifier(name)
        if (len(set(fields)) != len(fields) or not isinstance(identities, (tuple, list))
                or not identities or any(not isinstance(k, str) or k not in fields for k in identities)
                or len(set(identities)) != len(identities)):
            raise ValueError("查询字段必须唯一且包含全部复合内码。")
        if (not isinstance(nullable_identity, (tuple, list))
                or any(not isinstance(k, str) or k not in identities for k in nullable_identity)
                or set(nullable_identity) == set(identities)):
            raise ValueError("可空分录键必须显式声明，且不能把全部身份键设为空。")
        if type(page_size) is not int or not 1 <= page_size <= 2000:
            raise ValueError("分页大小必须为1到2000。")
        if type(max_rows) is not int or not 1 <= max_rows <= 1000000:
            raise ValueError("全量读取上限必须为1到1000000。")
        output, seen = [], set()
        while True:
            limit = min(page_size, max_rows + 1 - len(output))
            rows = self._request("ExecuteBillQuery", {
                "FormId": form_id, "FieldKeys": ",".join(fields), "FilterString": "",
                "OrderString": ",".join(k + " ASC" for k in identities), "TopRowCount": 0,
                "StartRow": len(output), "Limit": limit,
            })
            if (not isinstance(rows, list) or len(rows) > limit or any(
                    not isinstance(row, list) or len(row) != len(fields)
                    or any(isinstance(v, (dict, list)) for v in row) for row in rows)):
                raise KingdeeClientError("kingdee_invalid_response", "目标系统列表查询失败或结构错误；未当作空列表。")
            for row in rows:
                item = dict(zip(fields, row, strict=True))
                key = []
                for name in identities:
                    value = item[name]
                    if value is None and name in nullable_identity:
                        key.append(None)
                    elif type(value) not in (int, str) or not str(value).strip():
                        raise KingdeeClientError("kingdee_unstable_scan", "目标内码为空或类型无效，请停止并重新对账。")
                    else:
                        key.append(str(value))
                key = tuple(key)
                if key in seen:
                    raise KingdeeClientError("kingdee_unstable_scan", "目标复合内码跨页重复，请停止并重新对账。")
                seen.add(key)
                output.append(item)
                if len(output) > max_rows:
                    raise KingdeeClientError("kingdee_catalog_limit", "目标数据超过读取上限；未返回不完整对账数据。")
            if len(rows) < limit:
                return output
