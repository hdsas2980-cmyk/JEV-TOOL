from copy import deepcopy

import pytest

from jev_workspace.configuration_review import (
    confirmation_binding,
    dependency_review,
    preserve_confirmation_audit,
)
from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.preview import validate_target


def test_indirect_variable_dependencies_and_cycle(config):
    config["target_options"]["shared_context"]["variables"] = {
        "code": {"type": "text", "expression": "gone.code"},
        "indirect": {"type": "text", "expression": "任务.code"},
    }
    config["mappings"][0]["expression"] = {"kind": "variable", "value": "任务.indirect"}
    result = dependency_review(config)
    assert any(
        i["step"] == "mapping" and "gone.code" in i["message"] for i in result["issues"]
    )
    config["target_options"]["shared_context"]["variables"]["code"]["expression"] = (
        "任务.indirect"
    )
    assert any("循环" in i["message"] for i in dependency_review(config)["issues"])


def test_constant_text_is_not_dependency(config):
    config["target_options"]["shared_context"]["variables"] = {
        "code": {"type": "text", "expression": "'gone.code'"}
    }
    assert dependency_review(config)["issues"] == []


def test_business_and_action_dependency_review(config):
    config["target_options"]["business_parameters"] = {
        "mapping": {"buyer_source_field": "gone.code"}
    }
    config["target_options"]["action_parameters"] = {
        "document_expression": {"kind": "field", "value": "gone.id"}
    }
    assert len(dependency_review(config)["issues"]) == 2


def test_confirmation_requires_evidence_and_stamps_server_time(config):
    old = deepcopy(config)
    old["target_options"]["pending_confirmations"] = ["核对类型"]
    new = deepcopy(old)
    new["target_options"]["pending_confirmations"] = []
    with pytest.raises(ValueError, match="不能直接删除"):
        preserve_confirmation_audit(old, new)
    new["target_options"]["confirmation_records"] = [
        {"item": "核对类型", "confirmed": True, "evidence": "负责人核对记录"}
    ]
    new["target_options"]["confirmation_review_binding"] = confirmation_binding(new)
    result = preserve_confirmation_audit(old, new)
    assert result["target_options"]["confirmation_records"][0]["confirmed_at"]
    assert result["target_options"]["pending_confirmations"] == []
    changed = deepcopy(result)
    changed["target_account"] = "different-account"
    result = preserve_confirmation_audit(result, changed)
    assert result["target_options"]["pending_confirmations"] == ["核对类型"]
    assert not result["target_options"]["confirmation_records"][0]["confirmed"]


def test_dependency_api_readonly_and_validate_rejects_stale_variable(admin, config):
    config["target_options"]["shared_context"]["variables"] = {
        "code": {"type": "text", "expression": "gone.code"}
    }
    config["mappings"][0]["expression"] = {"kind": "variable", "value": "任务.code"}
    response = admin.post("/v1/integration/tasks/dependencies", json=config)
    assert response.status_code == 200 and response.json()["target_written"] is False
    assert response.json()["issues"]
    checked = admin.post("/v1/integration/tasks/validate", json=config)
    assert checked.json()["valid"] is False
    assert "gone.code" in checked.json()["errors"][0]
    assert admin.get("/v1/integration/tasks").json()["items"] == []


def test_legacy_route_state_is_removed_and_does_not_create_a_second_gate(admin, config):
    config["source_entities"][0]["key"] = "RecordID"
    config["target_actions"] = ["Save"]
    config["mappings"] = [
        {"target": "Model.FName", "expression": {"kind": "field", "value": "s.name"}},
        {"target": "Model.FNumber", "expression": {"kind": "field", "value": "s.code"}},
        {
            "target": "Model.FFinanceInfo.FPayCurrencyId.FNumber",
            "expression": {"kind": "constant", "value": "PRE001"},
        },
    ]
    config["target_options"] = {
        "trigger_selector": "record_id",
        "route_review": {"state": "pending", "form_id": "BD_SUPPLIER"},
        "shared_context": {"constants": {}, "variables": {}},
    }

    checked = admin.post("/v1/integration/tasks/validate", json=config)
    assert checked.status_code == 200, checked.text
    body = checked.json()
    assert body["valid"] is True
    assert body["ready_for_enable"] is True
    assert body["errors"] == []
    assert body["issues"] == []

    saved = admin.post("/v1/integration/tasks", json=config)
    assert saved.status_code == 200, saved.text
    result = saved.json()
    assert result["enabled"] is False and result["status"] == "saved"
    assert "state" not in result["target_options"]["route_review"]

    strict = IntegrationConfig.from_dict(result)
    validate_target(strict)


