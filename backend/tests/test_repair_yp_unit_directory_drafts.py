from copy import deepcopy

import importlib
from pathlib import Path


def test_known_directory_update_changes_only_draft_and_keeps_unit_roles(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'scripts'))
    repair = importlib.import_module('repair_yp_unit_directory_drafts')
    path = next(iter(repair.TARGETS["purchase_order"]))
    published = dict(id=repair.SOURCE + "-purchase_order", source_id=repair.SOURCE,
                     source_database="YP", version=9, target_type="purchase_order", enabled=True,
                     source_entities=[{"kind": "table", "name": "UNITTABLE", "alias": "u"}],
                     mappings=[{"target": path, "expression": {"kind": "field", "value": "u.UnitID2"}},
                               {"target": "Model.X", "expression": {"kind": "field", "value": "u.UnitID"}}])
    draft = deepcopy(published)
    draft["name"] = "untouched draft"
    old = {**published, "_release": {"draft": draft, "revision": 20, "published": True}}
    new, changed = repair.repair_draft(old, "YP")
    assert changed == [path]
    assert {k: v for k, v in new.items() if k != "_release"} == published
    assert new["_release"]["revision"] == 21
    assert new["_release"]["draft"]["name"] == draft["name"]
    assert new["_release"]["draft"]["mappings"][0]["expression"]["value"] == "u.BaseID"
    assert new["_release"]["draft"]["mappings"][1]["expression"]["value"] == "u.UnitID"
    assert repair.repair_draft(new, "YP") == (new, [])
    assert repair.repair_draft(old, "other-db") == (old, [])

