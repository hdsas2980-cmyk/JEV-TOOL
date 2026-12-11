"""Configuration-only migration: formal eligibility, roles, preservation and CAS."""
import importlib
from copy import deepcopy
from pathlib import Path

import pytest

from jev_workspace.core.integrations.configuration import IntegrationConfig, IntegrationConfigurations, ExpressionNode
from jev_workspace.core.integrations.evaluation import evaluate
from jev_workspace.core.kingdee.storage import KingdeeStore


@pytest.fixture
def migration(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return importlib.import_module("formal_unit_task_migration")


def eq(field, value):
    return {"kind": "comparison", "value": "eq", "args": [
        {"kind": "field", "value": field}, {"kind": "constant", "value": value}]}


def task(m, kind):
    header, detail, key = ("WMM", "WMM", "RecordID") if kind == "material" else (
        ("MMPO", "MMPOD", "POID") if kind == "purchase_order" else ("IO", "IOD", "IOID"))
    entities = [{"kind": "table", "schema": "dbo", "name": header, "alias": header, "key": "RecordID"}]
    joins = []
    if detail != header:
        entities += [{"kind": "table", "schema": "dbo", "name": detail, "alias": detail, "key": key},
                     {"kind": "table", "schema": "dbo", "name": "WMM", "alias": "unit_material", "key": "mID"}]
        joins = [{"left_entity": header, "left_field": "RecordID", "join_type": "LEFT", "right_entity": detail, "right_field": "RecordID"},
                 {"left_entity": detail, "left_field": "mID", "join_type": "LEFT", "right_entity": "unit_material", "right_field": "mID"}]
    unit_source = "WMM.UnitID" if kind == "material" else "unit_material.UnitID"
    filters = [eq(header + ".ReportStatus", 1)]
    if kind in m.REPLACEMENTS:
        filters.append(eq("IO.RTID", m.REPLACEMENTS[kind][0]))
    mappings = [{"target": target, "expression": {"kind": "field", "value": unit_source}, "target_type": "text",
                 "required": True, "scope": "header" if kind == "material" else "detail", "use_target_default": False}
                for target in sorted(m.BASE_ROLES.get(kind, set()) | m.CURRENT_ROLES[kind])]
    mappings.append({"target": "Model.FDescription", "expression": {"kind": "constant", "value": "keep me"},
                     "target_type": "text", "required": False, "scope": "header", "use_target_default": False})
    return {"id": m.SOURCE + "-" + kind, "source_id": m.SOURCE, "source_database": "YP", "name": "RTID" + str(m.REPLACEMENTS.get(kind, (0, 0))[0]),
            "target_system": "kingdee", "target_type": kind, "target_profile_id": "test-profile", "target_account": "test-account",
            "enabled": False, "status": "disabled", "version": 1, "detail_entity": "" if kind == "material" else detail,
            "target_actions": ["Save"], "source_entities": entities, "joins": joins, "filters": filters, "mappings": mappings,
            "target_options": {"pending_confirmations": ["ReportStatus=2旧要求", "UNITTABLE 是否存在", "keep unresolved"],
                               "source_rule_history": [{"original": True}], "reference_binding": {"keep": True}}}


@pytest.mark.parametrize("kind", ["material", "purchase_order", "purchase_in_stock", "purchase_return", "other_out_stock", "production_return"])
def test_transform_is_idempotent_preserves_other_fields_and_roles(migration, kind):
    before = task(migration, kind)
    snapshot = deepcopy(before)
    result = migration.transform(before)
    assert before == snapshot
    assert migration.transform(result) == result
    IntegrationConfig.from_dict(result)
    assert result["target_profile_id"] == before["target_profile_id"]
    assert result["target_options"]["reference_binding"] == {"keep": True}
    assert result["target_options"]["source_rule_history"][0] == {"original": True}
    assert result["target_options"]["pending_confirmations"] == ["keep unresolved"]
    assert result["enabled"] is False and result["version"] == 1
    assert result["id"] == before["id"]
    assert before["mappings"][-1] in result["mappings"]
    assert not any(e["alias"] == "unit_material" for e in result["source_entities"])
    directory = [j for j in result["joins"] if j["right_entity"] == "UNITTABLE"]
    assert len(directory) == 1 and directory[0]["join_type"] == "LEFT"
    for mapping in result["mappings"]:
        if mapping["target"] in migration.BASE_ROLES.get(kind, set()):
            assert mapping["expression"]["value"] == "UNITTABLE.UnitID2"
        if mapping["target"] in migration.CURRENT_ROLES[kind]:
            assert mapping["expression"]["value"] == "UNITTABLE.UnitID"


@pytest.mark.parametrize("kind,new,old", [("other_out_stock",225,106),("production_return",224,223)])
@pytest.mark.parametrize("status", [1, 2])
def test_formal_status_and_template_replacement(migration, kind, new, old, status):
    result = migration.transform(task(migration, kind))
    for rtid in (old, new):
        matched = all(evaluate(ExpressionNode.from_dict(f), {"IO.ReportStatus": status, "IO.RTID": rtid}, {}) for f in result["filters"])
        assert matched is (status == 1 and rtid == new)
    assert result["target_options"]["business_parameters"]["source"]["rtid"] == new
    assert result["name"] == "RTID" + str(new)


@pytest.mark.parametrize("fault", ["active", "dirty", "status2", "wrong_task", "detail_key", "unit_mapping", "default", "missing_role", "duplicate_role", "reverse_join"])
def test_unreviewed_conflicts_are_not_silently_overwritten(migration, fault):
    value = task(migration, "purchase_order")
    if fault == "active": value["enabled"] = True
    if fault == "dirty": value["editor_state"] = {"filter_dirty": True}
    if fault == "status2": value["filters"][0] = eq("MMPO.ReportStatus", 2)
    if fault == "wrong_task": value["id"] = "other-task"
    if fault == "detail_key": value["source_entities"][1]["key"] = "RecordID"
    if fault == "unit_mapping": value["mappings"][0]["expression"] = {"kind": "constant", "value": "tai"}
    if fault == "default": value["mappings"][0]["use_target_default"] = True
    if fault == "missing_role": value["mappings"].pop(0)
    if fault == "duplicate_role": value["mappings"].append(deepcopy(value["mappings"][0]))
    if fault == "reverse_join": value["joins"].append({"left_entity":"MMPOD","left_field":"UnitID","join_type":"LEFT","right_entity":"UNITTABLE","right_field":"UnitID2"})
    with pytest.raises(ValueError): migration.transform(value)


def test_keep_old_material_join_if_still_used(migration):
    value = task(migration, "purchase_order")
    value["mappings"][-1]["expression"] = {"kind": "field", "value": "unit_material.mDesc"}
    result = migration.transform(value)
    assert any(e["alias"] == "unit_material" for e in result["source_entities"])


def test_prices_are_explicit_and_conflicts_rejected(migration):
    value = task(migration, "purchase_return")
    result = migration.transform(value)
    for suffix, source in [("FPrice", "price"), ("FTAXPRICE", "taxPrice")]:
        mapping = next(r for r in result["mappings"] if r["target"].endswith("." + suffix))
        assert mapping["expression"] == {"kind": "field", "value": "IOD." + source}
    result["mappings"][-1]["expression"] = {"kind": "constant", "value": 99}
    with pytest.raises(ValueError): migration.transform(result)


@pytest.mark.parametrize("kind", ["material", "purchase_order", "purchase_in_stock", "purchase_return", "other_out_stock", "production_return"])
def test_normal_save_publish_increments_once_and_preserves_unrelated_draft(migration, kind):
    store = KingdeeStore()
    try:
        repo = IntegrationConfigurations(store)
        draft = repo.save_draft(task(migration, kind), create=True)
        published = repo.publish(draft["id"], expected_version=1, expected_revision=draft["revision"])
        untouched = task(migration, "material")
        untouched["id"] = "unrelated"
        repo.save_draft(untouched, create=True)
        original_other = store.setting(repo.PREFIX + "unrelated")
        changed = migration.transform(published)
        saved = repo.save_draft(changed)
        assert saved["version"] == 1 and saved["revision"] > published["revision"]
        assert repo.get(published["id"])["joins"] == published["joins"]
        new = repo.publish(saved["id"], expected_version=1, expected_revision=saved["revision"])
        assert new["version"] == 2 and new["enabled"] is False
        repeat = repo.save_draft(migration.transform(new))
        again = repo.publish(repeat["id"], expected_version=2, expected_revision=repeat["revision"])
        assert again["version"] == 2 and again["revision"] == new["revision"]
        assert store.setting(repo.PREFIX + "unrelated") == original_other
        with pytest.raises(ValueError): repo.save_draft(changed)
    finally:
        store.close()



def test_editor_ast_is_regenerated_and_unrelated_expression_spelling_preserved(migration):
    value = task(migration, "other_out_stock")
    unchanged = {"target": "Model.FDescription", "ast": "original", "text": "保留原文"}
    value["editor_state"] = {"step": "mapping", "filter_dirty": False, "filter_text": "IO.RTID = 106",
                             "filter_ast": "old", "mapping_texts": [unchanged, {
                                 "target": value["mappings"][0]["target"], "ast": "old", "text": "unit_material.UnitID"}]}
    result = migration.transform(value)
    assert result["editor_state"] == {"step": "mapping", "filter_dirty": False, "mapping_texts": [unchanged]}


@pytest.mark.parametrize("kind", ["material", "purchase_order", "purchase_in_stock", "purchase_return", "other_out_stock", "production_return"])
def test_actual_planner_assembly_keeps_unit_roles_and_forwards_missing_unit(migration, kind):
    from jev_workspace.core.integrations.preview import build_read_plan, preview_rows
    value = migration.transform(task(migration, kind))
    header = value["source_entities"][0]["alias"]
    detail = value["detail_entity"] or header
    if kind != "material":
        section = value["mappings"][0]["target"].split("[].")[0] + "[]"
        value["mappings"].append({"target": section + ".FQty", "expression": {"kind":"field","value":detail+".Qty"},
                                  "scope":"detail","target_type":"decimal","required":True,"use_target_default":False})
    config = IntegrationConfig.from_dict(value)
    metadata = {e["alias"]: [{"name": n, "type": t} for n,t in [
        (e["key"],"int" if e["key"]!="UnitID" else "nvarchar"), ("ReportStatus","int"), ("RTID","int"),
        ("RecordID","int"),("UnitID","nvarchar"),("UnitID2","nvarchar"),("Qty","decimal"),
        ("price","decimal"),("taxPrice","decimal")]] for e in value["source_entities"]}
    plan = build_read_plan(config, metadata)
    assert f"[{detail}].[UnitID] = [UNITTABLE].[UnitID]" in plan.sql
    row = {header+".RecordID": 42, header+".ReportStatus": 1, "IO.RTID": migration.REPLACEMENTS.get(kind,(0,0))[1],
           "UNITTABLE.UnitID": "tiao", "UNITTABLE.UnitID2": "tai", detail+".UnitID":"tiao",
           detail+".Qty":7, detail+".price":4.6, detail+".taxPrice":4.6}
    for e in value["source_entities"]:
        row.setdefault(e["alias"]+"."+e["key"], 7)
    result = preview_rows(config, plan, [row])
    assert result["errors"] == [] and len(result["documents"]) == 1
    model = result["documents"][0]["data"]
    for path in migration.BASE_ROLES.get(kind,set()) | migration.CURRENT_ROLES[kind]:
        actual = model
        for segment in path.split("."):
            actual = actual[segment.replace("[]", "")]
            if "[]" in segment: actual = actual[0]
        assert actual == ("tai" if path in migration.BASE_ROLES.get(kind,set()) else "tiao")
    if kind != "material":
        assert model["Model"][section.split(".")[-1].replace("[]", "")][0]["FQty"] == 7
    row["UNITTABLE.UnitID"] = None
    row["UNITTABLE.UnitID2"] = None
    missing = preview_rows(config, plan, [row])
    # A missing business value is not a JEV-side source-integrity blocker.
    # The assembled payload is forwarded so Kingdee can return its authoritative
    # operation error instead of forcing the caller to guess a local rule.
    assert missing["errors"] == [] and len(missing["documents"]) == 1


@pytest.mark.parametrize('kind', ['material','purchase_order','purchase_in_stock','purchase_return','other_out_stock','production_return'])
def test_unit_migration_preserves_new_saved_or_audited_gate(migration,kind):
    before=task(migration,kind)
    before['filters'][0]['value']='ge'
    result=migration.transform(before)
    assert result['filters'][0]['value']=='ge'
    assert 'required_report_status' not in result['target_options']['source_contract']
    assert result['target_options']['source_contract']['report_status']['operator']=='ge'
    assert migration.transform(result)==result

def test_transform_upgrades_published_legacy_unit_directory_alias(migration):
    value = migration.transform(task(migration, "purchase_order"))
    directory = next(entity for entity in value["source_entities"] if entity["name"] == "UNITTABLE")
    directory["alias"] = "unit_directory"
    for join in value["joins"]:
        for side in ("left_entity", "right_entity"):
            if join[side] == "UNITTABLE": join[side] = "unit_directory"
    for mapping in value["mappings"]:
        if mapping["expression"].get("value", "").startswith("UNITTABLE."):
            mapping["expression"]["value"] = mapping["expression"]["value"].replace("UNITTABLE.", "unit_directory.", 1)
    value["target_options"]["source_contract"]["unit_directory"] = value["target_options"]["source_contract"].pop("UNITTABLE")
    value["target_options"]["reference_resolution"]["unit_mode"] = "explicit_unit_directory_join"
    result = migration.transform(value)
    directory = next(entity for entity in result["source_entities"] if entity["name"] == "UNITTABLE")
    assert directory["alias"] == "UNITTABLE"
    assert any(join["right_entity"] == "UNITTABLE" for join in result["joins"])
    assert all(not m["expression"].get("value", "").startswith("unit_directory.") for m in result["mappings"])
    assert result["target_options"]["source_contract"]["UNITTABLE"]["join_key"] == "UNITTABLE.UnitID"
