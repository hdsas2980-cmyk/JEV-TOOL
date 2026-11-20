from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.evaluation import evaluate
from jev_workspace.core.integrations.material_category import (
    MATERIAL_CATEGORY_VARIABLE_PATH,
    MATERIAL_TASK_SETTING,
    upgrade_material_category_task_config,
)
from jev_workspace.core.integrations.shared_context import evaluate_shared_context


def material_task() -> dict:
    return {
        "id": "yp-review-20261031-material",
        "name": "YP material",
        "target_system": "kingdee",
        "target_type": "material",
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
                "name": "WMM",
                "alias": "WMM",
                "key": "RecordID",
                "version_column": "",
            }
        ],
        "joins": [],
        "filters": [],
        "mappings": [
            {
                "target": "Model.FNumber",
                "expression": {"kind": "field", "value": "WMM.mID"},
                "target_type": "text",
                "required": True,
                "scope": "header",
                "use_target_default": False,
            },
            {
                "target": "Model.SubHeadEntity.FCategoryID.FNumber",
                "expression": {"kind": "field", "value": "WMM.mCategory"},
                "target_type": "text",
                "required": True,
                "scope": "header",
                "use_target_default": False,
            },
        ],
        "target_actions": ["Save", "Submit"],
        "target_options": {
            "shared_context": None,
            "target_metadata_review": {"fields": ["stale"]},
            "route_review": {"form_id": "BD_MATERIAL"},
        },
        "version": 23,
        "remark": "existing material review",
        "detail_entity": "",
    }


def test_upgrade_replaces_missing_source_field_with_controlled_variable():
    upgraded = upgrade_material_category_task_config(material_task())
    assert upgraded["version"] == 24
    assert upgraded["enabled"] is False and upgraded["status"] == "saved"
    variable = upgraded["target_options"]["shared_context"]["variables"]["存货类别编码"]
    assert variable == {"type": "text", "expression": "'CHLB01_SYS'"}
    mapping = next(
        item
        for item in upgraded["mappings"]
        if item["target"] == "Model.SubHeadEntity.FCategoryID.FNumber"
    )
    assert mapping["expression"] == {
        "kind": "variable",
        "value": MATERIAL_CATEGORY_VARIABLE_PATH,
    }
    assert "target_metadata_review" not in upgraded["target_options"]
    assert upgraded["target_options"]["material_category_contract"] == {
        "version": 1,
        "target_field": "Model.SubHeadEntity.FCategoryID.FNumber",
        "variable": "任务.存货类别编码",
        "default_code": "CHLB01_SYS",
        "reference_form": "BD_MATERIALCATEGORY",
        "target_metadata_refresh_required": True,
        "target_written": False,
    }
    assert upgrade_material_category_task_config(upgraded) == upgraded


def test_category_variable_evaluates_to_target_number():
    config = IntegrationConfig.from_dict(
        upgrade_material_category_task_config(material_task())
    )
    variables = evaluate_shared_context(config.target_options["shared_context"], {}, {})
    mapping = next(
        item
        for item in config.mappings
        if item.target == "Model.SubHeadEntity.FCategoryID.FNumber"
    )
    assert evaluate(mapping.expression, {}, variables) == "CHLB01_SYS"


def _database(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "CREATE TABLE kingdee_settings(name TEXT PRIMARY KEY,value_json TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO kingdee_settings(name,value_json) VALUES (?,?)",
            (MATERIAL_TASK_SETTING, json.dumps(material_task(), ensure_ascii=False)),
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
            str(project / "scripts" / "backfill_material_category_contract.py"),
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


def test_migration_is_dry_by_default_and_apply_requires_backup(tmp_path):
    database = tmp_path / "sqlite.db"
    _database(database)
    result = _run_script(database)
    assert result.returncode == 0
    assert json.loads(result.stdout)["changed"] is True
    with sqlite3.connect(database) as connection:
        stored = json.loads(
            connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE name=?",
                (MATERIAL_TASK_SETTING,),
            ).fetchone()[0]
        )
    assert stored == material_task()
    rejected = _run_script(database, "--apply")
    assert rejected.returncode == 2 and "--apply requires --backup" in rejected.stderr


def test_migration_backs_up_applies_and_is_idempotent(tmp_path):
    database = tmp_path / "sqlite.db"
    backup = tmp_path / "before.sqlite.db"
    _database(database)
    result = _run_script(database, "--apply", "--backup", str(backup))
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["mode"] == "applied" and report["version_after"] == 24
    with sqlite3.connect(backup) as connection:
        assert connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    with sqlite3.connect(database) as connection:
        stored = json.loads(
            connection.execute(
                "SELECT value_json FROM kingdee_settings WHERE name=?",
                (MATERIAL_TASK_SETTING,),
            ).fetchone()[0]
        )
        assert connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    assert stored["version"] == 24
    mapping = next(
        item
        for item in stored["mappings"]
        if item["target"] == "Model.SubHeadEntity.FCategoryID.FNumber"
    )
    assert mapping["expression"]["value"] == "任务.存货类别编码"

    unused_backup = tmp_path / "unchanged.sqlite.db"
    second = _run_script(database, "--apply", "--backup", str(unused_backup))
    assert second.returncode == 0
    assert json.loads(second.stdout)["mode"] == "unchanged"
    assert not unused_backup.exists()
