"""Create two editable NX count-result drafts, never a Kingdee count worksheet."""
from __future__ import annotations

import json

from .configuration import ExpressionNode, FieldMapping, IntegrationConfig, SourceEntity, SourceJoin
from .expression import parse_expression
from .kingdee.inspection import OBJECTS


def count_result_drafts(*, source_id, database, target_profile_id, account_id, organization, template_id):
    """Return unpublished tasks. Identity slots are a proposed NX writeback contract."""
    if type(template_id) is not int or template_id <= 0 or not organization:
        raise ValueError("请选择盘点模板和库存组织。")
    return [
        _draft(kind, source_id, database, target_profile_id, account_id, organization, template_id)
        for kind in ("stock_gain", "stock_loss")
    ]


def _draft(kind, source_id, database, profile, account, organization, template):
    gain = kind == "stock_gain"
    form, label = OBJECTS[kind]
    code, slot, diff = ("PY", "kdCode", "FGainQty") if gain else ("PK", "kdCode2", "FLossQty")
    high, low = ("planQty", "invQty") if gain else ("invQty", "planQty")
    lines = "Model.FBillEntry[]."
    rows = []

    def add(path, expr, value_type="text"):
        rows.append(FieldMapping(path, expr, value_type, scope="detail" if path.startswith(lines) else "header"))

    def reference(path, value, category="enum"):
        key = form if category == "bill_type" else path
        pair = json.dumps([key, value], ensure_ascii=False, separators=(",", ":"))
        add(path, ExpressionNode("target_parameter", f"target.{category}:{pair}"))

    org = ExpressionNode("target_parameter", "target.organization:default")
    add("Model.FBillNo", parse_expression(f'拼接([IO.toNo], "-{code}")'))
    reference("Model.FBillTypeID.FNumber", "标准" + label, "bill_type")
    add("Model.FStockOrgId.FNumber", org)
    add("Model.FDate", parse_expression("日期([IO.cDate])"), "date")
    reference("Model.FSourceType", "第三方同步")
    if not gain:
        reference("Model.FBusinessType", "标准")
    reference("Model.FOwnerTypeIdHead", "业务组织")
    add("Model.FOwnerIdHead.FNumber", org)
    for key, field in (("FMaterialId", "IOD.mID"), ("FStockId", "IOD.whID"),
                       ("FUnitID", "UNITTABLE.UnitID"), ("FBaseUnitId", "UNITTABLE.BaseID")):
        add(lines + key + ".FNumber", ExpressionNode("field", field))
    add(lines + "FStockStatusId.FNumber", ExpressionNode("target_parameter", "jev:kingdee.stock_status_code"))
    for role, field in (("FOwner", "FOwnerid"), ("FKeeper", "FKeeperId")):
        reference(lines + role + "TypeId", "业务组织")
        add(lines + field + ".FNumber", org)
    add(lines + "FAcctQty", ExpressionNode("field", "IOD.invQty"), "decimal")
    add(lines + "FCountQty", ExpressionNode("field", "IOD.planQty"), "decimal")
    add(lines + diff, parse_expression(f"[IOD.{high}] - [IOD.{low}]"), "decimal")
    return IntegrationConfig(
        id=f"nx-{template}-{kind}", name="盘点单 · " + label[:-1], target_system="kingdee", target_type=kind,
        source_id=source_id, source_database=database, target_profile_id=profile, target_account=account,
        source_entities=[SourceEntity("table", "dbo", "IO", "IO", "RecordID", "LastEditTime"),
                         SourceEntity("table", "dbo", "IOD", "IOD", "IOID"),
                         SourceEntity("table", "dbo", "UNITTABLE", "", "UnitID")],
        joins=[SourceJoin("IO", "RecordID", "LEFT", "IOD", "RecordID"),
               SourceJoin("IOD", "UnitID", "LEFT", "UNITTABLE", "UnitID")],
        detail_entity="IOD", filters=[parse_expression(
            f'[IO.RTID] = {template} AND [IO.ReportStatus] >= 1 AND 去空格(空值取代([IO.dStatus], "")) <> "归档" '
            f'AND [IOD.{high}] > [IOD.{low}]')], mappings=rows, target_actions=["Save"],
        target_options={"trigger_selector": "record_id", "route_review": {"form_id": form},
                        "action_options": {"verify_base_data": True, "stock_fid_column": slot},
                        "business_parameters": {"source": {"business_field": "IO.RecordID"}, "target": {"form_id": form, "organization_code": str(organization)}}},
        remark=f"{label}按实盘与账存差额取正值。回填内码拟用 IO.{slot}，发布前确认 NX 回填及库存影响。",
    ).validate()
