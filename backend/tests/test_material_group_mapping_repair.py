"""Pure mapping regression: no source database or Kingdee connection is used."""
from copy import deepcopy
import importlib.util
from pathlib import Path

import pytest

from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.preview import build_read_plan, preview_rows
from jev_workspace.core.api.integration_trigger import _external_writeback_payload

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
           {"name": "kgCode", "type": "bigint"}]


def preview(task, remark, *, parent_id=None, parent_kg=None, current_id="0101"):
    config = IntegrationConfig.from_dict(task)
    plan = build_read_plan(config, {"WMMG": COLUMNS, "parent_group": COLUMNS})
    result = preview_rows(config, plan, [{
        "WMMG.RecordID": 1, "WMMG.rem": remark, "WMMG.mgID": current_id,
        "WMMG.pmgID": parent_id, "WMMG.kgCode": 987654,
        "parent_group.mgID": parent_id if parent_kg is not None else None,
        "parent_group.kgCode": parent_kg,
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
    affected = {"mappings", "source_entities", "joins", "filters"}
    assert {k: v for k, v in changed.items() if k not in affected} == {
        k: v for k, v in task.items() if k not in affected}
    assert changed["source_entities"][:1] == task["source_entities"]
    assert len(changed["joins"]) == len(changed["filters"]) == 1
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


def test_child_uses_parent_kgcode_not_current_kgcode():
    task = module.repair(fixture(), COLUMNS)
    data = payload(task, "Child", parent_id="01", parent_kg=110118)
    assert data["FParentId"] == 110118
    assert "GroupPkId" not in data
    config = IntegrationConfig.from_dict(task)
    plan = build_read_plan(config, {"WMMG": COLUMNS, "parent_group": COLUMNS})
    assert "LEFT JOIN [dbo].[WMMG] AS [parent_group]" in plan.sql
    assert "[WMMG].[pmgID] = [parent_group].[mgID]" in plan.sql


@pytest.mark.parametrize("parent_id", [None, "", "  "])
def test_blank_parent_means_root(parent_id):
    task = module.repair(fixture(), COLUMNS)
    assert payload(task, None, parent_id=parent_id)["FParentId"] == 0


@pytest.mark.parametrize("parent_kg", [None, 0, -1])
def test_parent_without_positive_fid_is_not_silently_sent_as_root(parent_kg):
    task = module.repair(fixture(), COLUMNS)
    result = preview(task, None, parent_id="01", parent_kg=parent_kg)
    assert result["documents"] == []
    assert result["status"] == "empty"


def test_self_parent_is_not_sent():
    task = module.repair(fixture(), COLUMNS)
    assert preview(task, None, parent_id="01", parent_kg=110118, current_id="01")["documents"] == []


def test_prior_unapplied_placeholder_becomes_parent_lookup():
    task = fixture()
    task["mappings"].append({"target": "FParentId", "target_type": "integer",
        "scope": "header", "required": False, "use_target_default": True,
        "expression": {"kind": "constant"}})
    changed = module.repair(task, COLUMNS)
    assert len(changed["mappings"]) == 5
    assert payload(changed, "note", parent_id="01", parent_kg=110118)["FParentId"] == 110118


def test_alias_conflict_is_not_overwritten():
    task = fixture()
    task["source_entities"].append({"name": "AnotherTable", "alias": "parent_group"})
    with pytest.raises(ValueError, match="alias already exists"):
        module.repair(task, COLUMNS)


def test_missing_hierarchy_columns_require_review():
    with pytest.raises(ValueError, match="mgID/pmgID"):
        module.repair(fixture(), [{"name": "rem", "type": "nvarchar"}])


def test_save_return_identifies_current_row_for_nx_kgcode_writeback():
    result = _external_writeback_payload({
        "source_system": "nx-task:" + module.TASK_ID, "source_record_id": "9001",
        "source_document_no": "NEW", "document_type": "material_group",
        "status": "saved", "kingdee_save_status": "success", "kingdee_fid": "120001",
    })
    assert result["record_id"] == "9001"
    assert result["kingdee_fid"] == "120001"
    assert result["kingdee_save_status"] == "success"
    assert result["nx_writeback_persisted"] is False


def test_other_task_cannot_be_changed():
    task = fixture()
    task["id"] = "other"
    with pytest.raises(ValueError, match="named material-group"):
        module.repair(task, COLUMNS)
