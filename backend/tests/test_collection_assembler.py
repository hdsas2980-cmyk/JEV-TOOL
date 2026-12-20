"""Conformance cases for the shared preview and dispatch collection tree."""

import json
from dataclasses import replace
from itertools import product

import pytest

from jev_workspace.configuration_review import confirmation_binding
from jev_workspace.core.integrations.configuration import (
    ExpressionNode,
    FieldMapping,
    IntegrationConfig,
    SourceEntity,
    SourceJoin,
)
from jev_workspace.core.integrations.kingdee.mutations import _bind_entries
from jev_workspace.core.integrations.preview import (
    build_read_plan,
    identity_source,
    preview_rows,
    validate_target,
)
from jev_workspace.core.services.kingdee import KingdeeRequestError

LINES = "Model.FEntity[]"
SN = LINES + ".FSerialSubEntity[]"
TAX = LINES + ".FTaxDetailSubEntity[]"
TRACE = "Model.FOutStockTrace[]"
EVENT = TRACE + ".FOutStockTraceDetail[]"
BIND = {LINES: "L", SN: "S", TAX: "T", TRACE: "P", EVENT: "E"}


def task(kind="sales_out_stock"):
    production = kind == "production_in_stock"
    mapping = [
        ("Model.FBillNo", "H.Bill", "text"),
        (LINES + ".FMaterialId.FNumber", "L.Material", "text"),
        (LINES + ".FRealQty", "L.Qty", "decimal"),
        (SN + ".FSerialNo", "S.Serial", "text"),
    ]
    if not production:
        mapping.extend(
            [
                (TAX + ".FTaxAmount", "T.Amount", "decimal"),
                (TAX + ".FVAT", "T.Vat", "boolean"),
                (TRACE + ".FCarryBillNo", "P.No", "text"),
                (EVENT + ".FTraceDetail", "E.Event", "text"),
            ]
        )
    aliases = "HLS" if production else "HLSTPE"
    return IntegrationConfig(
        "test-shape",
        "多集合",
        "kingdee",
        kind,
        "fixture",
        "Fixture",
        "YP",
        target_profile_id="test",
        source_entities=[
            SourceEntity("table", "dbo", a, a, "RecordID") for a in aliases
        ],
        joins=[
            SourceJoin(parent, "RecordID", "LEFT", child, "ParentID")
            for parent, child in [
                ("H", "L"),
                ("L", "S"),
                ("L", "T"),
                ("H", "P"),
                ("P", "E"),
            ]
            if child in aliases
        ],
        mappings=[
            FieldMapping(
                path,
                ExpressionNode("field", src),
                typ,
                False,
                "detail" if "[]" in path else "header",
            )
            for path, src, typ in mapping
        ],
        target_options={
            "collection_sources": {k: v for k, v in BIND.items() if v in aliases}
        },
    )


def source(cfg):
    meta = {
        e.alias: [
            {"name": name, "type": "int"}
            for name in [
                "RecordID",
                "ParentID",
                "kdCode" if e.alias == "H" else "kdEntryID",
            ]
        ]
        for e in cfg.source_entities
    }
    for m in cfg.mappings:
        alias, name = m.expression.value.split(".")
        meta[alias].append(
            {
                "name": name,
                "type": {"boolean": "bit", "decimal": "decimal", "text": "nvarchar"}[
                    m.target_type
                ],
            }
        )
    return build_read_plan(cfg, meta, read_identity=True)


def joined(line=1, serial=1, tax=1, parcel=1, event=1):
    return {
        "H.RecordID": 1,
        "H.kdCode": 100,
        "H.Bill": "D1",
        "L.RecordID": line,
        "L.kdEntryID": line + 10,
        "L.Material": "M" + str(line),
        "L.Qty": 3,
        "S.RecordID": serial,
        "S.Serial": f"{line}/{serial}",
        "S.kdEntryID": line * 100 + serial,
        "T.RecordID": tax,
        "T.Amount": 0,
        "T.Vat": False,
        "T.kdEntryID": line * 1000 + tax,
        "P.RecordID": parcel,
        "P.No": "P" + str(parcel),
        "P.kdEntryID": 20 + parcel,
        "E.RecordID": event,
        "E.Event": f"E{parcel}/{event}",
        "E.kdEntryID": parcel * 200 + event,
    }


