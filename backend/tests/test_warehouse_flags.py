from copy import deepcopy

import pytest

from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.kingdee.catalog import target_fields
from jev_workspace.core.integrations.preview import build_read_plan, preview_rows
from jev_workspace.core.integrations.warehouse_flags import (
    WAREHOUSE_FLAGS,
    upgrade_warehouse_flags,
)
from jev_workspace.target_catalog import merge_target_metadata


def fixture():
    values = {"FNumber": "WH-NEW", "FName": "New warehouse", "FStockProperty": "1", "FStockStatusType": "0,1", "FLocListFormatter": "3"}
    task = {"id": "yp-review-20261031-warehouse", "name": "Warehouse", "target_system": "kingdee", "target_type": "warehouse", "source_id": "yp", "source_database": "YP", "target_account": "account", "target_profile_id": "profile", "execution_mode": "manual", "schedule": "", "enabled": True, "status": "enabled", "source_entities": [{"kind": "table", "schema": "dbo", "name": "WMWH", "key": "RecordID"}], "joins": [], "filters": [], "mappings": [{"target": "Model."+key, "expression": {"kind": "constant", "value": value}, "target_type": "text", "scope": "header", "required": True, "use_target_default": False} for key, value in values.items()], "target_actions": ["Save"], "target_options": {"shared_context": {"constants": {}, "variables": {}}, "custom_user_option": {"untouched": True}}, "version": 12, "remark": "Keep user text"}
    remote = {"Entrys": [{"Key": "FBillHead", "EntityType": "HeadEntity", "Fields": [{"Key": path.split('.')[-1], "Name": path, "DefValue": "True" if path.endswith("FAvailableAlert") else "False", "MustInput": 0, "FieldType": 175, "ElementType": 8, "IsNewVisible": True, "IsNewLock": False} for path in WAREHOUSE_FLAGS]}]}
    catalog = {**merge_target_metadata("warehouse", remote), "form_id": "BD_STOCK", "account_id": "account", "profile_id": "profile", "source": "Kingdee.QueryBusinessInfo"}
    # Synthetic target operation evidence; QueryBusinessInfo alone is insufficient.
    for field in catalog["fields"]:
        field["default_evidence"] = {"api_omission_allowed": True, "source": "test.target.operation"}
    return task, catalog


def payload(task):
    config = IntegrationConfig.from_dict(task)
    plan = build_read_plan(config, {"WMWH": [{"name": "RecordID", "type": "int"}]})
    result = preview_rows(config, plan, [{"WMWH.RecordID": 1}])
    assert result["errors"] == []
    return result["documents"][0]["data"]


def test_all_switches_are_optional_boolean_catalog_fields():
    fields = {f.path: f for f in target_fields("kingdee", "warehouse")}
    for path in WAREHOUSE_FLAGS:
        assert fields[path].value_type == "boolean"
        assert fields[path].scope == "header"
        assert fields[path].required is False


def test_live_defaults_added_without_changing_existing_payload_or_configuration():
    original, catalog = fixture()
    before = deepcopy(original)
    upgraded = upgrade_warehouse_flags(original, catalog)
    assert original == before
    assert upgraded["version"] == 13
    assert upgraded["mappings"][:len(original["mappings"])] == original["mappings"]
    for key in original:
        if key not in {"version", "mappings", "target_options"}:
            assert upgraded[key] == original[key]
    assert upgraded["target_options"]["custom_user_option"] == original["target_options"]["custom_user_option"]
    assert payload(upgraded) == payload(original)
    assert all(row["use_target_default"] for row in upgraded["mappings"][-4:])
    assert [row["expression"]["value"] for row in upgraded["mappings"][-4:]] == [False, False, False, True]
    assert upgrade_warehouse_flags(upgraded, catalog) == upgraded


@pytest.mark.parametrize("mode", ["constant", "shared_constant", "variable"])
def test_constant_and_variable_switches_emit_native_boolean(mode):
    original, catalog = fixture()
    task = upgrade_warehouse_flags(original, catalog)
    mapping = next(m for m in task["mappings"] if m["target"] == WAREHOUSE_FLAGS[0])
    mapping["use_target_default"] = False
    mapping["expression"] = {"kind": "constant", "value": True}
    if mode != "constant":
        task["target_options"]["shared_context"]["constants"]["allow_negative"] = {"type": "boolean", "value": True}
        name = "allow_negative"
        if mode == "variable":
            task["target_options"]["shared_context"]["variables"]["negative_switch"] = {"type": "boolean", "expression": "任务.allow_negative"}
            name = "negative_switch"
        mapping["expression"] = {"kind": "variable", "value": "任务."+name}
    assert payload(task)["Model"]["FAllowMinusQty"] is True


def test_existing_user_mapping_is_never_replaced():
    original, catalog = fixture()
    existing = {"target": WAREHOUSE_FLAGS[0], "expression": {"kind": "constant", "value": True}, "target_type": "boolean", "required": False, "scope": "header", "use_target_default": False}
    original["mappings"].append(existing)
    upgraded = upgrade_warehouse_flags(original, catalog)
    assert next(m for m in upgraded["mappings"] if m["target"] == WAREHOUSE_FLAGS[0]) == existing
    assert len(upgraded["target_options"]["warehouse_flags_contract"]["added_fields"]) == 3


@pytest.mark.parametrize("change", ["account", "type", "default", "unavailable"])
def test_unverified_default_or_binding_fails_closed(change):
    task, catalog = fixture()
    field = next(f for f in catalog["fields"] if f["path"] == WAREHOUSE_FLAGS[0])
    if change == "account":
        catalog["account_id"] = "another-account"
    elif change == "type":
        field["value_type"] = "text"
    elif change == "default":
        field["metadata_default"] = ""
    else:
        field["available"] = False
    with pytest.raises(ValueError):
        upgrade_warehouse_flags(task, catalog)


def test_legacy_migration_honors_explicit_target_omission_prohibition():
    task, catalog = fixture()
    for field in catalog["fields"]:
        field["default_evidence"] = {"api_omission_allowed": False, "source":"test.target.operation"}
    with pytest.raises(ValueError, match="Missing verified"):
        upgrade_warehouse_flags(task, catalog)
