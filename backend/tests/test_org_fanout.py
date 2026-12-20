from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_org_delivery import FakeTarget, route, task
from test_org_delivery import routed as routed_fixture

from jev_workspace import organizations as org
from jev_workspace.core.api import integration_trigger as api
from jev_workspace.core.integrations import org_delivery as fan
from jev_workspace.core.integrations.kingdee.client import (
    KingdeeClientError,
    KingdeeOperationResult,
)
from jev_workspace.core.services.kingdee import KingdeeRequestError


@pytest.fixture
def routed(monkeypatch):
    yield from routed_fixture.__wrapped__(monkeypatch)


def payload(**kw):
    args = {
        "task_id": "org-supplier",
        "record_id": "7",
        "org_codes": ["01", "02"],
    }
    return api.FixedExternalTriggerRequest(**(args | kw))


def mock_views(monkeypatch, accounts):
    from jev_workspace.core.integrations.kingdee import mutations

    states = {}
    monkeypatch.setattr(
        mutations.KingdeeInspection,
        "business_info",
        lambda self, f: {"PkFieldName": "FSupplierId"},
    )

    def view(api, form, kind, *, target_id, **kw):
        code = api.client.code
        assert target_id == "900" + code
        return dict(
            kingdee_document_exists=True,
            kingdee_fid=target_id,
            kingdee_bill_no="S7",
            kingdee_document_status=states.get(code, "A"),
        )

    monkeypatch.setattr(mutations, "read_target_document", view)
    return states


@pytest.fixture
def states(routed, monkeypatch):
    return mock_views(monkeypatch, routed[1])


@pytest.mark.parametrize(
    "bad",
    [
        {"org_codes": x}
        for x in [
            ["01"],
            ["01", "01"],
            ["01", 2],
            ["01", "ALL"],
            ["01", ""],
            ["a", "A"],
            "01,02",
            list("123456"),
            None,
        ]
    ]
    + [
        {"org_code": "02"},
        {"batch_id": None},
        {"retry_command_id": "kdx-" + "a" * 32},
    ],
)
def test_bad_shape(bad):
    with pytest.raises(ValidationError):
        payload(**bad)


def test_five_parallel_one_lookup_per_click(routed, states):
    s, accounts = routed
    config = task(True)
    codes = ["01", "02", "03", "04", "05"]
    config.target_options["org_routes"] = [route(c) for c in codes]
    s.configurations.save(config.to_dict())
    barrier = Barrier(5, timeout=4)
    reads = []
    s.sources.resolve_integration_record = lambda *a, **kw: reads.append(1) or "7"
    for code in codes:
        client = accounts[code] = FakeTarget(code)
        original = client.save

        def save(fn=original, **kw):
            barrier.wait()
            return fn(**kw)

        client.save = save
    req = payload(org_codes=codes)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: fan.execute(s, req), range(2)))
    assert all(r["success_count"] == 5 and r["all_succeeded"] for r in results), results
    assert reads == [1, 1] and [len(a.calls) for a in accounts.values()] == [1] * 5
    first = next(row for row in results if "未变化" not in row["message"])
    assert results[0]["batch_id"] != results[1]["batch_id"]
    for code in codes:
        assert (
            s.store.get(fan.summary(s.store, first["batch_id"], code)["command_id"])[
                "kingdee_fid"
            ]
            == "900" + code
        )


def test_repeat_reads_current_source_and_skips_completed(routed, states):
    s, accounts = routed
    accounts["02"].case = "failed"
    first = fan.execute(s, payload())
    assert not first["success"] and first["failed_org_codes"] == "02"
    accounts["02"].case = "ok"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: fan.execute(s, payload()), range(2)))
    assert all(r["success"] for r in results)
    assert [len(a.calls) for a in accounts.values()] == [1, 2]
    assert not fan.summary(s.store, first["batch_id"])["success"]


def test_unknown_rechecks_each_click_but_does_not_guess(routed, states, monkeypatch):
    from jev_workspace.core.integrations import master_recovery

    s, accounts = routed
    accounts["02"].case = "unknown"
    assert fan.execute(s, payload())["pending_count"] == 1
    reads = []

    def read(*a, **kw):
        reads.append(kw["target_number"])
        if len(reads) == 1:
            raise KingdeeClientError("kingdee_timeout", "timeout")
        if len(reads) == 2:
            return dict(
                kingdee_document_exists=True, kingdee_fid="90002", kingdee_bill_no="S7"
            )
        return dict(kingdee_document_exists=False, kingdee_query_status="not_found")

    monkeypatch.setattr(master_recovery, "read_target_document", read)
    accounts["02"].case = "ok"
    for _ in range(2):
        assert not fan.execute(s, payload())["success"]
        assert [len(x.calls) for x in accounts.values()] == [1, 1]
    assert fan.execute(s, payload())["success"]
    assert reads == ["S7"] * 3 and [len(x.calls) for x in accounts.values()] == [1, 2]


