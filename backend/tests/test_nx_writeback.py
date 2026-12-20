"""NX writeback contract and retry tests. All target calls are synthetic."""

from copy import deepcopy
from types import SimpleNamespace
from xml.etree.ElementTree import fromstring

import pytest
from test_org_delivery import task, trigger
from test_org_fanout import payload
from test_org_lifecycle_fanout import env as lifecycle_env

from jev_workspace.core.integrations import nx_writeback as wb
from jev_workspace.core.integrations import org_delivery
from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.delivery_receipt import execution_payload
from jev_workspace.core.integrations.kingdee import mutations


@pytest.fixture
def env(monkeypatch):
    gen = lifecycle_env.__wrapped__(monkeypatch, SimpleNamespace(param=2))
    values = next(gen)
    s = values[0]
    original = mutations.read_target_document

    def read(*a, **kw):
        value = original(*a, **kw)
        value.update(kingdee_status_verified=True, kingdee_document_status_name="创建")
        return value

    monkeypatch.setattr(mutations, "read_target_document", read)
    c = task(True)
    c.target_options["nx_writeback"] = {"template_id": 113}
    s.configurations.save(c.to_dict())
    yield values
    try:
        next(gen)
    except StopIteration:
        pass


def test_opt_in_config_has_no_effect_by_default():
    assert wb.validate(task(True)) is None


@pytest.mark.parametrize(
    "value",
    [
        {},
        {"template_id": True},
        {"template_id": 0},
        {"template_id": "113"},
        {"template_id": 113, "sql": "delete"},
    ],
)
def test_bad_config_rejected(value):
    c = task(True)
    c.target_options["nx_writeback"] = value
    with pytest.raises(ValueError, match="模板 ID"):
        c.validate()


def test_master_all_accounts_call_distinct_fids_and_template(env, monkeypatch):
    s, targets, *_ = env
    calls = []
    monkeypatch.setattr(
        wb,
        "_execute",
        lambda service, c, proc, params: calls.append((proc, deepcopy(params))),
    )
    result = org_delivery.execute(s, payload())
    assert result["success"], result
    assert sorted(
        (p["OrgID"], p["FID"], p["TemplateID"], p["RecordID"]) for _, p in calls
    ) == [("01", 90001, 113, 7), ("02", 90002, 113, 7)]
    assert all(proc == "SP_KD_MDB_WriteBack" for proc, _ in calls)
    assert all(p["SrcCode"] == "S7" and "SrcName" not in p for _, p in calls)
    assert [len(t.calls) for t in targets.values()] == [1, 1]


def test_master_local_failure_retry_no_extra_remote_save(env, monkeypatch):
    s, targets, *_ = env
    counts = {"01": 0, "02": 0}

    def write(service, c, proc, params):
        code = params["OrgID"]
        counts[code] += 1
        if code == "02" and counts[code] == 1:
            raise OSError("private-connection-secret")

    monkeypatch.setattr(wb, "_execute", write)
    first = org_delivery.execute(s, payload())
    assert not first["success"] and first["delivery_status"] == "partial_success", first
    assert (
        "NX 回填未完成" in first["message"]
        and "private-connection-secret" not in first["message"]
    )
    cmd = org_delivery.summary(s.store, first["batch_id"], "02")["command_id"]
    before = s.store.get(cmd)["response"]
    assert before["nx_writeback"]["success"] is False
    second = org_delivery.execute(s, payload())
    assert second["success"], second
    assert s.store.get(cmd)["response"] == {**before, "nx_writeback": {"success": True}}
    assert [len(t.calls) for t in targets.values()] == [1, 1]
    assert counts == {"01": 2, "02": 2}  # harmless upsert; no queue or freeze token


def test_master_retry_does_not_acknowledge_another_template(env, monkeypatch):
    s, targets, *_ = env
    monkeypatch.setattr(wb, "_execute", lambda *a: (_ for _ in ()).throw(ValueError("missing")))
    first = trigger(s, master=True, operation="auto")
    original = s.store.get(first["outbox_id"])["response"]
    assert original["nx_writeback"]["success"] is False
    c = IntegrationConfig.from_dict(s.configurations.get("org-supplier"))
    c.target_options["nx_writeback"] = {"template_id": 114}
    s.configurations.save(c.to_dict())
    monkeypatch.setattr(wb, "_execute", lambda *a: None)
    retried = trigger(s, master=True, operation="auto")
    assert retried["unchanged"] and retried["response"]["nx_writeback"]["success"]
    assert len(targets["01"].calls) == 1
    assert s.store.get(first["outbox_id"])["response"] == original


def test_single_uses_same_result_rule(env, monkeypatch):
    s, *_ = env
    monkeypatch.setattr(
        wb, "_execute", lambda *a: (_ for _ in ()).throw(ValueError("测试回填失败"))
    )
    r = trigger(s, master=True)
    out = execution_payload(r, True, "优品：")
    assert not out["success"] and out["delivery_status"] == "failed"
    assert "优品：" in out["message"] and "测试回填失败" in out["message"]
    assert r["status"] == "saved"  # remote result is not rewritten as a target error
    old = s.store.get(r["outbox_id"])
    assert old["response"]["nx_writeback"]["success"] is False