def run(cfg, rows, **kw):
    plan = source(cfg)
    return preview_rows(
        cfg, plan, [{k: row.get(k) for k in plan.fields} for row in rows], **kw
    )


def test_cross_join_nested_reuses_key_only_within_parent_and_isolates_roots():
    cfg = task()
    rows = [joined(*x) for x in product([2, 1], repeat=5)]
    rows.append(dict(rows[0], **{"H.RecordID": 2, "H.Bill": "D2", "H.kdCode": 101}))
    preview = run(cfg, rows)
    result = run(cfg, rows, operation="update")
    assert result["errors"] == [] and len(result["documents"]) == 2
    first, second = result["documents"]
    assert first["data"] == preview["documents"][0]["data"]
    model = first["data"]["Model"]
    assert "[]" not in json.dumps(model)
    assert [r["FMaterialId"]["FNumber"] for r in model["FEntity"]] == ["M2", "M1"]
    assert sum(r["FRealQty"] for r in model["FEntity"]) == 6
    for line, n in zip(model["FEntity"], [2, 1], strict=True):
        assert [x["FSerialNo"] for x in line["FSerialSubEntity"]] == [
            f"{n}/2",
            f"{n}/1",
        ]
        assert line["FTaxDetailSubEntity"] == [{"FTaxAmount": 0, "FVAT": False}] * 2
    assert [len(p["FOutStockTraceDetail"]) for p in model["FOutStockTrace"]] == [2, 2]
    assert len(second["data"]["Model"]["FEntity"]) == 1
    assert [x["entry_field"] for x in first["identity"]["collections"]] == [
        "L.kdEntryID",
        "P.kdEntryID",
    ]
    assert not any("kdEntryID" in k for k in source(identity_source(cfg)).fields)


def test_left_join_absence_skips_child_and_orphan_is_actionable():
    cfg = task("production_in_stock")
    row = joined()
    empty = lambda prefix: {k: None for k in row if k.startswith(prefix + ".")}
    result = run(cfg, [row | empty("S")])
    assert result["errors"] == []
    assert (
        "FSerialSubEntity" not in result["documents"][0]["data"]["Model"]["FEntity"][0]
    )
    bad = run(cfg, [row | empty("L")])
    assert (
        not bad["documents"]
        and "L.RecordID" in bad["errors"][0]
        and SN in bad["errors"][0]
    )
    bad = run(cfg, [row | {"S.RecordID": None}])
    assert "S.RecordID" in bad["errors"][0] and not bad["documents"]


def test_conflicting_key_does_not_return_partial_documents():
    result = run(task(), [joined(), joined() | {"S.Serial": "wrong"}])
    assert result["documents"] == []
    assert all(
        t in result["errors"][0] for t in ["第 2 行", "S.RecordID=1", SN, "FSerialNo"]
    )


def test_layout_is_explicit_and_reviewed_before_publish():
    cfg = task()
    before = confirmation_binding(cfg.to_dict())
    cfg.target_options["collection_sources"].pop(SN)
    assert before != confirmation_binding(cfg.to_dict())
    with pytest.raises(ValueError, match="FSerialSubEntity"):
        validate_target(cfg)
    cfg.target_options["collection_sources"][SN] = "Unknown"
    with pytest.raises(ValueError, match="明细来源"):
        validate_target(cfg)
    cfg = task()
    cfg.target_options["action_options"] = {"delete_missing_entries": True}
    with pytest.raises(ValueError, match="删除未传入"):
        validate_target(cfg)
    cfg = task("production_in_stock")
    cfg.target_options["collection_sources"].pop(LINES)
    validate_target(replace(cfg, detail_entity="L"))


@pytest.mark.parametrize(
    "bad",
    [
        "Model.FEntity[]X.FQty",
        "Model.FEntity[].FSub[]",
        "Model.FEntity.FName",
        "Model.FEntity[]..Bad",
    ],
)
def test_malformed_and_mixed_shapes_rejected(bad):
    cfg = task()
    cfg.mappings.append(
        FieldMapping(
            bad,
            ExpressionNode("constant", "x"),
            scope="detail" if "[]" in bad else "header",
        )
    )
    with pytest.raises(ValueError, match="目标"):
        validate_target(cfg)