def test_confirmation_persists_without_enablement(admin, config):
    config["target_options"]["pending_confirmations"] = ["核对类型"]
    saved = admin.post("/v1/integration/tasks", json=config).json()
    saved["target_options"]["pending_confirmations"] = []
    rejected = admin.put(f"/v1/integration/tasks/{config['id']}", json=saved)
    assert rejected.status_code == 400
    saved["target_options"]["confirmation_records"] = [
        {"item": "核对类型", "confirmed": True, "evidence": "测试确认依据"}
    ]
    saved["target_options"]["confirmation_review_binding"] = confirmation_binding(saved)
    accepted = admin.put(f"/v1/integration/tasks/{config['id']}", json=saved)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["enabled"] is False
    reopened = admin.get(f"/v1/integration/tasks/{config['id']}").json()
    assert reopened["target_options"]["confirmation_records"][0]["confirmed_at"]


@pytest.mark.parametrize(
    "payload",
    [
        {"source_entities": "invalid"},
        {"target_options": {"action_parameters": "invalid"}},
        {"target_options": {"business_parameters": "invalid"}},
        {"target_options": {"business_parameters": {"source": []}}},
        {"target_options": {"route_review": "invalid"}},
        {"mappings": ["invalid"]},
        {"target_options": []},
        {"target_options": {"shared_context": {"variables": {"v": None}}}},
    ],
)
def test_malformed_dependency_requests_are_explicit_errors(admin, payload):
    response = admin.post("/v1/integration/tasks/dependencies", json=payload)
    assert response.status_code == 200
    assert response.json()["issues"] and response.json()["target_written"] is False


def test_nested_action_dependencies_are_checked(config):
    config["target_options"]["action_parameters"] = {
        "action": {"source_field": "gone.action_no"},
        "nested": {"document_expression": {"kind": "field", "value": "gone.fid"}},
        "malformed_constant": {"kind": "constant", "value": "literal", "args": [{"kind": "field", "value": "gone.hidden"}]},
    }
    result = dependency_review(config)
    messages = [item["message"] for item in result["issues"]]
    assert any("gone.action_no" in message for message in messages)
    assert any("gone.fid" in message for message in messages)
    assert any("gone.hidden" in message for message in messages)


def test_malformed_shared_constant_and_expression_nodes_are_not_ignored(config):
    config["target_options"]["shared_context"] = {
        "constants": {"broken": None},
        "variables": {},
    }
    assert dependency_review(config)["issues"]
    config["target_options"]["shared_context"] = {"constants": {}, "variables": {}}
    config["mappings"][0]["expression"] = {"kind": "future_node", "args": []}
    result = dependency_review(config)
    assert any("不支持的表达式节点" in item["message"] for item in result["issues"])


def test_confirmation_binding_changes_invalidate_mapping_and_route(config):
    old = deepcopy(config)
    old["target_options"]["pending_confirmations"] = []
    old["target_options"]["confirmation_records"] = [
        {"item": "配置核对", "confirmed": True, "evidence": "已核对"}
    ]
    saved = preserve_confirmation_audit(None, old)
    changed = deepcopy(saved)
    changed["mappings"][0]["expression"] = {"kind": "constant", "value": "different"}
    changed["target_options"]["route_review"] = {"form_id": "BD_SUPPLIER", "bill_type": "NEW"}
    result = preserve_confirmation_audit(saved, changed)
    assert result["target_options"]["pending_confirmations"] == ["配置核对"]
    assert result["target_options"]["confirmation_records"][0]["confirmed"] is False


def test_current_business_field_dependency_blocks_validate_api(admin, config):
    config["target_options"]["business_parameters"] = {
        "source": {"business_field": "missing.business_no"}
    }
    reviewed = admin.post("/v1/integration/tasks/dependencies", json=config).json()
    assert any("missing.business_no" in item["message"] for item in reviewed["issues"])
    validated = admin.post("/v1/integration/tasks/validate", json=config).json()
    assert validated["valid"] is False
    assert any("missing.business_no" in message for message in validated["errors"])


def test_current_business_parameter_is_the_only_reviewed_business_reference(config):
    config["target_options"]["business_parameters"] = {
        "source": {"business_field": "s.code"}
    }
    result = dependency_review(config)
    assert ["s", "code"] in result["source_fields"]


