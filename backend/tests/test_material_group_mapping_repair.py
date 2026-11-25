"""Pure mapping regression: no source database or Kingdee connection is used."""
from copy import deepcopy
import importlib.util
from pathlib import Path

import pytest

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


COLUMNS = [{"name": "RecordID", "type": "bigint"}, {"name": "rem", "type": "nvarchar"}]


def payload(task, remark):
    config = IntegrationConfig.from_dict(task)
    plan = build_read_plan(config, {"WMMG": COLUMNS})
    result = preview_rows(config, plan, [{"WMMG.RecordID": 1, "WMMG.rem": remark}])
    assert result["errors"] == []
    assert result["target_written"] is False
    return result["documents"][0]["data"]


def test_only_missing_rows_added_and_repeat_is_noop():
    task = fixture()
    original = deepcopy(task)
    changed = module.repair(task, COLUMNS)
    assert task == original
    assert changed["mappings"][:3] == task["mappings"]
    assert len(changed["mappings"]) == 5
    assert {k: v for k, v in changed.items() if k != "mappings"} == {
        k: v for k, v in task.items() if k != "mappings"}
    assert module.repair(changed, COLUMNS) == changed


@pytest.mark.parametrize("remark", [None, "", "中文描述", "Preserve  spaces  "])
def test_description_is_text_and_default_parent_is_not_emitted(remark):
    task = module.repair(fixture(), COLUMNS)
    data = payload(task, remark)
    assert data["FDescription"] == (None if remark in (None, "") else remark)
    assert "FParentId" not in data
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
    with pytest.raises(ValueError, match="WMMG.rem"):
        module.repair(fixture(), columns)


def test_other_task_cannot_be_changed():
    task = fixture()
    task["id"] = "other"
    with pytest.raises(ValueError, match="named material-group"):
        module.repair(task, COLUMNS)
