"""Isolated form observations. No server, saved task or credentials required."""

import json
from copy import deepcopy
from itertools import product

import pytest
from test_collection_assembler import run

from jev_workspace import target_catalog
from jev_workspace.core.integrations.business_parameters import (
    default_business_parameters,
)
from jev_workspace.core.integrations.configuration import (
    ExpressionNode,
    FieldMapping,
    IntegrationConfig,
    SourceEntity,
    SourceJoin,
)
from jev_workspace.core.integrations.kingdee.catalog import (
    target_action_chains,
    target_fields,
)
from jev_workspace.core.integrations.kingdee.document_inspection import (
    document_read_spec,
)
from jev_workspace.core.integrations.kingdee.field_projection import (
    project_save_catalog,
)
from jev_workspace.core.integrations.kingdee.inspection import OBSERVED_TASK_FORMS
from jev_workspace.core.integrations.kingdee.mutations import _bind_entries
from jev_workspace.core.integrations.kingdee.observed_defaults import (
    observed_default_mapping,
)
from jev_workspace.core.integrations.preview import validate_target
from jev_workspace.core.integrations.task_inspection import scan_target
from jev_workspace.core.services.kingdee import KingdeeRequestError, KingdeeService
from jev_workspace.object_directory import directory, inspect_form

BANK = "FT_BD_CUSTBANK"
CONTACT = "FT_BD_CUSTCONTACT"
ORG = "FT_BD_CUSTORDERORG"
SUB = "FT_BD_CUSTSUBACCOUNT"
EXT = "FT_BD_CUSTOMEREXT"


def entity(key, kind, pk, *fields):
    return {
        "Key": key,
        "EntityType": kind,
        "EntryName": key.removeprefix("FT_"),
        "EntryPkFieldName": pk,
        "Fields": [
            {"Key": f, "ElementType": 1, "FieldType": 231} if isinstance(f, str) else f
            for f in fields
        ],
    }


def ref(key, form):
    return {"Key": key, "LookUpObjectFormId": form, "ElementType": 13, "FieldType": 127}


def metadata(kind="customer"):
    if kind == "customer":
        pk = "FCUSTID"
        entities = [
            entity(
                "FBillHead",
                "HeadEntity",
                pk,
                "FNumber",
                "FName",
                ref("FCreateOrgId", "ORG_Organizations"),
                ref("FUseOrgId", "ORG_Organizations"),
                ref("FTRADINGCURRID", "BD_Currency"),
                "FDocumentStatus",
                "FForbidStatus",
            ),
            entity(BANK, "EntryEntity", "FENTRYID", "FBANKCODE"),
            entity(CONTACT, "EntryEntity", "FENTRYID", "FNUMBER1"),
            entity(
                ORG, "EntryEntity", "FEntryID", ref("FOrderOrgId", "ORG_Organizations")
            ),
            entity(
                EXT,
                "SubHeadEntity",
                "FEntryId",
                {"Key": "FEnableSL", "ElementType": 8},
                ref("FFreezeOperator", "SEC_User"),
            ),
            entity(SUB, "EntryEntity", "FEntryID", "FSUBACCOUNT"),
        ]
    else:
        pk = "FID"
        entities = [
            entity(
                "FBillHead",
                "HeadEntity",
                pk,
                "FBillNo",
                "FApplicationDate",
                "FDocumentStatus",
                "FModifyDate",
                ref("FApplicationOrgId", "ORG_Organizations"),
            ),
            entity(
                "FEntity",
                "EntryEntity",
                "FEntryID",
                ref("FMaterialId", "BD_MATERIAL"),
                ref("FUnitId", "BD_UNIT"),
                {"Key": "FReqQty", "ElementType": 3, "FieldType": 106},
            ),
            entity("FMobBillHead", "SubHeadEntity", "FEntryId", "FOrderName"),
        ]
    return {
        "Id": OBSERVED_TASK_FORMS[kind],
        "PkFieldName": pk,
        "Entrys": entities,
        "Operations": [{"OperationNumber": x} for x in ["Save", "Submit", "Audit"]],
    }