def test_confirmed_business_gate_reopens_after_mapping_edit_api(admin, config):
    config["target_options"]["pending_confirmations"] = ["组织映射已确认"]
    saved = admin.post("/v1/integration/tasks", json=config).json()
    saved["target_options"]["pending_confirmations"] = []
    saved["target_options"]["confirmation_records"] = [
        {"item": "组织映射已确认", "confirmed": True, "evidence": "由业务负责人核对"}
    ]
    saved["target_options"]["confirmation_review_binding"] = confirmation_binding(saved)
    confirmed = admin.put(f"/v1/integration/tasks/{config['id']}", json=saved)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["enabled"] is False
    assert confirmed.json()["target_options"]["pending_confirmations"] == []
    changed = confirmed.json()
    changed["mappings"][0]["expression"] = {"kind": "constant", "value": "changed"}
    reopened = admin.put(f"/v1/integration/tasks/{config['id']}", json=changed)
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["target_options"]["pending_confirmations"] == ["组织映射已确认"]
    assert reopened.json()["target_options"]["confirmation_records"][0]["confirmed"] is False
    assert reopened.json()["enabled"] is False


def test_legacy_confirmation_records_are_retained_without_execution_gate(admin, config):
    config["target_options"]["pending_confirmations"] = ["组织映射已确认"]
    created = admin.post("/v1/integration/tasks", json=config)
    assert created.status_code == 200, created.text
    saved = created.json()

    # Editing the mapping while resubmitting the old confirmed record is not a fresh review.
    saved["mappings"][0]["expression"] = {"kind": "constant", "value": "new-mapping"}
    saved["target_options"]["pending_confirmations"] = []
    saved["target_options"]["confirmation_records"] = [
        {"item": "组织映射已确认", "confirmed": True, "evidence": "旧绑定确认记录"}
    ]
    stale = admin.put(f"/v1/integration/tasks/{saved['id']}", json=saved)
    assert stale.status_code == 200, stale.text
    assert stale.json()["target_options"]["pending_confirmations"] == ["组织映射已确认"]
    assert stale.json()["target_options"]["confirmation_records"][0]["confirmed"] is False
    assert stale.json()["enabled"] is False
    checked_stale = admin.post("/v1/integration/tasks/validate", json=stale.json())
    assert checked_stale.status_code == 200
    assert checked_stale.json()["valid"] is False
    assert not any("待业务确认" in error for error in checked_stale.json()["errors"])
    assert checked_stale.json()["target_written"] is False

    # Reconfirming the same draft with the current binding snapshot is accepted.
    reviewed = stale.json()
    reviewed["target_options"]["pending_confirmations"] = []
    reviewed["target_options"]["confirmation_records"] = [
        {"item": "组织映射已确认", "confirmed": True, "evidence": "新映射已由业务负责人复核"}
    ]
    reviewed["target_options"]["confirmation_review_binding"] = confirmation_binding(reviewed)
    accepted = admin.put(f"/v1/integration/tasks/{reviewed['id']}", json=reviewed)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["target_options"]["pending_confirmations"] == []
    assert accepted.json()["target_options"]["confirmation_records"][0]["confirmed"] is True
    assert accepted.json()["enabled"] is False

    validated = admin.post("/v1/integration/tasks/validate", json=accepted.json())
    assert validated.status_code == 200
    assert validated.json()["valid"] is False  # Fixture lacks real business parameters.\n    assert not any("待业务确认" in error for error in validated.json()["errors"])
    assert validated.json()["target_written"] is False



@pytest.mark.parametrize("value", [1, 0, "text", None])
def test_dependency_review_rejects_nonboolean_filter_constants(config, value):
    config["filters"] = [{"kind": "constant", "value": value}]
    assert any(i["step"] == "filters" and "布尔" in i["message"] for i in dependency_review(config)["issues"])


@pytest.mark.parametrize("value", [True, False])
def test_dependency_review_accepts_boolean_filter_constants(config, value):
    config["filters"] = [{"kind": "constant", "value": value}]
    assert not [i for i in dependency_review(config)["issues"] if i["step"] == "filters"]


def test_dependency_api_rejects_numeric_shared_variable_as_filter(admin, config):
    config["target_options"]["shared_context"]["variables"] = {"amount": {"type": "decimal", "expression": "1"}}
    config["filters"] = [{"kind": "variable", "value": "任务.amount"}]
    response = admin.post("/v1/integration/tasks/dependencies", json=config)
    assert response.status_code == 200
    assert any(i["step"] == "filters" and "布尔" in i["message"] for i in response.json()["issues"])


def test_dependency_review_accepts_target_parameters_without_treating_them_as_source_fields(config):
    parameter = {"kind": "target_parameter", "value": "jev:kingdee.settle_currency_code"}
    config["mappings"][0]["expression"] = parameter
    config["target_options"]["action_parameters"] = {"currency": parameter}
    result = dependency_review(config)
    assert result["issues"] == []
    assert result["source_fields"] == []
    config["mappings"][0]["expression"] = {"kind": "unknown_node", "value": "x"}
    assert any("unknown_node" in i["message"] for i in dependency_review(config)["issues"])
