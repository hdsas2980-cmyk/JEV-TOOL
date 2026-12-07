"""Add missing warehouse switches without changing existing mapping choices.

The migration consumes current account metadata, never copies row values from a
screenshot. New mappings omit their keys at Save time (target defaults), exactly
as before the catalog expansion. They remain editable as constants/variables.
"""
from __future__ import annotations

from copy import deepcopy

from .configuration import IntegrationConfig, require_legacy_migration
from .target_defaults import has_target_default

WAREHOUSE_TASK_ID = "yp-review-20261031-warehouse"
WAREHOUSE_TASK_SETTING = "integration-config:" + WAREHOUSE_TASK_ID
WAREHOUSE_FLAGS = (
    "Model.FAllowMinusQty", "Model.FIsOpenLocation",
    "Model.FNotExpQty", "Model.FAvailableAlert",
)


def upgrade_warehouse_flags(value: dict, catalog: dict) -> dict:
    require_legacy_migration(value)
    if value.get("id") != WAREHOUSE_TASK_ID or value.get("target_type") != "warehouse":
        raise ValueError("Only the confirmed YP warehouse task can be upgraded")
    if (catalog.get("form_id") != "BD_STOCK"
            or catalog.get("profile_id") != value.get("target_profile_id")
            or catalog.get("account_id") != value.get("target_account")
            or catalog.get("source") != "Kingdee.QueryBusinessInfo"):
        raise ValueError("Warehouse metadata must match the saved target binding")
    existing = {str(m.get("target", "")).casefold() for m in value.get("mappings", [])}
    missing = [path for path in WAREHOUSE_FLAGS if path.casefold() not in existing]
    if not missing:
        return deepcopy(value)
    fields = {f["path"]: f for f in catalog.get("fields", [])}
    candidate = deepcopy(value)
    evidence = candidate.setdefault("target_options", {}).setdefault("target_default_evidence", {})
    for path in missing:
        field = fields.get(path, {})
        raw = str(field.get("metadata_default", "")).casefold()
        if (not has_target_default(field) or field.get("value_type") != "boolean"
                or raw not in {"true", "false"}):
            raise ValueError(f"Missing verified boolean default for {path}")
        default = raw == "true"
        candidate.setdefault("mappings", []).append({
            "target": path, "expression": {"kind": "constant", "value": default},
            "target_type": "boolean", "required": False, "scope": "header",
            "use_target_default": True,
        })
        evidence[path] = (
            f"QueryBusinessInfo DefValue={raw}; API omission behavior may be unknown; "
            "use_target_default omits the field from Save. "
            "Editable constant/variable; no historical row values copied."
        )
    candidate["target_options"]["target_metadata_review"] = deepcopy(catalog)
    candidate["target_options"]["warehouse_flags_contract"] = {
        "version": 1, "added_fields": missing, "initial_mode": "target_default",
        "target_written": False, "historical_values_migrated": False,
    }
    candidate["version"] = int(value["version"]) + 1
    # Validate shape without normalizing or overwriting unrelated user settings.
    IntegrationConfig.from_dict(candidate)
    return candidate