class Reader:
    def __init__(self, observation):
        self.observation = observation

    def business_info(self, form):
        if form == "SEC_User":
            return {
                "Id": form,
                "PkFieldName": "FUserID",
                "Entrys": [entity("FBillHead", "HeadEntity", "FUserID", "FName")],
            }
        assert form == self.observation["Id"]
        return self.observation


def task(kind="customer"):
    if kind == "customer":
        aliases = "HBCOS"
        paths = [
            ("Model.FNumber", "H.Code", "text"),
            ("Model.FName", "H.Name", "text"),
            ("Model.FCreateOrgId.FNumber", "H.Org", "text"),
            ("Model.FTRADINGCURRID.FNumber", "H.Currency", "text"),
            ("Model." + EXT + ".FEnableSL", "H.Enabled", "boolean"),
            ("Model.ft_bd_custbank[].FBankCode", "B.Code", "text"),
            ("Model." + CONTACT + "[].FNUMBER1", "C.Code", "text"),
            ("Model." + ORG + "[].FOrderOrgId.FNUMBER", "O.Code", "text"),
            ("Model." + SUB + "[].FSUBACCOUNT", "S.Code", "text"),
        ]
    else:
        aliases = "HL"
        paths = [
            ("Model.FBillNo", "H.Bill", "text"),
            ("Model.FMobBillHead.FOrderName", "H.Name", "text"),
            ("Model.FEntity[].FMaterialId.FNumber", "L.Material", "text"),
            ("Model.FEntity[].FUnitId.FNumber", "L.Unit", "text"),
            ("Model.FEntity[].FReqQty", "L.Qty", "decimal"),
        ]
    return IntegrationConfig(
        "shape-test",
        "观察",
        "kingdee",
        kind,
        "local",
        "Fixture",
        "test",
        target_profile_id="isolated",
        source_entities=[
            SourceEntity("table", "dbo", a, a, "RecordID") for a in aliases
        ],
        joins=[SourceJoin("H", "RecordID", "LEFT", a, "ParentID") for a in aliases[1:]],
        mappings=[
            FieldMapping(
                p,
                ExpressionNode("field", f),
                t,
                False,
                "detail" if "[]" in p else "header",
            )
            for p, f, t in paths
        ],
        target_options={
            "collection_sources": {
                p.rsplit("[]", 1)[0] + "[]": f[0] for p, f, _ in paths if "[]" in p
            }
        },
    )


def bound(cfg, md, monkeypatch):
    assert target_catalog.FORM_IDS[cfg.target_type] == OBSERVED_TASK_FORMS[cfg.target_type]
    return target_catalog.read_bound_target_catalog(
        Reader(md), cfg.to_dict(), "fixture"
    )[0]


def rows():
    for ids in product([2, 1], repeat=4):
        row = {
            "H.RecordID": 1,
            "H.kdCode": 100,
            "H.Org": "A",
            "H.Currency": "C",
            "H.Code": "D",
            "H.Name": "Fixture",
            "H.Enabled": False,
        }
        for alias, i in zip("BCOS", ids, strict=True):
            row.update(
                {
                    alias + ".RecordID": i,
                    alias + ".kdEntryID": i + 10,
                    alias + ".Code": alias + str(i),
                }
            )
        yield row


