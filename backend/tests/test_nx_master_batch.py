"""Real task, org storage, outbox, target-query and command paths, no external I/O."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from jev_workspace.core.integrations.kingdee.client import KingdeeClientError


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    from nx_master_batch_lab import Lab, run

    lab = Lab()
    db, checkpoint = tmp_path / "lab.db", tmp_path / "intents"
    with lab.open(db) as service:
        yield SimpleNamespace(
            lab=lab,
            service=service,
            book=lab.books["01"],
            db=db,
            checkpoint=checkpoint,
            run=lambda plan, **kw: run(service, plan, checkpoint, **kw),
        )


def apply(env, plan, action="deliver", limit=1):
    preview = env.run(plan, limit=limit)
    assert preview["status"] == "ready" and preview["action"] == action
    return env.run(plan, mode=action, confirm=preview["confirm"], limit=limit)


def test_explicit_bounded_two_books_and_restart(env):
    from nx_master_batch import run

    config = env.lab.install(env.service)
    a, b = [env.lab.plan(config, org) for org in ("01", "02")]
    preview = env.run(a)
    assert preview["count"] == 1 and preview["counts"] == {"deliver": 2}
    assert env.run(a, mode="reconcile")["status"] == "incomplete"
    for plan, kwargs in [
        (a, {}),
        (b, {"confirm": preview["confirm"]}),
        (a, {"confirm": preview["confirm"], "limit": 2}),
    ]:
        assert env.run(plan, mode="deliver", **kwargs)["status"] == "confirmation_required"
    assert env.run(a, mode="seed", confirm=preview["confirm"])["attempted"] == 0
    assert not env.checkpoint.exists() and not env.service.store.settings("org-master:")
    assert not any(book.calls for book in env.lab.books.values())
    result = apply(env, a)
    command = result["rows"][0]["command_id"]
    assert env.service.query_command(command)["response"]["mutation"]["operation"] == "insert"
    assert result["counts"] == {"verified": 1, "deliver": 1}
    assert env.run(a, mode="deliver", confirm=preview["confirm"])["attempted"] == 0
    assert apply(env, b, limit=2)["attempted"] == 2
    with env.lab.open(env.db) as reopened:
        plan = run(reopened, a, env.checkpoint)
        assert plan["count"] == 1
        assert run(reopened, a, env.checkpoint, mode="deliver", confirm=plan["confirm"])["attempted"] == 1
        for book in (a, b):
            assert run(reopened, book, env.checkpoint, mode="reconcile")["counts"] == {"verified": 2}
            assert (
                run(reopened, book, env.checkpoint, mode="deliver", confirm=plan["confirm"])["attempted"] == 0
            )
        assert {r["fid"] for r in reopened.store.settings("org-master:")} == {"101", "102", "201", "202"}
        assert all(len(book.calls) == 2 for book in env.lab.books.values())
    assert len(list(env.checkpoint.glob("*.intent"))) == 4
    assert "LAB-A" not in json.dumps(result) and "book-01" not in json.dumps(result)


@pytest.mark.parametrize("org", [None, 1, "1", "ALL", "01,02", ["01"]])
def test_no_default_or_broadcast(env, org):
    plan = env.lab.plan(env.lab.install(env.service))
    plan["org_code"] = org
    assert "confirm" not in env.run(plan)
    assert not env.book.calls


@pytest.mark.parametrize(
    "case",
    [
        "version",
        "scope_pin",
        "org_code",
        "kind",
        "duplicate",
        "same_number",
        "record_id",
        "bad_fid",
        "number",
        "unknown_field",
        "target_changed",
    ],
)
def test_fail_closed_before_first_write(env, case):
    plan = env.lab.plan(env.lab.install(env.service))
    stage = plan["stages"][0]
    rows = stage["rows"]
    if case == "duplicate":
        rows.append(rows[0])
    elif case == "same_number":
        rows[1]["number"] = rows[0]["number"].lower()
    elif case in ("org_code", "scope_pin"):
        plan[case] = "02" if case == "org_code" else "changed"
    elif case in ("kind", "version"):
        stage[case] = "purchase_order" if case == "kind" else 2
    elif case == "target_changed":
        env.service.targets.command_binding = lambda c: {}
    else:
        rows[1][{"bad_fid": "expect"}.get(case, case)] = "0"
    assert "confirm" not in env.run(plan)
    assert env.run(plan, mode="deliver", confirm="guess")["attempted"] == 0
    assert not env.book.calls and not env.checkpoint.exists()


def test_legacy_never_auto_copied_and_verified_seed_is_ledger_specific(env):
    env.lab.legacy = {"-7": 888, "8": 999}
    config = env.lab.install(env.service)
    assert env.run(env.lab.plan(config))["counts"] == {"deliver": 2}
    env.book.put("501", "LAB-A")
    env.book.put("502", "LAB-B")
    plan = env.lab.plan(config, existing={"-7": "501", "8": "502"})
    assert "confirm" not in env.run(plan)
    env.service.configurations.set_status(
        config.id, enabled=False, expected_version=1, expected_revision=None
    )
    assert env.run(plan)["action"] == "seed"
    assert not env.service.store.settings("org-master:")
    assert apply(env, plan, "seed", 2)["counts"] == {"verified": 2}
    assert env.run(plan, mode="reconcile")["status"] == "verified"
    assert env.run(plan, mode="seed")["attempted"] == 0
    assert {item["fid"] for item in env.service.store.settings("org-master:")} == {"501", "502"}
    assert env.lab.legacy == {"-7": 888, "8": 999} and not env.book.calls
    other = env.lab.plan(config, "02", existing={"-7": "501", "8": "502"})
    assert "confirm" not in env.run(other)
    assert not env.lab.books["02"].calls


@pytest.mark.parametrize("case", ["missing", "disabled", "ambiguous", "wrong_fid", "fields", "query_error"])
def test_existing_must_be_uniquely_and_fully_verifiable(env, case):
    config = env.lab.install(env.service, enabled=False)
    plan = env.lab.plan(config, existing={"-7": "501", "8": "502"})
    env.book.put("501", "LAB-A")
    if case != "missing":
        env.book.put("502", "LAB-B")
    if case == "disabled":
        env.book.records["502"]["FForbidStatus"] = "B"
    if case == "ambiguous":
        env.book.put("503", "LAB-B")
    if case == "wrong_fid":
        plan["stages"][0]["rows"][1]["expect"] = "504"
    if case == "fields":

        def changed(*a, **kw):
            result = env.lab.integration_preview(*a, **kw)
            result["documents"][0]["data"]["Model"]["FName"] = "unverified"
            return result

        env.service.sources.integration_preview = changed
    if case == "query_error":
        env.book._request = Mock(side_effect=RuntimeError("NEVER_ECHO_FIXTURE_ERROR"))
    report = env.run(plan)
    assert report["status"] == "blocked" and "confirm" not in report
    assert "NEVER_ECHO" not in json.dumps(report)
    assert not env.service.store.settings("org-master:") and not env.book.calls


@pytest.mark.parametrize("case", ["exists", "timeout", "truncated", "mapped_pk", "wrong_identity"])
def test_absence_is_not_inferred(env, case):
    plan = env.lab.plan(env.lab.install(env.service))
    if case == "exists":
        env.book.put("501", "LAB-B")
    if case == "timeout":
        env.book._request = Mock(side_effect=TimeoutError())

    def preview(*a, **kw):
        result = env.lab.integration_preview(*a, **kw)
        if case == "truncated":
            result["has_more"] = True
        if case == "mapped_pk":
            result["documents"][0]["data"]["Model"]["FID"] = 88
        if case == "wrong_identity":
            result["documents"][0]["identity"]["record_id"] = "8"
        return result

    env.service.sources.integration_preview = preview
    assert env.run(plan)["status"] == "blocked"
    assert not env.book.calls


@pytest.mark.parametrize("case", ["unknown", "rejected", "readback"])
def test_stop_on_partial_success_and_original_command_only(env, case):
    plan = env.lab.plan(env.lab.install(env.service))
    error = KingdeeClientError("synthetic", "never print this", unknown=case == "unknown")
    if case == "readback":
        env.service.targets.command_document_status = Mock(side_effect=TimeoutError())
    else:
        env.book.save = Mock(side_effect=error)
    result = apply(env, plan, limit=2)
    assert result["attempted"] == 1 and result["rows"][0]["state"] == "check_original"
    assert result["rows"][0]["command_id"].startswith("kdx-")
    assert "never print" not in json.dumps(result)
    existing = env.service.store.settings("org-master:")
    assert len(existing) == 1
    assert existing[0]["state"] == {"unknown": "pending", "rejected": "rejected"}.get(case, "bound")
    for mode in ("reconcile", "preflight", "deliver"):
        assert env.run(plan, mode=mode)["status"] == "blocked"
    assert len(env.book.calls) == 1 if case == "readback" else env.book.save.call_count == 1


def test_crash_before_command_leaves_durable_no_retry_marker(env, monkeypatch):
    plan = env.lab.plan(env.lab.install(env.service))
    monkeypatch.setattr(type(env.service), "trigger_task", Mock(side_effect=KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        apply(env, plan)
    assert len(list(env.checkpoint.glob("*.intent"))) == 1
    assert env.run(plan)["counts"]["intent_without_binding"] == 1
    assert env.run(plan, mode="deliver")["attempted"] == 0
    assert not env.book.calls


def test_source_changes_in_actual_trigger_does_not_write(env):
    plan = env.lab.plan(env.lab.install(env.service))

    def preview(*a, **kw):
        result = env.lab.integration_preview(*a, **kw)
        if "evaluation_id" in kw:
            result["documents"][0]["data"]["Model"]["FNumber"] = "DRIFT"
        return result

    env.service.sources.integration_preview = preview
    result = apply(env, plan)
    assert result["rows"][0]["state"] == "check_original"
    assert not env.book.calls and "confirm" not in env.run(plan)


def test_dependency_order_cannot_skip_and_unit_autocreation_is_not_inserted(env):
    group, unit, material = [
        env.lab.plan(env.lab.install(env.service, kind))["stages"][0]
        for kind in ("unit_group", "unit", "material")
    ]
    plan = env.lab.plan(env.lab.install(env.service))
    plan["stages"] = [material, unit, group]
    assert env.run(plan)["status"] == "dependency_order"
    plan["stages"] = [group, unit, material]
    assert env.run(plan)["counts"] == {"deliver": 2, "waiting": 4}
    assert apply(env, plan, limit=2)["attempted"] == 2
    # Same number now exists in the synthetic directory for the next stage.
    assert env.run(plan)["counts"] == {"verified": 2, "not_proven_empty": 2, "waiting": 2}
    assert env.book.calls == ["BD_UNITGROUP", "BD_UNITGROUP"]


def test_bound_target_missing_cannot_recreate(env):
    plan = env.lab.plan(env.lab.install(env.service))
    apply(env, plan, limit=2)
    env.book.records.pop("101")
    assert env.run(plan, mode="reconcile")["counts"]["target_mismatch"] == 1
    assert "confirm" not in env.run(plan)
    assert len(env.book.calls) == 2


@pytest.mark.parametrize(
    "fault", [None, "wrong_parent", "same_phase", "wrong_group_field", "mapped_id", "target_parent"]
)
def test_existing_material_group_requires_verified_earlier_parent(env, fault):
    from jev_workspace.core.integrations.configuration import (
        ExpressionNode,
        FieldMapping,
    )

    config = env.lab.install(env.service, "material_group", enabled=False)
    config.mappings = [
        FieldMapping("GroupFieldKey", ExpressionNode("constant", "FMaterialGroup"), "text", True, "header")
    ]
    config.version = env.service.configurations.save(config.to_dict())["version"]
    plan = env.lab.plan(config, existing={"-7": "501", "8": "502"})
    stage = plan["stages"][0]
    root, child = stage["rows"]
    root["parent"], child["parent"] = "root", "-7"
    if fault != "same_phase":
        stage["rows"] = [root]
        plan["stages"].append(dict(stage, rows=[child]))

    def model(key):
        return {"FNumber": env.lab.source[key], "FName": "LAB-G", "FParentId": 0 if key == "-7" else 501}

    def preview(*a, **kw):
        result = env.lab.integration_preview(*a, **kw)
        key = kw["record_key"]
        data = dict(model(key), GroupFieldKey="FMaterialGroup")
        if key == "8":
            if fault == "wrong_parent":
                data["FParentId"] = 555
            if fault == "wrong_group_field":
                data["GroupFieldKey"] = "Other"
            if fault == "mapped_id":
                data["GroupPkId"] = 88
        result["documents"][0]["data"] = data
        return result

    env.service.sources.integration_preview = preview
    directory = [dict(model("-7"), FID=501), dict(model("8"), FID=502)]
    if fault == "target_parent":
        directory[1]["FParentId"] = 555
    env.book.group_records = lambda form, key: (
        directory if form == "BD_MATERIAL" and key == "FMaterialGroup" else []
    )
    if fault != "same_phase":
        assert apply(env, plan, "seed")["attempted"] == 1
    if fault:
        assert env.run(plan)["status"] == "blocked"
    else:
        assert apply(env, plan, "seed")["counts"] == {"verified": 2}
        assert env.run(plan, mode="reconcile")["status"] == "verified"
    assert not env.book.calls


def test_reverse_owner_conflict_blocks_even_before_maintenance_write(env):
    from nx_master_batch import fingerprint, routing

    config = env.lab.install(env.service, enabled=False)
    plan = env.lab.plan(config, existing={"-7": "501", "8": "502"})
    env.book.put("501", "LAB-A")
    env.book.put("502", "LAB-B")
    scope = routing.source_scope(config, config.target_options["org_routes"][0], "BD_SUPPLIER", "8", {})
    env.service.store.put_setting(
        "org-target:" + fingerprint([scope["target_scope"], "502"]), {"name": "other"}
    )
    report = env.run(plan)
    assert report["counts"] == {"seed": 1, "reverse_owner": 1} and "confirm" not in report
    assert not env.service.store.settings("org-master:")


def test_mixed_success_then_unknown_preserves_both_without_any_replay(env):
    plan = env.lab.plan(env.lab.install(env.service))
    original = env.book.save

    def save(**kw):
        result = original(**kw)
        if len(env.book.calls) == 2:
            raise KingdeeClientError("fixture", "lost response", unknown=True)
        return result

    env.book.save = save
    result = apply(env, plan, limit=2)
    assert result["counts"] == {"verified": 1, "check_original": 1}
    assert env.run(plan, mode="reconcile")["counts"] == {"verified": 1, "unresolved_or_retired": 1}
    assert env.run(plan, mode="deliver", confirm="old")["attempted"] == 0
    assert len(env.book.calls) == 2


def test_response_lost_after_persist_recovers_by_original_command(env, monkeypatch):
    service = env.service
    plan = env.lab.plan(env.lab.install(service))
    trigger = type(service).trigger_task

    def crash(*a, **kw):
        trigger(*a, **kw)
        raise KeyboardInterrupt()

    monkeypatch.setattr(type(service), "trigger_task", crash)
    with pytest.raises(KeyboardInterrupt):
        apply(env, plan)
    report = env.run(plan, mode="reconcile")
    assert report["counts"] == {"verified": 1, "deliver": 1}
    assert report["rows"][0]["command_id"].startswith("kdx-")
    assert len(env.book.calls) == 1


@pytest.mark.parametrize(
    "actions",
    [["Save", "Submit"], ["Save", "Submit", "Audit"], ["Save", "Audit"], ["Submit"], ["Save→Submit"]],
)
def test_insert_never_inherits_any_lifecycle_actions(env, actions):
    plan = env.lab.plan(env.lab.install(env.service, actions=actions))
    env.book.submit = Mock()
    env.book.audit = Mock()
    assert env.run(plan)["status"] == "save_only_required"
    assert env.run(plan, mode="deliver", confirm="guess")["attempted"] == 0
    assert not env.book.calls and not env.book.submit.called and not env.book.audit.called


@pytest.mark.parametrize("flag", ["IsAutoSubmitAndAudit", "IsAutoSubmit", "IsAutoAudit"])
def test_save_payload_cannot_enable_auto_workflow(env, flag):
    plan = env.lab.plan(env.lab.install(env.service))

    def preview(*a, **kw):
        result = env.lab.integration_preview(*a, **kw)
        result["documents"][0]["data"][flag] = True
        return result

    env.service.sources.integration_preview = preview
    assert env.run(plan)["counts"] == {"save_only_required": 2}


def test_maintenance_cli_injected_service(env, tmp_path, capsys):
    from nx_master_batch import main

    plan = env.lab.plan(env.lab.install(env.service))
    manifest = tmp_path / "input.json"
    manifest.write_text(json.dumps(plan), encoding="utf8")
    args = ["--manifest", str(manifest), "--checkpoint", str(env.checkpoint), "--limit", "2"]
    assert main(args, service=env.service) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["workflow"] == ["Save"]
    delivery = args + ["--mode", "deliver", "--confirm", preview["confirm"]]
    assert main(delivery, service=env.service) == 2
    assert not env.book.calls
    assert main([*delivery, "--allow-test-save"], service=env.service) == 0
    assert main([*args, "--mode", "reconcile"], service=env.service) == 0
    assert len(env.book.calls) == 2 and len(env.service.store.settings("org-master:")) == 2
    manifest.write_text('{"stages":[],"stages":[]}', encoding="utf8")
    assert main(args, service=env.service) == 2
    assert "duplicate_json_key" in capsys.readouterr().out


def test_standalone_cli_real_service_existing_empty_test_db_only(tmp_path, env, capsys):
    from nx_master_batch import main

    manifest = tmp_path / "input.json"
    plan = env.lab.plan(env.lab.install(env.service))
    plan["stages"][0]["task_id"] = "missing"
    manifest.write_text(json.dumps(plan), encoding="utf8")
    args = ["--manifest", str(manifest), "--checkpoint", str(env.checkpoint), "--test-db"]
    assert main([*args, str(env.db)]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "published_task"
    missing = tmp_path / "missing.db"
    assert main([*args, str(missing)]) == 2
    assert not missing.exists()


@pytest.fixture
def workbench(env, monkeypatch):
    from jev_workspace.core.integrations import initial_push as push
    from jev_workspace.core.integrations.kingdee.client import KingdeeOperationResult
    # Keep the real SQLite outbox and task service. Only substitute the MSSQL entry gate.
    original = env.service.sources.integration_preview
    def preview(config, **kw):
        if "record_key" in kw:
            return original(config, **kw)
        keys = [key for key in env.lab.source if kw.get("after_key") is None or int(key)>int(kw["after_key"])]
        selected = keys[:kw["document_limit"]]
        return dict(status="sample_validated" if keys else "empty", has_more=len(keys)>len(selected),
            next_key=selected[-1] if selected else None,
            documents=[original(config,record_key=k)["documents"][0] for k in selected])
    env.service.sources.integration_preview = preview
    def advance(action):
        def step(*, form_id, fid, **kw):
            env.book.records[str(fid)]["FDocumentStatus"] = "B" if action == "submit" else "C"
            return KingdeeOperationResult(action, True, str(fid), env.book.records[str(fid)]["FNumber"], {})
        return step
    env.book.submit,env.book.audit = advance("submit"),advance("audit")
    def invoke(config, **kw):
        page = push.PushPage(**({"org_code":"01", "version":config.version, "limit":1} | kw))
        facade = SimpleNamespace(store=SimpleNamespace(engine="mssql"),configurations=env.service.configurations)
        real = push._published
        with monkeypatch.context() as m:
            m.setattr(push.org_storage,"require_projection",lambda store: None)
            m.setattr(push,"_published",lambda svc,tid:real(facade,tid))
            return push.execute(env.service,config.id,page)
    return invoke


@pytest.mark.parametrize("actions",[["Save"],["Save","Submit"],["Save","Submit","Audit"]])
def test_workbench_verified_page_and_resume(env,workbench,actions):
    config = env.lab.install(env.service,actions=actions)
    plan = workbench(config)
    assert plan["status"] == "ready" and plan["workflow"] == actions and not env.book.calls
    assert workbench(config,selected=["-7"],mode="deliver",confirm="0"*64)["attempted"] == 0
    assert not workbench(config,mode="deliver",confirm=plan["confirm"])["attempted"]
    result = workbench(config,selected=["-7"],mode="deliver",confirm=plan["confirm"])
    assert result["status"] == "reconcile_required", result
    assert result["next"] is None and len(env.book.calls)==1
    check = workbench(config,mode="reconcile")
    assert check["next"] == "-7" and check["status"] == "verified", check
    assert workbench(config,selected=["-7"],mode="deliver",confirm=plan["confirm"])["attempted"] == 0
    assert workbench(config,after="-7")["rows"][0]["number"] == "LAB-B"
    assert len(env.book.calls)==1


def test_first_push_ignores_old_single_account_id_but_still_checks_target(env, workbench):
    env.lab.legacy = {"-7": 888, "8": 999}
    config = env.lab.install(env.service)
    plan = workbench(config)
    assert plan["status"] == "ready"
    result = workbench(config, selected=["-7"], mode="deliver", confirm=plan["confirm"])
    assert result["attempted"] == 1 and len(env.book.calls) == 1
    assert [r["fid"] for r in env.service.store.settings("org-master:")] == ["101"]
    assert env.lab.legacy["-7"] == 888
    env.book.put("777", "LAB-B")
    assert "confirm" not in workbench(config, after="-7")
    assert len(env.book.calls) == 1


def test_workbench_source_change_or_cross_center_never_delivers(env,workbench):
    config = env.lab.install(env.service)
    token = workbench(config)["confirm"]
    assert not workbench(config,selected=["-7"],mode="deliver",confirm=token,org_code="02")["attempted"]
    env.lab.source["-7"] = "CHANGED"
    assert not workbench(config,selected=["-7"],mode="deliver",confirm=token)["attempted"]
    assert not env.book.calls and not env.lab.books["02"].calls


def test_initial_push_api_denies_sqlite_and_caller_supplied_routes(admin):
    url = "/v1/integration/tasks/task1/initial-push"
    assert admin.get(url).status_code == 409
    assert "SQL Server" in admin.get(url).text
    for bad in ({"org_code":1}, {"account_id":"a"}, {"limit":51}, {"mode":"seed"}, {"data":{}}):
        assert admin.post(url,json={"org_code":"01","version":1}|bad).status_code == 422


def test_batch_checked_subset_ignores_conflict_and_can_browse_without_writes(env,workbench):
    config = env.lab.install(env.service)
    env.book.put("999", "LAB-A")
    first = workbench(config)
    assert first["next"] == "-7" and first["rows"][0]["state"] == "unbound_number"
    plan = workbench(config, limit=2)
    assert plan["counts"] == {"unbound_number": 1, "deliver": 1} and not env.book.calls
    for bad in (["-7"], ["99"], ["8", "-7"]):
        assert not workbench(
            config, limit=2, mode="deliver", selected=bad, confirm=plan["confirm"]
        )["attempted"]
    result = workbench(
        config, limit=2, mode="deliver", selected=["8"], confirm=plan["confirm"]
    )
    assert result["attempted"] == 1 and result["counts"] == {
        "unbound_number": 1,
        "verified": 1,
    }, result
    assert len(env.book.calls) == 1 and env.book.records["999"]["FNumber"] == "LAB-A"
    assert not (env.db.parent / ".initial-push").exists()


def test_batch_selected_only_and_recheck_without_replay(env, workbench):
    config = env.lab.install(env.service)
    plan = workbench(config, limit=2)
    assert (
        workbench(
            config, limit=2, mode="deliver", selected=["8"], confirm=plan["confirm"]
        )["attempted"]
        == 1
    )
    assert env.book.records["101"]["FNumber"] == "LAB-B"
    assert (
        workbench(
            config, limit=2, mode="deliver", selected=["-7"], confirm=plan["confirm"]
        )["attempted"]
        == 0
    )
    assert workbench(config, limit=2, mode="reconcile")["counts"] == {
        "deliver": 1,
        "verified": 1,
    }
    assert len(env.book.calls) == 1
    with pytest.raises(ValueError):
        workbench(config, mode="deliver", selected=["8", "8"], confirm=plan["confirm"])
    with pytest.raises(ValueError):
        workbench(config, selected=["8"])


def test_batch_bound_update_reuses_fid_checks_fields_and_rejects_target_drift(
    env, workbench, monkeypatch
):
    from jev_workspace.core.integrations.kingdee import mutations
    from jev_workspace.core.integrations.kingdee.client import KingdeeOperationResult

    config = env.lab.install(env.service)
    source = {"-7": "before", "8": "other"}
    preview = env.service.sources.integration_preview

    def named(c, **kw):
        value = preview(c, **kw)
        for doc in value["documents"]:
            doc["data"]["Model"]["FName"] = source[doc["source_key"]]
        return value

    env.service.sources.integration_preview = named
    metadata = env.book.business_info("BD_SUPPLIER")
    metadata["Entrys"][0]["Fields"].append({"Key": "FName", "PropertyName": "FName"})
    monkeypatch.setattr(env.book, "business_info", lambda form: metadata)
    monkeypatch.setattr(mutations, "KingdeeInspection", lambda book: book)

    def save(*, form_id, data):
        model = data["Model"]
        fid = str(model.get("FID") or 101)
        env.book.calls.append(model.get("FID"))
        env.book.put(fid, model["FNumber"])
        env.book.records[fid]["FName"] = model["FName"]
        return KingdeeOperationResult("save", True, fid, model["FNumber"], {})

    monkeypatch.setattr(env.book, "save", save)
    plan = workbench(config)
    first = workbench(config, mode="deliver", selected=["-7"], confirm=plan["confirm"])
    assert first["counts"] == {"verified": 1}, first
    assert workbench(config)["status"] == "verified"
    source["-7"] = "after"
    plan = workbench(config, limit=2)
    assert plan["counts"] == {"update": 1, "deliver": 1}, plan
    assert plan["rows"][0]["fields"] == ["Model.FName"] and "before" not in json.dumps(
        plan
    )
    assert not workbench(config, limit=2, mode="deliver", confirm=plan["confirm"])[
        "attempted"
    ]
    env.book.records["101"]["FName"] = "target edited"
    assert workbench(config)["rows"][0]["state"] == "target_changed"
    assert not workbench(
        config, limit=2, mode="deliver", selected=["-7"], confirm=plan["confirm"]
    )["attempted"]
    env.book.records["101"]["FName"] = "before"
    source["-7"] = "changed again"
    assert not workbench(
        config, limit=2, mode="deliver", selected=["-7"], confirm=plan["confirm"]
    )["attempted"]
    plan = workbench(config, limit=2)
    result = workbench(
        config, limit=2, mode="deliver", selected=["-7"], confirm=plan["confirm"]
    )
    assert result["counts"] == {"verified": 1, "deliver": 1}, result
    assert (
        env.book.calls == [None, 101]
        and env.book.records["101"]["FName"] == "changed again"
    )
    assert workbench(config)["status"] == "verified" and not env.lab.books["02"].calls
    assert not workbench(
        config, limit=2, mode="deliver", selected=["-7"], confirm=plan["confirm"]
    )["attempted"]
    source["-7"] = "next"
    assert workbench(config)["counts"] == {"update": 1}


def test_batch_duplicate_codes_exclude_both_and_allow_unrelated(env, workbench):
    config = env.lab.install(env.service)
    env.lab.source["8"] = "lab-a"
    env.lab.source["9"] = "LAB-C"
    plan = workbench(config, limit=5)
    assert plan["counts"] == {"duplicate": 2, "deliver": 1}
    result = workbench(
        config, limit=5, mode="deliver", confirm=plan["confirm"], selected=["9"]
    )
    assert (
        result["counts"] == {"duplicate": 2, "verified": 1} and len(env.book.calls) == 1
    )


@pytest.mark.parametrize("actions", [["Save"], ["Save", "Submit"], ["Save", "Submit", "Audit"]])
def test_batch_failed_nx_writeback_not_reported_as_success(env, workbench, monkeypatch, actions):
    from jev_workspace.core.integrations import nx_writeback

    config = env.lab.install(env.service, actions=actions)
    raw = config.to_dict()
    raw["target_options"]["nx_writeback"] = {"template_id": 42}
    from jev_workspace.core.integrations.configuration import IntegrationConfig

    config = IntegrationConfig.from_dict(env.service.configurations.save(raw))
    env.service.sources._source = lambda key: {"id": key}
    calls = []

    def fail(service, config, proc, params):
        calls.append(
            (service.sources._source(config.source_id)["id"], params["RecordID"])
        )
        raise RuntimeError(15517, b"driver-private-fixture")

    monkeypatch.setattr(nx_writeback, "_execute", fail)
    plan = workbench(config)
    result = workbench(config, mode="deliver", confirm=plan["confirm"], selected=["-7"])
    assert result["status"] == "writeback_failed" and result["counts"] == {
        "writeback_failed": 1
    }, result
    assert "15517" in result["rows"][0]["writeback_error"]
    assert "driver-private-fixture" not in str(result)
    assert calls == [("fixture", -7)]
    check = workbench(config)
    assert check["counts"] == {"repair": 1} and len(env.book.calls) == 1, check
    assert calls == [("fixture", -7)]
    retry = dict(confirm=check["confirm"], selected=["-7"])
    assert not workbench(config, mode="deliver", **retry)["attempted"]
    failed = workbench(config, mode="bind", **retry)
    assert failed["status"] == "binding_writeback_failed"
    assert "15517" in failed["rows"][0]["writeback_error"]
    assert "driver-private-fixture" not in str(failed)
    cmd = check["rows"][0]["command_id"]
    before = env.service.store.get(cmd)
    params = []
    monkeypatch.setattr(nx_writeback, "_execute", lambda *args: params.append(args[-1]))
    result = workbench(config, mode="bind", **retry)
    assert result["counts"] == {"verified": 1}, result
    assert workbench(config)["counts"] == {"verified": 1}
    assert not workbench(config, mode="bind", **retry)["attempted"]
    assert len(params) == len(env.book.calls) == 1
    assert params[0]["FID"] == int(before["kingdee_fid"]) and params[0]["RecordID"] == -7
    after = env.service.store.get(cmd)
    assert after["response"] == {**before["response"], "nx_writeback": {"success": True}}
    assert before["status"] == after["status"]


def test_batch_window_sql_and_bigint_cursor(env):
    from jev_workspace.core.integrations.initial_push import PushPage, _window
    from jev_workspace.core.integrations.preview import SourceWindowError
    from jev_workspace.core.kingdee.sources import SourceMappings

    cfg = env.lab.install(env.service)
    columns = [
        {"name": "RecordID", "type": "bigint"},
        {"name": "Code", "type": "nvarchar"},
        {"name": "createtime", "type": "datetime"},
        {"name": "LastEditTime", "type": "datetime2"},
    ]
    reader = SimpleNamespace(columns=lambda *_: columns)
    src = SourceMappings(env.service, reader=reader)
    src._source = lambda _: {"database": "LAB"}

    def plan(**kwargs):
        page = PushPage(version=1, org_code="01", **kwargs)
        return src._integration_read_plan(
            cfg, after_key=page.after, source_window=_window(page)
        )[1]

    legacy = plan()
    assert " WHERE " not in legacy.sql and not legacy.params
    cursor = "-9007199254740993"
    p = plan(
        after=cursor, date_from="2026-12-14", date_to="2026-12-14"
    )
    assert p.params == (int(cursor), "20261214", "20261215")
    assert (
        "[h].[RecordID] > %s AND [h].[createtime] >= %s AND [h].[createtime] < %s ORDER BY"
        in p.sql
    )
    assert p.fields == legacy.fields and "202612" not in p.sql
    p = plan(date_field="LastEditTime", date_to="2026-12-31")
    assert " WHERE [h].[LastEditTime] < %s" in p.sql and p.params == (
        "20270101",
    )
    assert plan(date_from="2026-12-14").params == ("20261214",)
    assert plan(after="8").params == (8,)
    columns.pop()
    with pytest.raises(SourceWindowError, match="LastEditTime"):
        plan(date_field="LastEditTime", date_from="2026-12-01")
    columns[-1]["type"] = "nvarchar"
    with pytest.raises(SourceWindowError, match="CreateTime"):
        plan(date_to="2026-12-01")
    from pydantic import ValidationError
    for old in ("history", "nx", "all"):
        with pytest.raises(ValidationError, match="origin"):
            plan(origin=old)


@pytest.mark.parametrize(
    "bounds",
    [
        {"date_from": "2026-02-29"},
        {"date_to": "9999-12-31"},
        {"date_from": "2026-12-31", "date_to": "2026-01-01"},
        {"date_from": "20261214"},
    ],
)
def test_batch_date_rejects_invalid_bounds_before_source(env, workbench, bounds):
    from jev_workspace.core.integrations.preview import SourceWindowError

    config = env.lab.install(env.service)
    with pytest.raises(SourceWindowError):
        workbench(config, **bounds)
    assert not env.book.calls


def test_batch_range_pinned_for_delivery_and_actual_assembly(env, workbench):
    config = env.lab.install(env.service)
    audit = []
    preview = env.service.sources.integration_preview

    def scoped(cfg, **kw):
        audit.append((kw.get("record_key"), kw.get("source_window")))
        return preview(cfg, **kw)

    env.service.sources.integration_preview = scoped
    args = {"date_from": "2026-12-14"}
    first = workbench(config, **args)
    confirm = {"mode": "deliver", "selected": ["-7"], "confirm": first["confirm"]}
    assert not workbench(config, **confirm)["attempted"]
    assert not workbench(config, **confirm, **args, date_to="2026-12-31")["attempted"]
    assert not env.book.calls
    audit.clear()
    result = workbench(config, **confirm, **args)
    assert result["counts"] == {"verified": 1}, result
    assert len(audit) >= 5 and all(
        w and str(w.start) == "2026-12-14" for _, w in audit
    )
    assert len(env.book.calls) == 1
    assert workbench(config, **args, mode="reconcile")["status"] == "verified"

@pytest.fixture
def matched_master(env, workbench, monkeypatch):
    from jev_workspace.core.integrations.kingdee import mutations
    from jev_workspace.core.integrations.configuration import IntegrationConfig
    original = env.service.sources.integration_preview
    values = {"FName": "仓库一", "FDescription": "原始"}
    def named(c, **kw):
        result = original(c, **kw)
        for doc in result["documents"]:
            doc["data"]["Model"].update(values)
        return result
    monkeypatch.setattr(env.service.sources, "integration_preview", named)
    monkeypatch.setattr(mutations, "KingdeeInspection", lambda book: book)
    for code, book in env.lab.books.items():
        meta = book.business_info("")
        meta["Entrys"][0]["Fields"].extend({"Key": k,"PropertyName": k} for k in values)
        monkeypatch.setattr(book,"business_info",lambda form, m=meta:m)
        fid = "73" + code
        book.put(fid,"LAB-A")
        book.records[fid].update(values)
    def install(kind="warehouse",writeback=False,actions=None):
        config = env.lab.install(env.service,kind,actions=actions)
        if writeback:
            raw = config.to_dict()
            raw["target_options"]["nx_writeback"] = {"template_id":42}
            config = IntegrationConfig.from_dict(env.service.configurations.save(raw))
        return config
    return install, values


@pytest.mark.parametrize("kind", ["warehouse", "supplier", "material", "unit", "unit_group", "customer", "department"])
def test_first_bind_two_accounts_without_kingdee_writes(env, workbench, matched_master, kind):
    config = matched_master[0](kind,actions=["Save","Submit","Audit"])
    env.lab.legacy["-7"] = 999
    for code, book in env.lab.books.items():
        before = workbench(config,org_code=code,limit=2)
        assert before["counts"] == {"bind":1,"deliver":1} and before["action"] == "mixed", before
        assert before["rows"][0]["target_fid"] == "73"+code
        for mode, selected in [("deliver",["-7"]),("bind",["8"]),("bind",["8","-7"]),("bind",None)]:
            assert workbench(config, org_code=code, limit=2, mode=mode, selected=selected, confirm=before["confirm"])["attempted"] == 0
        args = dict(org_code=code,limit=2,mode="bind",selected=["-7"],confirm=before["confirm"])
        result = workbench(config, **args)
        assert result["counts"] == {"verified":1,"deliver":1} and result["attempted"] == 1, result
        assert not workbench(config, **args)["attempted"]
        assert not book.calls
    assert {r["fid"] for r in env.service.store.settings("org-master:")} == {"7301","7302"}
    assert len(env.service.store.settings("org-target:")) == 2
    assert env.service.store.integration_execution_records(config.id) == []


@pytest.mark.parametrize("fault", ["account", "source", "date", "fid", "target", "name", "duplicate", "forbidden", "owner"])
def test_first_bind_rechecks_facts_and_ownership(env,workbench,matched_master,fault):
    from jev_workspace.core.kingdee.mapping import fingerprint
    from jev_workspace.core.integrations.org_routing import source_scope
    config = matched_master[0]()
    token = workbench(config)["confirm"]
    actual = env.book.records["7301"]
    args = {}
    if fault == "account": args["org_code"] = "02"
    if fault == "source": matched_master[1]["FDescription"] = "编辑"
    if fault == "date": args["date_from"] = "2026-12-14"
    if fault == "fid":
        env.book.records["777"] = dict(env.book.records.pop("7301"),Id="777")
    if fault == "target": actual["FDescription"] = "其他"
    if fault == "name": actual["FName"] = "不匹配"
    if fault == "duplicate": env.book.put("777","LAB-A")
    if fault == "forbidden": actual["FForbidStatus"] = "B"
    if fault == "owner":
        scope = source_scope(config,config.target_options["org_routes"][0],"BD_STOCK","-7",{})
        env.service.store.put_setting("org-target:" + fingerprint([scope["target_scope"],"7301"]), {"name":"other"})
    result = workbench(config,mode="bind",confirm=token,selected=["-7"],**args)
    assert result["attempted"] == 0 and not env.service.store.settings("org-master:") and not env.book.calls, result
    if fault in ("owner", "name", "duplicate", "forbidden"):
        assert "confirm" not in workbench(config)


def test_binding_then_explicit_update_uses_original_fid(env,workbench,matched_master,monkeypatch):
    from jev_workspace.core.integrations.kingdee.client import KingdeeOperationResult
    from jev_workspace.core.integrations.configuration import ExpressionNode, FieldMapping, IntegrationConfig
    config = matched_master[0]("supplier")
    config.mappings.append(FieldMapping("Model.FDescription",ExpressionNode("field","h.Description")))
    config = IntegrationConfig.from_dict(env.service.configurations.save(config.to_dict()))
    matched_master[1]["FDescription"] = "改动"
    plan = workbench(config)
    assert plan["rows"][0]["fields"] == ["Model.FDescription"]
    diff = plan["rows"][0]["differences"][0]
    assert (diff["actual"],diff["expected"],diff["source"]) == ("原始","改动","来源字段 · h.Description")
    result = workbench(config,mode="bind",confirm=plan["confirm"],selected=["-7"])
    assert result["counts"] == {"update":1} and not env.book.calls, result
    def save(*,form_id,data):
        assert data["Model"]["FID"] == 7301
        env.book.calls.append(7301)
        env.book.records["7301"].update(matched_master[1])
        return KingdeeOperationResult("save", True, "7301", "LAB-A", {})
    monkeypatch.setattr(env.book, "save", save)
    env.book.records["7301"]["FDescription"] = "外部改动"
    assert workbench(config)["counts"] == {"target_changed":1}
    env.book.records["7301"]["FDescription"] = "原始"
    result = workbench(config,mode="deliver",confirm=workbench(config)["confirm"],selected=["-7"])
    assert result["counts"] == {"verified":1} and env.book.calls == [7301], result


def test_bind_retry_only_failed_nx_projection(env,workbench,matched_master,monkeypatch):
    from jev_workspace.core.integrations import nx_writeback
    config = matched_master[0](writeback=True)
    calls = []
    def execute(service,config,proc,params):
        assert (params["SrcCode"],params["SrcName"]) == ("LAB-A", "仓库一")
        calls.append((proc,params["OrgID"],params["RecordID"],params["FID"]))
        if len(calls)==1: raise ValueError("fixture")
    monkeypatch.setattr(nx_writeback,"_execute",execute)
    def bind(): return workbench(config,mode="bind",confirm=workbench(config)["confirm"],selected=["-7"])
    assert bind()["counts"] == {"binding_writeback_failed":1}
    assert workbench(config)["counts"] == {"repair":1}
    assert bind()["counts"] == {"verified":1}
    assert workbench(config)["counts"] == {"verified":1}
    assert calls == [("SP_KD_MDB_WriteBack","01",-7,7301)]*2 and not env.book.calls


def test_bind_group_by_owner_and_parent(env,workbench,monkeypatch):
    from jev_workspace.core.integrations.configuration import ExpressionNode,FieldMapping
    config = env.lab.install(env.service,"material_group")
    config.mappings=[FieldMapping("GroupFieldKey",ExpressionNode("constant","FMaterialGroup"),"text",True,"header")]
    config.version=env.service.configurations.save(config.to_dict())["version"]
    original=env.service.sources.integration_preview
    def model(key):return {"FNumber":env.lab.source[key],"FName":"组"+key,"FParentId":0 if key=="-7" else 501}
    def preview(c,**kw):
        result=original(c,**kw)
        for doc in result["documents"]:doc["data"]={**model(doc["source_key"]),"GroupFieldKey":"FMaterialGroup"}
        return result
    monkeypatch.setattr(env.service.sources,"integration_preview",preview)
    env.book.group_records=lambda form,key:[dict(model("-7"),FID=501),dict(model("8"),FID=502)]
    assert workbench(config,after="-7")["counts"]=={"group_parent_or_field":1}
    for after,key in [(None,"-7"),("-7","8")]:
        plan=workbench(config,after=after)
        result=workbench(config,after=after,mode="bind",confirm=plan["confirm"],selected=[key])
        assert result["counts"] == {"verified":1} and not env.book.calls,result


def test_bind_unapproved_does_not_claim_workflow_done(env,workbench,matched_master):
    config=matched_master[0]("supplier",actions=["Save","Submit","Audit"])
    env.book.records["7301"]["FDocumentStatus"]="B"
    before = workbench(config)
    result = workbench(config,mode="bind",confirm=before["confirm"],selected=["-7"])
    assert result["counts"] == {"resume":1} and not env.book.calls, result
    plan=workbench(config)
    result=workbench(config,mode="deliver",confirm=plan["confirm"],selected=["-7"])
    assert result["counts"] == {"verified":1} and not env.book.calls, result
    assert env.book.records["7301"]["FDocumentStatus"]=="C"


def test_display_differences_uses_bound_enum_and_hides_sensitive_values():
    from jev_workspace.core.integrations.configuration import ExpressionNode, FieldMapping
    from jev_workspace.core.integrations.master_comparison import compare_saved_model, display_differences

    path = 'Model.FStockProperty'
    config = SimpleNamespace(target_system='kingdee', target_type='warehouse', mappings=[
        FieldMapping(path,ExpressionNode('target_parameter','target.enum:["Model.FStockProperty","普通仓库"]')),
        FieldMapping('Model.FName',ExpressionNode('field','WMWH.whDesc')),
        FieldMapping('Model.FTaxRegisterCode',ExpressionNode('field','MMV.Tax')),
        FieldMapping('Model.FUseOrgId.FNumber',ExpressionNode('constant','100')),
    ])
    catalog = {'fields':[{'path':path,'label':'仓库属性','enum_values':[
        {'value':'1','label':'普通仓库'},{'value':'4','label':'客户仓库'}]}]}
    proposed = {'FName':'新名称','FStockProperty':'1','FTaxRegisterCode':'secretA','FUseOrgId':{'FNumber':'100'}}
    actual = {'FName':'旧名称','FStockProperty':'4','FTaxRegisterCode':'secretB','FUseOrgId':{'Number':'200'}}
    fields = [{'Key':k,'PropertyName':k,'LookUpObjectFormId':'org' if k=='FUseOrgId' else None} for k in proposed]
    comparison = compare_saved_model({'Entrys':[{'Key':'Head','EntityType':'HeadEntity','Fields':fields}]},{'Model':proposed},actual)
    items = display_differences(comparison,config,catalog)
    assert items[0]['source']=='来源字段 · WMWH.whDesc' and items[0]['actual']=='旧名称'
    assert items[1]==dict(path=path,label='仓库属性',actual='客户仓库（4）',expected='普通仓库（1）',source='目标枚举参数')
    assert 'secret' not in json.dumps(items) and 'note' in items[2]
    assert items[3]['actual']=='200' and items[3]['expected']=='100' and items[3]['source']=='固定值'
    assert '客户仓库' not in str(display_differences(comparison,config,{}))


def test_display_group_and_child_summary_only():
    from jev_workspace.core.integrations.configuration import ExpressionNode, FieldMapping
    from jev_workspace.core.integrations.master_comparison import display_differences
    c = SimpleNamespace(target_system='kingdee',target_type='material_group',mappings=[FieldMapping('FName',ExpressionNode('field','g.name'))])
    diffs=display_differences({'checks':[{'field':'FName','actual':'组1','expected':'组2','matches':False},
        {'path':'Model.FEntry','expected_rows':1,'expected':[['private']],'actual':[],'passed':False}]},c,{})
    assert diffs[0]['expected']=='组2' and diffs[0]['actual']=='组1'
    assert 'private' not in str(diffs) and 'note' in diffs[1]


def test_workbench_removed_reverse_mode_rejected(admin):
    assert admin.post('/v1/integration/tasks/lab/initial-push',json={'mode':'system','version':1,'org_code':'01'}).status_code==422


def test_flat_master_reuses_only_complete_page_and_rechecks_writes(env,workbench,monkeypatch):
    cfg=env.lab.install(env.service)
    orig=env.service.sources.integration_preview
    calls=[]
    def counted(config,**kw):
        calls.append(kw.get('record_key'))
        result=orig(config,**kw)
        if 'record_key' not in kw:
            result.update(source_count=len(result['documents']),source_document_count=len(result['documents']))
        return result
    monkeypatch.setattr(env.service.sources,'integration_preview',counted)
    result=workbench(cfg,limit=2)
    assert result['counts']=={'deliver':2} and calls==[None]
    env.lab.source['-7']='LAB-DRIFT'
    assert not workbench(cfg,limit=2,mode='deliver',selected=['-7'],confirm=result['confirm'])['attempted']
    assert '-7' in calls and not env.book.calls


def test_customer_uppercase_tax_difference_blocks_first_bind(env, workbench, matched_master):
    config = matched_master[0]("customer")
    matched_master[1]["FTAXREGISTERCODE"] = "123456789"
    env.book.business_info("")["Entrys"][0]["Fields"].append(
        {"Key": "FTAXREGISTERCODE", "PropertyName": "FTAXREGISTERCODE"}
    )
    env.book.records["7301"]["FTAXREGISTERCODE"] = "999999999"
    report = workbench(config)
    assert report["counts"] == {"identity_conflict": 1}, report
    assert not env.book.calls
