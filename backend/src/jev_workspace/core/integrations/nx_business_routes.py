"""User-confirmed NX template IDs and conservative restored-account route review.

Do not infer a production route from a template display name or an enabled module.
The old PRD return draft is retained as disabled history, not silently rebound.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

from jev_workspace.core.integrations.business_parameters import (
    materialize_blueprint_parameters,
    default_business_parameters,
)
from jev_workspace.core.integrations.configuration import (
    ExpressionNode,
    FieldMapping,
    IntegrationConfig,
)

PAUSED_KINDS = frozenset({"transfer", "stock_count"})
PRODUCTION_CANDIDATES = {
    "other_out_stock": (
        {
            "form_id": "STK_MisDelivery",
            "bill_type_field": "FBillTypeID",
            "bill_type": "QTCKD01_SYS",
            "label": "标准其他出库单",
            "quantity_field": "FQty",
            "role": "recommended_pending_confirmation",
        },
        {
            "form_id": "SP_PickMtrl",
            "bill_type_field": "FBillType",
            "bill_type": "JDSCLL01_SYS",
            "label": "简单生产领料",
            "quantity_field": "FActualQty",
            "role": "alternative",
        },
    ),
    "production_return": (
        {
            "form_id": "STK_Miscellaneous",
            "bill_type_field": "FBillTypeID",
            "bill_type": "QTRKD01_SYS",
            "label": "标准其他入库单",
            "quantity_field": "FQty",
            "role": "candidate",
        },
        {
            "form_id": "SP_ReturnMtrl",
            "bill_type_field": "FBillType",
            "bill_type": "JDSCTL01_SYS",
            "label": "简单生产退料",
            "quantity_field": "FQty",
            "role": "candidate",
        },
    ),
}


def validate_route_review(value):
    """Independent fail-closed gate, even if generic pending text is removed."""
    if value is None:
        return
    if not isinstance(value, dict) or value.get("state") != "object_confirmed":
        raise ValueError("业务路径尚未确认、已排除或已暂停；禁止预检和启用。")


def refine_restored_drafts(configs, units):
    """Return revised copies only. Caller must restrict this to isolated review IDs."""
    # `units` remains in the signature for callers that pass a previously
    # loaded UNITTABLE snapshot, but the revised contract deliberately does not
    # translate names through a condition lookup.  NX mUn is the code sent to
    # Kingdee and is therefore independent of the snapshot contents.
    revised = []
    for original in configs:
        config = IntegrationConfig.from_dict(deepcopy(original.to_dict()))
        kind = config.target_type
        config.enabled = False
        pending = config.target_options.setdefault("pending_confirmations", [])
        if kind in PAUSED_KINDS:
            config.status = "disabled"
            config.target_options["route_review"] = {
                "state": "paused_by_user",
                "target_probe_allowed": False,
            }
            pending.append("用户已暂停调拨/盘点确认：不继续映射、目标探测或写入测试。")
            # Keep original mappings and filters untouched while paused.
            config.remark = "\n".join(pending)
            revised.append(config.validate())
            continue
        config.status = "draft"
        pending = [p for p in pending if not p.startswith("确认hf-yp账套与SP_KD_SYNC")]
        config.target_options["pending_confirmations"] = pending
        pending.append(
            "hf-yp与YP已按用户说明恢复；编码存在性已复核，仍需按单据完整内容及单位编码核对，不能因数量一致自动写入。"
        )
        pending.append("最新单位目录存在同名不同编码（米、本）；不可复用旧快照的单一名称映射。")
        config.target_options["route_review"] = {
            "state": "object_confirmed",
            "target_written": False,
        }
        # Source template numbers and ReportStatus are task-owned filter
        # expressions. Preserve the saved filter verbatim; never inject an
        # RTID/ReportStatus value from target-object classification.
        if kind == "purchase_return":
            config.target_options["route_review"].update(form_id="PUR_MRB", bill_type="TLD01_SYS")
            pending.append(
                "目标已实读采购标准退料单TLD01_SYS，部分分录来源为STK_InStock；须确认退货关联/转换策略后再启用。"
            )
        if kind == "other_out_stock":
            config.target_options["route_review"].update(
                state="selection_required", candidates=deepcopy(PRODUCTION_CANDIDATES[kind])
            )
            pending.append(
                "同一NX模板只能选择一条目标业务路径；其他出入库与简单生产不可同时发送，不自动二选一。"
            )
        if kind == "other_out_stock":
            config.name = "领料（RTID106，其他出库候选待确认）"
        if kind == "production_return":
            # Migrate the old SP_ReturnMtrl-shaped review payload to the actual
            # STK_Miscellaneous schema while keeping the source task kind/RTID.
            migrated = {}
            rename = {"model.fbilltype.fnumber": "Model.FBillTypeID.FNumber"}
            deprecated = {"model.fprdorgid.fnumber", "model.fentity[].freturntype",
                          "model.fentity[].fsrcbilltype", "model.fentity[].fbaseunitid.fnumber",
                          "model.fentity[].fparentownertypeid", "model.fentity[].fparentownerid.fnumber",
                          "model.fentity[].fprice"}
            for mapping in config.mappings:
                key = mapping.target.casefold()
                if key in deprecated:
                    continue
                target = rename.get(key, mapping.target)
                migrated[target] = replace(mapping, target=target)
            for target, expression, scope in (
                ("Model.FStockOrgId.FNumber", ExpressionNode("field", "IO.org"), "header"),
                ("Model.FBillTypeID.FNumber", ExpressionNode("constant", "QTRKD01_SYS"), "header"),
                ("Model.FOwnerTypeIdHead", ExpressionNode("constant", "BD_OwnerOrg"), "header"),
                ("Model.FStockDirect", ExpressionNode("constant", "IN"), "header"),
                ("Model.FEntity[].FOwnerTypeId", ExpressionNode("constant", "BD_OwnerOrg"), "detail"),
                ("Model.FEntity[].FOwnerId.FNumber", ExpressionNode("field", "IO.org"), "detail"),
                ("Model.FEntity[].FKeeperTypeId", ExpressionNode("constant", "BD_KeeperOrg"), "detail"),
                ("Model.FEntity[].FKeeperId.FNumber", ExpressionNode("field", "IO.org"), "detail"),
            ):
                mapped = FieldMapping(target, expression, "text", True, scope)
                if target == "Model.FBillTypeID.FNumber":
                    # A migrated PRD/SP bill type must not survive setdefault when
                    # the user explicitly chose the miscellaneous-receipt route.
                    migrated[target] = mapped
                else:
                    migrated.setdefault(target, mapped)
            config.mappings = list(migrated.values())
            config.target_actions = ["Save", "Submit"]
            # User-confirmed route: RTID=223 is the Kingdee standard miscellaneous
            # receipt, never SP_ReturnMtrl/simple production. Keep the task disabled
            # until the independent unit/mapping gates are resolved.
            config.status = "disabled"
            config.name = "生产退料（RTID223，其他入库，待单位确认）"
            config.target_options["route_review"].update(
                state="object_confirmed", form_id="STK_Miscellaneous",
                bill_type="QTRKD01_SYS", excluded_form_id="PRD_ReturnMtrl",
                historical_excluded_form_id="SP_ReturnMtrl",
                candidates=deepcopy(PRODUCTION_CANDIDATES["production_return"]),
            )
            pending = [p for p in pending if "同一NX模板只能选择一条目标业务路径" not in p]
            pending.append("生产退料已确认走目标系统其他入库QTRKD01_SYS；禁止走简单生产退料SP_ReturnMtrl。")
        if kind == "material":
            unit_source = "WMM.mUn"
        elif config.detail_entity:
            unit_source = config.detail_entity + ".mUn"
        else:
            unit_source = None
        if unit_source:
            unit_expression = ExpressionNode("field", unit_source)
            config.mappings = [
                replace(m, expression=unit_expression, required=True)
                if m.target.lower().endswith((".funitid.fnumber", ".fbaseunitid.fnumber", ".fstoreunitid.fnumber"))
                else m
                for m in config.mappings
            ]
        config.target_options["pending_confirmations"] = pending
        config.remark = "\n".join(pending)
        # Keep route constants and confirmed NX fields in the task-owned
        # parameter block so the editor, preview and dispatcher share one value.
        config.target_options["business_parameters"] = default_business_parameters(config)
        revised.append(materialize_blueprint_parameters(config))
    return revised
