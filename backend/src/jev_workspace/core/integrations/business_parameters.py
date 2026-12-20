"""Task-owned business parameters for NX -> Kingdee integrations.

The adapter keeps protocol and safety invariants in code, but values that vary
between deployments belong to the saved task.  This module is the single
normalisation point used by the editor, preview and dispatch paths.  It is
intentionally conservative: changing a value changes the task payload; it
never weakens the trigger guard or enables a task with unresolved review items.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from typing import Any

from jev_workspace.core.integrations.configuration import (
    ExpressionNode,
    FieldMapping,
    IntegrationConfig,
)
from jev_workspace.core.integrations.kingdee.catalog import (
    effective_target_type,
    target_fields,
)
from jev_workspace.core.integrations.kingdee.inspection import (
    OBJECTS,
    OBSERVED_TASK_FORMS,
)

_FORM_DEFAULTS = {
    **OBSERVED_TASK_FORMS,
    "department": OBJECTS["department"][0],
    "stock_gain": OBJECTS["stock_gain"][0],
    "stock_loss": OBJECTS["stock_loss"][0],
    "warehouse": "BD_STOCK", "unit_group": "BD_UNITGROUP", "unit": "BD_UNIT",
    "supplier": "BD_SUPPLIER", "material_group": "BD_MATERIAL", "material": "BD_MATERIAL",
    "purchase_order": "PUR_PurchaseOrder", "purchase_in_stock": "STK_InStock",
    "purchase_return": "PUR_MRB", "other_out_stock": "STK_MisDelivery",
    "sales_order": "SAL_SaleOrder", "production_in_stock": OBJECTS["production_in_stock"][0],
    "sales_out_stock": OBJECTS["sales_out_stock"][0], "production_return": "STK_Miscellaneous",
}
_BILL_TYPE_DEFAULTS = {"purchase_return": "TLD01_SYS", "other_out_stock": "QTCKD01_SYS",
                       "production_return": "QTRKD01_SYS"}
_QUANTITY_SOURCE_DEFAULTS = {
    "purchase_order": "Qty", "purchase_in_stock": "iQty", "purchase_return": "oQty",
    "other_out_stock": "oQty", "transfer": "oQty", "stock_count": "planQty",
    "production_return": "iQty",
}

# The UI uses these rows to render a dense, searchable basic-information panel.
# `security` rows are deliberately not editable: they are invariants, not tenant
# business settings.
COMMON_PARAMETER_SPECS = (
    ("source.business_field", "来源主表业务编号字段", "text", True),
    ("target.form_id", "目标 FormId", "text", True),
    ("target.bill_type", "目标单据类型标识", "text", True),
    ("target.organization_code", "任务组织编码（目标组织 FNumber）", "text", True),
    ("mapping.organization_source_field", "库存组织来源字段", "field", True),
    ("mapping.quantity_source_field", "明细数量来源字段", "field", True),
    ("mapping.buyer_source_field", "采购员来源字段", "field", True),
    ("mapping.department_source_field", "部门编码来源字段", "field", True),
    ("mapping.owner_type", "货主类型", "enum", True),
    ("mapping.owner_code", "货主编码", "text", True),
    ("mapping.keeper_type", "保管者类型", "enum", True),
    ("mapping.keeper_code", "保管者编码", "text", True),
    ("mapping.stock_status_code", "库存状态编码", "text", True),
    ("mapping.business_type", "业务类型", "text", True),
    ("mapping.settle_currency_code", "结算币别编码", "text", True),
    ("mapping.stock_direction", "库存方向", "enum", True),
)


def _root(config: IntegrationConfig) -> str:
    entity = config.source_entities[0] if config.source_entities else None
    return (entity.alias or entity.name) if entity else ""


def default_business_parameters(config: IntegrationConfig) -> dict[str, dict[str, Any]]:
    root = _root(config)
    route = config.target_options.get("route_review", {}) if isinstance(config.target_options, dict) else {}
    if not isinstance(route, dict): route = {}
    saved = config.target_options.get("business_parameters", {}) if isinstance(config.target_options, dict) else {}
    if not isinstance(saved, dict):
        saved = {}
    saved_source = saved.get("source") if isinstance(saved.get("source"), dict) else {}
    kind = config.target_type
    detail = config.detail_entity or (config.source_entities[-1].alias or config.source_entities[-1].name
                                       if len(config.source_entities) > 1 else root)
    organization_code = ""
    for item in config.mappings:
        path = item.target.casefold()
        if path.endswith(("fuseorgid.fnumber", "fcreateorgid.fnumber", "fpurchaseorgid.fnumber",
                          "fstockorgid.fnumber", "frequireorgid.fnumber", "fentrysettleorgid.fnumber", "fsettleorgid.fnumber"))                 and not item.use_target_default and item.expression.kind == "constant" and item.expression.value not in (None, ""):
            organization_code = str(item.expression.value)
            break
    params: dict[str, dict[str, Any]] = {
        "source": {
            "business_field": str(saved_source.get("business_field") or ""),
        },
        "target": {
            "form_id": str(route.get("form_id") or _FORM_DEFAULTS.get(kind, "")),
            "bill_type": str(route.get("bill_type") or _BILL_TYPE_DEFAULTS.get(kind, "")),
            "organization_code": organization_code,
        },
        "mapping": {
            "organization_source_field": f"{root}.org" if kind not in {"department", "supplier", "material_group", *OBSERVED_TASK_FORMS} else "",
            "quantity_source_field": f"{detail}.{_QUANTITY_SOURCE_DEFAULTS[kind]}" if kind in _QUANTITY_SOURCE_DEFAULTS else "",
            "buyer_source_field": "MMPO.creNumber" if kind == "purchase_order" else "",
            "department_source_field": "IO.wcID" if kind in {"other_out_stock", "production_return"} else "",
            "owner_type": "BD_OwnerOrg",
            "owner_code": "",
            "keeper_type": "BD_KeeperOrg",
            "keeper_code": "",
            "stock_status_code": "KCZT01_SYS",
            "business_type": "",
            "settle_currency_code": "PRE001",
            "stock_direction": "IN" if kind == "production_return" else "OUT" if kind == "other_out_stock" else "",
        },
    }
    for group, values in saved.items():
        if isinstance(values, dict) and group in params:
            params[group].update({key: value for key, value in values.items() if key in params[group]})
    return params


def flatten_business_parameters(config: IntegrationConfig) -> list[dict[str, Any]]:
    params = default_business_parameters(config)
    return [{"key": f"{group}.{key}", "value": value, "type": next(
        (kind for path, _label, kind, _editable in COMMON_PARAMETER_SPECS if path == f"{group}.{key}"), "text"
    )} for group, values in params.items() for key, value in values.items()]


def _set_mapping(mappings: dict[str, FieldMapping], target: str, expression: ExpressionNode) -> None:
    old = mappings.get(target)
    if old is not None:
        mappings[target] = replace(old, expression=expression)


def _replace_tax_rate_expression(node: ExpressionNode, multiplier: Any) -> ExpressionNode:
    """Normalize legacy percentage input without exposing a global multiplier.

    New/default tasks receive source percentage points and send the target-side
    rate as source / 100. A non-default multiplier is retained only for old
    explicitly customized configurations so existing saved tasks remain readable
    until they are migrated in the editor.
    """
    args = tuple(_replace_tax_rate_expression(arg, multiplier) for arg in node.args)
    if multiplier == 100:
        if node.kind == "function" and node.value == "div" and len(args) == 2:
            # The revised contract already uses source / 100. Do not divide
            # constants, fields, or an already-normalized expression twice.
            denominator = args[1]
            if denominator.kind == "constant" and str(denominator.value) == "100":
                return ExpressionNode("function", "div", (args[0], ExpressionNode("constant", 100)))
            return ExpressionNode("function", "div", args)
        if node.kind == "function" and node.value == "mul" and len(args) == 2:
            return ExpressionNode("function", "div", (args[0], ExpressionNode("constant", 100)))
        return ExpressionNode(node.kind, node.value, args)
    if node.kind == "function" and node.value == "mul" and len(args) == 2:
        return ExpressionNode(node.kind, node.value, (args[0], ExpressionNode("constant", multiplier)))
    return ExpressionNode(node.kind, node.value, args)

def _replace_mul_constant(node: ExpressionNode, multiplier: Any) -> ExpressionNode:
    args = tuple(_replace_mul_constant(arg, multiplier) for arg in node.args)
    if node.kind == "function" and node.value == "mul" and len(args) == 2:
        return ExpressionNode(node.kind, node.value, (args[0], ExpressionNode("constant", multiplier)))
    return ExpressionNode(node.kind, node.value, args)


def apply_business_parameters(config: IntegrationConfig, *, field_catalog: dict | None = None) -> IntegrationConfig:
    """Runtime uses exactly the saved mappings, never a second business contract.

    The catalog validates target-owned fields; it cannot authorize changing a
    user's expression, dropping a mapped path or inventing a source alias.
    Convenience parameters must be materialized visibly in a draft before
    publication. Returning an independent copy also prevents preview mutation.
    """
    return IntegrationConfig.from_dict(deepcopy(config.to_dict()))


def materialize_blueprint_parameters(config: IntegrationConfig, *, field_catalog: dict | None = None) -> IntegrationConfig:
    """Author a NEW offline blueprint before its first save, never a runtime task.

    Historical NX template choices become explicit stored expressions here.
    Existing tasks must be edited through their draft, not run through this
    template generator. No execution/preview/publication caller uses it.
    """
    # Existing generic configurations may not yet have opted into this task
    # parameter block.  Preserve their hand-authored mappings exactly; newly
    # generated NX tasks and the editor always persist the block explicitly.
    saved = config.target_options.get("business_parameters") if isinstance(config.target_options, dict) else None
    if not isinstance(saved, dict):
        return config
    result = IntegrationConfig.from_dict(deepcopy(config.to_dict()))
    params = default_business_parameters(result)
    result.target_options["business_parameters"] = deepcopy(params)
    target = params["target"]
    mapping = params["mapping"]
    root = _root(result)
    # A route review is an explicit safety gate.  Do not create one for generic
    # adapter fixtures or old non-NX tasks merely because defaults exist; route
    # tasks create it in the review/refinement step and then share these values.
    route = result.target_options.get("route_review")
    route_is_configured = isinstance(route, dict)
    if route_is_configured:
        if target.get("form_id"):
            route["form_id"] = str(target["form_id"])
        if target.get("bill_type"):
            route["bill_type"] = str(target["bill_type"])

    from types import SimpleNamespace
    # Runtime callers pass a freshly acquired target catalog. The historical
    # templates remain hints for offline blueprint generation only, never a
    # runtime field whitelist or authority for a bound task.
    available_fields = (
        [SimpleNamespace(path=f["path"], value_type=f.get("value_type") or "text",
                         scope=f.get("scope", "header"), required=bool(f.get("required")))
         for f in field_catalog.get("fields", []) if f.get("path") and f.get("mapping_supported") is not False]
        if field_catalog is not None else list(target_fields(result.target_system,
            effective_target_type(result.target_type, result.target_options)))
    )
    mappings = {item.target: item for item in result.mappings}
    # QueryBusinessInfo exposes PUR_MRB as FSupplierID, but the deployed
    # DynamicForm model accepts the camel-case JSON property FSupplierId.
    # Normalize old drafts before validation and dispatch so preview and write
    # use the same target contract.
    if result.target_type == "purchase_return":
        supplier_key = next((key for key in mappings if key.casefold() == "model.fsupplierid.fnumber"), None)
        if supplier_key is not None and supplier_key != "Model.FSupplierId.FNumber":
            mappings["Model.FSupplierId.FNumber"] = replace(
                mappings.pop(supplier_key), target="Model.FSupplierId.FNumber"
            )
    buyer = str(mapping.get("buyer_source_field") or "").strip()
    if buyer and result.target_type == "purchase_order":
        target_path = "Model.FPurchaserId.FNumber"
        meta = next((f for f in available_fields
                     if f.path == target_path), None)
        if meta:
            mappings[target_path] = FieldMapping(target_path, ExpressionNode("field", buyer), meta.value_type, True, meta.scope)
    department = str(mapping.get("department_source_field") or "").strip()
    if department and result.target_type in {"other_out_stock", "production_return"}:
        target_path = "Model.FDeptId.FNumber" if result.target_type == "other_out_stock" else "Model.FDEPTID.FNumber"
        meta = next((f for f in available_fields
                     if f.path == target_path), None)
        if meta:
            mappings[target_path] = FieldMapping(target_path, ExpressionNode("field", department), meta.value_type, meta.required, meta.scope)
    def _catalog_meta(path: str):
        wanted = path.casefold()
        return next((field for field in available_fields if field.path.casefold() == wanted), None)

    def _set_target(path: str, expression: ExpressionNode, *, required: bool | None = None) -> None:
        existing_key = next((key for key in mappings if key.casefold() == path.casefold()), None)
        if existing_key is not None:
            mappings[existing_key] = replace(mappings[existing_key], expression=expression)
            return
        if field_catalog is not None:
            # Discovery of more target fields must not expand a published
            # payload. Runtime conveniences only update explicitly mapped paths;
            # adding a field remains an editor/draft/publication decision.
            return
        meta = _catalog_meta(path)
        if meta is not None:
            mappings[meta.path] = FieldMapping(
                meta.path, expression, meta.value_type, meta.required if required is None else required, meta.scope
            )

    org = str(mapping.get("organization_source_field") or "").strip()
    organization_code = str(target.get("organization_code") or "").strip()
    # A configured account-scoped organization is authoritative.  The source
    # organization field is retained as a compatibility fallback for old tasks
    # which have not yet been completed in the editor.
    if organization_code:
        organization_expr = ExpressionNode("constant", organization_code)
        for path, item in list(mappings.items()):
            folded = path.casefold()
            if folded.endswith(("fstockorgid.fnumber", "fpurchaseorgid.fnumber", "fuseorgid.fnumber",
                                "fcreateorgid.fnumber", "frequireorgid.fnumber", "fentrysettleorgid.fnumber", "fsettleorgid.fnumber")):
                mappings[path] = replace(item, expression=organization_expr)
    elif org:
        for path, item in list(mappings.items()):
            folded = path.casefold()
            if folded.endswith(("fstockorgid.fnumber", "fpurchaseorgid.fnumber", "fuseorgid.fnumber",
                                "fcreateorgid.fnumber", "frequireorgid.fnumber", "fentrysettleorgid.fnumber", "fsettleorgid.fnumber")):
                mappings[path] = replace(item, expression=ExpressionNode("field", org))
    quantity = str(mapping.get("quantity_source_field") or "").strip()
    if quantity:
        quantity_expr = ExpressionNode("field", quantity)
        for path, item in list(mappings.items()):
            if path.casefold().endswith((".fqty", ".frealqty", ".frmrealqty", ".fcountqty")):
                mappings[path] = replace(item, expression=quantity_expr)
    # Tax rate conversion is an expression rule, not a user-editable global
    # parameter: source percentage points are always written as source / 100.
    multiplier = 100
    for path, item in list(mappings.items()):
        if path.casefold().endswith(".fentrytaxrate"):
            mappings[path] = replace(item, expression=_replace_tax_rate_expression(item.expression, multiplier))
    owner_type = mapping.get("owner_type")
    owner_code = str(mapping.get("owner_code") or organization_code).strip()
    keeper_type = mapping.get("keeper_type")
    keeper_code = str(mapping.get("keeper_code") or organization_code).strip()
    stock_status_code = str(mapping.get("stock_status_code") or "").strip()
    business_type = str(mapping.get("business_type") or "").strip()
    settle_currency_code = str(mapping.get("settle_currency_code") or "").strip()
    detail = result.detail_entity or root
    single_unit_targets = {
        "material": (
            "Model.SubHeadEntity.FBaseUnitId.FNumber",
            "Model.SubHeadEntity1.FStoreUnitID.FNumber",
            "Model.SubHeadEntity2.FSalePriceUnitId.FNumber",
            "Model.SubHeadEntity2.FSaleUnitId.FNumber",
            "Model.SubHeadEntity3.FPurchaseUnitId.FNumber",
            "Model.SubHeadEntity3.FPurchasePriceUnitId.FNumber",
            "Model.SubHeadEntity5.FMinIssueUnitId.FNumber",
        ),
        "purchase_order": (
            "Model.FPOOrderEntry[].FUnitID.FNumber",
            "Model.FPOOrderEntry[].FPriceUnitId.FNumber",
            "Model.FPOOrderEntry[].FStockUnitID.FNumber",
        ),
        "purchase_in_stock": (
            "Model.FInStockEntry[].FUnitID.FNumber",
            "Model.FInStockEntry[].FPriceUnitID.FNumber",
        ),
        "purchase_return": (
            "Model.FPURMRBENTRY[].FUnitID.FNumber",
            "Model.FPURMRBENTRY[].FPRICEUNITID.FNumber",
        ),
        "other_out_stock": ("Model.FEntity[].FUnitID.FNumber",),
        "production_return": ("Model.FEntity[].FUnitID.FNumber",),
    }
    if result.target_type == "material":
        unit_expr = ExpressionNode("field", "WMM.UnitID")
    elif result.target_type in single_unit_targets:
        unit_expr = ExpressionNode("field", "materials.UnitID")
    else:
        unit_expr = ExpressionNode("field", f"{detail}.mUn") if detail else None

    # These fields are account/document invariants observed from the target
    # metadata.  Their values are task-owned, while the code only knows the
    # target field contract and never embeds a deployment organization.
    for path in ("Model.FOwnerIdHead.FNumber", "Model.FEntity[].FOwnerId.FNumber",
                 "Model.FInStockEntry[].FOWNERID.FNumber",
                 "Model.FPURMRBENTRY[].FOWNERID.FNumber"):
        if owner_code:
            _set_target(path, ExpressionNode("constant", owner_code))
    for path in ("Model.FEntity[].FKeeperId.FNumber",):
        if keeper_code:
            _set_target(path, ExpressionNode("constant", keeper_code))
    if stock_status_code:
        for path in ("Model.FInStockEntry[].FStockStatusId.FNumber",
                     "Model.FEntity[].FStockStatusId.FNumber"):
            _set_target(path, ExpressionNode("constant", stock_status_code))
    if business_type:
        _set_target("Model.FBizType", ExpressionNode("constant", business_type))
    if settle_currency_code:
        currency_paths = (
            "Model.FPURMRBFIN.FSettleCurrId.FNumber",
            "Model.FInStockFin.FSettleCurrId.FNumber",
            "Model.FPOOrderFinance.FSettleCurrId.FNumber",
            "Model.SubHeadEntity1.FCurrencyId.FNumber",
        )
        for path in currency_paths:
            _set_target(path, ExpressionNode("constant", settle_currency_code))
        # Reuse the controlled currency parameter for any future adapter field
        # that exposes the same Kingdee reference shape.
        for meta in available_fields:
            if field_catalog is not None and not any(key.casefold() == meta.path.casefold() for key in mappings):
                continue
            if meta.path.casefold().endswith(("fcurrencyid.fnumber", "fsettlecurrid.fnumber")):
                _set_target(meta.path, ExpressionNode("constant", settle_currency_code))
    if unit_expr is not None:
        if result.target_type in single_unit_targets:
            derived = {
                "purchase_in_stock": {
                    "model.finstockentry[].fremaininstockunitid.fnumber",
                    "model.finstockentry[].fbaseunitid.fnumber",
                    "model.fpurchaseorgid.fnumber",
                    "model.finstockfin.fsettleorgid.fnumber",
                },
                "purchase_return": {
                    "model.fpurmrbentry[].fcarryunitid.fnumber",
                    "model.fpurmrbentry[].fbaseunitid.fnumber",
                },
                "other_out_stock": {"model.fentity[].fbaseunitid.fnumber"},
            }.get(result.target_type, set())
            mappings = {
                path: item
                for path, item in mappings.items()
                if path.casefold() not in derived
            }
            for path in single_unit_targets[result.target_type]:
                _set_target(path, unit_expr, required=True)
        else:
            unit_suffixes = (
                "funitid.fnumber", "fbaseunitid.fnumber", "fstoreunitid.fnumber",
                "fpriceunitid.fnumber", "fstockunitid.fnumber",
                "fremaininstockunitid.fnumber", "fcarryunitid.fnumber",
            )
            for path in (
                "Model.SubHeadEntity.FBaseUnitId.FNumber",
                "Model.SubHeadEntity1.FStoreUnitID.FNumber",
                "Model.FPOOrderEntry[].FPriceUnitId.FNumber",
                "Model.FPOOrderEntry[].FStockUnitID.FNumber",
                "Model.FInStockEntry[].FPriceUnitID.FNumber",
                "Model.FInStockEntry[].FRemainInStockUnitId.FNumber",
                "Model.FPURMRBENTRY[].FPRICEUNITID.FNumber",
                "Model.FPURMRBENTRY[].FBASEUNITID.FNumber",
                "Model.FPURMRBENTRY[].FCarryUnitId.FNumber",
                "Model.FEntity[].FBaseUnitId.FNumber",
            ):
                _set_target(path, unit_expr)
            # Keep the legacy direct mUn rule aligned with other adapters.
            for meta in available_fields:
                if field_catalog is not None and not any(key.casefold() == meta.path.casefold() for key in mappings):
                    continue
                if result.target_type == "material" and meta.path.casefold() == "model.fbaseunitid.fnumber":
                    continue
                if meta.path.casefold().endswith(unit_suffixes):
                    _set_target(meta.path, unit_expr)
    constants = {
        "Model.FOwnerTypeIdHead": owner_type,
        "Model.FEntity[].FOwnerTypeId": owner_type,
        "Model.FPURMRBENTRY[].FOWNERTYPEID": owner_type,
        "Model.FEntity[].FKeeperTypeId": keeper_type,
        "Model.FStockDirect": mapping.get("stock_direction"),
        "Model.FBillTypeID.FNumber": target.get("bill_type"),
        "Model.FBillType.FNumber": target.get("bill_type"),
    }
    for path, value in constants.items():
        if value not in (None, "") and path in mappings:
            mappings[path] = replace(mappings[path], expression=ExpressionNode("constant", value))
    result.mappings = list(mappings.values())
    return result.validate()


def validate_business_parameters(config: IntegrationConfig) -> None:
    params = default_business_parameters(config)
    if not isinstance(params, dict):
        raise TypeError("业务参数必须是对象。")
    for path, _label, kind, _editable in COMMON_PARAMETER_SPECS:
        group, key = path.split(".", 1)
        value = params[group].get(key)
        if kind == "integer" and value not in (None, ""):
            try: int(value)
            except (TypeError, ValueError) as exc: raise ValueError(f"业务参数 {path} 必须是整数。") from exc
