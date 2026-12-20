"""Stage the independent NX return → receipt draft; never enable it here."""

from copy import deepcopy

from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.kingdee.entry_links import (
    RETURN_ENTITY,
    RETURN_PARENT,
    RETURN_PREFIX,
)
from jev_workspace.core.integrations.preview import validate_target


def return_draft(original, *, rule_id, source_table):
    if (
        original["target_type"] != "purchase_return"
        or not rule_id.strip()
        or source_table.upper() != "T_STK_INSTOCKENTRY"
    ):
        raise ValueError("请选择普通退货任务、已核实的采购入库转换规则及来源分录表。")
    doc = deepcopy(original)
    doc.update(
        id="nx-160-purchase-return-linked",
        name="采购退货 · 关联采购入库",
        version=1,
        status="draft",
        enabled=False,
        execution_mode="manual",
        schedule="",
        remark="按退货 RecordID 投递。每行 IOD.SourceID 取原采购入库明细 IOD.IOID，原入库已回填 kdCode、kdEntryID 并由 POID 关联订单行。仅有入库号不能定位分录。",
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
    for left, field, table, alias, key in [
        ("IOD", "SourceID", "IOD", "ReceiptLine", "IOID"),
        ("ReceiptLine", "RecordID", "IO", "ReceiptHead", "RecordID"),
        ("ReceiptLine", "POID", "MMPOD", "MMPOD", "POID"),
        ("MMPOD", "RecordID", "MMPO", "MMPO", "RecordID"),
    ]:
        doc["source_entities"].append(
            dict(
                kind="table",
                schema="dbo",
                name=table,
                alias=alias,
                key=key,
                version_column="",
            )
        )
        doc["joins"].append(
            dict(
                join_type="LEFT",
                left_entity=left,
                left_field=field,
                right_entity=alias,
                right_field=key,
            )
        )
    from jev_workspace.core.integrations.expression import parse_expression

    for suffix, mode, value, kind in [
        ("FSRCBillTypeId", "constant", "STK_InStock", "text"),
        ("FSRCBillNo", "field", "ReceiptHead.toNo", "text"),
        ("FORDERNO", "field", "MMPO.poNo", "text"),
        ("FPOORDERENTRYID", "field", "MMPOD.kdEntryID", "integer"),
        ("FRuleId", "constant", rule_id, "text"),
        ("FSTableName", "constant", source_table, "text"),
        (
            "FSBillId",
            "expression",
            "如果([ReceiptHead.RTID] = 181, [ReceiptHead.kdCode], 0)",
            "integer",
        ),
        ("FSId", "field", "ReceiptLine.kdEntryID", "integer"),
    ]:
        path = (
            RETURN_PARENT + "." + suffix
            if suffix in ("FSRCBillTypeId", "FSRCBillNo", "FORDERNO", "FPOORDERENTRYID")
            else RETURN_PREFIX + RETURN_ENTITY + "_" + suffix
        )
        expression = (
            parse_expression(value).to_dict()
            if mode == "expression"
            else dict(kind=mode, value=value)
        )
        doc["mappings"].append(
            dict(
                target=path,
                target_type=kind,
                scope="detail",
                required=False,
                use_target_default=False,
                expression=expression,
            )
        )
    cfg = IntegrationConfig.from_dict(doc)
    validate_target(cfg, check_defaults=False)
    return cfg.to_dict()