def test_customer_four_sibling_arrays_and_subhead_update_by_view_identity(monkeypatch):
    cfg, md = task(), metadata()
    cat = bound(cfg, md, monkeypatch)
    before = deepcopy(cfg.to_dict())
    preview = run(cfg, list(rows()), field_catalog=cat)
    result = run(cfg, list(rows()), field_catalog=cat, operation="update")
    assert not result["errors"] and not result["target_written"]
    (doc,) = result["documents"]
    assert doc["data"] == preview["documents"][0]["data"] and cfg.to_dict() == before
    model = doc["data"]["Model"]
    assert model[EXT] == {"FEnableSL": False}
    assert model["FTRADINGCURRID"] == {"FNumber": "C"} and model["FCreateOrgId"] == {
        "FNumber": "A"
    }
    assert model[ORG] == [
        {"FOrderOrgId": {"FNumber": "O2"}},
        {"FOrderOrgId": {"FNumber": "O1"}},
    ]
    assert [b["FBANKCODE"] for b in model[BANK]] == ["B2", "B1"]
    assert [b["FNUMBER1"] for b in model[CONTACT]] == ["C2", "C1"]
    assert [b["FSUBACCOUNT"] for b in model[SUB]] == ["S2", "S1"]
    assert len(doc["identity"]["collections"]) == 4
    original = {k[3:]: [{"Id": 11}, {"Id": 12}] for k in (BANK, CONTACT, ORG, SUB)}

    def bind(view):
        return _bind_entries(
            doc["identity"],
            md,
            {"kingdee_fid": "100", "target_data_json": json.dumps(view)},
            model,
        )

    assert not bind(original)
    for key in (BANK, CONTACT, ORG, SUB):
        assert [
            r["FENTRYID" if key in (BANK, CONTACT) else "FEntryID"] for r in model[key]
        ] == [12, 11]
    with pytest.raises(KingdeeRequestError, match="C.kdEntryID"):
        bind({**original, "BD_CUSTCONTACT": [{"Id": 11}]})


def test_missing_left_join_and_empty_model(monkeypatch):
    cfg = task()
    cat = bound(cfg, metadata(), monkeypatch)
    row = next(rows())
    missing = {k: None if k.startswith("B.") else v for k, v in row.items()}
    (doc,) = run(cfg, [missing], field_catalog=cat)["documents"]
    assert BANK not in doc["data"]["Model"]
    cfg.mappings = [m for m in cfg.mappings if "ft_bd_custbank" in m.target]
    result = run(cfg, [row, {**missing, "H.RecordID": 2}], field_catalog=cat)
    assert (
        not result["documents"] and result["issues"][0]["code"] == "empty_target_model"
    )


def test_requisition_not_purchase_order_or_receipt(monkeypatch):
    cfg = task("purchase_requisition")
    md = metadata(cfg.target_type)
    cat = bound(cfg, md, monkeypatch)
    spec = document_read_spec(cfg.target_type, md)
    assert (
        "FApplicationDate" in spec["header_fields"]
        and "FDate" not in spec["header_fields"]
    )
    assert "FReqQty" in spec["detail_fields"] and spec["unscanned_entities"] == [
        "FMobBillHead"
    ]
    data = [
        {
            "H.RecordID": 1,
            "H.Bill": "T",
            "H.Name": "N",
            "L.RecordID": i,
            "L.Material": "X",
            "L.Qty": i,
            "L.Unit": "U",
        }
        for i in [1, 2]
    ]
    result = run(cfg, data, field_catalog=cat, operation="insert")
    (doc,) = result["documents"]
    model = doc["data"]["Model"]
    assert model["FMobBillHead"] == {"FOrderName": "N"} and [
        x["FReqQty"] for x in model["FEntity"]
    ] == [1, 2]
    assert all(x["FUnitId"] == {"FNumber": "U"} for x in model["FEntity"])
    md["Entrys"][1]["Fields"].pop()
    with pytest.raises(ValueError, match="数量"):
        document_read_spec(cfg.target_type, md)


