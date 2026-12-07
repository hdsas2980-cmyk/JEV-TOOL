from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.evaluation import evaluate
from jev_workspace.core.integrations.preview import target_value
from jev_workspace.core.integrations.targets import TargetProfiles
from jev_workspace.core.integrations.unit_conversion import (
    UNIT_GROUP_TASK_SETTING,
    UNIT_TASK_SETTING,
    upgrade_unit_group_task_config,
    upgrade_unit_task_config,
)


def unit_task() -> dict:
    return {
        "id": "yp-review-20261031-unit",
        "name": "YP unit",
        "target_system": "kingdee",
        "target_type": "unit",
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
                "kind": "table", "schema": "dbo", "name": "UNITTABLE",
                "alias": "", "key": "RecordID", "version_column": "LastEditTime",
            },
            {
                "kind": "table", "schema": "dbo", "name": "UNITGROUP",
                "alias": "groups", "key": "RecordID", "version_column": "",
            },
        ],
        "joins": [{
            "left_entity": "UNITTABLE", "left_field": "UnitGroupID",
            "join_type": "INNER", "right_entity": "groups", "right_field": "uGroupID",
        }],
        "filters": [
            {
                "kind": "comparison", "value": "eq",
                "args": [
                    {"kind": "field", "value": "UNITTABLE.RTID"},
                    {"kind": "constant", "value": 256},
                ],
            },
            {
                "kind": "comparison", "value": "ne",
                "args": [
                    {"kind": "field", "value": "UNITTABLE.UnitID"},
                    {"kind": "field", "value": "groups.UnitID"},
                ],
            },
        ],
        "mappings": [
            {
                "target": "Model.FNumber",
                "expression": {"kind": "field", "value": "UNITTABLE.UnitID"},
                "target_type": "text", "required": True, "scope": "header",
                "use_target_default": False,
            },
            {
                "target": "Model.FName",
                "expression": {"kind": "field", "value": "UNITTABLE.UnitName"},
                "target_type": "text", "required": True, "scope": "header",
                "use_target_default": False,
            },
        ],
        "target_actions": ["Save", "Submit", "Audit"],
        "target_options": {
            "target_metadata_review": {"fields": ["stale"]},
            "route_review": {"form_id": "BD_UNIT"},
        },
        "version": 9,
        "remark": "existing review",
        "detail_entity": "",
    }


def unit_group_task() -> dict:
    return {
        "id": "yp-review-20261031-unit_group",
        "name": "YP unit group",
        "target_system": "kingdee",
        "target_type": "unit_group",
        "source_id": "yp-review-20261031",
        "source_database": "YP",
        "target_account": "account",
        "target_profile_id": "target",
        "execution_mode": "manual",
        "schedule": "",
        "enabled": True,
        "status": "enabled",
        "source_entities": [
            {
                "kind": "table", "schema": "dbo", "name": "UNITGROUP",
                "alias": "UNITGROUP", "key": "uGroupID",
                "version_column": "LastEditTime",
            }
        ],
        "joins": [],
        "filters": [],
        "mappings": [
            {
                "target": "Model.FNumber",
                "expression": {"kind": "field", "value": "UNITGROUP.uGroupID"},
                "target_type": "text", "required": True, "scope": "header",
                "use_target_default": False,
            },
            {
                "target": "Model.FName",
                "expression": {"kind": "field", "value": "UNITGROUP.uGroupName"},
                "target_type": "text", "required": True, "scope": "header",
                "use_target_default": False,
            },
            {
                "target": "Model.FBaseUnitNumber",
                "expression": {"kind": "field", "value": "UNITGROUP.UnitID"},
                "target_type": "text", "required": True, "scope": "header",
                "use_target_default": False,
            },
            {
                "target": "Model.FBaseUnitName",
                "expression": {"kind": "field", "value": "UNITGROUP.UnitName"},
                "target_type": "text", "required": True, "scope": "header",
                "use_target_default": False,
            },
            {
                "target": "Model.FRoundType",
                "expression": {"kind": "constant", "value": "1"},
                "target_type": "text", "required": True, "scope": "header",
                "use_target_default": True,
            },
        ],
        "target_actions": ["Save"],
        "target_options": {
            "target_metadata_review": {"fields": ["stale"]},
            "route_review": {"form_id": "BD_UNITGROUP"},
        },
        "version": 15,
        "remark": "existing unit-group review",
        "detail_entity": "",
    }


