"""YP review drafts backed by SP_KD_SYNC and observed NX template metadata.

Produces disabled configurations only. No existing source, task or target is mutated.
Unknown references resolve to null (never a default code); write policy stays pending.
"""

from __future__ import annotations

from collections import defaultdict

from jev_workspace.core.integrations.business_parameters import (
    materialize_blueprint_parameters,
    default_business_parameters,
)
from jev_workspace.core.integrations.configuration import (
    ExpressionNode,
    FieldMapping,
    IntegrationConfig,
    SourceEntity,
    SourceJoin,
)
from jev_workspace.core.integrations.expression import parse_expression
from jev_workspace.core.integrations.kingdee.catalog import target_fields
from jev_workspace.core.integrations.kingdee.inspection import OBJECTS
from jev_workspace.core.integrations.kingdee.observed_defaults import (
    observed_default_mapping,
)

# Header RecordID is unique in YP. Detail RecordID is a parent FK, NOT a row key.
YP_SPECS = {
    "supplier": ("MMV", "venID", "", "", ""),
    "material_group": ("WMMG", "mgCode", "", "", ""),
    "material": ("WMM", "mID", "", "", ""),
    "purchase_order": ("MMPO", "poNo", "MMPOD", "POID", "采购订单"),
    "purchase_in_stock": ("IO", "toNo", "IOD", "IOID", "采购入库"),
    "purchase_return": ("IO", "toNo", "IOD", "IOID", "采购退货"),
    "other_out_stock": ("IO", "toNo", "IOD", "IOID", "其他出库"),
    "transfer": ("IO", "toNo", "DBIOD", "IOID", "厂内调拨单"),
    "stock_count": ("IO", "toNo", "IOD", "IOID", "盘点单"),
    "production_return": ("IO", "toNo", "IOD", "IOID", "生产退料"),
}
DETAIL_ENTITIES = {
    "purchase_order": "FPOOrderEntry",
    "purchase_in_stock": "FInStockEntry",
    "purchase_return": "FPURMRBENTRY",
    "other_out_stock": "FEntity",
    "transfer": "FBillEntry",
    "stock_count": "FBillEntry",
    "production_return": "FEntity",
}
SINGLE_UNIT_DOCUMENTS = {
    "purchase_order",
    "purchase_in_stock",
    "purchase_return",
    "other_out_stock",
    "production_return",
}


def unique_lookup(rows, name_key="FName", code_key="FNumber"):
    values = defaultdict(set)
    for row in rows:
        if row.get(name_key) not in (None, "") and row.get(code_key) not in (None, ""):
            values[str(row[name_key])].add(row[code_key])
    return {name: next(iter(codes)) for name, codes in values.items() if len(codes) == 1}


def lookup_expression(field, lookup):
    """Account-scoped exact-name/code lookup. No first-wins or identity fallback."""
    node = ExpressionNode("constant", None)
    for key, value in sorted(lookup.items(), reverse=True):
        node = ExpressionNode(
            "function",
            "条件取值",
            (
                ExpressionNode(
                    "comparison",
                    "eq",
                    (ExpressionNode("field", field), ExpressionNode("constant", key)),
                ),
                ExpressionNode("constant", value),
                node,
            ),
        )
    return node