@pytest.mark.parametrize("kind", OBSERVED_TASK_FORMS)
def test_task_only_no_raw_route_or_automatic_directory_promotion(kind, tmp_path):
    cfg = task(kind)
    form = OBSERVED_TASK_FORMS[kind]
    assert (
        not target_fields("kingdee", kind)
        and len(target_action_chains("kingdee", kind)) == 3
    )
    params = default_business_parameters(cfg)
    assert (
        params["target"]["form_id"] == form
        and not params["mapping"]["organization_source_field"]
    )
    request = {
        "request_id": "r",
        "source_system": "nx",
        "document_type": kind,
        "form_id": form,
        "source_document_id": "s",
        "data": {"Model": {"FName": "x"}},
    }
    with pytest.raises(KingdeeRequestError, match="未纳入"):
        KingdeeService._validate_request(request)
    assert KingdeeService._validate_request(request, allow_task=True)["form_id"] == form
    with pytest.raises(KingdeeRequestError, match="不匹配"):
        KingdeeService._validate_request(
            dict(request, form_id="BD_SUPPLIER"), allow_task=True
        )
    profile = {
        "id": "x",
        "system": "kingdee",
        "base_url": "https://test.invalid",
        "account_id": "x",
        "username": "x",
    }
    (pilot,) = [
        i for i in directory(tmp_path, profile, [])["items"] if i["form_id"] == form
    ]
    assert "code" not in pilot and pilot["reason"]
    info = inspect_form(Reader(metadata(kind)), form)
    assert (
        not info["write_verified"]
        and "Save" in info["operation_evidence"]["operation_numbers"]
    )


def test_bound_form_and_operation_evidence_fail_closed(monkeypatch):
    cfg = task()
    md = metadata()
    cfg.target_options["target_metadata_review"] = bound(cfg, md, monkeypatch)
    with pytest.raises(ValueError, match="当前账套"):
        run(cfg, list(rows()))
    for operations in [
        [],
        None,
        [{"OperationNumber": "Save"}, {"OperationNumber": "SAVE"}],
    ]:
        with pytest.raises(ValueError, match="Save"):
            validate_target(
                cfg,
                field_catalog=bound(cfg, dict(md, Operations=operations), monkeypatch),
            )
    for pk in ["FID", "bad.key", ""]:
        with pytest.raises(ValueError, match="主键"):
            validate_target(
                cfg, field_catalog=bound(cfg, dict(md, PkFieldName=pk), monkeypatch)
            )
    cfg.target_actions = ["Save", "Submit", "Audit"]
    validate_target(cfg, field_catalog=bound(cfg, md, monkeypatch))
    with pytest.raises(ValueError, match="Audit"):
        validate_target(
            cfg,
            field_catalog=bound(
                cfg, dict(md, Operations=md["Operations"][:2]), monkeypatch
            ),
        )


@pytest.mark.parametrize(
    ("path", "match"),
    [
        ("Model.FCUSTID", "主键"),
        ("Model.ft_bd_custbank[].FEntryID", "主键"),
        ("Model.FT_BD_CUSTOMEREXT.FEntryId", "主键"),
        ("Model.FT_BD_CUSTLOCATION[].FIsCopy", "未返回"),
    ],
)
def test_imported_mapping_cannot_create_missing_entities_or_override_pk(
    path, match, monkeypatch
):
    cfg = task()
    md = metadata()
    md["Entrys"][1]["Fields"].append({"Key": "FENTRYID"})
    cfg.target_options["collection_sources"]["Model.FT_BD_CUSTLOCATION[]"] = "C"
    cfg.mappings.append(
        FieldMapping(
            path,
            ExpressionNode("constant", 1),
            "integer",
            False,
            "detail" if "[]" in path else "header",
        )
    )
    with pytest.raises(ValueError, match=match):
        validate_target(cfg, field_catalog=bound(cfg, md, monkeypatch))


@pytest.mark.parametrize("parent", [None, "FBillHead", EXT])
def test_orphan_subentry_is_not_a_standalone_array(parent):
    md = metadata()
    md["Entrys"].append(
        dict(
            entity("FChild", "SubEntryEntity", "FDetailID", "FValue"), ParentKey=parent
        )
    )
    fields = project_save_catalog(md)["fields"]
    (child,) = [f for f in fields if f.get("key") == "FValue"]
    assert not child["mapping_supported"] and child["path"] is None
    assert not any("FChild" in str(f["path"]) for f in fields)


