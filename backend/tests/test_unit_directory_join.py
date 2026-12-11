"""Explicit single-key directory joins, not a hidden unit-role migration."""
import importlib
from copy import deepcopy
from pathlib import Path

import pytest

from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.preview import build_read_plan, preview_rows


@pytest.fixture
def audit(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return importlib.import_module("integration_unit_directory_audit")


def units():
    return [{"UnitID": current, "UnitID2": base, "UnitGroupID": "Machine", "convertN": 1, "convertD": 1}
            for current, base in [("tai", "tai"), ("tiao", "tai")]]


def test_one_key_identifies_pair_but_base_does_not_choose_an_alternate(audit):
    source = units()
    original = deepcopy(source)
    result = audit.assess_directory(source)
    assert result["status"] == "verified"
    assert result["different_unit_pairs"] == [{"current": "tiao", "base": "tai"}]
    assert result["ambiguous_reverse_keys"] == {"tai": ["tai", "tiao"]}
    assert result["auxiliary_unit_inferred"] is False
    assert source == original


@pytest.mark.parametrize("change,code", [
    ({"UnitID": " TAI "}, "invalid_or_duplicate_unitid"),
    ({"UnitID2": "missing"}, "missing_destination"),
    ({"UnitGroupID": "Other"}, "cross_group_destination"),
    ({"convertN": 0}, "invalid_ratio"),
    ({"convertD": None}, "invalid_ratio"),
    ({"convertD": "NaN"}, "invalid_ratio"),
])
def test_directory_faults_never_validate(audit, change, code):
    source = units()
    source[1].update(change)
    result = audit.assess_directory(source)
    assert result["status"] == "blocked"
    assert code in {row["code"] for row in result["errors"]}


def test_non_identity_ratio_requires_conversion_not_quantity_relabeling(audit):
    source = units()
    source[1]["convertN"] = 12
    result = audit.assess_directory(source)
    assert result["status"] == "verified"
    assert result["requires_quantity_conversion"] == ["tiao"]


def test_missing_document_unitid_is_not_hidden_by_material_fallback(audit):
    evidence = {"units": units(), **{table + "_join_coverage": [{"source_rows": 8, "empty_unitid": 0, "unmatched": 0}]
                                    for table in ("WMM", "MMPOD", "IOD")}}
    evidence["IOD_join_coverage"][0].update(empty_unitid=1, unmatched=1)
    result = audit.assess_evidence(evidence)
    assert result["coverage"]["WMM"]["status"] == "verified"
    assert result["coverage"]["IOD"] == {"status": "blocked", "rows": 8, "matched": 7,
                                           "empty_unitid": 1, "unknown_nonempty_unitid": 0}
    assert result["target_business_acceptance"] == "not_proven_by_join_audit"


def test_generic_preview_supports_current_and_base_from_one_source_unitid_and_forwards_missing():
    task = {"id": "unit-directory-test", "name": "test", "target_system": "kingdee", "target_type": "material",
            "source_id": "test", "source_database": "YP", "target_account": "test", "target_profile_id": "test", "target_actions": ["Save"],
            "source_entities": [{"kind": "table", "schema": "dbo", "name": "WMM", "alias": "m", "key": "RecordID"},
                                {"kind": "table", "schema": "dbo", "name": "UNITTABLE", "alias": "u", "key": "UnitID"}],
            "joins": [{"left_entity": "m", "left_field": "UnitID", "join_type": "LEFT", "right_entity": "u", "right_field": "UnitID"}],
            "mappings": [{"target": path, "expression": {"kind": "field", "value": field}, "target_type": "text",
                          "scope": "header", "required": True, "use_target_default": False}
                         for path, field in [("Model.SubHeadEntity.FBaseUnitId.FNumber", "u.UnitID2"),
                                             ("Model.SubHeadEntity3.FPurchaseUnitId.FNumber", "u.UnitID")]]}
    config = IntegrationConfig.from_dict(task)
    metadata = {"m": [{"name": "RecordID", "type": "int"}, {"name": "UnitID", "type": "nvarchar"}],
                "u": [{"name": "UnitID", "type": "nvarchar"}, {"name": "UnitID2", "type": "nvarchar"}]}
    plan = build_read_plan(config, metadata)
    assert "[m].[UnitID] = [u].[UnitID]" in plan.sql
    result = preview_rows(config, plan, [{"m.RecordID": 1, "m.UnitID": "tiao", "u.UnitID": "tiao", "u.UnitID2": "tai"}])
    assert result["errors"] == []
    model = result["documents"][0]["data"]["Model"]
    assert model["SubHeadEntity"]["FBaseUnitId"]["FNumber"] == "tai"
    assert model["SubHeadEntity3"]["FPurchaseUnitId"]["FNumber"] == "tiao"
    assert result["target_written"] is False  # Assembly evidence, not Kingdee Save evidence.
    missing = preview_rows(config, plan, [{"m.RecordID": 2, "m.UnitID": None, "u.UnitID": None, "u.UnitID2": None}])
    assert missing["errors"] == [] and len(missing["documents"]) == 1
    assert missing["documents"][0]["data"]["Model"]["SubHeadEntity"]["FBaseUnitId"]["FNumber"] is None