def test_fail_closed_preflight_and_documents(routed):
    s, accounts = routed
    for req in [payload(org_codes=["01", "03"]), payload(task_id="org-po")]:
        with pytest.raises(KingdeeRequestError):
            fan.execute(s, req)
    accounts["02"].configured = False
    with pytest.raises(KingdeeRequestError):
        fan.execute(s, payload())
    assert not any(a.calls for a in accounts.values())


def test_http_and_read_only_history(routed, monkeypatch, states):
    s, accounts = routed
    accounts["02"].case = "failed"
    app = FastAPI()
    app.state.kingdee_service = s
    app.include_router(api.trigger_router)
    client = TestClient(app)
    post = "/v1/nx/integration/external-executions"
    get = "/v1/nx/integration/commands"
    body = payload().model_dump(exclude_unset=True)
    monkeypatch.setattr(api, "has_valid_access_token", lambda req: False)
    assert client.post(post, json=body).status_code == 401
    monkeypatch.setattr(api, "has_valid_access_token", lambda req: True)
    res = client.post(post, json=body)
    assert (
        res.status_code == 200
        and set(res.json()) == {"success", "delivery_status", "message"}
        and res.json()["success"] is False
    )
    batch = s.store.integration_execution_records("org-supplier")[0]["batch_id"]
    assert (
        client.get(get, params={"batch_id": batch, "command_id": "x"}).status_code
        == 422
    )
    accounts["02"].case = "ok"
    assert client.post(post, json=body).json()["success"] is True
    assert (
        client.get(get, params={"batch_id": batch, "org_code": "02"}).json()[
            "branch_status"
        ]
        == "failed"
    )
    assert [len(x.calls) for x in accounts.values()] == [1, 2]


def test_reopen_and_resubmit(routed, tmp_path, states):
    from contextlib import closing
    from jev_workspace.core.kingdee.storage import KingdeeStore

    s, accounts = routed
    original = s.store
    db = tmp_path / "isolated.db"
    try:
        with closing(KingdeeStore(db)) as disk:
            original._connection.backup(disk._connection)
            s.store = disk
            accounts["02"].case = "failed"
            first = fan.execute(s, payload())
        with closing(KingdeeStore(db)) as disk:
            s.store = disk
            accounts["02"].case = "ok"
            assert not fan.summary(disk, first["batch_id"])["success"]
            assert fan.execute(s, payload())["success"]
            assert [len(x.calls) for x in accounts.values()] == [1, 2]
    finally:
        s.store = original


def test_missing_outbox_is_not_success(routed, monkeypatch):
    s, accounts = routed
    monkeypatch.setattr(
        fan, "_write", lambda *a: (_ for _ in ()).throw(RuntimeError("offline"))
    )
    assert fan.execute(s, payload())["pending_count"] == 2
    assert not any(a.calls for a in accounts.values())


def test_real_read_plan_one_immutable_sample(routed, monkeypatch):
    from types import SimpleNamespace

    from jev_workspace.core.integrations import business_parameters, preview
    from jev_workspace.core.kingdee.sources import SourceMappings

    s, _ = routed
    reads = []
    source = SourceMappings(
        s,
        reader=SimpleNamespace(
            integration_sample=lambda *a: reads.append(1) or [{"n": "before"}]
        ),
    )
    plan = preview.ReadPlan("select fixture", ("n",), {}, 1)
    source._integration_read_plan = lambda *a, **kw: ({"database": "NX"}, plan)
    monkeypatch.setattr(
        business_parameters, "apply_business_parameters", lambda config, **kw: config
    )
    monkeypatch.setattr(preview, "validate_target", lambda *a, **kw: None)

    def render(config, plan, rows, **kw):
        assert rows[0]["n"] == "before"
        rows[0]["n"] = "after"
        return {}

    monkeypatch.setattr(preview, "preview_page", render)
    snapshot = {}
    for _ in range(5):
        source.integration_preview(
            task(True), field_catalog={}, organizations=[], batch_snapshot=snapshot
        )
    assert reads == [1]
    source._integration_read_plan = lambda *a, **kw: ({"database": "wrong"}, plan)
    with pytest.raises(ValueError, match="读取计划"):
        source.integration_preview(
            task(True), field_catalog={}, organizations=[], batch_snapshot=snapshot
        )