def test_nested_update_uses_original_view_parent_and_pk_not_positions():
    cfg = task()
    doc = run(cfg, [joined(2), joined(1)], operation="save")["documents"][0]
    meta = {
        "Entrys": [
            {
                "Key": key,
                "EntryName": label,
                "EntryPkFieldName": pk,
                "ParentKey": parent,
            }
            for key, label, pk, parent in [
                ("FEntity", "Lines", "FENTRYID", ""),
                ("FSerialSubEntity", "SN", "FDetailID", "FEntity"),
                ("FTaxDetailSubEntity", "Tax", "FDetailID", "FEntity"),
                ("FOutStockTrace", "Trace", "FEntryID", ""),
                ("FOutStockTraceDetail", "History", "FDetailID", "FOutStockTrace"),
            ]
        ]
    }
    original = {
        "Lines": [
            {"Id": 10 + i, "SN": [{"Id": 100 * i + 1}], "Tax": [{"Id": 1000 * i + 1}]}
            for i in [1, 2]
        ],
        "Trace": [{"Id": 21, "History": [{"Id": 201}]}],
    }
    observed = {"kingdee_fid": "100", "target_data_json": json.dumps(original)}
    model = doc["data"]["Model"]
    assert not _bind_entries(doc["identity"], meta, observed, model)
    assert [x["FENTRYID"] for x in model["FEntity"]] == [12, 11]
    assert model["FEntity"][0]["FSerialSubEntity"][0]["FDetailID"] == 201
    assert model["FOutStockTrace"][0]["FOutStockTraceDetail"][0]["FDetailID"] == 201
    bad = run(cfg, [joined(2) | {"S.kdEntryID": 101}], operation="save")["documents"][0]
    with pytest.raises(KingdeeRequestError, match="S.kdEntryID"):
        _bind_entries(bad["identity"], meta, observed, bad["data"]["Model"])


def test_department_is_task_only_without_a_local_field_whitelist():
    from jev_workspace.core.services.kingdee import KingdeeService
    from jev_workspace.management import catalog

    dept = next(d for d in catalog()["types"] if d["code"] == "department")
    assert (
        dept["form_id"] == "BD_Department"
        and not dept["fields"]
        and dept["action_chains"]
        == (("Save",), ("Save", "Submit"), ("Save", "Submit", "Audit"))
    )
    assert "department" not in KingdeeService._DOCUMENT_FORMS
    assert KingdeeService._TASK_DOCUMENT_FORMS["department"] == dept["form_id"]


def test_three_levels_and_default_only_missing_children_never_emit_empty_rows():
    from jev_workspace.core.integrations.collection_assembler import (
        append_row,
        compile_layout,
    )

    leaf = SN + ".Checks[]"
    paths = ["Model.No", leaf + ".OK"]
    layout = compile_layout(
        paths, {LINES: "L", SN: "S", leaf: "C"}, {a: "ID" for a in "LSC"}
    )
    root = None
    for i, (line, serial, check) in enumerate(
        [(1, None, None), (2, 1, 0), (2, 1, 1), (2, 2, None)], 1
    ):
        root = append_row(
            root,
            layout,
            {"L.ID": line, "S.ID": serial, "C.ID": check},
            {paths[0]: "X", paths[1]: False}.__getitem__,
            i,
            {},
            [],
            "H.ID=1",
        )
    data, ids = root.render(layout, {})
    assert data == {
        "Model": {
            "No": "X",
            "FEntity": [
                {"FSerialSubEntity": [{"Checks": [{"OK": False}, {"OK": False}]}]}
            ],
        }
    }
    assert len(ids[0]["entries"]) == 1


def test_default_delegation_does_not_require_or_emit_a_phantom_collection():
    from jev_workspace.core.integrations.preview import collection_layout

    cfg = task("production_in_stock")
    cfg.mappings[-1] = replace(cfg.mappings[-1], use_target_default=True)
    cfg.target_options["collection_sources"].pop(SN)
    assert set(collection_layout(cfg)) == {"", LINES}
