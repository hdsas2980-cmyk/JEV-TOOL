"""Create an independent receipt draft from a released direct receipt. Never publish."""

from copy import deepcopy

from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.kingdee.entry_links import ENTITY, PARENT, PREFIX
from jev_workspace.core.integrations.preview import validate_target


def receipt_draft(original, *, rule_id, source_table):
    if (
        original["target_type"] != "purchase_in_stock"
        or not rule_id.strip()
        or not source_table.strip()
    ):
        raise ValueError("请指定普通采购入库任务和已核实的上游转换规则、分录表。")
    doc = deepcopy(original)
    doc.update(
        id="nx-181-purchase-in-stock-linked",
        name="采购入库 · 关联采购订单",
        version=1,
        status="draft",
        enabled=False,
        execution_mode="manual",
        schedule="",
        remark="按入库 RecordID 投递。每行 IOD.POID 关联订单分录，订单须已回填金蝶内码。无订单请使用普通入库任务。",
    )
    doc["target_options"] = {
        k: v
        for k, v in doc["target_options"].items()
        if k
        in (
            "business_parameters",
            "action_options",
            "shared_context",
            "route_review",
            "trigger_selector",
        )
    }
    for left, field, right in [("IOD", "POID", "MMPOD"), ("MMPOD", "RecordID", "MMPO")]:
        doc["source_entities"].append(
            {
                "kind": "table",
                "schema": "dbo",
                "name": right,
                "alias": "",
                "key": field,
                "version_column": "",
            }
        )
        doc["joins"].append(
            {
                "join_type": "LEFT",
                "left_entity": left,
                "left_field": field,
                "right_entity": right,
                "right_field": field,
            }
        )
    for key, value, kind in [
        ("FSRCBILLTYPEID", "PUR_PurchaseOrder", "text"),
        ("FSRCBillNo", "MMPO.poNo", "text"),
        ("FSRCRowId", "MMPOD.kdEntryID", "integer"),
        ("FPOOrderNo", "MMPO.poNo", "text"),
        ("FPOORDERENTRYID", "MMPOD.kdEntryID", "integer"),
        ("FRuleId", rule_id, "text"),
        ("FSTableName", source_table, "text"),
        ("FSBillId", "MMPO.kdCode", "integer"),
        ("FSId", "MMPOD.kdEntryID", "integer"),
    ]:
        path = (
            PREFIX + ENTITY + "_" + key
            if key in ("FRuleId", "FSTableName", "FSBillId", "FSId")
            else PARENT + "." + key
        )
        mode = (
            "constant"
            if key in ("FSRCBILLTYPEID", "FRuleId", "FSTableName")
            else "field"
        )
        doc["mappings"].append(
            {
                "target": path,
                "target_type": kind,
                "scope": "detail",
                "required": False,
                "use_target_default": False,
                "expression": {"kind": mode, "value": value},
            }
        )
    cfg = IntegrationConfig.from_dict(doc)
    validate_target(cfg, check_defaults=False)
    return cfg.to_dict()