def test_upgrade_uses_single_unittable_and_complete_conversion_contract_idempotently():
    upgraded = upgrade_unit_task_config(unit_task())
    assert upgraded["version"] == 10
    assert upgraded["enabled"] is False and upgraded["status"] == "saved"
    assert len(upgraded["source_entities"]) == 1
    assert upgraded["source_entities"][0]["name"] == "UNITTABLE"
    assert upgraded["joins"] == []
    assert not any("groups." in json.dumps(item) for item in upgraded["filters"])
    mappings = {item["target"]: item for item in upgraded["mappings"]}
    assert mappings["Model.SubHeadEntity.FCurrentUnitId.FNumber"]["expression"] == {
        "kind": "field", "value": "UNITTABLE.UnitID"
    }
    assert mappings["Model.SubHeadEntity.FDestUnitId.FNumber"]["expression"] == {
        "kind": "field", "value": "UNITTABLE.UnitID2"
    }
    assert mappings["Model.SubHeadEntity.FConvertDenominator"]["expression"] == {
        "kind": "field", "value": "UNITTABLE.convertD"
    }
    assert mappings["Model.SubHeadEntity.FConvertNumerator"]["expression"] == {
        "kind": "field", "value": "UNITTABLE.convertN"
    }
    assert mappings["Model.FPrecision"]["expression"] == {
        "kind": "field", "value": "UNITTABLE.UnitAcc"
    }
    assert mappings["Model.FIsBaseUnit"]["expression"] == {
        "kind": "constant", "value": False
    }
    assert "target_metadata_review" not in upgraded["target_options"]
    assert upgraded["target_options"]["unit_conversion_contract"] == {
        "version": 2,
        "source_table": "UNITTABLE",
        "base_unit_source_field": "UNITTABLE.UnitID2",
        "precision_source_field": "UNITTABLE.UnitAcc",
        "convert_type_values": {"固定": "0", "浮动": "1"},
        "unknown_convert_type": "fail_closed",
        "target_metadata_refresh_required": True,
        "target_written": False,
    }
    assert upgrade_unit_task_config(upgraded) == upgraded


def test_upgrade_unit_group_maps_precision_and_requires_fresh_review_idempotently():
    upgraded = upgrade_unit_group_task_config(unit_group_task())
    assert upgraded["version"] == 16
    assert upgraded["enabled"] is False and upgraded["status"] == "saved"
    mappings = {item["target"]: item for item in upgraded["mappings"]}
    assert mappings["Model.FPrecision"] == {
        "target": "Model.FPrecision",
        "expression": {"kind": "field", "value": "UNITGROUP.UnitAcc"},
        "target_type": "integer",
        "required": False,
        "scope": "header",
        "use_target_default": False,
    }
    assert "target_metadata_review" not in upgraded["target_options"]
    assert upgraded["target_options"]["unit_group_precision_contract"] == {
        "version": 1,
        "source_field": "UNITGROUP.UnitAcc",
        "target_field": "Model.FPrecision",
        "target_metadata_refresh_required": True,
        "target_written": False,
    }
    assert upgrade_unit_group_task_config(upgraded) == upgraded


def test_unit_group_precision_evaluates_as_integer():
    config = IntegrationConfig.from_dict(
        upgrade_unit_group_task_config(unit_group_task())
    )
    mapping = next(item for item in config.mappings if item.target == "Model.FPrecision")
    value = evaluate(mapping.expression, {"UNITGROUP.UnitAcc": 3}, {})
    assert target_value(value, "integer", required=False) == 3


def test_convert_type_accepts_only_confirmed_labels_and_fails_closed():
    config = IntegrationConfig.from_dict(upgrade_unit_task_config(unit_task()))
    mapping = next(
        item for item in config.mappings
        if item.target == "Model.SubHeadEntity.FConvertType"
    )
    assert evaluate(mapping.expression, {"UNITTABLE.ConverType": "固定"}, {}) == "0"
    assert evaluate(mapping.expression, {"UNITTABLE.ConverType": "浮动"}, {}) == "1"
    unknown = evaluate(mapping.expression, {"UNITTABLE.ConverType": "其他"}, {})
    assert unknown is None
    with pytest.raises(ValueError, match="必填值为空"):
        target_value(unknown, "text", required=True)


def unit_payload(*, current="U002", base="U001", group="G001"):
    return {
        "Model": {
            "FNumber": current,
            "FUnitGroupId": {"FNumber": group},
            "SubHeadEntity": {
                "FCurrentUnitId": {"FNumber": current},
                "FDestUnitId": {"FNumber": base},
                "FConvertType": "0",
                "FConvertDenominator": 1,
                "FConvertNumerator": 10,
            },
        }
    }