def test_no_verified_state_no_sql(env, monkeypatch):
    s, *_ = env
    c = IntegrationConfig.from_dict(s.configurations.get("org-supplier"))
    result = {
        "kingdee_fid": "10",
        "response": {
            "mutation": {
                "nx_writeback": {"template_id": 113},
                "operation": "save",
                "org_scope": {
                    "source_id": c.source_id,
                    "source_database": c.source_database,
                    "source_table": "dbo.MMV",
                    "source_key": "7",
                    "account_id": c.target_account,
                    "master": True,
                    "org_code": "01",
                },
            }
        },
    }
    monkeypatch.setattr(wb, "_execute", lambda *a: pytest.fail("must not write"))
    wb.apply(s, c, result, verified=True)
    assert "未核验" in wb.message(result)


def test_delete_absence_is_verified_without_document_status(env, monkeypatch):
    s, *_ = env
    writes = []
    monkeypatch.setattr(wb, "_execute", lambda *a: writes.append(a[-1]))
    first = trigger(s, master=True)
    result = deepcopy(first)
    result.pop("outbox_id", None)
    result.pop("command_id", None)
    result.update(
        kingdee_document_exists=False,
        kingdee_status_verified=False,
        kingdee_query_status="not_found",
    )
    result["response"]["mutation"]["operation"] = "delete"
    c = IntegrationConfig.from_dict(s.configurations.get("org-supplier"))
    wb.apply(s, c, result, verified=True)
    assert not wb.message(result) and writes[-1]["TargetExists"] is False


def test_document_xml_uses_verified_source_keys_not_array_index(env, monkeypatch):
    s, *_ = env
    c = task(False)
    c.target_options["nx_writeback"] = {"template_id": 112}
    scope = {
        "source_id": c.source_id,
        "source_database": c.source_database,
        "source_table": "dbo.MMPO",
        "source_key": "-19",
        "account_id": c.target_account,
        "master": False,
        "org_code": "01",
    }
    r = {
        "kingdee_fid": "800",
        "kingdee_document_exists": True,
        "kingdee_status_verified": True,
        "kingdee_document_status_name": "创建",
        "response": {
            "mutation": {
                "nx_writeback": {"template_id": 112},
                "org_scope": scope,
                "operation": "insert",
                "entry_plan": {"proof": True},
            },
            "entry_receipt": {
                "state": "ready",
                "rows": [
                    {"source_entry_key": "A&1", "entry_id": "501", "index": 9},
                    {"source_entry_key": "B", "entry_id": "502", "index": 0},
                ],
            },
        },
    }
    writes = []
    monkeypatch.setattr(wb, "_execute", lambda *a: writes.append(a[-1]))
    wb.apply(s, c, r, verified=True)
    assert not wb.message(r)
    assert [
        (e.attrib["key"], e.attrib["id"]) for e in fromstring(writes[0]["Entries"])
    ] == [("A&1", "501"), ("B", "502")]
    assert writes[0]["RecordID"] == -19
    r["response"]["entry_receipt"]["state"] = "pending"
    wb.apply(s, c, r, verified=True)
    assert wb.message(r) and len(writes) == 1


def test_document_failed_callback_retried_before_current_source_read(env, monkeypatch):
    s, targets, *_ = env
    c = task(False)
    c.target_options["nx_writeback"] = {"template_id": 112}
    s.configurations.save(c.to_dict())
    # Keep fresh document identity to isolate retry ordering, not mock a persisted NX read.
    original = s.sources.integration_preview
    order = []

    def preview(*a, **kw):
        order.append("read-current")
        return original(*a, **kw)

    s.sources.integration_preview = preview
    s.targets.command_document_status = lambda *a: {
        "kingdee_document_exists": True,
        "kingdee_status_verified": True,
        "kingdee_fid": "800",
        "kingdee_document_status_name": "创建",
    }
    attempts = []

    def write(service, config, proc, params):
        order.append("writeback")
        attempts.append(params)
        raise OSError("offline")

    monkeypatch.setattr(wb, "_execute", write)
    first = trigger(s)
    assert first["status"] == "saved" and wb.message(first)
    assert len(targets["01"].calls) == 1
    order.clear()
    with pytest.raises(ValueError, match="回填未完成"):
        wb.retry_document_writeback(
            s, IntegrationConfig.from_dict(s.configurations.get("org-po")), "7"
        )
    assert order == ["writeback"] and len(targets["01"].calls) == 1
    monkeypatch.setattr(wb, "_execute", lambda *a: order.append("repair-only"))
    wb.retry_document_writeback(
        s, IntegrationConfig.from_dict(s.configurations.get("org-po")), "7"
    )
    history = s.store.source_history("nx-task:org-po", "purchase_order", "7")
    assert history[0]["response"]["nx_writeback"]["success"] is True
    assert len(targets["01"].calls) == 1


def test_connection_rebind_same_database_never_writes(env, monkeypatch):
    s, *_ = env
    c = task(True)
    c.target_options['source_binding'] = {'server':'original','port':1433,'database':'NX'}
    s.sources._source = lambda _: {'server':'changed','port':1433,'database':'NX'}
    monkeypatch.setattr(wb, 'mssql_connect', lambda **kw: pytest.fail('must not connect'))
    with pytest.raises(ValueError, match='服务器'):
        wb._execute(s, c, 'SP_KD_MDB_WriteBack', {})
