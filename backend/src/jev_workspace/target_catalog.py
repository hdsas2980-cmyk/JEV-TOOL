"""Account-bound metadata refresh over the existing read-only Kingdee client."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from jev_workspace.core.integrations.kingdee.inspection import OBJECTS
from jev_workspace.core.integrations.kingdee.catalog import (
    target_action_chains,
)
from jev_workspace.core.integrations.kingdee.metadata import normalize_business_info
from jev_workspace.core.integrations.target_defaults import default_errors, has_target_default

FORM_IDS = {
    "customer": OBJECTS["customer"][0],
    "purchase_requisition": OBJECTS["purchase_requisition"][0],
    "department": OBJECTS["department"][0],
    "supplier": "BD_SUPPLIER",
    "material_group": "BD_MATERIAL",
    "material": "BD_MATERIAL",
    "purchase_order": "PUR_PurchaseOrder",
    "purchase_in_stock": "STK_InStock",
    "purchase_return": "PUR_MRB",
    "other_out_stock": "STK_MisDelivery",
    "production_return": "STK_Miscellaneous",
    "sales_order": "SAL_SaleOrder",
    "production_in_stock": OBJECTS["production_in_stock"][0],
    "sales_out_stock": OBJECTS["sales_out_stock"][0],
    # Confirmed by the user and the bound account QueryBusinessInfo on 2026-11-09.
    "stock_gain": OBJECTS["stock_gain"][0],
    "stock_loss": OBJECTS["stock_loss"][0],
    "warehouse": "BD_STOCK",
    "unit_group": "BD_UNITGROUP",
    "unit": "BD_UNIT",
}

# Workflow hints affect picker order only. No field, value or API requirement
# can be inferred from a different account or from a historical template.
_DOCUMENT_HINTS = {
    "production_in_stock": {"Model.FBillNo", "Model.FEntity[].FRealQty"},
    "sales_out_stock": {
        "Model.FBillNo", "Model.FEntity[].FRealQty", "Model.FEntity[].FStockID.FNumber",
        "Model.FEntity[].FStockStatusID.FNumber", "Model.FEntity[].FPriceUnitId.FNumber",
        "Model.FEntity[].FPrice", "Model.FEntity[].FTaxPrice", "Model.FEntity[].FEntryTaxRate",
    },
}


def merge_target_metadata(kind, metadata, *, reader=None, selected_paths=None):
    """Project target-owned observations, never extend a local business whitelist."""
    from jev_workspace.core.integrations.kingdee.field_projection import (
        group_parameter_hints,
        project_save_catalog,
    )
    catalog = group_parameter_hints(metadata) if kind == "material_group" else project_save_catalog(
        metadata, reader=reader, selected_paths=selected_paths)
    fields = catalog["fields"]
    for field in fields:
        if (kind == "sales_out_stock" and field.get("entity") == "FOutStockTrace"
                and field["requirement"]["level"] == "business_required"):
            field["requirement"].update(level="conditional_required", reason="仅填写物流跟踪分录时适用。")
        if (field.get("path") in _DOCUMENT_HINTS.get(kind, ()) and field.get("mapping_supported")
                and field["requirement"]["level"] == "unknown"):
            field["requirement"].update(level="recommended", source="JEV.workflow_hint",
                                        reason="建议按业务核对并映射，不作为接口必填条件。")
    catalog["operation"] = catalog.get("operation", "Save")
    catalog["directory_counts"] = {
        "observed": catalog.get("metadata_field_count", 0),
        "operation_fields": len(fields),
        "mappable": sum(bool(f.get("path")) and f.get("mapping_supported") is not False
                        and f.get("available") is not False for f in fields),
        "interface_required": sum(f.get("requirement", {}).get("level") == "interface_required" for f in fields),
        "business_required": sum(f.get("requirement", {}).get("level") in {"business_required", "conditional_required"} for f in fields),
        "with_default": sum(has_target_default(f) for f in fields),
    }
    return catalog


def _material_category_reference_parameters(reader):
    rows = reader._request(
        "ExecuteBillQuery",
        {
            "FormId": "BD_MATERIALCATEGORY",
            "FieldKeys": "FCategoryID,FNumber,FName,FDocumentStatus,FForbidStatus",
            "FilterString": "FDocumentStatus = 'C' AND FForbidStatus = 'A'",
            "OrderString": "FCategoryID",
            "TopRowCount": 501,
            "StartRow": 0,
            "Limit": 501,
        },
    )
    if (
        not isinstance(rows, list)
        or not rows
        or len(rows) > 500
        or any(not isinstance(row, list) or len(row) != 5 for row in rows)
    ):
        raise ValueError("存货类别目录读取失败、为空或超限，未返回不完整目录。")
    values = [
        {"id": str(row[0]), "value": str(row[1]), "label": str(row[2])}
        for row in rows
        if row[1] not in (None, "") and row[3] == "C" and row[4] == "A"
    ]
    if not values:
        raise ValueError("当前账套没有可用存货类别，不能猜测类别编码。")
    return [
        {
            "path": "Model.SubHeadEntity.FCategoryID.FNumber",
            "label": "存货类别",
            "reference_form": "BD_MATERIALCATEGORY",
            "values": values,
            "source": "Kingdee.ExecuteBillQuery",
            "description": "当前账套已审核、未禁用的存货类别编码；映射时传 FNumber。",
        }
    ]


def target_catalog_identity(payload):
    """Validate the requested binding/form before any target observation read."""
    kind = payload.get("target_type")
    form = FORM_IDS.get(kind)
    if not form:
        raise ValueError("当前目标对象不在支持目录中。")
    profile = payload.get("target_profile_id")
    account = payload.get("target_account")
    if not profile or not account:
        raise ValueError("请先选择目标连接和账套，再刷新目标字段。")
    review = (payload.get("target_options") or {}).get("route_review") or {}
    parameter_form = (
        (payload.get("target_options") or {}).get("business_parameters") or {}
    ).get("target", {}).get("form_id")
    configured_forms = (parameter_form, review.get("form_id"))
    if any(value and str(value).casefold() != form.casefold() for value in configured_forms):
        raise ValueError(
            "目标对象与表单标识不一致，请先在基本信息中修正；未读取其他对象。"
        )
    return kind, form, profile, account


def read_bound_target_catalog(reader, payload, fingerprint, *, selected_paths=None):
    """Shared observation gate for editing, execution and reconciliation.

    Return the exact raw observation alongside its catalog so reconciliation
    can build its own projection without a second read or weaker form check.
    """
    kind, form, profile, account = target_catalog_identity(payload)
    metadata = reader.business_info(form)
    if not isinstance(metadata, dict) or str(metadata.get("Id") or "").casefold() != form.casefold():
        raise ValueError("目标返回的元数据表单与任务不一致；未使用本地目录替代。")
    observation = normalize_business_info(metadata)
    # QueryBusinessInfo is field evidence, not the complete Save/GroupSave
    # operation schema. Keep one snapshot/digest for all consumers.
    observation["account_id"] = account
    observation["profile_id"] = profile
    observation["binding_fingerprint"] = fingerprint
    # Raw field/entity records stay in the normalizer/evidence layer, not in
    # every task-edit response or publication snapshot.
    for entity in observation["entities"]:
        entity.pop("raw", None)
    for field in observation["fields"]:
        field.pop("raw", None)
        for option in field["enums"]:
            option.pop("raw", None)
    merged = merge_target_metadata(kind, metadata, reader=reader, selected_paths=selected_paths)
    # The current editor copies a refresh response into its draft. Keep full
    # observations opt-in until the unified catalogue replaces that legacy
    # snapshot path; otherwise each task would duplicate all form metadata.
    include_observation = payload.get("include_observation") is True
    merged["target_observation"] = (
        observation if include_observation else {
            key: observation[key] for key in (
                "schema_version", "source", "form_id", "metadata_digest", "coverage",
                "operation_schema_status", "account_id", "profile_id", "binding_fingerprint")
        }
    )
    merged["target_observation"]["fields_included"] = include_observation
    catalog = {
        **merged,
        "code": kind,
        "form_id": form,
        "account_id": account,
        "profile_id": profile,
        "binding_fingerprint": fingerprint,
        "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": "Kingdee.QueryBusinessInfo",
        "action_chains": target_action_chains(
            "kingdee", "production_return_misc" if kind == "production_return" else kind
        ),
        "target_written": False,
    }
    catalog.update(reference_parameters=[], bill_types=[])
    return catalog, metadata


def refresh_target_catalog(targets, payload, *, include_value_directories=True, selected_paths=None):
    kind, form, profile, account = target_catalog_identity(payload)
    reader, fingerprint = targets.readonly_inspection(
        SimpleNamespace(target_profile_id=profile, target_account=account, target_system="kingdee")
    )
    merged, metadata = read_bound_target_catalog(reader, payload, fingerprint, selected_paths=selected_paths)
    merged["reference_parameters"] = (
        _material_category_reference_parameters(reader) if kind == "material" and include_value_directories else []
    )
    bill_types = []
    if include_value_directories and any(
        f.get("LookUpObjectFormId") == "BOS_BillType"
        for e in metadata.get("Entrys", [])
        for f in e.get("Fields", [])
    ):
        rows = reader._request(
            "ExecuteBillQuery",
            {
                "FormId": "BOS_BillType",
                "FieldKeys": "FBILLTYPEID,FNumber,FName,FDocumentStatus,FForbidStatus",
                "FilterString": f"FBillFormID = '{form}'",
                "OrderString": "FBILLTYPEID",
                "TopRowCount": 501,
                "StartRow": 0,
                "Limit": 501,
            },
        )
        if (
            not isinstance(rows, list)
            or len(rows) > 500
            or any(not isinstance(row, list) or len(row) != 5 for row in rows)
        ):
            raise ValueError("单据类型目录读取失败或超限，未返回不完整枚举。")
        bill_types = [
            {"value": str(row[1]), "label": str(row[2]), "id": str(row[0])}
            for row in rows
            if row[3] == "C" and row[4] == "A"
        ]
    merged["bill_types"] = bill_types
    return merged


def target_constraint_errors(config, catalog):
    """Validate only target observations and explicit assembler limitations.

    Unverified operation hints are not a whitelist. Required child fields apply
    to their own emitted collection, never to every detail entity on the form.
    """
    rows = [row for row in (config.get("mappings") or []) if isinstance(row, dict)]
    errors = default_errors(rows, catalog)
    fields = {str(field["path"]).casefold(): field for field in catalog.get("fields", []) if field.get("path")}
    strict_fields = catalog.get("field_authority") == "target"
    from jev_workspace.core.integrations.collection_assembler import collections
    active_collections = {c.casefold() for row in rows if not row.get("use_target_default") and "[]" in str(row.get("target"))
                          for c in collections(str(row.get("target") or "")) if "[]" in c}
    mapped_paths = {str(row.get("target", "")).casefold() for row in rows}
    for row in rows:
        path = str(row.get("target") or "")
        field = fields.get(path.casefold())
        if field is None:
            reference = fields.get((path + ".FNumber").casefold())
            owner = path.rsplit(".", 1)[0].casefold()
            replacement = next((f for f in fields.values() if f.get("codec") == "reference_identity"
                                and str(f.get("metadata_path")).casefold() in {owner, path.casefold()}), None)
            compound = next((f for p, f in fields.items() if path.casefold().startswith(p + ".")
                             and f.get("mapping_supported") is False and f.get("mapping_limitation")), None)
            if replacement:
                errors.append(f"{path} 与当前目标的引用身份不一致；请选择 {replacement['label']}（{replacement['path']}），并核对来源值。")
            elif compound:
                errors.append(f"{path} 不在可用维度中：{compound['mapping_limitation']}")
            elif reference and reference.get("codec") == "reference_number":
                errors.append(f"目标引用字段不能按旧标量路径填充：{path}；请使用 {reference['path']}。")
            elif strict_fields:
                errors.append(f"当前目标元数据未返回该字段/报文路径：{path}；请刷新目录核对，不以本地清单判定字段。")
            continue
        if field.get("source") == "legacy_protocol_hint":
            continue
        if field.get("deprecated_path"):
            errors.append(f"目标引用字段使用了旧标量路径：{path}；请改用 {field['deprecated_path']}。")
        if field.get("available") is False:
            errors.append(f"已映射目标字段不在当前账套元数据中：{path}。")
        if field.get("mapping_supported") is False:
            errors.append(f"目标字段 {field['label']}（{path}）存在，但JEV暂不能组装：{field.get('mapping_limitation') or '未提供对应组装器'}")
        if row.get("scope") and field.get("scope") != row["scope"]:
            errors.append(f"目标字段实体层级与当前目标元数据不一致：{path}。")
        hint, conversion = field.get("value_type"), row.get("target_type")
        compatible = ({"integer", "decimal"}, {"date", "datetime"})
        if (hint and conversion and hint != conversion and
                (field.get("type_status") == "codec_defined" or
                 (field.get("type_status") == "target_operation_defined" and
                  not any({hint, conversion} <= pair for pair in compatible)))):
            errors.append(f"目标字段 {path} 的填充类型与目标元数据对应的转换方式不一致：{conversion} / {hint}。")
        enum_values = field.get("enum_values") or []
        expression = row.get("expression")
        if (not row.get("use_target_default") and enum_values and isinstance(expression, dict)
                and expression.get("kind") == "constant"):
            allowed = {str(item.get("value")) for item in enum_values if item.get("value") is not None}
            actual = str(expression.get("value"))
            tokens = [token.strip() for token in actual.split(",")] if "," in actual else [actual]
            if not all(token in allowed for token in tokens):
                labels = "、".join(f"{item.get('value')}（{item.get('label') or item.get('value')}）" for item in enum_values)
                errors.append(f"目标枚举字段 {field['label']}（{path}）的值不在当前账套有效枚举中；请传 Value。有效值：{labels}。")
    for path, field in fields.items():
        if field.get("required") and path not in mapped_paths:
            collections = field.get("collection_paths") or ([field["path"].split("[].", 1)[0] + "[]"] if "[]." in field["path"] else [])
            if collections and not all(collection.casefold() in active_collections for collection in collections):
                continue
            errors.append(f"当前目标操作必填字段未映射：{field['label']}（{field['path']}）。")
    if catalog.get("additional_required"):
        errors.append("当前目标操作存在尚不能组装的必填字段：" + "、".join(
            x["entity"] + "." + x["key"] for x in catalog["additional_required"]))
    return errors


def prepare_target_configuration(targets, config, *, allow_unbound=True):
    """One root read per preview/dispatch, plus used linked definitions once each.

    An unbound editor can do an explicitly offline structural preview, but no
    publication or dispatch is authorized by that path. No client review is used
    as the live directory. Business-parameter conveniences resolve only against
    the acquired fields before the same validation and payload assembly.
    """
    from jev_workspace.core.integrations.business_parameters import (
        apply_business_parameters,
    )
    from jev_workspace.core.integrations.preview import validate_target
    if not config.target_profile_id and not allow_unbound:
        raise ValueError("任务未绑定目标连接，不能以离线目录授权执行。")
    try:
        from jev_workspace.core.integrations.target_parameters import needs_target_value_directories
        catalog = refresh_target_catalog(targets, config.to_dict(), include_value_directories=needs_target_value_directories(config),
                                         selected_paths=[m.target for m in config.mappings]) if config.target_profile_id else None
    except Exception:  # noqa: BLE001 - do not leak target connection/driver diagnostics
        raise ValueError("目标字段读取失败；请核对目标连接、账套、表单和只读权限。未以本地清单替代，未开始投递。") from None
    resolved = apply_business_parameters(config, field_catalog=catalog)
    validate_target(resolved, field_catalog=catalog)
    return resolved, catalog
