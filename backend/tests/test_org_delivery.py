"""Synthetic accounts, no service credentials or business data."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from jev_workspace.core.api.integration_trigger import (
    FixedExternalTriggerRequest,
    _external_writeback_payload,
)
from jev_workspace.core.integrations.configuration import (
    ExpressionNode,
    FieldMapping,
    IntegrationConfig,
    SourceEntity,
)
from jev_workspace.core.integrations.entry_receipts import (
    prepare_entries,
    verify_entries,
)
from jev_workspace.core.integrations.kingdee.client import (
    KingdeeClientError,
    KingdeeOperationResult,
)
from jev_workspace.core.integrations.org_routing import (
    check_routes,
    master_key,
    resolve_route,
)
from jev_workspace.core.services.kingdee import KingdeeRequestError, KingdeeService


def route(code):
    return {
        "org_code": code,
        "binding": {
            "profile_id": "target-" + code,
            "system": "kingdee",
            "base_url": "http://isolated.invalid/K3Cloud",
            "account_id": "ledger-" + code,
        },
    }


def task(master=False):
    return IntegrationConfig(
        id="org-supplier" if master else "org-po",
        name="组织回归",
        target_system="kingdee",
        target_type="supplier" if master else "purchase_order",
        source_id="fixture",
        source_database="NX",
        target_profile_id="target-01",
        target_account="ledger-01",
        source_entities=[
            SourceEntity("table", "dbo", "MMV" if master else "MMPO", "h", "RecordID")
        ],
        mappings=[
            FieldMapping(
                "Model.FNumber" if master else "Model.FBillNo",
                ExpressionNode("constant", "TEST"),
                "text",
                True,
                "header",
            )
        ],
        enabled=True,
        status="enabled",
        target_actions=["Save"],
        target_options={
            "trigger_selector": "record_id",
            "route_review": {"state": "object_confirmed"},
            "org_routes": [route("01"), route("02")],
        },
    )


def sample(form="PUR_PurchaseOrder"):
    entity = "FPOOrderEntry" if form == "PUR_PurchaseOrder" else "FInStockEntry"
    identity = {
        "field": "kdCode",
        "record_id": "7",
        "fid": None,
        "path": "Model." + entity,
        "org_code": "01",
        "entries": [None, None],
        "entry_field": "d.kdEntryID",
        "source_keys": ["A", "B"],
    }
    data = {
        "Model": {
            "FBillNo": "T7",
            entity: [{"FMaterialId": {"FNumber": "MAT"}, "FQty": 1} for _ in range(2)],
        }
    }
    return identity, data


def answer(data, form="PUR_PurchaseOrder"):
    entity = "FPOOrderEntry" if form == "PUR_PurchaseOrder" else "FInStockEntry"
    lines = [
        dict(r, FEntryID=r.get("FEntryID") or (101 + n))
        for n, r in enumerate(data["Model"][entity])
    ]
    return {
        "Result": {
            "NeedReturnData": [{"FID": 800, "FBillNo": "T7", entity: lines[::-1]}]
        }
    }


class FakeTarget:
    configured = True

    def __init__(self, code):
        self.code, self.calls, self.case = code, [], "ok"

    def save(self, *, form_id, data):
        self.calls.append(deepcopy(data))
        if self.case in ("unknown", "failed"):
            raise KingdeeClientError(
                "fixture", "fixture", unknown=self.case == "unknown"
            )
        if form_id == "BD_SUPPLIER":
            return KingdeeOperationResult("save", True, "900" + self.code, "S7", {})
        return KingdeeOperationResult(
            "save", True, "800", "T7", answer(data) if self.case != "missing" else {}
        )

    def submit(self, **kw):
        raise KingdeeClientError("rejected", "fixture")


@pytest.fixture
def routed(monkeypatch):
    service = KingdeeService.in_memory()
    accounts = {c: FakeTarget(c) for c in ("01", "02")}
    for master in (False, True):
        service.configurations.save(task(master).to_dict())

    def preview(config, **kwargs):
        identity, data = sample()
        if config.target_type == "supplier":
            identity, data = (
                {"field": "kdCode", "record_id": "7"},
                {"Model": {"FNumber": "S7"}},
            )
        return {
            "status": "sample_validated",
            "errors": [],
            "has_more": False,
            "documents": [{"source_key": "7", "identity": identity, "data": data}],
        }

    service.sources = SimpleNamespace(
        resolve_integration_record=lambda *a, **kw: "7", integration_preview=preview
    )
    service.targets = SimpleNamespace(
        command_binding=lambda config: route(config.target_profile_id[-2:])["binding"],
        dispatch_client=lambda config: accounts[config.target_account[-2:]],
        command_document_status=lambda *a: {
            "kingdee_entry_ids": [{"index": 0, "entry_id": "WRONG"}]
        },
    )
    monkeypatch.setattr(
        "jev_workspace.target_catalog.prepare_target_configuration",
        lambda c, config, **kw: (config, {}),
    )
    yield service, accounts
    service.close()


def trigger(service, code="01", master=False, **kw):
    return service.trigger_task(
        "org-supplier" if master else "org-po",
        selector={"record_id": "7"},
        org_code=code,
        **kw,
    )


@pytest.mark.parametrize("bad", ["", "ALL,01", "01|02", " 01", 1, None, ["01"]])
def test_strict_json_org(bad):
    with pytest.raises(ValidationError):
        FixedExternalTriggerRequest(task_id="test", record_id="1", org_code=bad)


@pytest.mark.parametrize("code", [None, "ALL", "03", "02"])
def test_unmatched_org_cannot_write(routed, code):
    service, clients = routed
    with pytest.raises(KingdeeRequestError, match="组织|org_code"):
        trigger(service, code)
    assert all(not c.calls for c in clients.values())


def test_changed_or_duplicate_binding_is_not_an_authority():
    config = task()
    with pytest.raises(ValueError, match="身份已经变化"):
        resolve_route(
            config,
            "01",
            SimpleNamespace(command_binding=lambda c: route("02")["binding"]),
        )
    config.target_options["org_routes"][1]["org_code"] = "01"
    with pytest.raises(ValueError, match="重复"):
        check_routes(config)
    config.target_options.clear()
    with pytest.raises(ValueError):
        resolve_route(config, "01", None)
    assert resolve_route(config, None, None) == (config, None)


def test_save_correlates_original_and_query_envelopes(routed):
    service, clients = routed
    result = trigger(service)
    assert result["status"] == "saved"
    for item in [result, service.query_command(result["command_id"])]:
        envelope = _external_writeback_payload(item)
        assert (
            envelope["org_code"] == "01" and envelope["entry_receipt_status"] == "ready"
        )
        assert [
            (r["source_entry_key"], r["entry_id"])
            for r in envelope["kingdee_entry_ids"]
        ] == [("A", "101"), ("B", "102")]
    assert len(clients["01"].calls) == 1 and not clients["02"].calls


def test_missing_receipt_is_not_fabricated_on_view(routed):
    service, clients = routed
    clients["01"].case = "missing"
    item = trigger(service)
    assert item["status"] == "unknown" and item["kingdee_save_status"] == "success"
    envelope = _external_writeback_payload(service.query_command(item["command_id"]))
    assert (
        envelope["entry_receipt_status"] == "unverified"
        and "kingdee_entry_ids" not in envelope
    )
    assert len(clients["01"].calls) == 1


def test_master_two_targets_partial_failure_and_recovery(routed):
    service, clients = routed
    first = trigger(service, "01", True)
    clients["02"].case = "failed"
    assert trigger(service, "02", True)["status"] == "failed"
    clients["02"].case = "ok"
    second = trigger(service, "02", True)
    for item, fid in [(first, "90001"), (second, "90002")]:
        scope = item["response"]["mutation"]["org_scope"]
        assert service.store.setting(master_key(scope))["fid"] == fid
        assert _external_writeback_payload(item)["kingdee_fid"] == fid
    assert len(clients["01"].calls) == 1 and len(clients["02"].calls) == 2


@pytest.mark.parametrize("legacy", [None, 0, 1067166, "invalid", "missing"])
def test_master_read_plan_ignores_obsolete_header_identity(legacy):
    from jev_workspace.core.integrations.preview import build_read_plan, preview_rows

    config = task(True)
    meta = {"h": [{"name": "RecordID", "type": "bigint"}]}
    row = {"h.RecordID": 7}
    if legacy != "missing":
        meta["h"].append({"name": "kdCode", "type": "bigint"})
        row["h.kdCode"] = legacy
    plan = build_read_plan(config, meta, record_key=7, read_identity=True)
    assert plan.fields == ("h.RecordID",)
    identity = preview_rows(config, plan, [row], operation="auto")["documents"][0]["identity"]
    assert identity["record_id"] == 7 and identity["field"] is identity["fid"] is None


@pytest.mark.parametrize("operation", ["update", "delete", "submit", "audit", "withdraw", "unaudit"])
def test_unbound_master_cannot_use_old_fid_for_existing_target(routed, operation):
    service, clients = routed
    original = service.sources.integration_preview

    def preview(*args, **kw):
        result = original(*args, **kw)
        result["documents"][0]["identity"]["fid"] = 1067166
        return result

    service.sources.integration_preview = preview
    with pytest.raises(KingdeeRequestError, match="主档的金蝶绑定"):
        trigger(service, "01", True, operation=operation)
    assert not any(c.calls for c in clients.values())


def test_unknown_master_save_requires_reconciliation(routed):
    service, clients = routed
    clients["01"].case = "unknown"
    assert trigger(service, "01", True)["status"] == "unknown"
    with pytest.raises(KingdeeRequestError, match="核验"):
        trigger(service, "01", True)
    assert len(clients["01"].calls) == 1


@pytest.mark.parametrize("form", ["PUR_PurchaseOrder", "STK_InStock"])
@pytest.mark.parametrize(
    "issue",
    [
        "none",
        "duplicate",
        "missing",
        "extra",
        "wrong",
        "badmaterial",
        "header",
        "exception",
        "old",
    ],
)
def test_protocol(form, issue):
    identity, data = sample(form)
    entity = identity["path"][6:]
    if issue == "old":
        identity["entries"][0] = 911
        data["Model"][entity][0]["FEntryID"] = 911
    plan = prepare_entries(form, identity, data)
    response = answer(data, form)
    header = response["Result"]["NeedReturnData"][0]
    lines = header[entity]
    if issue == "none":
        assert [r["entry_id"] for r in verify_entries(plan, "800", response)] == [
            "101",
            "102",
        ]
        return
    if issue == "duplicate":
        lines[0]["FEntryID"] = 101
    if issue == "missing":
        lines.pop()
    if issue == "extra":
        lines.append(lines[0])
    if issue == "wrong":
        lines[0].update(FSeq=123, FTHIRDENTRYID="X")
    if issue == "badmaterial":
        lines[0]["FMaterialId"] = {"FNumber": "other"}
    if issue == "header":
        header["FID"] = 912
    if issue == "exception":
        header["Exception"] = "warning"
    if issue == "old":
        lines[-1]["FEntryID"] = 997
    with pytest.raises(ValueError):
        verify_entries(plan, "800", response)


@pytest.mark.parametrize("master", [False, True])
def test_receipt_db_failure_after_save_is_not_replayed(routed, monkeypatch, master):
    service, clients = routed
    from jev_workspace.core.integrations import org_storage

    original = org_storage.persist

    def fail(store, db, record):
        original(store, db, record)
        raise RuntimeError("simulated transaction fault")

    monkeypatch.setattr(org_storage, "persist", fail)
    result = trigger(service, master=master)
    read = service.query_command(result["command_id"])
    assert read["status"] == "unknown" and read["kingdee_save_status"] == "success"
    assert read["kingdee_fid"] == ("90001" if master else "800")
    assert read["error_code"] == "receipt_persist_failed"
    assert service.store.setting("org-receipt:" + result["command_id"]) is None
    if master:
        with pytest.raises(KingdeeRequestError, match="核验"):
            trigger(service, master=True)
    else:
        assert _external_writeback_payload(read)["entry_receipt_status"] == "unverified"
    assert len(clients["01"].calls) == 1


def test_frozen_command_survives_submit_failure(routed):
    service, clients = routed
    t = task()
    t.target_actions = ["Save", "Submit"]
    service.configurations.save(t.to_dict())
    result = trigger(service)
    assert result["status"] == "failed" and result["kingdee_save_status"] == "success"
    assert result["kingdee_fid"] == "800"
    assert (
        _external_writeback_payload(service.query_command(result["command_id"]))[
            "entry_receipt_status"
        ]
        == "ready"
    )
    assert len(clients["01"].calls) == 1


def test_ambiguous_read_never_defaults_to_first_ledger(routed):
    with pytest.raises(KingdeeRequestError, match="command_id"):
        routed[0].query_target("org-po", target_id="800")


def test_concurrent_master_reservation_and_reopen(tmp_path):
    from contextlib import closing

    from jev_workspace.core.integrations import org_routing, org_storage
    from jev_workspace.core.kingdee.storage import KingdeeStore

    scope = org_routing.source_scope(task(True), route("01"), "BD_SUPPLIER", "7", {})
    with closing(KingdeeStore(tmp_path / "sqlite.db")) as store:
        org_storage.reserve(store, scope, "C1", None)
    with closing(KingdeeStore(tmp_path / "sqlite.db")) as store:
        with pytest.raises(org_storage.BindingConflict):
            org_storage.reserve(store, scope, "C2", None)
        org_storage.release_rejected(store, scope, "C2")
        assert store.setting(master_key(scope))["command"] == "C1"
        with store._connection as db:
            org_storage.persist(
                store,
                db,
                {"scope": scope, "command": "C1", "state": "bound", "fid": "321"},
            )
        assert org_routing.master_identity(store, scope, {})["fid"] == "321"
        org_storage.reserve(store, scope, "C3", "321")
        org_storage.release_rejected(store, scope, "C3")
        assert org_routing.master_identity(store, scope, {})["fid"] == "321"


def test_read_plan_to_real_assembler_to_receipt():
    from jev_workspace.core.integrations.configuration import SourceJoin
    from jev_workspace.core.integrations.preview import build_read_plan, preview_rows

    t = task()
    t.source_entities.append(SourceEntity("table", "dbo", "MMPOD", "d", "POID"))
    t.joins = [SourceJoin("h", "RecordID", "INNER", "d", "RecordID")]
    t.detail_entity = "d"
    t.mappings.append(
        FieldMapping(
            "Model.FPOOrderEntry[].FMaterialId.FNumber",
            ExpressionNode("field", "d.material"),
            "text",
            True,
            "detail",
        )
    )
    meta = {
        a: [{"name": n, "type": "nvarchar"} for n in names]
        for a, names in [
            ("h", ["RecordID", "orgID", "kdCode"]),
            ("d", ["RecordID", "POID", "material", "kdEntryID"]),
        ]
    }
    plan = build_read_plan(t, meta, record_key="7", read_identity=True)
    rows = [
        {
            "h.RecordID": "7",
            "h.kdCode": None,
            "h.orgID": "01",
            "d.material": "MAT",
            "d.POID": k,
            "d.kdEntryID": None,
        }
        for k in ["PO-2", "PO-1"]
    ]
    rendered = preview_rows(t, plan, rows, operation="save")
    doc = rendered["documents"][0]
    identity = doc["identity"]
    assert identity["source_keys"] == ["PO-2", "PO-1"] and identity["org_code"] == "01"
    planned = prepare_entries("PUR_PurchaseOrder", identity, doc["data"])
    response = answer(doc["data"])
    response["Result"]["NeedReturnData"][0]["FBillNo"] = "TEST"
    assert [
        r["source_entry_key"] for r in verify_entries(planned, "800", response)
    ] == ["PO-2", "PO-1"]
    rows[-1]["h.orgID"] = "02"
    assert preview_rows(t, plan, rows, operation="save")["status"] == "failed"


def test_organization_rejects_missing_original_entry_ids():
    from jev_workspace.core.integrations.kingdee.mutations import _bind_entries

    identity, data = sample()
    metadata = {"Entrys": [{"Key": "FPOOrderEntry", "EntryPkFieldName": "FEntryID"}]}
    with pytest.raises(KingdeeRequestError, match="原单"):
        _bind_entries(identity, metadata, {}, data["Model"])


def test_organization_confirmation_includes_second_account():
    from jev_workspace.configuration_review import confirmation_binding

    old = task().to_dict()
    new = deepcopy(old)
    new["target_options"]["org_routes"][1]["binding"]["account_id"] = "new-center"
    assert confirmation_binding(old) != confirmation_binding(new)
    old["target_options"].pop("org_routes")
    assert "org_routes" not in confirmation_binding(old)


def test_link_and_current_receipt_keys_are_distinct():
    identity, data = sample("STK_InStock")
    row = data["Model"]["FInStockEntry"][0]
    row["FInStockEntry_Link"] = [
        {"FInStockEntry_Link_FSBillId": 456, "FInStockEntry_Link_FSId": 987}
    ]
    plan = prepare_entries("STK_InStock", identity, data)
    assert row["FTHIRDENTRYID"] == "A"
    assert row["FInStockEntry_Link"][0]["FInStockEntry_Link_FSId"] == 987
    assert (
        verify_entries(plan, "800", answer(data, "STK_InStock"))[0]["entry_id"] == "101"
    )


def test_verified_import_rejects_reverse_conflict_without_partial_binding(routed):
    from jev_workspace.core.integrations import org_routing, org_storage

    store = routed[0].store
    scope = org_routing.source_scope(task(True), route("01"), "BD_SUPPLIER", "7", {})
    record = {
        "scope": scope,
        "command": "seed-01",
        "number": "VEN001",
        "state": "bound",
        "fid": "501",
        "record_id": "7",
    }
    assert org_storage.import_verified_master(store, record)
    assert not org_storage.import_verified_master(store, record)
    other = {**scope, "source_key": "8"}
    with pytest.raises(org_storage.BindingConflict):
        org_storage.import_verified_master(
            store, {**record, "scope": other, "command": "seed-02", "record_id": "8"}
        )
    assert store.setting(master_key(other)) is None
    assert org_routing.master_identity(store, scope, {"fid": "500"})["fid"] == "501"


def test_linked_receipt_rejects_cross_org_even_when_numbers_collide():
    from jev_workspace.core.integrations.configuration import SourceJoin
    from jev_workspace.core.integrations.kingdee import entry_links
    from jev_workspace.core.integrations.preview import build_read_plan, preview_rows

    t = task()
    t.target_type = "purchase_in_stock"
    t.detail_entity = "d"
    t.source_entities = [
        SourceEntity("table", "dbo", "IO", "h", "RecordID"),
        SourceEntity("table", "dbo", "IOD", "d", "IOID"),
        SourceEntity("table", "dbo", "MMPO", "po", "RecordID"),
    ]
    t.joins = [
        SourceJoin("h", "RecordID", "INNER", "d", "RecordID"),
        SourceJoin("d", "po", "INNER", "po", "RecordID"),
    ]
    t.mappings.append(
        FieldMapping(
            "Model.FInStockEntry[].FMaterialId.FNumber",
            ExpressionNode("constant", "MAT"),
            "text",
            True,
            "detail",
        )
    )
    for key, (_, kind) in entry_links.COLUMNS.items():
        expr = (
            ExpressionNode("field", "po.kdCode")
            if key == "FSBillId"
            else ExpressionNode("constant", 123 if kind == "integer" else "test")
        )
        t.mappings.append(
            FieldMapping(
                entry_links.PREFIX + entry_links.ENTITY + "_" + key,
                expr,
                kind,
                True,
                "detail",
            )
        )
    meta = {
        a: [
            {"name": n, "type": "bigint" if n == "kdCode" else "nvarchar"}
            for n in names
        ]
        for a, names in [
            ("h", ["RecordID", "orgID", "kdCode"]),
            ("d", ["RecordID", "IOID", "po", "kdEntryID"]),
            ("po", ["RecordID", "orgID", "kdCode"]),
        ]
    }
    plan = build_read_plan(t, meta, record_key="7", read_identity=True)
    assert "po.orgID" in plan.fields
    row = {
        "h.RecordID": "7",
        "h.orgID": "01",
        "d.IOID": "I1",
        "po.RecordID": "9",
        "po.orgID": "02",
        "po.kdCode": 321,
    }
    assert preview_rows(t, plan, [row], operation="save")["status"] == "failed"
    row["po.orgID"] = "01"
    doc = preview_rows(t, plan, [row], operation="save")["documents"][0]
    assert doc["identity"]["source_keys"] == ["I1"]
    assert (
        doc["data"]["Model"]["FInStockEntry"][0]["FInStockEntry_Link"][0][
            "FInStockEntry_Link_FSBillId"
        ]
        == 321
    )


def test_verified_seed_reads_current_account_before_any_write(routed, monkeypatch):
    from jev_workspace.core.integrations import org_storage

    service, clients = routed
    config = task(True)
    config.enabled = False
    config.status = "saved"
    service.configurations.save(config.to_dict())
    service.targets.readonly_inspection = lambda config: (
        config.target_account,
        "unused",
    )

    def read(api, form, kind, **kw):
        assert api == "ledger-02" and kw["target_number"] == "S7"
        return {
            "kingdee_document_exists": True,
            "kingdee_bill_no": "S7",
            "kingdee_fid": "231",
        }

    monkeypatch.setattr(
        "jev_workspace.core.integrations.kingdee.target_query.read_target_document",
        read,
    )
    seed = org_storage.seed_from_verified_source
    with pytest.raises(org_storage.BindingConflict):
        seed(service, config.id, "02", "7", "999", apply=True)
    assert not seed(service, config.id, "02", "7", "231")["applied"]
    assert seed(service, config.id, "02", "7", "231", apply=True)["applied"]
    assert not seed(service, config.id, "02", "7", "231", apply=True)["applied"]
    assert not any(c.calls for c in clients.values())


def test_retirement_accepts_only_complete_owned_projection():
    from jev_workspace.collection.storage_retirement_dialect import _check_org_projection
    from jev_workspace.core.integrations.org_storage import COLUMNS, PROJECTION_VIEWS

    names = {"JEV_OrgIdentity"}
    columns = COLUMNS.split(",")
    views = [("dbo", name, query) for name, query in PROJECTION_VIEWS.items()]
    _check_org_projection(set(), [], [])
    _check_org_projection(names, views, columns)
    for tables, actual, fields in [
        (names, views, columns[:-1]),
        (names, views[:1], columns),
        (names, views + [views[0]], columns),
        (set(), views, columns),
        (names, views + [("dbo", "custom", "SELECT 1")], columns),
        (names, [("other", *views[0][1:]), views[1]], columns),
        (names, [(*views[0][:2], None), views[1]], columns),
        (names, [(*views[0][:2], "SELECT * FROM attendance_people"), views[1]], columns),
    ]:
        with pytest.raises(ValueError, match="未知视图"):
            _check_org_projection(tables, actual, fields)


def test_same_org_and_record_use_real_database_identity_not_calendar():
    from jev_workspace.core.integrations.org_routing import source_scope

    config = task(master=True)
    binding = route("01")

    def key(**changes):
        selected = deepcopy(binding)
        selected["binding"].update(changes)
        scope = source_scope(config, selected, "BD_SUPPLIER", "17", {})
        assert "epoch" not in scope
        return master_key(scope)

    assert key() == key(profile_id="renamed-connection")
    assert key() != key(account_id="new-center")
    assert key() != key(base_url="http://second.invalid/K3Cloud")
    config.target_options["org_routes"][0]["epoch"] = "2026-12"
    with pytest.raises(ValueError, match="数据中心绑定"):
        check_routes(config)
