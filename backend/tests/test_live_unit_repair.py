"""Pure repair planning, no external connection or publication."""
import importlib
from copy import deepcopy
from pathlib import Path

import pytest


@pytest.fixture
def repair(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return importlib.import_module("repair_live_task_units").replace_unit_fields


def config():
    return {"id":"t", "version":3, "enabled":False,
            "source_entities":[{"name":"D","alias":"d"}], "joins":[],
            "filters":[{"kind":"comparison","value":"eq","args":[]}],
            "target_options":{"trigger_selector":"business_no"},
            "mappings":[{"target":"Model.Rows[].FUnitId.FNumber","expression":{"kind":"field","value":"d.unit"},"required":True},
                        {"target":"Model.Rows[].FQty","expression":{"kind":"function","value":"除","args":[{"kind":"field","value":"d.qty"},{"kind":"constant","value":1000}]}}]}


def test_only_reviewed_reference_changes_and_join_does_not_modify_other_contract(repair):
    old=config();before=deepcopy(old)
    joins={"entity":{"name":"WMM","alias":"units","key":"mID"},"join":{"join_type":"LEFT","left_entity":"d","left_field":"mID","right_entity":"units","right_field":"mID"}}
    new,changes=repair(old,{"Model.Rows[].FUnitId.FNumber":("d.unit","units.UnitID")},material_join=joins)
    assert old==before
    assert new["mappings"][1:]==old["mappings"][1:]
    assert new["mappings"][0]["required"] is True
    for key in ["id","version","enabled","filters","target_options"]:assert new[key]==old[key]
    assert len(changes)==1 and new["joins"][-1]==joins["join"]


@pytest.mark.parametrize("mode",["expression","default","missing","duplicate"])
def test_unreviewed_mapping_refuses_repair(repair,mode):
    value=config()
    if mode=="expression":value["mappings"][0]["expression"]={"kind":"constant","value":"kg"}
    if mode=="default":value["mappings"][0]["use_target_default"]=True
    if mode=="missing":value["mappings"].pop(0)
    if mode=="duplicate":value["mappings"].append(deepcopy(value["mappings"][0]))
    with pytest.raises(ValueError):repair(value,{"Model.Rows[].FUnitId.FNumber":("d.unit","units.UnitID")})


def test_repair_refuses_alias_collision(repair):
    with pytest.raises(ValueError,match="alias"):
        repair(config(),{},material_join={"entity":{"name":"WMM","alias":"d"},"join":{}})


def test_business_selector_source_lookup_reads_real_record_id_and_cross_checks_key():
    from types import SimpleNamespace

    from jev_workspace.core.integrations.configuration import (
        IntegrationConfig,
        SourceEntity,
    )
    from jev_workspace.core.kingdee.sources import SourceMappings
    calls=[]
    source={"database":"YP"}
    config=IntegrationConfig(id="lookup",name="lookup",target_system="kingdee",target_type="supplier",
        source_id="s",source_database="YP",target_account="test",source_entities=[SourceEntity("table","dbo","H","h","StableKey")],
        target_options={"business_parameters":{"source":{"business_field":"h.Number"}}})
    def find_key(src,**kwargs):
        calls.append(kwargs)
        return "4571" if kwargs["key"]=="RecordID" else "S-7"
    mappings=object.__new__(SourceMappings)
    mappings._source=lambda source_id:source
    mappings.reader=SimpleNamespace(find_key=find_key)
    assert mappings.external_record_id_for_business(config,"PO-7","S-7")=="4571"
    assert calls[0]["key"]=="RecordID" and calls[0]["business_no"]=="PO-7"
    assert calls[1]["record_id"]=="4571" and calls[1]["business_no"]=="PO-7"
    with pytest.raises(ValueError,match="发生变化"):
        mappings.external_record_id_for_business(config,"PO-7","CHANGED")
