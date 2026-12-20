"""Metadata-backed full primary-entry scans, with no source mapping assumptions."""
from __future__ import annotations

from collections import Counter

from jev_workspace.core.integrations.document_reconciliation import assemble_documents
from jev_workspace.core.integrations.kingdee.inspection import OBJECTS

DOCUMENT_ENTITIES = {
    'purchase_return': 'FPURMRBENTRY',
    'transfer': 'FBillEntry',
    'stock_count': 'FBillEntry',
    "stock_gain": "FBillEntry",
    "stock_loss": "FBillEntry",
    'production_return': 'FEntity',
    "purchase_requisition": "FEntity",
    "purchase_order": "FPOOrderEntry",
    "purchase_in_stock": "FInStockEntry",
    "other_out_stock": "FEntity",
    "sales_order": "FSaleOrderEntry",
    "production_in_stock": "FEntity",
    "sales_out_stock": "FEntity",
}
HEADER_KEYS = (
    "FBillNo", "FDate", "FDocumentStatus", "FCreateDate", "FModifyDate", "FBillTypeID", "FBillType",
    "FPurchaseOrgId", "FStockOrgId", "FSaleOrgId", "FPrdOrgId", "FSupplierId", "FCustId",
    "FCustomerId", "FSourceBillNo",
)
DETAIL_KEYS = (
    "FRMREALQTY", "FCountQty", "FGainQty", "FLossQty", "FAcctQty", "FSrcStockId", "FDestStockId",
    "FMaterialId", "FUnitId", "FBaseUnitId", "FPriceUnitId", "FStockUnitId", "FStockId",
    "FStockStatusId", "FQty", "FRealQty", "FMustQty", "FPrice", "FTaxPrice", "FEntryTaxRate",
    "FEntryTaxAmount", "FAmount", "FEntryAmount", "FAllAmount", "FLot", "FSrcBillNo",
    "FSrcBillTypeId", "FSrcBillType", "FSrcRowId", "FMoBillNo",
)


def _query_field(field):
    return field["Key"] + (".FNumber" if field.get("LookUpObjectFormId") else "")


def document_read_spec(kind, metadata):
    """Expose exact observed field keys and an explicit, bounded comparison scope.

    This intentionally does not claim to query every extension, auxiliary entity,
    installment, serial number or financial subentity in the business object.
    """
    if kind not in DOCUMENT_ENTITIES:
        raise ValueError("当前业务对象没有已核验的主要分录扫描配置。")
    if str(metadata.get("Id", "")).casefold() != OBJECTS[kind][0].casefold():
        raise ValueError("目标系统业务对象与扫描配置不一致。")
    entities = metadata.get("Entrys", [])
    heads = [e for e in entities if e.get("EntityType") == "HeadEntity"]
    entries = [e for e in entities if e.get("Key") == DOCUMENT_ENTITIES[kind]]
    if len(heads) != 1 or len(entries) != 1 or entries[0].get("EntityType") != "EntryEntity":
        raise ValueError("业务对象头/主要分录实体不唯一或已变化。")
    head, entry = heads[0], entries[0]
    head_fields = {f["Key"].casefold(): f for f in head["Fields"]}
    line_fields = {f["Key"].casefold(): f for f in entry["Fields"]}
    if len(head_fields) != len(head["Fields"]) or len(line_fields) != len(entry["Fields"]):
        raise ValueError("元数据存在大小写冲突的字段标识，禁止选择最后一项。")
    quantity = {"purchase_requisition": "FReqQty", "purchase_return": "FRMREALQTY", "stock_count": "FCountQty",
                "stock_gain": "FGainQty", "stock_loss": "FLossQty"}.get(
        kind, "FQty" if kind in {"purchase_order", "sales_order", "other_out_stock",
                               "transfer", "production_return"} else "FRealQty")
    date_key = "FApplicationDate" if kind == "purchase_requisition" else "FDate"
    for key in ("FBillNo", date_key, "FDocumentStatus", "FModifyDate"):
        if key.casefold() not in head_fields:
            raise ValueError("单据头关键字段/修改日期缺失，不能降低扫描范围。")
    for key in ("FMaterialId", "FUnitId", quantity):
        if key.casefold() not in line_fields:
            raise ValueError("分录物料、单位或数量字段缺失，不能降低扫描范围。")
    pk = metadata["PkFieldName"]
    entry_pk = entry["Key"] + "_" + entry["EntryPkFieldName"]
    header_fields, detail_keys = HEADER_KEYS, DETAIL_KEYS
    if kind == "purchase_requisition":
        header_fields = tuple(k for k in HEADER_KEYS if k != "FDate") + (date_key, "FApplicationOrgId", "FRequestType")
        detail_keys += (quantity, "FRequireOrgId", "FPurchaseOrgId", "FREQSTOCKUNITID", "FREQSTOCKQTY")
    header_keys = [pk] + [_query_field(head_fields[k.casefold()]) for k in header_fields if k.casefold() in head_fields]
    if kind == "production_in_stock":
        detail_keys += ("FWorkShopId1", "FInStockType", "FProductNo")
    line_keys = [pk, entry_pk] + [_query_field(line_fields[k.casefold()]) for k in detail_keys if k.casefold() in line_fields]
    required_header = [_query_field(head_fields["fbillno"])] + [_query_field(f) for f in head_fields.values()
                                      if f.get("MustInput") and _query_field(f) in header_keys]
    required_detail = [_query_field(f) for f in line_fields.values()
                       if f.get("MustInput") and _query_field(f) in line_keys]
    return {"form_id": metadata["Id"], "header_key": pk, "entry_key": entry_pk,
            "required_header_fields": list(dict.fromkeys(required_header)),
            "required_detail_fields": required_detail,
            "entity_key": entry["Key"], "header_fields": header_keys, "detail_fields": line_keys,
            "missing_optional_header_fields": [k for k in header_fields if k.casefold() not in head_fields],
            "missing_optional_detail_fields": [k for k in detail_keys if k.casefold() not in line_fields],
            "unscanned_entities": [e["Key"] for e in entities if e not in (head, entry)],
            "scope": "all_headers_and_primary_entries_for_listed_fields_not_all_object_fields"}


