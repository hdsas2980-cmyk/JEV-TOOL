"""Review-only task scaffolds. Unknown NX mappings are deliberately not invented."""
from __future__ import annotations

from jev_workspace.core.integrations.configuration import (
    IntegrationConfig,
    SourceEntity,
    SourceJoin,
)
from jev_workspace.core.integrations.expression import parse_expression
from jev_workspace.core.integrations.kingdee.inspection import OBJECTS

# Observed NX template/physical tables. The business choice still needs confirmation.
SOURCE_SPECS = {
    "material_group": ("WMMG", "mgID", None, None),
    "material": ("WMM", "mID", None, None),
    "purchase_order": ("MMPO", "poNo", "MMPOD", "采购订单"),
    "purchase_in_stock": ("IO", "toNo", "IOD", "采购入库"),
    "other_out_stock": ("IO", "toNo", "IOD", "其他出库"),
    "sales_order": ("SDSO", "soNo", "SDSOD", "销售订单"),
    "production_in_stock": ("IO", "toNo", "IOD", "生产入库"),
    "sales_out_stock": ("IO", "toNo", "IOD", "销售出库"),
}
DETAIL_KEYS = {"MMPOD": "POID", "IOD": "IOID", "SDSOD": "SOID"}


def review_drafts(*, source_id, database, target_profile_id, account_id, prefix="review"):
    """Return disabled drafts, never save or enable them. Confirmation gate persists in UI."""
    result = []
    for kind, (table, key, detail, template) in SOURCE_SPECS.items():
        form_id, label = OBJECTS[kind]
        issues = ["确认NX与目标系统匹配键/旧编码对照、组织和允许更新字段。",
                  "确认业务状态、日期范围、删除/停用策略与实际写入测试账套。",
                  "确认单位、物料组、客户、供应商、仓库和组织编码对应。"]
        if kind in {"other_out_stock", "sales_order", "production_in_stock", "sales_out_stock"}:
            issues.append("当前候选来源为空，确认正确来源表/业务模板；禁止以生产领料或手工入库代替。")
        if kind == "production_in_stock":
            issues.append("按简单生产入库明细核对生产车间、实收数量和仓库；不套用生产订单入库字段。")
        if kind == "material":
            issues.append("旧ceshi1的分组描述/中文单位不能直接作为目标编码，须先确认映射。")
        entities = [SourceEntity("table", "dbo", table, table, key, "LastEditTime")]
        joins = []
        if detail:
            entities.append(SourceEntity("table", "dbo", detail, detail, DETAIL_KEYS[detail]))
            joins.append(SourceJoin(table, key, "INNER", detail, key))
        config = IntegrationConfig(
            id=f"{prefix}-{kind}", name=label + "（待NX确认）", target_system="kingdee", target_type=kind,
            source_id=source_id, source_database=database, target_account=account_id,
            target_profile_id=target_profile_id, status="draft", enabled=False,
            source_entities=entities, joins=joins, detail_entity=detail or "",
            filters=[parse_expression(f'{table}.tmp == "{template}"')] if template else [],
            mappings=[], target_actions=["Save"] if kind == "material_group" else ["Save", "Submit", "Audit"],
            target_options={"pending_confirmations": issues},
            remark=f"实际目标系统对象：{form_id}。来源/关联/筛选仅为核查候选，NX字段映射待确认，不允许预检/启用。"
                   + "\n" + "\n".join(issues),
        )
        result.append(config.validate())
    return result