def yp_review_drafts(
    *,
    source_id,
    target_profile_id,
    account_id,
    metadata,
    references,
    source_columns,
    prefix="yp-review",
    database="YP",
):
    """Fill proven direct fields; all drafts retain explicit confirmation gates.

    `metadata` and `references` MUST come from the bound account. This factory is
    not a migration or dispatcher. Target/source provenance must be checked by
    the caller before persistence.
    """
    result = []
    if len({key.casefold() for key in metadata}) != len(metadata):
        raise ValueError("目标元数据目录存在大小写冲突。")
    metadata = {key.casefold(): value for key, value in metadata.items()}
    # Resolve both exact names and exact codes in one pass. Any cross-name/code
    # ambiguity fails closed instead of being overwritten by an identity alias.
    aliases = []
    for row in references.get("units", []):
        aliases.extend([row, {"FName": row["FNumber"], "FNumber": row["FNumber"]}])
    unique_lookup(aliases)
    for kind, (table, business_key, detail, detail_key, template) in YP_SPECS.items():
        form, label = OBJECTS[kind]
        catalog_kind = kind
        # Restored YP data is now routed to STK_Miscellaneous. Keep the old
        # PRD_ReturnMtrl fixture readable, but build new account-bound tasks
        # against the actual miscellaneous-receipt field catalog.
        if kind == "production_return" and form.casefold() not in metadata and "stk_miscellaneous" in metadata:
            form, label, catalog_kind = "STK_Miscellaneous", "生产退料（其他入库）", "production_return_misc"
        info = metadata[form.casefold()]
        if info["Id"].casefold() != form.casefold():
            raise ValueError("目标元数据与任务对象不一致。")
        columns = {name: set(fields) for name, fields in source_columns.items()}

        def require(name, field, columns=columns):
            if field not in columns.get(name, set()):
                raise ValueError(f"已核验来源字段缺失：{name}.{field}")

        require(table, "RecordID")
        require(table, business_key)
        entities = [SourceEntity("table", "dbo", table, table, "RecordID")]
        joins = []
        if detail:
            require(detail, detail_key)
            require(detail, "RecordID")
            entities.append(SourceEntity("table", "dbo", detail, detail, detail_key))
            # LEFT retains incomplete headers; validators must reject empty lines.
            joins.append(SourceJoin(table, "RecordID", "LEFT", detail, "RecordID"))
        if kind in SINGLE_UNIT_DOCUMENTS:
            require("WMM", "mID")
            require("WMM", "UnitID")
            entities.append(SourceEntity("table", "dbo", "WMM", "materials", "RecordID"))
            joins.append(SourceJoin(detail, "mID", "LEFT", "materials", "mID"))
        if kind == "material":
            for key in ("mgID", "mgCode"):
                require("WMMG", key)
            require("WMM", "mgID")
            entities.append(SourceEntity("table", "dbo", "WMMG", "groups", "mgID"))
            joins.append(SourceJoin("WMM", "mgID", "LEFT", "groups", "mgID"))
        catalog = {f.path.casefold(): f for f in target_fields("kingdee", catalog_kind)}
        def target_available(path, metadata=info):
            parts = path.removeprefix("Model.").split(".")
            field_key = parts[0].removesuffix("[]")
            entry_key = field_key if parts[0].endswith("[]") else None
            if entry_key:
                field_key = parts[1]
            return any(
                f.get("Key", "").casefold() == field_key.casefold()
                for entry in metadata["Entrys"]
                if (entry_key is None and entry.get("EntityType") == "HeadEntity")
                or (entry_key is not None and entry.get("Key", "").casefold() == entry_key.casefold())
                for f in entry.get("Fields", [])
            )
        mappings = {}

        def add(path, expression, catalog=catalog, mappings=mappings):
            field = catalog[path.casefold()]
            mappings[field.path] = FieldMapping(
                field.path, expression, field.value_type, field.required, field.scope
            )

        def field(path, source_field, source_table=None, table=table, catalog=catalog):
            owner = source_table or table
            physical = "WMMG" if owner == "groups" else owner
            require(physical, source_field)
            expression = ExpressionNode("field", f"{owner}.{source_field}")
            if catalog[path.casefold()].value_type == "date":
                expression = ExpressionNode("function", "日期", (expression,))
            add(path, expression)

        issues = [
            "确认hf-yp账套与SP_KD_SYNC源库/备份时点、账号组织可见范围；来源有目标未查到的记录，禁止直接判为新增。",
            "确认已有单据按组织+业务编码匹配；已审核单据禁止覆盖，未审核差异只生成更新建议，不自动回写。",
            "确认供应商、物料、单位、仓库和组织编码；名称相同仅为候选，不代表业务等价。",
            "确认来源单据状态、完整分录及来源版本/摘要；LastEditTime大量为空，不可单独用作并发版本。",
            "真实写入未授权；Save权限、业务必填及回写闭环尚未验证。",
        ]
        if kind in {"supplier", "material", "material_group"}:
            if kind == "supplier":
                field("Model.FNumber", "venID")
                field("Model.FName", "venName")
            elif kind == "material_group":
                field("FNumber", "mgCode")
                field("FName", "mgDesc")
                issues.append(
                    "分组编码使用mgCode保留点号，不用去点号的mgID；当前分组内码存WMMG.kdCode，"
                    "上级分组内码存WMMG.kdCode2并映射FParentId，不能用当前kdCode代替上级。"
                    "先确认新来源字段、类型及父级映射；新字段缺失时不得回退旧kgCode/pkdCode。"
                )
            else:
                field("Model.FNumber", "mID")
                field("Model.FName", "mName")
                field("Model.FSpecification", "mSpec")
                field("Model.FMaterialGroup.FNumber", "mgCode", "groups")
                require("WMM", "UnitID")
                add("Model.SubHeadEntity.FBaseUnitId.FNumber", ExpressionNode("field", "WMM.UnitID"))
                issues.append(
                    "物料属性/存货类别按目标目录枚举核对；单位统一使用 WMM.UnitID 目标编码。"
                )
        else:
            field("Model.FBillNo", business_key)
            field("Model.FDate", "cDate")
            entity = DETAIL_ENTITIES[kind]
            base = f"Model.{entity}[]."
            field(base + "FMaterialId.FNumber", "mID", detail)
            unit_source = "materials.UnitID" if kind in SINGLE_UNIT_DOCUMENTS else f"{detail}.mUn"
            if kind not in SINGLE_UNIT_DOCUMENTS:
                require(detail, "mUn")
            add(base + "FUnitId.FNumber", ExpressionNode("field", unit_source))
            qty_target, qty_source = {
                "purchase_order": ("FQty", "Qty"),
                "purchase_in_stock": ("FRealQty", "iQty"),
                "purchase_return": ("FRMREALQTY", "oQty"),
                "other_out_stock": ("FQty", "oQty"),
                "transfer": ("FQty", "oQty"),
                "stock_count": ("FCountQty", "planQty"),
                "production_return": ("FQty", "iQty"),
            }[kind]
            field(base + qty_target, qty_source, detail)
            if kind == "production_return" and catalog_kind == "production_return_misc":
                # RTID=223 is stored as a standard miscellaneous receipt.
                # These are the actual STK_Miscellaneous enum/organization
                # fields, not the old SP_ReturnMtrl production fields.
                require(table, "org")
                field("Model.FStockOrgId.FNumber", "org")
                add("Model.FOwnerTypeIdHead", ExpressionNode("constant", "BD_OwnerOrg"))
                add("Model.FStockDirect", ExpressionNode("constant", "IN"))
                add(base + "FOwnerTypeId", ExpressionNode("constant", "BD_OwnerOrg"))
                field(base + "FOwnerId.FNumber", "org")
                add(base + "FKeeperTypeId", ExpressionNode("constant", "BD_KeeperOrg"))
                field(base + "FKeeperId.FNumber", "org")
            if kind in {"purchase_order", "purchase_in_stock", "purchase_return"}:
                field("Model.FSupplierId.FNumber", "venID")
            if kind == "purchase_order":
                # NX now persists the logged-in user's UUID/employee number in
                # MMPO.creNumber; this is the Kingdee buyer code sent as FNumber.
                if "creNumber" in columns.get(table, set()) and target_available("Model.FPurchaserId.FNumber"):
                    add("Model.FPurchaserId.FNumber", ExpressionNode("field", f"{table}.creNumber"))
                else:
                    issues.append("来源尚未提供MMPO.creNumber；采购员映射保持缺失，禁止猜测或按姓名回退。")
            if kind == "other_out_stock":
                # IO.wcID is the confirmed Kingdee department code (for example
                # BM000002), not a work-centre id or a Kingdee internal id.
                if "wcID" in columns.get(table, set()) and target_available("Model.FDeptId.FNumber"):
                    field("Model.FDeptId.FNumber", "wcID")
                else:
                    issues.append("来源尚未提供IO.wcID；其他出库部门映射保持缺失，禁止默认BM000002。")
            if kind == "production_return" and catalog_kind == "production_return_misc":
                if "wcID" in columns.get(table, set()) and target_available("Model.FDEPTID.FNumber"):
                    field("Model.FDEPTID.FNumber", "wcID")
                else:
                    issues.append("来源尚未提供IO.wcID；生产退料部门映射保持缺失，禁止默认部门。")
            if kind in {"purchase_order", "purchase_in_stock"}:
                field(base + "FPrice", "mPrice" if kind == "purchase_order" else "price", detail)
                field(base + "FTaxPrice", "taxPrice", detail)
                require(detail, "taxRate")
                # Target-side Kingdee rate is a fraction; source taxRate is
                # percentage points and is therefore divided by 100.
                add(
                    base + "FEntryTaxRate",
                    ExpressionNode(
                        "function",
                        "div",
                        (
                            ExpressionNode("field", f"{detail}.taxRate"),
                            ExpressionNode("constant", 100),
                        ),
                    ),
                )
                issues.append(
                    "采购税率按来源字段 / 100 写入目标；金额由目标系统计算，不把汇总金额重复写成单价。计价/库存单位换算待确认。"
                )
            if kind == "transfer":
                field(base + "FSrcStockId.FNumber", "whID", detail)
                field(base + "FDestStockId.FNumber", "whID2", detail)
                issues.append(
                    "调拨仅取DBIOD作为主分录；IOD是出入库展开候选，禁止两张明细并联产生乘积。确认组织内直接调拨及仓位/批次。"
                )
            elif kind != "purchase_order":
                field(base + "FStockId.FNumber", "whID", detail)
            if kind == "stock_count":
                field(base + "FAcctQty", "invQty", detail)
                issues.append(
                    "盘点：planQty=实盘、invQty=账存；确认目标是盘点作业而非盘盈盘亏单，来源/盘点方案和库存调整流程不得猜测。"
                )
            if kind == "production_return":
                issues.append(
                    "RTID=223固定映射目标系统其他入库QTRKD01_SYS；不使用SP_ReturnMtrl简单生产退料字段。"
                )
            if kind not in {"purchase_order", "purchase_in_stock"}:
                issues.append(
                    "NX模板存在但当前无业务样本；行键、数量正负及状态规则须以真实单据验证。"
                )
        default = observed_default_mapping(kind, info, references.get("bill_types", []), catalog_kind=catalog_kind)
        if default:
            mappings[default.target] = default
        # Plain enum defaults are observed metadata values, not guessed reference IDs.
        for entity in info["Entrys"]:
            for f in entity["Fields"]:
                if f.get("LookUpObjectFormId") or f.get("DefValue") in (None, ""):
                    continue
                suffix = (
                    ""
                    if entity["EntityType"] == "HeadEntity"
                    else entity["Key"] + ("[]." if entity["EntityType"] == "EntryEntity" else ".")
                )
                path = ("Model." + suffix + f["Key"]).casefold()
                if (
                    path in catalog
                    and catalog[path].path not in mappings
                    and catalog[path].value_type == "text"
                ):
                    add(catalog[path].path, ExpressionNode("constant", str(f["DefValue"])))
        missing = [f.path for f in catalog.values() if f.required and f.path not in mappings]
        if missing:
            issues.append("尚缺必填映射（不得猜测默认值）：" + "、".join(missing))
        config = IntegrationConfig(
            id=f"{prefix}-{kind}",
            name=label + "（YP待确认）",
            target_system="kingdee",
            target_type=kind,
            source_id=source_id,
            source_database=database,
            target_account=account_id,
            target_profile_id=target_profile_id,
            source_entities=entities,
            joins=joins,
            detail_entity=detail,
            filters=[parse_expression(f'{table}.tmp == "{template}"')] if template else [],
            mappings=list(mappings.values()),
            enabled=False,
            status="draft",
            target_actions=["Save"] if kind == "material_group" else ["Save", "Submit", "Audit"],
            target_options={
                "trigger_selector": "record_id" if kind in {"supplier", "material_group", "material"} else "business_no",
                "pending_confirmations": issues,
                "yp_review": {
                    "source_record_id": f"{table}.RecordID",
                    "form_id": form,
                    "primary_detail": detail,
                    "scope": "preview_configuration_only",
                    "missing_required_mappings": missing,
                    "target_written": False,
                    "provenance": "SP_KD_SYNC + YP schema/template fields + target QueryBusinessInfo; 2026-10-31",
                },
            },
            remark="\n".join(issues),
        ).validate()
        # Persist the same task-owned values the runtime will consume.  The
        # editor can change them later; this only supplies safe account-scoped
        # defaults for a newly generated draft.
        params = default_business_parameters(config)
        params["source"]["business_field"] = f"{table}.{business_key}"
        # A generated draft must not invent a field that the caller's metadata
        # snapshot did not contain.  Live YP metadata has these fields; older
        # fixtures remain useful for drift tests and stay explicitly pending.
        if "creNumber" not in columns.get(table, set()) or not target_available("Model.FPurchaserId.FNumber"):
            params["mapping"]["buyer_source_field"] = ""
        if "wcID" not in columns.get(table, set()) or not (
            target_available("Model.FDeptId.FNumber") if kind == "other_out_stock"
            else target_available("Model.FDEPTID.FNumber") if kind == "production_return" else True
        ):
            params["mapping"]["department_source_field"] = ""
        config.target_options["business_parameters"] = params
        config = materialize_blueprint_parameters(config)
        result.append(config)
    return result
