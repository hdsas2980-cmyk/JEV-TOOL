"""Account-bound metadata refresh over the existing read-only Kingdee client."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from types import SimpleNamespace

from jev_workspace.core.integrations.kingdee.catalog import (
    target_action_chains,
    target_fields,
)

FORM_IDS = {
    "supplier": "BD_SUPPLIER",
    "material_group": "BD_MATERIAL",
    "material": "BD_MATERIAL",
    "purchase_order": "PUR_PurchaseOrder",
    "purchase_in_stock": "STK_InStock",
    "purchase_return": "PUR_MRB",
    "other_out_stock": "STK_MisDelivery",
    "production_return": "STK_Miscellaneous",
    "sales_order": "SAL_SaleOrder",
    "production_in_stock": "PRD_INSTOCK",
    "sales_out_stock": "SAL_OUTSTOCK",
    # Confirmed by the user and the bound account QueryBusinessInfo on 2026-11-09.
    "warehouse": "BD_STOCK",
    "unit_group": "BD_UNITGROUP",
    "unit": "BD_UNIT",
}

# These fields are adapter-owned business inputs for non-base BD_UNIT records.
# QueryBusinessInfo marks some of them hidden/locked because the Kingdee form
# controls the conversion subentity.  Keep this exception narrow: it must not
# make unrelated lifecycle fields editable.
_UNIT_CONVERSION_CONTRACT_FIELDS = frozenset(
    {
        "model.subheadentity.fconverttype",
        "model.subheadentity.fdestunitid.fnumber",
        "model.subheadentity.fcurrentunitid.fnumber",
        "model.subheadentity.fconvertdenominator",
        "model.subheadentity.fconvertnumerator",
    }
)


def localized(value, fallback):
    if isinstance(value, list):
        return next(
            (str(x["Value"]) for x in value if x.get("Key") == 2052 and x.get("Value")),
            fallback,
        )
    return str(value or fallback)


def _truthy(value):
    return value is True or str(value).strip().casefold() in {"1", "true", "yes", "y"}


def _enum_value_description(key, value):
    """Explain high-risk system enums without making the user decode IDs.

    QueryBusinessInfo exposes the authoritative Value/Caption pair, but a
    caption such as ``业务范围`` is too ambiguous for a mapping editor. Keep
    the Value unchanged and add a business-facing explanation alongside it.
    """
    key = str(key or "").casefold()
    value = str(value)
    if key == "fsngeneratetime":
        return {
            "1": "自动生成：启用序列号管理的物料在业务保存/库存事务发生时由目标系统生成序列号。",
            "2": "预先生成：业务发生前先生成并分配序列号；只对启用序列号管理的物料生效。",
        }.get(value, "序列号生成方式；仅对启用序列号管理的物料生效。")
    if key == "fsnmanagetype":
        return {
            "1": "管理每个事务：收发、库存等每个业务事务都跟踪序列号。不是组织范围或业务单据范围。",
            "2": "仅管理发货序列号：只在发货环节跟踪序列号。不是组织范围或业务单据范围。",
        }.get(value, "序列号追踪范围；不是组织范围或业务单据范围。")
    return ""


def _enum_values(remote):
    key = str(remote.get("Key") or "").casefold()
    values = []
    for item in remote.get("Extends") or []:
        if not isinstance(item, dict) or item.get("Value") is None or item.get("Invalid"):
            continue
        label = item.get("Caption") or item.get("Value")
        # The account metadata contains a typo in this caption; expose the
        # business term used by the task editor and help text.
        if key == "fsnmanagetype" and str(item.get("Value")) == "1":
            label = "管理每个事务的序列号"
        value = item.get("Value")
        entry = {"value": value, "label": label}
        if description := _enum_value_description(key, value):
            entry["description"] = description
        values.append(entry)
    return values

def _enum_label(remote):
    key = str(remote.get("Key") or "")
    # Kingdee's current Chinese caption for FSNManageType is ambiguous in the
    # raw metadata.  JEV exposes the business meaning explicitly.
    if key.casefold() == "fsnmanagetype":
        return "序列号管理范围"
    return localized(remote.get("Name"), key)


def _metadata_field_path(entity, remote):
    entity_key = str(entity.get("Key") or "").strip()
    field_key = str(remote.get("Key") or "").strip()
    if not field_key:
        return ""
    # QueryBusinessInfo calls the bill header FBillHead/HeadEntity, while
    # adapter paths omit that transport-only container.  EntryEntity fields
    # use [] because their values are repeated in the Save payload.
    if entity_key.casefold() in {"fbillhead", "headentity"}:
        return f"Model.{field_key}"
    repeated = str(entity.get("EntityType") or "").casefold() == "entryentity"
    return f"Model.{entity_key}{'[]' if repeated else ''}.{field_key}"


def _discoverable_enum(remote):
    values = _enum_values(remote)
    if not values:
        return False
    # A missing UI flag is common in older QueryBusinessInfo responses.  Treat
    # it as visible/unlocked for compatibility, but never add an explicitly
    # hidden or locked lifecycle field to the ordinary editable mapping list.
    visible = remote.get("IsNewVisible")
    locked = remote.get("IsNewLock")
    return (visible is None or _truthy(visible)) and not _truthy(locked)


def _enum_parameter(entity, remote, fields_by_path):
    """Return a complete, account-bound enum descriptor for the UI directory.

    This is deliberately broader than the editable target-field catalog.  A
    target API may expose an enum that is hidden/locked in the bill form but it
    is still useful evidence when reviewing the final payload contract.
    """
    path = _metadata_field_path(entity, remote)
    values = _enum_values(remote)
    if not path or not values:
        return None
    matched = fields_by_path.get(path.casefold())
    visible_raw = remote.get("IsNewVisible")
    locked_raw = remote.get("IsNewLock")
    visible = None if visible_raw is None else _truthy(visible_raw)
    locked = None if locked_raw is None else _truthy(locked_raw)
    return {
        "path": path,
        "entity": str(entity.get("Key") or ""),
        "key": str(remote.get("Key") or ""),
        "label": (matched or {}).get("label") or _enum_label(remote),
        "scope": "detail" if str(entity.get("EntityType") or "").casefold() == "entryentity" else "header",
        "required": bool((matched or {}).get("required")) or _truthy(remote.get("MustInput")),
        "visible": visible,
        "locked": locked,
        "editable": locked is not True and visible is not False,
        "default": remote.get("DefValue"),
        "must_input": _truthy(remote.get("MustInput")),
        "is_new_visible": visible_raw,
        "is_new_lock": locked_raw,
        "values": values,
        "description": _enum_value_description(str(remote.get("Key") or ""), "")
        or "枚举值由当前账套 QueryBusinessInfo 返回；映射时传 Value，不传显示名称或序号。",
        "source": "Kingdee.QueryBusinessInfo",
    }


def merge_target_metadata(kind, metadata):
    fields = [
        asdict(f)
        for f in target_fields(
            "kingdee", "production_return_misc" if kind == "production_return" else kind
        )
    ]
    if not fields:
        raise ValueError("目标适配器尚未提供字段契约；不能将空目录当作刷新成功。")
    entities = metadata.get("Entrys") or []
    observed = [(e, f) for e in entities for f in e.get("Fields", [])]
    configured_paths = {field["path"].casefold(): field["path"] for field in fields}
    deprecated_aliases = {}
    for candidate in fields:
        candidate_path = candidate["path"]
        if candidate_path.casefold().endswith(".fnumber"):
            parent = candidate_path[:-len(".FNumber")]
            if parent.casefold() in configured_paths:
                deprecated_aliases[parent.casefold()] = candidate_path
    deprecated_fields = []
    fields_by_path = {str(field.get("path") or "").casefold(): field for field in fields}
    enum_parameters = [
        parameter
        for entity, remote in observed
        if (parameter := _enum_parameter(entity, remote, fields_by_path)) is not None
    ]
    if kind == "material_group":
        if not any(
            f.get("Key", "").casefold() == "fmaterialgroup" for _, f in observed
        ):
            raise ValueError("当前账套未提供物料分组字段；未使用本地目录冒充刷新结果。")
        return {
            "fields": fields,
            "additional_required": [],
            "unavailable_fields": [],
            "metadata_field_count": len(observed),
            "enum_parameters": enum_parameters,
            "mode": "group_operation_contract",
            "warnings": [
                "分组使用独立保存接口；已核对账套的物料分组字段，以下为分组操作契约而非单据字段。"
            ],
        }
    represented = set()
    active_entities = set()
    unavailable = []
    hidden_or_locked = set()
    for field in fields:
        replacement = deprecated_aliases.get(field["path"].casefold())
        if replacement:
            field.update(available=False, required=False, metadata_required=False,
                         deprecated_path=replacement)
            deprecated_fields.append({"path": field["path"], "replacement_path": replacement})
            continue
        parts = field["path"].removeprefix("Model.").split(".")
        entity_key = (
            parts.pop(0).removesuffix("[]")
            if parts
            and any(
                e.get("Key", "").casefold() == parts[0].removesuffix("[]").casefold()
                for e in entities
            )
            else None
        )
        candidates = [
            (e, f)
            for e, f in observed
            if f.get("Key", "").casefold() == parts[0].casefold()
            and (
                e.get("Key", "").casefold() == entity_key.casefold()
                if entity_key
                else e.get("EntityType") == "HeadEntity"
            )
        ]
        if len(candidates) != 1:
            field["available"] = False
            unavailable.append(field["path"])
            continue
        entity, remote = candidates[0]
        adapter_business_contract = (
            kind == "unit"
            and field["path"].casefold() in _UNIT_CONVERSION_CONTRACT_FIELDS
        )
        metadata_locked = _truthy(remote.get("IsNewLock"))
        metadata_hidden = remote.get("IsNewVisible") is False
        if (metadata_locked or metadata_hidden) and not adapter_business_contract:
            # Keep the field in enum_parameters for read-only evidence, but
            # do not expose lifecycle-controlled fields as user mappings.
            hidden_or_locked.add(field["path"].casefold())
            continue
        identity = (entity["Key"], remote["Key"])
        represented.add(identity)
        active_entities.add(entity["Key"])
        field.update(
            available=True,
            required=bool(field["required"] or remote.get("MustInput")),
            metadata_required=bool(remote.get("MustInput")),
            metadata_default=remote.get("DefValue"),
            reference_form=remote.get("LookUpObjectFormId"),
            enum_values=[
                {"value": x.get("Value"), "label": x.get("Caption") or x.get("Value")}
                for x in remote.get("Extends") or []
                if isinstance(x, dict)
                and x.get("Value") is not None
                and not x.get("Invalid")
            ],
        )
        if adapter_business_contract:
            field.update(
                adapter_business_contract="unit_conversion",
                metadata_visible=not metadata_hidden,
                metadata_locked=metadata_locked,
            )
    discovered_enum_fields = []
    for entity, remote in observed:
        if not _discoverable_enum(remote):
            continue
        identity = (entity.get("Key"), remote.get("Key"))
        if identity in represented:
            continue
        path = _metadata_field_path(entity, remote)
        if not path or path.casefold() in configured_paths:
            continue
        enum_values = _enum_values(remote)
        field = {
            "path": path,
            "label": _enum_label(remote),
            "value_type": "text",
            "scope": "detail" if str(entity.get("EntityType") or "").casefold() == "entryentity" else "header",
            "required": _truthy(remote.get("MustInput")),
            "available": True,
            "metadata_required": _truthy(remote.get("MustInput")),
            "metadata_default": remote.get("DefValue"),
            "reference_form": remote.get("LookUpObjectFormId"),
            "enum_values": enum_values,
            "metadata_discovered": True,
        }
        fields.append(field)
        configured_paths[path.casefold()] = path
        represented.add(identity)
        active_entities.add(entity.get("Key"))

    if hidden_or_locked:
        fields = [field for field in fields if field["path"].casefold() not in hidden_or_locked]

    # `enum_parameters` is the authoritative complete directory.  The legacy
    # summary remains for existing consumers but now includes configured and
    # dynamically discovered enums alike.
    discovered_enum_fields = [
        {"path": item["path"], "label": item["label"], "count": len(item["values"]),
         "editable": item["editable"], "visible": item["visible"], "locked": item["locked"]}
        for item in enum_parameters
    ]
    additional = []
    for entity, remote in observed:
        # A hidden/locked field is controlled by Kingdee's form lifecycle,
        # not an omitted user mapping.  It must not become a false blocker;
        # ordinary visible required fields remain explicit blockers.
        editable_in_new = (
            not _truthy(remote.get("IsNewLock"))
            and (remote.get("IsNewVisible") is None or _truthy(remote.get("IsNewVisible")))
        )
        if (
            remote.get("MustInput")
            and editable_in_new
            and entity["Key"] in active_entities
            and (entity["Key"], remote["Key"]) not in represented
        ):
            additional.append(
                {
                    "entity": entity["Key"],
                    "key": remote["Key"],
                    "label": localized(remote.get("Name"), remote["Key"]),
                    "default_provided": remote.get("DefValue") not in (None, ""),
                }
            )
    return {
        "fields": fields,
        "additional_required": additional,
        "unavailable_fields": unavailable,
        "deprecated_fields": deprecated_fields,
        "metadata_field_count": len(observed),
        "discovered_enum_fields": discovered_enum_fields,
        "enum_parameters": enum_parameters,
        "mode": "live_account_metadata",
        "warnings": [
            "元数据能核对显式必填、字段和枚举；目标系统插件的运行期规则仍以真实Save/Submit结果为准。",
            f"已从当前目标目录自动发现 {len(discovered_enum_fields)} 个可配置枚举字段；枚举值使用当前账套 Value。"
            if discovered_enum_fields
            else "当前目标目录未发现可配置枚举字段。",
        ],
    }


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


def refresh_target_catalog(targets, payload):
    kind = payload.get("target_type")
    form = FORM_IDS.get(kind)
    if not form:
        raise ValueError("当前目标对象不在支持目录中。")
    profile = payload.get("target_profile_id")
    account = payload.get("target_account")
    if not profile or not account:
        raise ValueError("请先选择目标连接和账套，再刷新目标字段。")
    review = (payload.get("target_options") or {}).get("route_review") or {}
    configured = (
        (payload.get("target_options") or {}).get("business_parameters") or {}
    ).get("target", {}).get("form_id") or review.get("form_id")
    if configured and str(configured).casefold() != form.casefold():
        raise ValueError(
            "目标对象与表单标识不一致，请先在基本信息中修正；未读取其他对象。"
        )
    reader, fingerprint = targets.readonly_inspection(
        SimpleNamespace(
            target_profile_id=profile, target_account=account, target_system="kingdee"
        )
    )
    metadata = reader.business_info(form)
    merged = merge_target_metadata(kind, metadata)
    merged["reference_parameters"] = (
        _material_category_reference_parameters(reader) if kind == "material" else []
    )
    bill_types = []
    if any(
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
    return {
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


def target_constraint_errors(config, catalog):
    errors = []
    rows = config.get("mappings") or []
    # A required field inside a repeated target entity is required when a row
    # is emitted, not when the whole collection is absent.  BD_MATERIAL's
    # barcode entity is the concrete case: WMM.Barcode currently has no rows,
    # and the Kingdee Save API accepts an omitted barcode collection.  Do not
    # manufacture a detail row merely to satisfy metadata; if a task does emit
    # detail rows, the normal required-field gate remains strict.
    has_detail_mappings = any(row.get("scope") == "detail" for row in rows if isinstance(row, dict))
    for field in catalog["fields"]:
        mapped = next((row for row in rows if row.get("target") == field["path"]), None)
        if mapped and field.get("deprecated_path"):
            errors.append(f"目标引用字段使用了旧标量路径：{field['path']}；请改用目标系统编码路径 {field['deprecated_path']}。")
        elif mapped and field.get("available") is False:
            errors.append(f"已映射目标字段不在当前账套元数据中：{field['path']}。")
        enum_values = field.get("enum_values") or []
        expression = mapped.get("expression") if mapped else None
        use_target_default = bool(mapped and mapped.get("use_target_default"))
        # A source/function expression is intentionally left for preview/runtime
        # validation.  A literal, however, must be one of the account's live
        # Value entries; captions, enum GUIDs and array indexes are not valid
        # Kingdee payload values.
        if mapped and not use_target_default and enum_values and isinstance(expression, dict) and expression.get("kind") == "constant":
            allowed = {str(item.get("value")) for item in enum_values if item.get("value") is not None}
            actual = expression.get("value")
            actual_text = str(actual)
            # Some Kingdee fields are set-valued enums (for example a
            # warehouse's allowed stock-status list) and the Save payload
            # intentionally carries a comma-separated Value list. Validate
            # every token against the live directory rather than rejecting a
            # valid multi-select payload as one unknown enum value.
            tokens = [token.strip() for token in actual_text.split(",")] if "," in actual_text else [actual_text]
            valid = bool(tokens) and all(token in allowed for token in tokens)
            if not valid:
                labels = "、".join(f"{item.get('value')}（{item.get('label') or item.get('value')}）" for item in enum_values)
                errors.append(
                    f"目标枚举字段 {field['label']}（{field['path']}）的值 {actual!r} 不在当前账套有效枚举中；"
                    f"请从‘目标系统账套全局参数’目录选择 Value。有效值：{labels}。"
                )
        if field["required"] and not mapped:
            if field.get("scope") == "detail" and not has_detail_mappings:
                continue
            errors.append(
                f"当前账套必填字段未映射：{field['label']}（{field['path']}）。"
            )
    if catalog.get("additional_required"):
        errors.append(
            "当前账套存在适配器尚未支持的必填字段："
            + "、".join(
                x["entity"] + "." + x["key"] for x in catalog["additional_required"]
            )
        )
    return errors