def test_unit_preflight_requires_group_and_base_then_checks_duplicate(monkeypatch):
    observed = []

    class Reader:
        def business_info(self, form):
            return {"Id": form, "PkFieldName": "FCustomIdentity", "Entrys": [{"Key": "Head", "EntityType": "HeadEntity", "Fields": []}]}

        def exact_code_exists(self, form_id, field, value):
            observed.append((form_id, field, value))
            return (form_id, value) in {
                ("BD_UNITGROUP", "G001"),
                ("BD_UNIT", "U001"),
            }

    targets = TargetProfiles(None)
    monkeypatch.setattr(targets, "readonly_inspection", lambda config: (Reader(), "binding"))
    targets.ensure_new_record(SimpleNamespace(target_type="unit"), unit_payload(), "BD_UNIT")
    assert observed == [
        ("BD_UNITGROUP", "FNumber", "G001"),
        ("BD_UNIT", "FNumber", "U001"),
        ("BD_UNIT", "FNumber", "U002"),
    ]


@pytest.mark.parametrize(
    "payload,existing,message",
    [
        (unit_payload(group="G404"), set(), "所属计量组尚不存在"),
        (unit_payload(base="U404"), {("BD_UNITGROUP", "G001")}, "目标基准单位尚不存在"),
        (unit_payload(current="U001", base="U001"), set(), "禁止重复新建基准单位"),
    ],
)
def test_unit_preflight_blocks_incomplete_dependencies(monkeypatch, payload, existing, message):
    class Reader:
        def business_info(self, form):
            return {"Id": form, "PkFieldName": "FCustomIdentity", "Entrys": [{"Key": "Head", "EntityType": "HeadEntity", "Fields": []}]}

        def exact_code_exists(self, form_id, field, value):
            return (form_id, value) in existing

    targets = TargetProfiles(None)
    monkeypatch.setattr(targets, "readonly_inspection", lambda config: (Reader(), "binding"))
    with pytest.raises(ValueError, match=message):
        targets.ensure_new_record(SimpleNamespace(target_type="unit"), payload, "BD_UNIT")


def _database(path: Path, config: dict, group_config: dict | None = None) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "CREATE TABLE kingdee_settings(name TEXT PRIMARY KEY,value_json TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO kingdee_settings(name,value_json) VALUES (?,?)",
            (UNIT_TASK_SETTING, json.dumps(config, ensure_ascii=False)),
        )
        connection.execute(
            "INSERT INTO kingdee_settings(name,value_json) VALUES (?,?)",
            (
                UNIT_GROUP_TASK_SETTING,
                json.dumps(group_config or unit_group_task(), ensure_ascii=False),
            ),
        )
        connection.commit()
    finally:
        connection.close()


def _run_script(database: Path, *arguments: str):
    project = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(project / "backend" / "src")
    return subprocess.run(
        [
            sys.executable,
            str(project / "scripts" / "backfill_unit_conversion_contract.py"),
            "--database",
            str(database),
            *arguments,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )


def test_migration_dry_run_does_not_write_and_apply_requires_backup(tmp_path):
    database = tmp_path / "sqlite.db"
    original = unit_task()
    _database(database, original)
    result = _run_script(database)
    assert result.returncode == 0
    assert json.loads(result.stdout)["changed"] is True
    with sqlite3.connect(database) as connection:
        stored = json.loads(
            connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE name=?",
                (UNIT_TASK_SETTING,),
            ).fetchone()[0]
        )
    assert stored == original
    rejected = _run_script(database, "--apply")
    assert rejected.returncode == 2 and "--apply requires --backup" in rejected.stderr


def test_migration_apply_backs_up_and_is_idempotent(tmp_path):
    database = tmp_path / "sqlite.db"
    backup = tmp_path / "before.sqlite.db"
    _database(database, unit_task())
    result = _run_script(database, "--apply", "--backup", str(backup))
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["mode"] == "applied"
    reports = {item["task"]: item for item in report["tasks"]}
    assert reports[UNIT_TASK_SETTING]["version_after"] == 10
    assert reports[UNIT_GROUP_TASK_SETTING]["version_after"] == 16
    assert backup.exists()
    with sqlite3.connect(backup) as connection:
        assert connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    with sqlite3.connect(database) as connection:
        stored = json.loads(
            connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE name=?",
                (UNIT_TASK_SETTING,),
            ).fetchone()[0]
        )
        stored_group = json.loads(
            connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE name=?",
                (UNIT_GROUP_TASK_SETTING,),
            ).fetchone()[0]
        )
        assert connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    assert stored["version"] == 10
    assert stored_group["version"] == 16
    group_mapping = {
        item["target"]: item for item in stored_group["mappings"]
    }["Model.FPrecision"]
    assert group_mapping["expression"] == {
        "kind": "field", "value": "UNITGROUP.UnitAcc"
    }
    assert stored_group["enabled"] is False

    unused_backup = tmp_path / "unchanged.sqlite.db"
    second = _run_script(database, "--apply", "--backup", str(unused_backup))
    assert second.returncode == 0, second.stderr
    assert json.loads(second.stdout)["mode"] == "unchanged"
    assert not unused_backup.exists()
