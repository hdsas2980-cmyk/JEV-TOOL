"""Explicit activation contract for user-driven testing of new YP records."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from jev_workspace.core.integrations.configuration import (
    IntegrationConfig,
    require_legacy_migration,
)

PRODUCTION_TASK_IDS = (
    "yp-review-20261031-material_group",
    "yp-review-20261031-unit_group",
    "yp-review-20261031-unit",
    "yp-review-20261031-warehouse",
    "yp-review-20261031-supplier",
    "yp-review-20261031-material",
    "yp-review-20261031-purchase_order",
    "yp-review-20261031-purchase_in_stock",
    "yp-review-20261031-purchase_return",
    "yp-review-20261031-other_out_stock",
    "yp-review-20261031-production_return",
)
TASK_SETTINGS = tuple("integration-config:" + task_id for task_id in PRODUCTION_TASK_IDS)
CONTRACT_VERSION = 1


def activate_new_data_testing(value: dict[str, Any]) -> dict[str, Any]:
    """Enable one reviewed production task without validating historical rows.

    The caller must run the normal dependency, trigger and target-structure
    gates before applying this state change.  This function deliberately does
    not contact either database and never starts a target operation.
    """
    require_legacy_migration(value)

    original = deepcopy(value)
    candidate = deepcopy(value)
    task_id = str(candidate.get("id") or "")
    if task_id not in PRODUCTION_TASK_IDS:
        raise ValueError("new-data testing only accepts confirmed YP production tasks")

    config = IntegrationConfig.from_dict(candidate)
    pending = config.target_options.get("pending_confirmations")
    if pending not in (None, []):
        raise ValueError("task still has pending confirmations")
    if not config.target_profile_id:
        raise ValueError("task has no target profile")
    if not config.source_entities or not config.mappings:
        raise ValueError("task source or mappings are incomplete")
    if config.target_options.get("trigger_selector") not in {"record_id", "business_no"}:
        raise ValueError("task trigger selector is incomplete")

    required_contracts = {
        "material": ("material_category_contract", "single_unit_contract"),
        "unit_group": ("unit_group_precision_contract",),
        "unit": ("unit_conversion_contract",),
        "purchase_order": ("single_unit_contract",),
        "purchase_in_stock": ("single_unit_contract",),
        "purchase_return": ("single_unit_contract",),
        "other_out_stock": ("single_unit_contract",),
        "production_return": ("single_unit_contract",),
    }.get(config.target_type, ())
    missing = [name for name in required_contracts if not isinstance(config.target_options.get(name), dict)]
    if missing:
        raise ValueError("task is missing confirmed contracts: " + ", ".join(missing))

    options = candidate.setdefault("target_options", {})
    options["new_data_testing"] = {
        "version": CONTRACT_VERSION,
        "scope": "new_source_records_only",
        "historical_import_validation": "excluded_by_user_scope",
        "activation_mode": "manual_user_testing",
        "activated_on": "2026-11-20",
        "target_written": False,
        "user_acceptance_pending": True,
    }
    candidate["enabled"] = True
    candidate["status"] = "enabled"

    note = (
        "2026-11-20：按用户确认仅面向后续新填报数据逐项测试；"
        "历史导入记录不作为任务正确性门禁，激活本身不执行目标写入。"
    )
    remarks = [line for line in str(candidate.get("remark") or "").splitlines() if line]
    if note not in remarks:
        candidate["remark"] = "\n".join([*remarks, note])

    if candidate == original:
        return original
    candidate["version"] = int(original.get("version", 1)) + 1
    return IntegrationConfig.from_dict(candidate).to_dict()
