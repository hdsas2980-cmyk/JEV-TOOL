"""Regression for target-bound composite transports and NX child identities."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_collection_assembler import joined, run, task

from jev_workspace.core.api.integration_trigger import (
    _external_writeback_payload,
    _target_read_payload,
)
from jev_workspace.core.integrations.configuration import ExpressionNode, FieldMapping
from jev_workspace.core.integrations.kingdee.client import KingdeeClientError
from jev_workspace.core.integrations.kingdee.field_projection import (
    project_save_catalog,
)
from jev_workspace.core.integrations.kingdee.target_query import _entry_identities
from jev_workspace.target_catalog import (
    read_bound_target_catalog,
    target_constraint_errors,
)


def head(*fields):
    return {"Key": "FBillHead", "EntityType": "HeadEntity", "Fields": list(fields)}


def ref(key, form):
    return {"Key": key, "LookUpObjectFormId": form, "ElementType": 13, "FieldType": 127}


def flex(key):
    return {
        "Key": key,
        "Name": "仓位",
        "RelatedBaseDataFlexGroupField": "FStockId",
        "ElementType": 60523,
        "RelatedBDFlexItemLinkField": "BD_FLEXVALUESDETAIL",
    }


class Reader:
    def __init__(self):
        self.calls = []
        self.members = [
            ref("FF100001", "BD_Item"),
            {"Key": "FF100002", "Name": "区", "ElementType": 1, "FieldType": 231},
            {"Key": "FOPCODE", "ElementType": 1, "FieldType": 231},
            {"Key": "FF100003", "ElementType": 24},
        ]

    def business_info(self, form):
        self.calls.append(form)
        if form == "BD_FLEXVALUESDETAIL":
            return {"Id": form, "Entrys": [head(*self.members)]}
        if form == "BD_KD100LogisticsCom":
            return {"Id": form, "Entrys": [head({"Key": "FCODE"})]}
        if form == "SEC_User":
            return {
                "Id": form,
                "PkFieldName": "FUserID",
                "Entrys": [head({"Key": "FUserAccount"})],
            }
        assert form == "SP_InStock"
        return {
            "Id": form,
            "Entrys": [
                head(
                    {"Key": "FBillNo"},
                    ref("FLog", "BD_KD100LogisticsCom"),
                    ref("FUserId", "SEC_User"),
                    ref("FApproverID", "SEC_User"),
                ),
                {
                    "Key": "FEntity",
                    "EntityType": "EntryEntity",
                    "Fields": [
                        ref("FMaterialId", "BD_MATERIAL"),
                        ref("FStockId", "BD_STOCK"),
                        {"Key": "FRealQty"},
                        flex("FStockLocId"),
                        flex("FOtherLocation"),
                    ],
                },
                {
                    "Key": "FSerialSubEntity",
                    "EntityType": "SubEntryEntity",
                    "ParentKey": "FEntity",
                    "Fields": [{"Key": "FSerialNo"}],
                },
            ],
        }


def bound(reader, paths=None):
    cfg = task("production_in_stock")
    return read_bound_target_catalog(
        reader, cfg.to_dict(), "binding", selected_paths=paths
    )[0]


P = "Model.FEntity[].FStockLocId."
LOC = P + "FStockLocId__FF100001.FNumber"
ZONE = P + "FStockLocId__FF100002"


def test_multiple_dimensions_in_nested_task_preview_matches_delivery():
    reader = Reader()
    cat = bound(reader)
    assert (
        reader.calls.count("BD_FLEXVALUESDETAIL") == reader.calls.count("SEC_User") == 1
    )
    cfg = task("production_in_stock")
    cfg.mappings.extend(
        FieldMapping(path, ExpressionNode("field", alias), "text", False, scope)
        for path, alias, scope in [
            (LOC, "L.Location", "detail"),
            (ZONE, "L.Zone", "detail"),
            ("Model.FLog.FCode", "H.Carrier", "header"),
        ]
    )
    rows = [
        {
            **joined(i, j),
            "L.Location": "A01" if i == 1 else None,
            "L.Zone": "21" if i == 1 else None,
            "H.Carrier": "SF",
        }
        for i in [1, 2]
        for j in [1, 2]
    ]
    preview = run(cfg, rows, field_catalog=cat)
    delivery = run(cfg, rows, field_catalog=cat, operation="save")
    assert not preview["errors"] and not delivery["errors"]
    model = delivery["documents"][0]["data"]["Model"]
    assert preview["documents"][0]["data"]["Model"] == model
    assert model["FLog"] == {"FCode": "SF"}
    a, b = model["FEntity"]
    assert a["FStockLocId"] == {
        "FStockLocId__FF100001": {"FNumber": "A01"},
        "FStockLocId__FF100002": "21",
    }
    assert (
        "FStockLocId" not in b
        and len(a["FSerialSubEntity"]) == len(b["FSerialSubEntity"]) == 2
    )


def test_unused_dependencies_do_not_add_requests_and_no_cross_account_fallback():
    reader = Reader()
    bound(reader, ["Model.FBillNo", "Model.FEntity[].FMaterialId.FNumber"])
    assert reader.calls == ["SP_InStock"]
    first = bound(reader, [LOC])
    assert any(f["path"] == LOC for f in first["fields"])
    assert reader.calls[-1] == "BD_FLEXVALUESDETAIL"
    reader.members = []
    missing = bound(reader, [LOC])
    assert not any(f["path"] == LOC for f in missing["fields"])
    assert (
        "未返回可用维度"
        in target_constraint_errors({"mappings": [{"target": LOC}]}, missing)[0]
    )
    assert not any(
        "FOPCODE" in f["path"] or "FF100003" in f["path"] for f in first["fields"]
    )
    assert target_constraint_errors({"mappings": [{"target": P[:-1]}]}, first)
    assert target_constraint_errors({"mappings": [{"target": P + "other"}]}, first)


def test_lookup_identity_is_not_inferred_from_display_name_or_local_mapping():
    cat = bound(Reader())
    fs = {f["path"]: f for f in cat["fields"]}
    assert fs["Model.FApproverID.FUserID"]["value_type"] == "integer"
    assert fs["Model.FUserId.FUserAccount"]["value_type"] == "text"
    assert fs["Model.FLog.FCode"]["mapping_supported"]
    assert (
        "FCode"
        in target_constraint_errors(
            {"mappings": [{"target": "Model.FLog.FNumber"}]}, cat
        )[0]
    )
    assert (
        "FUserID"
        in target_constraint_errors(
            {
                "mappings": [
                    {"target": "Model.FApproverID.FUserID", "target_type": "text"}
                ]
            },
            cat,
        )[0]
    )
    assert fs["Model.FEntity[].FMaterialId.FNumber"]["mapping_supported"]


@pytest.mark.parametrize(
    ("form", "key", "expected"),
    [
        ("BD_CustContact", "FReceiverContactID", "FName"),
        ("BD_SupplierContact", "FProviderContactId", "FContactNumber"),
        ("BD_NEWSTAFF", "FPickerID", "FStaffNumber"),
        ("BD_MATERIAL", "FPickerID", "FNumber"),
    ],
)
def test_reference_lookup_and_role_must_agree(form, key, expected):
    data = {"Id": "Test", "Entrys": [head(ref(key, form))]}
    field = project_save_catalog(data)["fields"][0]
    assert field["path"] == f"Model.{key}.{expected}"


@pytest.mark.parametrize("mode", ["wrong_account_form", "denied", "duplicate"])
def test_unknown_linked_metadata_does_not_authorize_nested_paths(mode):
    class Unavailable(Reader):
        def business_info(self, form):
            if form == "SP_InStock":
                return super().business_info(form)
            if mode == "denied":
                raise KingdeeClientError("forbidden", "private")
            info = super().business_info(form)
            if mode == "duplicate":
                info["Entrys"][0]["Fields"] *= 2
            else:
                info["Id"] = "Wrong"
            return info

    catalog = bound(Unavailable())
    supported = [f["path"] for f in catalog["fields"] if f["mapping_supported"]]
    assert LOC not in supported and "Model.FLog.FCode" not in supported
    assert "Model.FBillNo" in supported and "private" not in str(catalog)


def test_query_and_writeback_trace_declared_descendants_without_moving_nx_root_rows():
    def entity(key, parent=None):
        return {
            "Key": key,
            "EntryName": key + "View",
            "EntryPkFieldName": "FPK",
            "ParentKey": parent,
            "EntityType": "SubEntryEntity" if parent else "EntryEntity",
        }

    md = {
        "Entrys": [
            entity("Tax", "Lines"),
            entity("Rows", "Tax"),
            entity("Lines"),
            entity("Orphan", "Missing"),
        ]
    }
    line = {
        "Id": 1,
        "Item": {"Id": 123},
        "TaxView": [{"FPK": 101, "Id": 444, "RowsView": [{"Id": 303}]}],
    }
    view = {
        "LinesView": [
            line,
            {**deepcopy(line), "Id": 2},
            {"Id": 0, "TaxView": [{"Id": 404}]},
        ],
        "TaxView": [{"Id": 909}],
    }
    result = _entry_identities(md, view)
    roots = result["kingdee_entry_ids"]
    children = result["kingdee_subentry_ids"]
    assert [i["entry_id"] for i in roots] == ["1", "2"]
    assert [i["entry_id"] for i in children] == ["101", "303", "101", "303"]
    assert children[1]["parents"] == [
        roots[0],
        {"entity": "Tax", "index": 0, "entry_id": "101"},
    ]
    assert children[3]["parents"][0] == roots[1]
    payload = {
        **result,
        "task_id": "T",
        "target_id": "10",
        "target_type": "x",
        "lookup_mode": "target_id",
        "kingdee_document_exists": True,
        "status": "saved",
    }
    for public in [_external_writeback_payload(payload), _target_read_payload(payload)]:
        assert (
            public["kingdee_entry_ids"] == roots
            and public["kingdee_subentry_ids"] == children
        )
    assert "kingdee_subentry_ids" not in _entry_identities(
        md, {"LinesView": [{"Id": 1}]}
    )
    for filename in ("jev-external-apifox", "integration-nx-apifox"):
        schema = json.loads(
            (
                Path(__file__).parents[2] / "docs" / (filename + ".openapi.json")
            ).read_text("utf8")
        )["components"]["schemas"]["IntegrationExecutionResult"]["properties"][
            "kingdee_subentry_ids"
        ]
        assert "$ref" not in str(schema) and "parents" in schema["items"]["required"]
