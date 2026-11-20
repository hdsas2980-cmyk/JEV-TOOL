from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from jev_workspace.core.integrations.single_unit_contract import (
    TASK_SETTINGS,
    upgrade_single_unit_task_config,
)


def task(kind: str) -> dict:
    material = kind == "material"
    task_id = "yp-review-20261031-material" if material else f"yp-review-20261031-{kind}"
    detail = "" if material else "MMPOD" if kind == "purchase_order" else "IOD"
    root = "WMM" if material else "MMPO" if kind == "purchase_order" else "IO"
    entity = (
        "FPOOrderEntry"
        if kind == "purchase_order"
        else "FInStockEntry"
        if kind == "purchase_in_stock"
        else "FPURMRBENTRY"
        if kind == "purchase_return"
        else "FEntity"
    )
    unit = (
        "Model.SubHeadEntity.FBaseUnitId.FNumber"
        if material
        else f"Model.{entity}[].FUnitID.FNumber"
    )
    mappings = [
        {
            "target": unit,
            "expression": {
                "kind": "field",
                "value": "WMM.mUn" if material else f"{detail}.mUn",
            },
            "target_type": "text",
            "required": True,
            "scope": "header" if material else "detail",
            "use_target_default": False,
        }
    ]
    if kind == "purchase_in_stock":
        mappings += [
            {
                **mappings[0],
                "target": "Model.FInStockEntry[].FRemainInStockUnitId.FNumber",
            },
            {
                **mappings[0],
                "target": "Model.FPurchaseOrgId.FNumber",
                "scope": "header",
            },
            {
                **mappings[0],
                "target": "Model.FInStockFin.FSettleOrgId.FNumber",
                "scope": "header",
            },
        ]
    if kind == "purchase_return":
        mappings.append(
            {**mappings[0], "target": "Model.FPURMRBENTRY[].FCarryUnitId.FNumber"}
        )
    if kind == "other_out_stock":
        mappings.append(
            {**mappings[0], "target": "Model.FEntity[].FBaseUnitId.FNumber"}
        )
    entities = [
        {
            "kind": "table",
            "schema": "dbo",
            "name": root,
            "alias": root,
            "key": "RecordID",
            "version_column": "",
        }
    ]
    joins = []
    if detail:
        entities.append(
            {
                "kind": "table",
                "schema": "dbo",
                "name": detail,
                "alias": detail,
                "key": "IOID" if detail == "IOD" else "POID",
                "version_column": "",
            }
        )
        joins.append(
            {
                "left_entity": root,
                "left_field": "RecordID",
                "join_type": "LEFT",
                "right_entity": detail,
                "right_field": "RecordID",
            }
        )
    return {
        "id": task_id,
        "name": task_id,
        "target_system": "kingdee",
        "target_type": kind,
        "source_id": "yp-review-20261031",
        "source_database": "YP",
        "target_account": "account",
        "target_profile_id": "target",
        "execution_mode": "manual",
        "schedule": "",
        "enabled": True,
        "status": "enabled",
        "source_entities": entities,
        "joins": joins,
        "filters": [],
        "mappings": mappings,
        "target_actions": ["Save"],
        "target_options": {"target_metadata_review": {"stale": True}},
        "version": 10,
        "remark": "existing",
        "detail_entity": detail,
    }


def test_business_tasks_join_wmm_use_unitid_and_remove_derived_fields():
    kinds = (
        "purchase_order",
        "purchase_in_stock",
        "purchase_return",
        "other_out_stock",
        "production_return",
    )
    for kind in kinds:
        upgraded = upgrade_single_unit_task_config(task(kind))
        assert upgraded["version"] == 11
        assert upgraded["enabled"] is False and upgraded["status"] == "saved"
        assert any(
            entity["alias"] == "materials" and entity["name"] == "WMM"
            for entity in upgraded["source_entities"]
        )
        assert any(
            join["left_entity"] == upgraded["detail_entity"]
            and join["right_entity"] == "materials"
            for join in upgraded["joins"]
        )
        unit_mappings = [
            mapping
            for mapping in upgraded["mappings"]
            if "unitid.fnumber" in mapping["target"].casefold()
        ]
        assert unit_mappings
        assert all(
            mapping["expression"]
            == {"kind": "field", "value": "materials.UnitID"}
            for mapping in unit_mappings
        )
        targets = {mapping["target"].casefold() for mapping in upgraded["mappings"]}
        assert "model.finstockentry[].fremaininstockunitid.fnumber" not in targets
        assert "model.fpurmrbentry[].fcarryunitid.fnumber" not in targets
        assert "model.fentity[].fbaseunitid.fnumber" not in targets
        assert upgrade_single_unit_task_config(upgraded) == upgraded


def test_material_units_use_the_same_wmm_unitid():
    upgraded = upgrade_single_unit_task_config(task("material"))
    mappings = [
        mapping
        for mapping in upgraded["mappings"]
        if "unitid.fnumber" in mapping["target"].casefold()
    ]
    assert len(mappings) == 7
    assert all(
        mapping["expression"] == {"kind": "field", "value": "WMM.UnitID"}
        for mapping in mappings
    )


def _database(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "CREATE TABLE kingdee_settings(name TEXT PRIMARY KEY,value_json TEXT NOT NULL)"
        )
        kinds = (
            "material",
            "purchase_order",
            "purchase_in_stock",
            "purchase_return",
            "other_out_stock",
            "production_return",
        )
        for setting, kind in zip(TASK_SETTINGS, kinds, strict=True):
            connection.execute(
                "INSERT INTO kingdee_settings(name,value_json) VALUES (?,?)",
                (setting, json.dumps(task(kind), ensure_ascii=False)),
            )
        connection.commit()
    finally:
        connection.close()


def _run(database: Path, *arguments: str):
    project = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(project / "backend" / "src")
    return subprocess.run(
        [
            sys.executable,
            str(project / "scripts" / "backfill_single_unit_contract.py"),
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


def test_migration_is_dry_by_default_and_apply_is_backed_up(tmp_path):
    database = tmp_path / "sqlite.db"
    _database(database)
    dry = _run(database)
    assert dry.returncode == 0 and json.loads(dry.stdout)["changed"] is True
    rejected = _run(database, "--apply")
    assert rejected.returncode == 2 and "--apply requires --backup" in rejected.stderr
    backup = tmp_path / "before.sqlite.db"
    applied = _run(database, "--apply", "--backup", str(backup))
    assert applied.returncode == 0, applied.stderr
    assert json.loads(applied.stdout)["mode"] == "applied"
    assert backup.exists()
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    unused_backup = tmp_path / "unused.sqlite.db"
    second = _run(database, "--apply", "--backup", str(unused_backup))
    assert second.returncode == 0
    assert json.loads(second.stdout)["mode"] == "unchanged"
    assert not unused_backup.exists()
