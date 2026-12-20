"""Shadow directory. Neither a module purchase nor a successful read grants write rights."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from . import kingdee_licenses
from .core.integrations.kingdee.field_projection import project_save_catalog
from .core.integrations.kingdee.inspection import OBSERVED_TASK_OBJECTS

from .kingdee_modules import MODULES

# Read-only pilots. A module in this list is NOT a declaration of entitlement.
PILOTS = (
    ("共享基础资料", *OBSERVED_TASK_OBJECTS["customer"]),
    ("共享基础资料", "BD_Empinfo", "员工"),
    ("简单生产", "SP_OUTSTOCK", "简单生产退库单"),
    ("简单生产", "SP_PickMtrl", "简单生产领料单"),
    ("简单生产", "SP_ReturnMtrl", "简单生产退料单"),
    ("库存管理", "STK_TransferDirect", "直接调拨"),
    ("库存管理", "STK_TRANSFEROUT", "分步调出"),
    ("库存管理", "STK_TRANSFERIN", "分步调入"),
    ("库存管理", "STK_StockCountInput", "盘点作业"),
    ("采购管理", *OBSERVED_TASK_OBJECTS["purchase_requisition"]),
)


def _indexed_business_form(module, form, label):
    """Shortlist documents, not settings, from the standard reference index.

    Names are a navigation filter only, never evidence of any permission.
    """
    family = form.partition("_")[0].upper()
    if family == "STK" and module == "采购管理":
        return form.casefold() in {"stk_instock", "stk_initinstock"}
    return (
        {"PUR": "采购管理", "STK": "库存管理", "SAL": "销售管理"}.get(family) == module
        and "_" in form
        and label.endswith(("单", "合同", "库存状态转换", "盘点表"))
    )


def scope_id(profile):
    identity = [
        profile[k] for k in ("id", "system", "base_url", "account_id", "username")
    ]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


def _text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ValueError("目录标识或名称无效")
    return value.strip()


def directory(root: Path, profile, types):
    scope = scope_id(profile)
    folder = root / "kingdee-directory"
    modules, warning = {}, ""
    licenses, license_checked = [], ""
    try:
        purchases, licenses, license_checked = kingdee_licenses.load(folder, scope)
        modules.update(purchases)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        warning += "金蝶许可清单无效或已过期，请重新读取。"
    grouped = {code: name for name, codes in MODULES.items() for code in codes}
    index = {}
    for item in types:
        adapter = OBSERVED_TASK_OBJECTS.get(item["code"])
        if adapter and adapter[0] != item["form_id"]:
            continue  # A mismatched editor registration cannot promote a pilot.
        op = "GroupSave" if item["code"] == "material_group" else "Save"
        index[(item["form_id"].casefold(), op)] = {
            "code": item["code"],
            "form_id": item["form_id"],
            "label": item["label"],
            "module": grouped.get(item["code"], "未归类"),
            "operation": op,
        }
    for module, form, label in PILOTS:
        index.setdefault(
            (form.casefold(), "Save"),
            {"module": module, "form_id": form, "label": label, "operation": "Save"},
        )
    # Optional local reference index. It can add read-only choices, never a
    # business adapter, a permission, or an override of the curated operation.
    reference = folder / "objects.json"
    if reference.is_file():
        try:
            if reference.stat().st_size > 4_194_304:
                raise ValueError()
            rows = json.loads(reference.read_text("utf8"))
            if not isinstance(rows, list) or len(rows) > 5000:
                raise ValueError()
            additions = {}
            for row in rows:
                module, form, label = (
                    _text(row[k]) for k in ("module", "form_id", "label")
                )
                if not re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", form):
                    raise ValueError()
                key = (form.casefold(), "Save")
                if key in additions:
                    raise ValueError()
                additions[key] = {
                    "module": module,
                    "form_id": form,
                    "label": label,
                    "operation": "Save",
                }
            for key, item in additions.items():
                if item["module"] not in MODULES or _indexed_business_form(
                    item["module"], item["form_id"], item["label"]
                ):
                    item["reference_module"] = item["module"]
                index.setdefault(key, item)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            warning += "本机对象索引无效，未采用。"
    for item in index.values():
        item["license"] = modules.setdefault(item["module"], "unknown")
        item.setdefault("permission", "unknown")
        item.setdefault("enabled", "unknown")
        reasons = [
            reason
            for match, reason in (
                (item["license"] == "denied", "模块未许可"),
                (item["enabled"] == "no", "对象未启用"),
                (item["permission"] == "denied", "当前用户无此操作权限"),
                ("code" not in item, "只读核对，尚未开放投递"),
            )
            if match
        ]
        item["reason"] = "；".join(reasons)
    # A price list is a navigation index only, never a grant or a denial.
    products = folder / "products.json"
    if products.is_file():
        try:
            if products.stat().st_size > 524288:
                raise ValueError("目录过大")
            names = json.loads(products.read_text("utf-8-sig"))
            if not isinstance(names, list) or len(names) > 5000:
                raise ValueError("模块目录无效")
            for name in [_text(n) for n in names]:
                modules.setdefault(name, "unknown")
        except (ValueError, OSError, RecursionError):
            warning += "产品目录格式无效，未采用。"
    return {
        "scope": scope,
        "modules": modules,
        "items": list(index.values()),
        "checked_at": license_checked,
        "licenses": licenses,
        "license_checked_at": license_checked,
        "warning": warning,
    }


def inspect_form(reader, form):
    """Generic capabilities from one actual form, including non-legacy objects."""
    metadata = reader.business_info(form)
    if metadata.get("Id", "").casefold() != form.casefold():
        raise ValueError("目标返回了不同的业务对象")
    catalog = project_save_catalog(metadata, reader=reader)
    return {
        "form_id": form,
        "raw_fields": catalog["metadata_field_count"],
        "digest": catalog["metadata_digest"],
        "inspected_at": datetime.now(UTC).isoformat(),
        "source": "Kingdee.QueryBusinessInfo",
        "entities": [e["Key"] for e in metadata["Entrys"]],
        "write_verified": False,
        "operation_evidence": catalog["operation_evidence"],
        "operation_schema_status": catalog["operation_schema_status"],
        "collection_labels": catalog["collection_labels"],
        "fields": [
            {
                key: field.get(key)
                for key in (
                    "label",
                    "path",
                    "scope",
                    "codec",
                    "mapping_supported",
                    "mapping_limitation",
                    "metadata_required",
                    "entity",
                    "key",
                    "reference_form",
                    "reference_identity",
                    "collection_paths",
                    "value_type",
                    "primary_key_descriptor",
                )
            }
            for field in catalog["fields"]
        ],
    }


# Kingdee product identity, not a fuzzy name match. The shared data family is
# not sold as an independent subsystem in the purchase response.
SUPPLY_CHAIN = {
    "采购管理": ("20", "SubSystem"),
    "库存管理": ("21", "SubSystem"),
    "销售管理": ("23", "SubSystem"),
    "简单生产": ("SimpleProduction", "Feature"),
}
STANDARD_NAMES = {
    "material": "物料",
    "material_group": "物料分组",
    "unit": "计量单位",
    "unit_group": "计量单位组",
    "other_out_stock": "其他出库单",
    "production_return": "其他入库单",
    "purchase_return": "采购退料单",
    "purchase_in_stock": "采购入库单",
    "production_in_stock": "简单生产入库单",
    "sales_out_stock": "销售出库单",
}


def licensed_directory(result, *, selectable_only):
    """Narrow discovery only. Do not reconcile, modify or gate existing dispatches."""
    modules = {}
    for name, identity in SUPPLY_CHAIN.items():
        matches = {
            (x["Id"], x["Type"], x["Isbought"])
            for x in result["licenses"]
            if x["Type"] != "Group" and (x["Name"] == name or x["Id"] == identity[0])
        }
        if matches == {(*identity, True)} and result["modules"].get(name) == "granted":
            modules[name] = "granted"
    if modules:
        modules["共享基础资料"] = "shared"
    # Non-pilot subsystems are discoverable, never executable by name alone.
    # Do not infer purchases from parent groups, product lists or ambiguous IDs.
    if not selectable_only:
        known_ids = {key for key, _ in SUPPLY_CHAIN.values()}
        identities = {}
        for row in result["licenses"]:
            if row["Type"] != "Group":
                identities.setdefault(row["Id"], set()).add(
                    (row["Name"], row["Type"], row["Isbought"])
                )
        for key, values in identities.items():
            if len(values) != 1 or key in known_ids:
                continue
            name, kind, bought = next(iter(values))
            if (
                kind == "SubSystem"
                and bought
                and name not in MODULES
                and result["modules"].get(name) == "granted"
            ):
                modules[name] = "granted"
    adapters = {code: name for name, codes in MODULES.items() for code in codes}
    pilots = {form.casefold(): name for name, form, _ in PILOTS}
    items = []
    for item in result["items"]:
        code = item.get("code")
        module = (
            adapters.get(code)
            if code
            else pilots.get(item["form_id"].casefold(), item.get("reference_module"))
        )
        if module not in modules or (
            not code and (selectable_only or item["operation"] != "Save")
        ):
            continue
        if item["license"] == "denied" or (selectable_only and item["reason"]):
            continue
        items.append(
            dict(
                item,
                module=module,
                license=modules[module],
                label=STANDARD_NAMES.get(code, item["label"]),
                alias=item["label"],
            )
        )
    items.sort(key=lambda row: list(modules).index(row["module"]))
    if selectable_only:
        modules = {
            k: v for k, v in modules.items() if any(x["module"] == k for x in items)
        }
    warning = result["warning"]
    if not result["licenses"]:
        warning = "请在目标连接读取或导入有效的金蝶许可清单。"
    elif not items and selectable_only:
        warning = "当前已购模块还没有可投递的对象，请切换到「已购模块」查看。"
    return dict(
        result,
        items=items,
        modules=modules,
        warning=warning,
        licenses=[] if selectable_only else result["licenses"],
    )
