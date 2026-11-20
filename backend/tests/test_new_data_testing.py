from __future__ import annotations

from copy import deepcopy

import pytest

from jev_workspace.core.integrations.new_data_testing import activate_new_data_testing


def supplier_task() -> dict:
    return {
        "id": "yp-review-20261031-supplier",
        "name": "YP supplier",
        "target_system": "kingdee",
        "target_type": "supplier",
        "source_id": "yp-review-20261031",
        "source_database": "YP",
        "target_account": "account",
        "target_profile_id": "target",
        "execution_mode": "manual",
        "schedule": "",
        "enabled": False,
        "status": "saved",
        "source_entities": [
            {
                "kind": "table",
                "schema": "dbo",
                "name": "MMV",
                "alias": "MMV",
                "key": "RecordID",
                "version_column": "",
            }
        ],
        "joins": [],
        "filters": [],
        "mappings": [
            {
                "target": "Model.FNumber",
                "expression": {"kind": "field", "value": "MMV.vID"},
                "target_type": "text",
                "required": True,
                "scope": "header",
                "use_target_default": False,
            }
        ],
        "target_actions": ["Save", "Submit", "Audit"],
        "target_options": {
            "trigger_selector": "record_id",
            "pending_confirmations": [],
            "route_review": {"form_id": "BD_SUPPLIER"},
        },
        "version": 4,
        "remark": "",
        "detail_entity": "",
    }


def test_activation_marks_only_new_data_manual_testing_scope():
    activated = activate_new_data_testing(supplier_task())
    assert activated["enabled"] is True
    assert activated["status"] == "enabled"
    assert activated["version"] == 5
    assert activated["target_options"]["new_data_testing"] == {
        "version": 1,
        "scope": "new_source_records_only",
        "historical_import_validation": "excluded_by_user_scope",
        "activation_mode": "manual_user_testing",
        "activated_on": "2026-11-20",
        "target_written": False,
        "user_acceptance_pending": True,
    }
    assert activate_new_data_testing(activated) == activated


def test_activation_rejects_pending_or_nonproduction_tasks():
    pending = supplier_task()
    pending["target_options"]["pending_confirmations"] = ["not confirmed"]
    with pytest.raises(ValueError, match="pending confirmations"):
        activate_new_data_testing(pending)

    legacy = deepcopy(supplier_task())
    legacy["id"] = "apifox-test-supplier-20261107"
    with pytest.raises(ValueError, match="production tasks"):
        activate_new_data_testing(legacy)