def scan_documents(api, kind, *, page_size=500, max_rows=100000):
    info = api.business_info(OBJECTS[kind][0])
    spec = document_read_spec(kind, info)
    form, pk, entry = spec["form_id"], spec["header_key"], spec["entry_key"]
    headers = api.rows(form, spec["header_fields"], identity=pk, page_size=page_size, max_rows=max_rows)
    lines = api.rows(form, spec["detail_fields"], identity=(pk, entry), nullable_identity=(entry,),
                     page_size=page_size, max_rows=max_rows)
    repeated_lines = api.rows(form, spec["detail_fields"], identity=(pk, entry), nullable_identity=(entry,),
                              page_size=page_size, max_rows=max_rows)
    repeated_headers = api.rows(form, spec["header_fields"], identity=pk, page_size=page_size, max_rows=max_rows)
    stable = headers == repeated_headers and lines == repeated_lines
    assembly = assemble_documents(headers, lines, header_key=pk, detail_parent_key=pk,
        detail_key=entry, empty_detail_values=(None, 0, "0"), payload_fields=spec["detail_fields"][2:])
    for rows, required, identity in ((headers, spec["required_header_fields"], pk),
                                     (lines, spec["required_detail_fields"], entry)):
        for row in rows:
            if identity == entry and row[entry] in (None, 0, "0"):
                continue
            for field in required:
                value = row.get(field)
                if value is None or (isinstance(value, str) and not value.strip()):
                    assembly["issues"].append({"code": "empty_current_required_field", "field": field,
                                               "header": str(row[pk]), "row": str(row[identity])})
    if assembly["issues"]:
        assembly["reconciliation_ready"] = False
        assembly["issue_counts"] = dict(Counter(i["code"] for i in assembly["issues"]))
    if not stable:
        assembly["reconciliation_ready"] = False
        assembly["issues"].append({"code": "changed_during_scan"})
        assembly["issue_counts"]["changed_during_scan"] = 1
    return {"spec": spec, "metadata": info, "headers": headers, "details": lines,
            "assembly": assembly, "two_pass_stable": stable,
            "snapshot_guarantee": "two_observations_not_transaction_snapshot",
            "target_written": False, "dispatch_allowed": False}