def test_workers_acquire_own_sessions(routed):
    from threading import get_ident

    s, accounts = routed
    caller = get_ident()
    dispatch = s.targets.dispatch_client

    def client(config):
        if get_ident() == caller:
            # Valid preflight clients, but never valid for a different thread's writes.
            return FakeTarget(config.target_account[-2:])
        return dispatch(config)

    s.targets.dispatch_client = client
    assert fan.execute(s, payload())["all_succeeded"]
    assert [len(a.calls) for a in accounts.values()] == [1, 1]


def test_org_catalog_path(routed, states):
    s, accounts = routed
    s.targets.store = s.store
    s.store.put_setting(
        "source:fixture",
        {"id": "fixture", "server": "isolated.invalid", "database": "NX", "port": 1433},
    )
    items = []
    for code in accounts:
        target = route(code)["binding"].copy()
        tid = target.pop("profile_id")
        s.store.put_setting("integration-target:" + tid, dict(target, id=tid))
        items.append(
            {
                "code": code,
                "id": "org-" + code,
                "name": "组织" + code,
                "source_id": "fixture",
                "target_id": tid,
            }
        )
    s.store.put_setting(org.KEY, {"items": items})
    config = task(True)
    ids = [x["id"] for x in items]
    snap = org.snapshot(s.store, ids)
    config.target_options.update(
        organization_ids=ids,
        source_binding=snap["source_binding"],
        org_routes=snap["org_routes"],
    )
    s.configurations.save(config.to_dict())
    accounts["02"].case = "failed"
    res = fan.execute(s, payload())
    assert res["failed_org_codes"] == "02"
    assert "组织01：投递成功" in res["message"] and "组织02：" in res["message"]
    items[1]["target_id"] = ""
    s.store.put_setting(org.KEY, {"items": items})
    with pytest.raises(KingdeeRequestError):
        fan.execute(s, payload())
    assert [len(x.calls) for x in accounts.values()] == [1, 1]
    items[1]["target_id"] = "target-02"
    s.store.put_setting(org.KEY, {"items": items})
    accounts["02"].case = "ok"
    assert fan.execute(s, payload())["success"]
    assert [len(x.calls) for x in accounts.values()] == [1, 2]


@pytest.mark.parametrize("stage", ["submit", "audit"])
def test_resume_missing_steps_from_live_status(routed, states, stage):
    s, accounts = routed
    config = task(True)
    config.target_actions = ["Save", "Submit", "Audit"]
    s.configurations.save(config.to_dict())
    calls = []

    def action(code, step):
        def invoke(**kw):
            calls.append((code, step))
            if code == "02" and step == stage and calls.count((code, step)) == 1:
                raise KingdeeClientError("kingdee_" + step + "_failed", "资料有误")
            states[code] = "B" if step == "submit" else "C"
            return KingdeeOperationResult(step, True, kw["fid"], "S7", {})

        return invoke

    for code, target in accounts.items():
        target.submit = action(code, "submit")
        target.audit = action(code, "audit")
    first = fan.execute(s, payload())
    assert not first["success"] and "资料有误" in first["message"]
    assert fan.execute(s, payload())["success"]
    assert [len(x.calls) for x in accounts.values()] == [1, 1]
    assert calls.count(("02", stage)) == 2 and len(calls) == 5
    assert fan.execute(s, payload())["success"] and len(calls) == 5


@pytest.mark.parametrize("before,reverse", [("C", "unaudit"), ("B", "withdraw")])
def test_edited_master_updates_audited_and_inserts_missing(
    routed, states, before, reverse
):
    s, accounts = routed
    config = task(True)
    config.target_actions = ["Save", "Submit", "Audit"]
    s.configurations.save(config.to_dict())
    actions = []

    def ok(**kw):
        if kw.get("action"):
            actions.append(kw["action"])
        return KingdeeOperationResult("ok", True, kw["fid"], "S7", {})

    for target in accounts.values():
        target.submit = target.audit = target.reverse_action = ok
    accounts["02"].case = "failed"
    assert not fan.execute(s, payload())["success"]
    states["01"] = before
    accounts["02"].case = "ok"
    preview = s.sources.integration_preview

    def changed(*a, **kw):
        r = preview(*a, **kw)
        r["documents"][0]["data"]["Model"]["FName"] = "修改后"
        return r

    s.sources.integration_preview = changed
    assert fan.execute(s, payload())["success"]
    assert [a.calls[-1]["Model"].get("FSupplierId") for a in accounts.values()] == [
        90001,
        None,
    ]
    assert actions == [reverse] and all(
        a.calls[-1]["Model"]["FName"] == "修改后" for a in accounts.values()
    )


