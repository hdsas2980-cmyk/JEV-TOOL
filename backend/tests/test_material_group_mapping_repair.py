"""Pure mapping regression: no source database or Kingdee connection is used."""
import importlib.util
from copy import deepcopy
from pathlib import Path

import pytest

from jev_workspace.core.api.integration_trigger import _external_writeback_payload
from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.preview import build_read_plan, preview_rows

spec = importlib.util.spec_from_file_location("group_repair", Path(__file__).resolve().parents[2]
                                            / "scripts" / "repair_material_group_mappings.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def fixture():
    return {
        "id": module.TASK_ID, "name": "Group", "target_system": "kingdee",
        "target_type": "material_group", "source_id": "yp", "source_database": "YP",
        "target_account": "test", "target_profile_id": "profile", "version": 13,
        "status": "enabled", "enabled": True, "target_actions": ["Save"],
        "source_entities": [{"kind": "table", "schema": "dbo", "name": "WMMG",
                             "alias": "WMMG", "key": "RecordID"}],
        "mappings": [{"target": path, "expression": {"kind": "constant", "value": value},
                      "target_type": "text", "scope": "header", "required": True,
                      "use_target_default": False}
                     for path, value in {"GroupFieldKey": "FMaterialGroup", "FNumber": "NEW",
                                         "FName": "New group"}.items()],
        "target_options": {}, "remark": "Keep user note",
    }


COLUMNS = [{"name": "RecordID", "type": "bigint"}, {"name": "rem", "type": "nvarchar"},
           {"name": "mgID", "type": "nvarchar"}, {"name": "pmgID", "type": "nvarchar"},
           {"name": "kdCode", "type": "bigint"}, {"name": "kdCode2", "type": "bigint"}]


def preview(task, remark, *, parent_id=None, parent_fid=None, current_id="0101"):
    config = IntegrationConfig.from_dict(task)
    plan = build_read_plan(config, {"WMMG": COLUMNS})
    result = preview_rows(config, plan, [{
        "WMMG.RecordID": 1, "WMMG.rem": remark, "WMMG.mgID": current_id,
        "WMMG.pmgID": parent_id, "WMMG.kdCode": 987654,
        "WMMG.kdCode2": parent_fid,
    }])
    assert result["errors"] == []
    assert result["target_written"] is False
    return result


def payload(task, remark, **kwargs):
    result = preview(task, remark, **kwargs)
    return result["documents"][0]["data"]


def test_only_missing_rows_added_and_repeat_is_noop():
    task = fixture()
    original = deepcopy(task)
    changed = module.repair(task, COLUMNS)
    assert task == original
    assert changed["mappings"][:3] == task["mappings"]
    assert len(changed["mappings"]) == 5
    affected = {"mappings", "filters"}
    assert {k: v for k, v in changed.items() if k not in affected} == {
        k: v for k, v in task.items() if k not in affected}
    assert changed["source_entities"] == task["source_entities"]
    assert "joins" not in changed
    assert len(changed["filters"]) == 1
    assert module.repair(changed, COLUMNS) == changed


@pytest.mark.parametrize("remark", [None, "", "中文描述", "Preserve  spaces  "])
def test_description_is_text_and_root_parent_is_zero(remark):
    task = module.repair(fixture(), COLUMNS)
    data = payload(task, remark)
    assert data["FDescription"] == (None if remark in (None, "") else remark)
    assert data["FParentId"] == 0
    assert data["FName"] == "New group"
    assert "Model" not in data


def test_explicit_parent_is_an_integer_and_existing_mapping_is_preserved():
    task = module.repair(fixture(), COLUMNS)
    parent = next(m for m in task["mappings"] if m["target"] == "FParentId")
    parent.update(expression={"kind": "constant", "value": 110118}, use_target_default=False)
    assert payload(task, "note")["FParentId"] == 110118
    assert type(payload(task, "note")["FParentId"]) is int
    assert module.repair(task, COLUMNS) == task


@pytest.mark.parametrize("columns", [[], [{"name": "rem", "type": "bigint"}]])
def test_missing_or_nontext_remark_is_not_guessed(columns):
    task = fixture()
    task["mappings"].append({"target": "FParentId", "target_type": "integer",
        "scope": "header", "required": False, "use_target_default": False,
        "expression": {"kind": "constant", "value": 0}})
    with pytest.raises(ValueError, match="WMMG.rem"):
        module.repair(task, columns)


def test_child_uses_kdcode2_not_current_kdcode_without_self_join():
    task = module.repair(fixture(), COLUMNS)
    data = payload(task, "Child", parent_id="01", parent_fid=110118)
    assert data["FParentId"] == 110118
    assert "GroupPkId" not in data
    config = IntegrationConfig.from_dict(task)
    plan = build_read_plan(config, {"WMMG": COLUMNS})
    assert "JOIN" not in plan.sql
    assert "[WMMG].[kdCode2]" in plan.sql
    assert "kgCode" not in plan.sql


@pytest.mark.parametrize("parent_id", [None, "", "  "])
def test_blank_parent_means_root(parent_id):
    task = module.repair(fixture(), COLUMNS)
    assert payload(task, None, parent_id=parent_id)["FParentId"] == 0


@pytest.mark.parametrize("parent_fid", [None, 0, -1])
def test_parent_without_positive_fid_is_not_silently_sent_as_root(parent_fid):
    task = module.repair(fixture(), COLUMNS)
    result = preview(task, None, parent_id="01", parent_fid=parent_fid)
    assert result["documents"] == []
    assert result["status"] == "empty"


def test_self_parent_is_not_sent():
    task = module.repair(fixture(), COLUMNS)
    assert preview(task, None, parent_id="01", parent_fid=110118, current_id="01")["documents"] == []


def test_prior_unapplied_placeholder_uses_current_rows_parent_fid():
    task = fixture()
    task["mappings"].append({"target": "FParentId", "target_type": "integer",
        "scope": "header", "required": False, "use_target_default": True,
        "expression": {"kind": "constant"}})
    changed = module.repair(task, COLUMNS)
    assert len(changed["mappings"]) == 5
    assert payload(changed, "note", parent_id="01", parent_fid=110118)["FParentId"] == 110118


def test_existing_alias_is_untouched_and_no_parent_alias_is_added():
    task = fixture()
    task["source_entities"].append({"name": "AnotherTable", "alias": "parent_group"})
    task["joins"] = [{"left_entity": "WMMG", "left_field": "RecordID", "join_type": "LEFT",
                      "right_entity": "parent_group", "right_field": "RecordID"}]
    changed = module.repair(task, COLUMNS)
    assert changed["source_entities"] == task["source_entities"]
    assert changed["joins"] == task["joins"]


def test_missing_hierarchy_columns_require_review():
    with pytest.raises(ValueError, match="mgID/pmgID"):
        module.repair(fixture(), [c for c in COLUMNS if c["name"] != "pmgID"])


@pytest.mark.parametrize("field_type", [None, "nvarchar", "varchar", "bit", "float"])
def test_missing_or_incompatible_new_field_never_falls_back_to_legacy(field_type):
    columns = [c for c in COLUMNS if c["name"] != "kdCode2"]
    columns.extend({"name": name, "type": "bigint"} for name in ("kgCode", "kgCode2", "pkdCode"))
    if field_type is not None:
        columns.append({"name": "kdCode2", "type": field_type})
    with pytest.raises(ValueError, match=r"WMMG.kdCode2 must exist and be numeric"):
        module.repair(fixture(), columns)


def test_managed_mapping_rechecks_schema_on_second_run():
    changed = module.repair(fixture(), COLUMNS)
    with pytest.raises(ValueError, match=r"WMMG.kdCode2"):
        module.repair(changed, [c for c in COLUMNS if c["name"] != "kdCode2"])


@pytest.mark.parametrize("legacy", ["kgCode", "kgCode2", "pkdCode", "KGCODE"])
@pytest.mark.parametrize("owner", ["WMMG", "parent_group"])
def test_legacy_parent_mapping_requires_explicit_review(legacy, owner):
    task = fixture()
    if owner != "WMMG":
        task["source_entities"].append({"name": "WMMG", "alias": owner})
    task["mappings"].append({"target": "FParentId", "target_type": "integer",
        "scope": "header", "required": False, "use_target_default": False,
        "expression": {"kind": "field", "value": owner + "." + legacy}})
    original = deepcopy(task)
    with pytest.raises(ValueError, match="Legacy WMMG identity field"):
        module.repair(task, COLUMNS)
    assert task == original


@pytest.mark.parametrize("location", ["filters", "joins"])
def test_legacy_filter_or_join_is_not_silently_retained(location):
    task = fixture()
    if location == "filters":
        task["filters"] = [module.node("comparison", "gt",
            module.node("field", "WMMG.kgCode"), module.node("constant", 0))]
    else:
        task["source_entities"].append({"name": "WMMG", "alias": "parent_group"})
        task["joins"] = [{"left_entity": "WMMG", "left_field": "kgCode",
                          "right_entity": "parent_group", "right_field": "kgCode",
                          "join_type": "LEFT"}]
    with pytest.raises(ValueError, match="Legacy WMMG identity field"):
        module.repair(task, COLUMNS)


def test_existing_filters_and_custom_parent_mapping_are_preserved():
    task = fixture()
    task["filters"] = [module.node("comparison", "gt",
        module.node("field", "WMMG.RecordID"), module.node("constant", 0))]
    changed = module.repair(task, COLUMNS)
    assert changed["filters"][:-1] == task["filters"]
    task["mappings"].append({"target": "FParentId", "target_type": "integer",
        "scope": "header", "required": False, "use_target_default": False,
        "expression": {"kind": "constant", "value": 110118}})
    changed = module.repair(task, [c for c in COLUMNS if c["name"] != "kdCode2"])
    assert changed["mappings"][:-1] == task["mappings"]
    assert changed["filters"] == task["filters"]


def test_save_return_identifies_current_row_for_nx_kdcode_writeback():
    result = _external_writeback_payload({
        "source_system": "nx-task:" + module.TASK_ID, "source_record_id": "9001",
        "source_document_no": "NEW", "document_type": "material_group",
        "status": "saved", "kingdee_save_status": "success", "kingdee_fid": "120001",
    })
    assert result["record_id"] == "9001"
    assert result["kingdee_fid"] == "120001"
    assert result["delivery_status"] == "saved"
    assert "kingdee_save_status" not in result
    assert "nx_writeback_persisted" not in result
    assert result["message"] == "新增成功。"


def test_other_task_cannot_be_changed():
    task = fixture()
    task["id"] = "other"
    with pytest.raises(ValueError, match="named material-group"):
        module.repair(task, COLUMNS)


def saved_fixture(original, desired):
    from jev_workspace.configuration_review import preserve_confirmation_audit
    actual = preserve_confirmation_audit(original, IntegrationConfig.from_dict(desired).to_dict())
    actual.update(version=original["version"] + 2, enabled=desired["enabled"],
                  status="enabled" if desired["enabled"] else "saved")
    return actual


def test_readback_accepts_server_audit_invalidation_without_retry():
    original = fixture()
    original["target_options"] = {
        "route_review": {"form_id": "BD_MATERIAL", "state": "confirmed"},
        "confirmation_records": [
            {"item": name, "confirmed": True, "evidence": "Prior user review",
             "confirmed_at": "2026-11-01T00:00:00+00:00", "confirmed_by": "administrator"}
            for name in ("second", "first")],
        "pending_confirmations": [],
    }
    desired = module.repair(original, COLUMNS)
    actual = saved_fixture(original, desired)
    assert all(not row["confirmed"] for row in actual["target_options"]["confirmation_records"])
    assert "state" not in actual["target_options"]["route_review"]
    actual["target_options"]["pending_confirmations"].reverse()
    module.verify_applied_configuration(original, desired, actual)
    assert all(row["confirmed"] for row in original["target_options"]["confirmation_records"])


@pytest.mark.parametrize("mutation", ["parent", "filter", "enabled", "version", "note"])
def test_readback_refuses_unexpected_configuration_drift(mutation):
    original = fixture()
    desired = module.repair(original, COLUMNS)
    actual = saved_fixture(original, desired)
    if mutation == "parent":
        next(m for m in actual["mappings"] if m["target"] == "FParentId")["expression"] = {"kind": "constant", "value": 0}
    elif mutation == "filter":
        actual["filters"] = []
    elif mutation == "enabled":
        actual["enabled"] = False
    elif mutation == "version":
        actual["version"] = original["version"]
    else:
        actual["remark"] = "Concurrent edit"
    with pytest.raises(RuntimeError, match="Read-back"):
        module.verify_applied_configuration(original, desired, actual)


def test_readback_accepts_single_explicit_publish_version():
    original = fixture()
    original.update(revision=17, published_version=13, has_unpublished_changes=False)
    desired = module.repair(original, COLUMNS)
    actual = saved_fixture(original, desired)
    actual.update(version=14, published_version=14, revision=19, has_unpublished_changes=False)
    module.verify_applied_configuration(original, desired, actual)


@pytest.mark.parametrize("state", ["pending", "unpublished"])
def test_readback_rejects_unpublished_repair(state):
    original = fixture()
    desired = module.repair(original, COLUMNS)
    actual = saved_fixture(original, desired)
    actual.update(published_version=None if state == "unpublished" else actual["version"],
                  revision=19, has_unpublished_changes=state == "pending")
    with pytest.raises(RuntimeError, match="not the published"):
        module.verify_applied_configuration(original, desired, actual)