def test_customer_header_read_is_not_a_detail_audit():
    reader = Reader(metadata())
    calls = []

    def read(form, fields, *, identity):
        calls.append((form, identity))
        assert "FUseOrgId.FNumber" in fields
        return [{"FCUSTID": 1, "FName": "test", "FNumber": "C"}]

    reader.rows = read
    result = scan_target(reader, "customer")
    assert calls == [("BD_Customer", "FCUSTID")] * 2 and result["two_pass_stable"]
    assert result["detail_count"] == 0 and result["scope"]["unscanned_entities"]
    assert observed_default_mapping("customer", metadata()) is None


@pytest.mark.parametrize(
    ("operation", "op_number"),
    [
        ("submit", "Submit"),
        ("audit", "Audit"),
        ("withdraw", "CancelAssign"),
        ("unaudit", "UnAudit"),
    ],
)
def test_identity_actions_require_the_current_operation(
    monkeypatch, operation, op_number
):
    from jev_workspace.core.integrations.kingdee import mutations

    md = metadata()
    md["Operations"] = [{"OperationNumber": "Cancel"}]
    reader = Reader(md)
    monkeypatch.setattr(mutations, "KingdeeInspection", lambda _: reader)

    def prepare(form="BD_Customer"):
        return mutations.prepare_operation(
            task(), None, form, operation, {"field": "H.kdCode", "fid": 4}, {}
        )

    with pytest.raises(KingdeeRequestError, match="不一致"):
        prepare("BD_SUPPLIER")
    with pytest.raises(KingdeeRequestError) as err:
        prepare()
    assert err.value.code == "target_operation_unverified"
    md["Operations"].append({"OperationNumber": op_number})
    assert prepare() == {"operation": operation, "fid": "4"}


@pytest.mark.parametrize(
    ("status", "reverse"), [("B", "CancelAssign"), ("C", "UnAudit")]
)
def test_delete_needs_evidence_for_implicit_reversal(monkeypatch, status, reverse):
    from jev_workspace.core.integrations.kingdee import mutations

    md = metadata()
    md["Operations"].append({"OperationNumber": "Delete"})
    monkeypatch.setattr(mutations, "KingdeeInspection", lambda _: Reader(md))
    monkeypatch.setattr(
        mutations,
        "read_target_document",
        lambda *a, **kw: {
            "kingdee_document_exists": True,
            "kingdee_fid": "4",
            "kingdee_document_status": status,
        },
    )

    def prepare():
        return mutations.prepare_operation(
            task(), None, "BD_Customer", "delete", {"field": "H.kdCode", "fid": 4}, {}
        )

    with pytest.raises(KingdeeRequestError, match=reverse):
        prepare()
    md["Operations"].append({"OperationNumber": reverse})
    assert prepare()["withdraw" if status == "B" else "unaudit"]


def test_customer_scan_refuses_changed_fields():
    md = metadata()
    md["Entrys"][0]["Fields"].append({"Key": "fnumber"})
    with pytest.raises(ValueError, match="不唯一"):
        scan_target(Reader(md), "customer")


def test_ambiguous_binding_and_unsupported_paths_never_emit(monkeypatch):
    cfg = task()
    cat = bound(cfg, metadata(), monkeypatch)
    cfg.target_options["collection_sources"]["Model.FT_BD_CUSTBANK[]"] = "C"
    with pytest.raises(ValueError, match="大小写冲突"):
        validate_target(cfg, field_catalog=cat)
    assert all(
        not f["mapping_supported"]
        for f in cat["fields"]
        if f.get("primary_key_descriptor")
    )


def test_misregistered_adapter_stays_read_only(tmp_path):
    profile = {
        "id": "x",
        "system": "kingdee",
        "base_url": "https://test.invalid",
        "account_id": "x",
        "username": "x",
    }
    entry = {"code": "customer", "form_id": "BD_SUPPLIER", "label": "客户"}
    assert not any(
        i.get("code") for i in directory(tmp_path, profile, [entry])["items"]
    )
    entry["form_id"] = "BD_Customer"
    (customer,) = [
        i
        for i in directory(tmp_path, profile, [entry])["items"]
        if i["form_id"] == "BD_Customer"
    ]
    assert (
        customer["code"] == "customer"
        and customer["module"] == "共享基础资料"
        and customer["permission"] == "unknown"
    )