def block_worker(s):
    from threading import get_ident

    original = s.targets.dispatch_client
    caller = get_ident()

    def interrupted(config):
        if get_ident() != caller and config.target_account.endswith("02"):
            raise RuntimeError("worker connection unavailable")
        return original(config)

    s.targets.dispatch_client = interrupted
    return original


def test_not_sent_recoverable_without_unlock(routed, states):
    s, accounts = routed
    original = block_worker(s)
    first = fan.execute(s, payload())
    assert "未发出" in first["message"] and first["failed_count"] == 1
    s.targets.dispatch_client = original
    assert fan.execute(s, payload())["success"] and [
        len(x.calls) for x in accounts.values()
    ] == [1, 1]


def test_submit_exception_without_receipt_is_not_preflight(routed, monkeypatch):
    s, _ = routed
    monkeypatch.setattr(
        s, "_submit", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("lost"))
    )
    res = fan.execute(s, payload())
    assert res["pending_count"] == 2 and "retry_command_id" not in res


def test_unknown_does_not_freeze_other_record_same_task(routed):
    s, accounts = routed
    accounts["02"].case = "unknown"
    first = fan.execute(s, payload())
    assert first["pending_org_codes"] == "02"
    assert not s._record_locks._items
    preview = s.sources.integration_preview

    def second_record(*args, **kwargs):
        result = preview(*args, **kwargs)
        row = result["documents"][0]
        row["source_key"] = row["identity"]["record_id"] = "8"
        row["data"]["Model"]["FNumber"] = "S8"
        return result

    s.sources.resolve_integration_record = lambda *a, **kw: "8"
    s.sources.integration_preview = second_record
    for code in accounts:
        accounts[code] = FakeTarget("8" + code)
    assert fan.execute(s, payload(record_id="8"))["all_succeeded"]
    assert fan.summary(s.store, first["batch_id"])["pending_org_codes"] == "02"
    assert not s._record_locks._items


@pytest.mark.parametrize("stage", ["save", "submit", "audit"])
def test_one_unapproved_material_whole_order_receipt(routed, monkeypatch, stage):
    s, accounts = routed
    config = task(False)
    config.target_actions = ["Save", "Submit", "Audit"]
    s.configurations.save(config.to_dict())
    preview = s.sources.integration_preview

    def three(*a, **kw):
        r = preview(*a, **kw)
        doc = r["documents"][0]
        doc["identity"].update(entries=[None] * 3, source_keys=["A", "B", "C"])
        doc["data"]["Model"]["FPOOrderEntry"] = [
            dict(FMaterialId=dict(FNumber=n), FQty=1) for n in ("M1", "M2", "M3")
        ]
        return r

    s.sources.integration_preview = three
    target = accounts["01"]
    save = target.save
    calls = []

    def step(name):
        def run(**kw):
            calls.append(name)
            if name == "save":
                assert [
                    r["FMaterialId"]["FNumber"]
                    for r in kw["data"]["Model"]["FPOOrderEntry"]
                ] == ["M1", "M2", "M3"]
            if name == stage:
                raise KingdeeClientError(
                    "kingdee_" + name + "_failed", "第3行物料M3未审核"
                )
            return (
                save(**kw)
                if name == "save"
                else KingdeeOperationResult(name, True, "800", "T7", {})
            )

        return run

    for name in ["save", "submit", "audit"]:
        setattr(target, name, step(name))
    app = FastAPI()
    app.state.kingdee_service = s
    app.include_router(api.trigger_router)
    monkeypatch.setattr(api, "has_valid_access_token", lambda req: True)
    res = TestClient(app).post(
        "/v1/nx/integration/external-executions",
        json={"task_id": "org-po", "record_id": "7", "org_code": "01"},
    )
    body = res.json()
    assert res.status_code == 200 and body["success"] is False
    assert body["failed_operation"] == stage and "第3行物料M3未审核" in body["message"]
    assert (
        calls
        == ["save", "submit", "audit"][: ["save", "submit", "audit"].index(stage) + 1]
    )
    if stage == "save":
        assert "kingdee_fid" not in body and "kingdee_entry_ids" not in body
    else:
        assert body["kingdee_fid"] == "800" and body["entry_receipt_status"] == "ready"
        assert len(body["kingdee_entry_ids"]) == 3 and "已完成保存" in body["message"]


