"""Step-three organization filters: real parser, read plans, preview and dispatch; isolated I/O."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from jev_workspace.core.integrations.configuration import (
    ExpressionNode,
    FieldMapping,
    IntegrationConfig,
    SourceEntity,
    SourceJoin,
)
from jev_workspace.core.integrations.evaluation import evaluate
from jev_workspace.core.integrations.expression import (
    ExpressionTypeError,
    format_expression,
    infer_type,
    parse_expression,
    resolve_type,
)
from jev_workspace.core.integrations.expression_assistance import analyze_expression
from jev_workspace.core.integrations.kingdee.client import KingdeeOperationResult
from jev_workspace.core.integrations.preview import (
    build_read_plan,
    identity_source,
    preview_page,
)
from jev_workspace.core.integrations.trigger_guard import IDENTITY_ONLY
from jev_workspace.core.services.kingdee import KingdeeRequestError

ORG = "组织包含(MMPO.org, '合丰优品')"
FILTER = f"MMPO.ReportStatus >= 1 并且 {ORG}"
COLUMNS = [{"name": name, "type": kind} for name, kind in (
    ("RecordID", "int"), ("ReportStatus", "int"), ("org", "nvarchar"), ("kdCode", "int"), ("unused", "text"),
)]


@pytest.mark.parametrize(("source", "wanted", "matched"), [
    ("合丰优品", "合丰优品", True),
    ("其他, 合丰优品 ，第三", "\t合丰优品　", True),
    ("合丰优品，其他", "合丰优品", True),
    (",，其他,,合丰优品,", "合丰优品", True),
    ("合丰优品分公司,新合丰优品", "合丰优品", False),
    ("合丰优品", "合丰", False),
    ("合丰 优品", "合丰优品", False),
    ("A_B%,Other", "a_b%", False),
    ("A_B%,Other", "A_B%", True),
    ("其他,合丰优品", "其他,合丰优品", False),
    ("其他，合丰优品", "其他，合丰优品", False),
    ("合丰优品", "合丰优品，", False),
    ("", "合丰优品", False), ("  ", "合丰优品", False), (None, "合丰优品", False),
    (",，", "", False), ("其他, ", "  ", False), ("合丰优品", None, False), (None, None, False),
])
def test_exact_single_organization(source, wanted, matched):
    node = parse_expression("org_contains(MMPO.org, MMPO.wanted)")
    assert evaluate(node, {"MMPO.org": source, "MMPO.wanted": wanted}, {}) is matched


def test_single_quoted_name_and_grouped_conditions_round_trip():
    node = parse_expression(r"组织包含(MMPO.org, 'O\'Neil') 并且 (MMPO.ReportStatus = 1 或者 MMPO.ReportStatus = 2)")
    assert parse_expression(format_expression(node)) == node
    assert evaluate(node, {"MMPO.org": "其他, O'Neil", "MMPO.ReportStatus": 2}, {}) is True
    assert evaluate(node, {"MMPO.org": "其他", "MMPO.ReportStatus": 2}, {}) is False


def test_null_literals_and_existing_comparisons():
    for expression in ("组织包含(NULL, '合丰优品')", "组织包含('合丰优品', 空)"):
        node = parse_expression(expression)
        assert resolve_type(node, {}) == "boolean"
        assert evaluate(node, {}, {}) is False
    eq = parse_expression("MMPO.org = '合丰优品'")
    assert (eq.kind, eq.value) == ("comparison", "eq")
    assert evaluate(eq, {"MMPO.org": "合丰优品"}, {}) is True
    for source in ("其他,合丰优品", " 合丰优品 ", None):
        assert evaluate(eq, {"MMPO.org": source}, {}) is False
    assert evaluate(parse_expression("MMPO.org 包含 '合丰'"), {"MMPO.org": "合丰优品"}, {}) is True


@pytest.mark.parametrize("args", ["", "MMPO.org", "MMPO.org, 'A', 'B'", "12, 'A'", "MMPO.org, 真"])
def test_reject_wrong_arity_and_non_text_literals(args):
    with pytest.raises(ExpressionTypeError):
        parse_expression(f"组织包含({args})")


def test_editor_type_and_runtime_checks():
    node = parse_expression(ORG)
    assert infer_type(node) == "boolean"
    with pytest.raises(ExpressionTypeError):
        resolve_type(node, {"MMPO.org": "number"})
    with pytest.raises(ExpressionTypeError):
        evaluate(node, {"MMPO.org": 123}, {})
    alias = ORG.replace("组织包含", "org_contains")
    result = analyze_expression(alias, fields={"MMPO.org": "text"}, expected_type="boolean", cursor=alias.index("'"))
    assert (result.status, result.function_name, result.argument_index) == ("valid", "组织包含", 2)
    assert result.highlights[0].kind == "function"


def test_catalog_and_parse_api_return_the_same_ast_for_both_names(admin):
    spec = next(f for f in admin.get("/v1/integration/catalog").json()["functions"] if f["name"] == "组织包含")
    assert (spec["minimum"], spec["maximum"], spec["result_type"]) == (2, 2, "boolean")
    assert "org_contains" in spec["aliases"]
    expected = {"kind": "logical", "value": "and", "args": [
        {"kind": "comparison", "value": "ge", "args": [
            {"kind": "field", "value": "MMPO.ReportStatus"}, {"kind": "constant", "value": 1}]},
        {"kind": "function", "value": "组织包含", "args": [
            {"kind": "field", "value": "MMPO.org"}, {"kind": "constant", "value": "合丰优品"}]},
    ]}
    for name in ("组织包含", "org_contains", "ORG_CONTAINS"):
        result = admin.post("/v1/integration/expressions/parse", json={
            "expression": FILTER.replace("组织包含", name),
            "filter_context": {"source_fields": {"MMPO.org": "nvarchar", "MMPO.ReportStatus": "int"}},
        })
        assert result.status_code == 200, result.text
        payload = result.json()
        assert payload["check"]["status"] == "valid"
        assert payload["node"] == expected
        assert payload["expression"] == format_expression(ExpressionNode.from_dict(expected)) == FILTER


def task():
    return IntegrationConfig(
        id="org-po", name="组织筛选", target_system="kingdee", target_type="purchase_order",
        source_id="src", source_database="fixture", target_account="acct", target_profile_id="target",
        source_entities=[SourceEntity("table", "dbo", "MMPO", "MMPO", "RecordID")],
        filters=[parse_expression(FILTER)],
        mappings=[FieldMapping("Model.FBillNo", ExpressionNode("constant", "PO-1"), "text", True, "header")],
        target_actions=["Save"], enabled=True, status="enabled",
        target_options={"route_review": {"state": "object_confirmed"}, "trigger_selector": "record_id"},
    )


@pytest.mark.parametrize("joined", [False, True])
def test_identity_query_prunes_only_unused_joins_and_keeps_both_conditions(joined):
    cfg = task()
    cfg.source_entities.append(SourceEntity("table", "dbo", "Ref", "ref", "RecordID"))
    cfg.joins.append(SourceJoin("MMPO", "RecordID", "LEFT", "ref", "RecordID"))
    org = "ref.org" if joined else "MMPO.org"
    cfg.filters = [parse_expression(FILTER.replace("MMPO.org", org))]
    projected = identity_source(cfg)
    plan = build_read_plan(projected, {"MMPO": COLUMNS, "ref": COLUMNS}, record_key=1, read_identity=True)
    assert ("JOIN" in plan.sql) is joined
    assert plan.params == (1,) and "合丰优品" not in plan.sql
    assert {org, "MMPO.ReportStatus", "MMPO.kdCode"} <= set(plan.fields)
    assert "MMPO.unused" not in plan.fields
    assert projected.filters == cfg.filters and not projected.mappings and cfg.mappings
    row = {"MMPO.RecordID": 1, "MMPO.kdCode": 25, "MMPO.ReportStatus": 1, org: "其他，合丰优品"}
    if joined:
        row["ref.RecordID"] = 1
    for operation in IDENTITY_ONLY:
        result = preview_page(projected, plan, [row], operation=operation)
        assert result["documents"][0]["identity"]["fid"] == 25
        for bad in ({org: "合丰优品二部"}, {"MMPO.ReportStatus": 0}):
            rejected = preview_page(projected, plan, [{**row, **bad}], operation=operation)
            assert not rejected["documents"]
            assert rejected["filter_miss"]["values"] == {key: bad.get(key, row[key]) for key in (org, "MMPO.ReportStatus")}


def test_preview_and_published_trigger_use_the_same_filter(admin, monkeypatch):
    service = admin.app.state.kingdee_service
    cfg = task()
    repo = service.configurations
    parsed = admin.post("/v1/integration/expressions/parse", json={"expression": FILTER.replace("组织包含", "org_contains")})
    assert parsed.status_code == 200, parsed.text
    filters = [parsed.json()["node"]]
    draft = repo.save_draft(dict(cfg.to_dict(), filters=filters), create=True)
    assert draft["filters"] == filters
    service.store.put_setting("source:src", {"database": "fixture"})
    rows = [
        {"MMPO.RecordID": i, "MMPO.ReportStatus": status, "MMPO.org": org, "MMPO.kdCode": None}
        for i, (status, org) in enumerate([(1, "其他， 合丰优品 "), (1, "合丰优品二部"), (0, "合丰优品"), (1, None)], 1)
    ]
    plans = []

    def sample(source, plan):
        plans.append(plan)
        return [{key: row[key] for key in plan.fields} for row in rows
                if not plan.params or plan.params == (row["MMPO.RecordID"],)]

    monkeypatch.setattr(service.sources, "reader", SimpleNamespace(
        columns=lambda *args: COLUMNS, find_key=lambda source, **kwargs: kwargs["record_id"], integration_sample=sample,
    ))
    save = Mock(return_value=KingdeeOperationResult("save", True, "9001", "PO-1", {"ok": True}))
    target = SimpleNamespace(configured=True, save=save)
    monkeypatch.setattr(service, "targets", SimpleNamespace(
        readonly_inspection=lambda config: (SimpleNamespace(business_info=lambda form: {
            "Id": form, "Entrys": [{"Key": "Head", "EntityType": "HeadEntity", "Fields": [{"Key": "FBillNo"}]}],
        }), "isolated-target"),
        binding=lambda config: {"status": "bound"},
        dispatch_client=lambda config: target,
        command_binding=lambda config: {"profile_id": "target", "system": "kingdee",
                                        "base_url": "http://test.invalid/K3Cloud", "account_id": "acct"},
    ))
    response = admin.post(f"/v1/integration/tasks/{cfg.id}/preview", json={})
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["status"] == "sample_validated", preview["errors"]
    assert [row["matched"] for row in preview["source_rows"]] == [True, False, False, False]
    assert [doc["source_key"] for doc in preview["documents"]] == ["1"]
    save.assert_not_called()

    published = repo.publish(cfg.id, expected_version=draft["version"], expected_revision=draft["revision"])
    repo.set_status(cfg.id, enabled=True, expected_version=published["version"], expected_revision=published["revision"])
    assert repo.get(cfg.id)["filters"] == filters
    for key in ("2", "3", "4"):
        with pytest.raises(KingdeeRequestError) as rejected:
            service.trigger_task(cfg.id, selector={"record_id": key})
        assert rejected.value.code == "source_filter_not_matched"
        assert rejected.value.details["stage"] == "source_filter"
        assert rejected.value.details["new_dispatch_started"] is False
    save.assert_not_called()
    result = service.trigger_task(cfg.id, selector={"record_id": "1"})
    assert result["status"] == "saved", result
    save.assert_called_once()
    assert save.call_args.kwargs["data"]["Model"]["FBillNo"] == "PO-1"
    assert [plan.params for plan in plans] == [(), (2,), (3,), (4,), (1,)]
    assert all({"MMPO.org", "MMPO.ReportStatus"} <= set(plan.fields) for plan in plans)