def test_repair_verified_save_after_local_transaction_failure(
    routed, states, monkeypatch
):
    from jev_workspace.core.integrations import master_recovery, org_storage

    s, accounts = routed
    persist = org_storage.persist

    def fail_once(store, db, record):
        persist(store, db, record)
        if record["fid"] == "90002":
            raise RuntimeError("storage failed")

    monkeypatch.setattr(org_storage, "persist", fail_once)
    assert fan.execute(s, payload())["pending_count"] == 1
    monkeypatch.setattr(org_storage, "persist", persist)

    def read(*a, **kw):
        assert kw["target_id"] == "90002"
        return dict(
            kingdee_document_exists=True, kingdee_bill_no="S7", kingdee_fid="90002"
        )

    monkeypatch.setattr(master_recovery, "read_target_document", read)
    result = fan.execute(s, payload())
    assert result["success"], result
    assert [len(a.calls) for a in accounts.values()] == [1, 1]


def test_business_response_never_exposes_sensitive_diagnostic():
    body = api._external_writeback_payload(
        dict(
            status="failed",
            error_code="kingdee_save_failed",
            error_message="token=private-value",
        )
    )
    assert "private-value" not in str(body)


def test_one_network_failure_in_preflight_does_not_prevent_other_branch(
    routed, states, monkeypatch
):
    from jev_workspace.core.integrations.kingdee import mutations

    s, accounts = routed
    accounts["02"].case = "failed"
    assert not fan.execute(s, payload())["success"]
    accounts["02"].case = "ok"

    def fail(*a, **kw):
        raise KingdeeClientError("kingdee_network_error", "timeout")

    monkeypatch.setattr(mutations, "read_target_document", fail)
    result = fan.execute(s, payload())
    assert result["failed_org_codes"] == "01" and result["succeeded_org_codes"] == "02"
    assert [len(a.calls) for a in accounts.values()] == [1, 2]


def test_unknown_audit_is_checked_not_repeated_when_target_already_approved(
    routed, states
):
    s, accounts = routed
    config = task(True)
    config.target_actions = ["Save", "Submit", "Audit"]
    s.configurations.save(config.to_dict())
    calls = []

    def action(code, step):
        def do(**kw):
            calls.append((code, step))
            states[code] = "B" if step == "submit" else "C"
            if code == "02" and step == "audit":
                raise KingdeeClientError(
                    "kingdee_network_error", "lost audit", unknown=True
                )
            return KingdeeOperationResult(step, True, kw["fid"], "S7", {})

        return do

    for code, target in accounts.items():
        target.submit = action(code, "submit")
        target.audit = action(code, "audit")
    lost = fan.execute(s, payload())
    assert lost["delivery_status"] == "pending_verification" and not lost["success"]
    assert "已完成保存、提交；金蝶审核结果未确认" in lost["message"]
    assert fan.execute(s, payload())["success"]
    assert len(calls) == 4 and [len(a.calls) for a in accounts.values()] == [1, 1]


@pytest.mark.parametrize("kind", sorted(fan.MASTER_TYPES))
def test_public_org_array_reports_all_unpublished_codes_without_writes(routed, monkeypatch, kind):
    service, accounts = routed
    config = task(True)
    config.id = "array-" + kind.replace("_", "-")
    config.target_type = kind
    service.configurations.save(config.to_dict())
    app = FastAPI()
    app.state.kingdee_service = service
    app.include_router(api.trigger_router)
    monkeypatch.setattr(api, "has_valid_access_token", lambda req: True)
    body = {"task_id":config.id, "record_id":"5845", "operation":"auto", "org_codes":["G01", "G02"]}
    result = TestClient(app).post("/v1/nx/integration/external-executions", json=body).json()
    assert not result["success"] and result["delivery_status"] == "rejected"
    assert "G01、G02" in result["message"] and "可用组织编码：01、02" in result["message"]
    assert "单个" not in result["message"] and not any(a.calls for a in accounts.values())
