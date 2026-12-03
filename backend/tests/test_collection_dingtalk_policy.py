"""Synthetic profiles only. No DingTalk requests or production configuration."""
import json
import pytest
from pydantic import ValidationError
from jev_workspace.collection.dingtalk_policy import DingTalkRequestPolicy
from jev_workspace.collection.resources import Resources
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.releases.data_compatibility import collection_capabilities


@pytest.mark.parametrize("values", [
 {"page_size": True}, {"page_size": "50"}, {"page_size": 101},
 {"max_pages": 5001}, {"max_retry": 11}, {"timeout_seconds": 31},
 {"timeout_seconds": float("nan")}, {"qps_interval_seconds": 0},
 {"backoff_base_seconds": 10, "backoff_max_seconds": 2},
 {"base_url": "https://invalid.example"},
])
def test_invalid_policy_rejected_without_clamping(values):
    with pytest.raises(ValidationError): DingTalkRequestPolicy.model_validate(values)


def test_saved_policy_reaches_client_and_partial_edit_preserves_it(tmp_path):
    store = KingdeeStore(tmp_path / "sqlite.db")
    try:
        resources = Resources(store)
        policy = DingTalkRequestPolicy(page_size=25, max_pages=300, max_retry=2,
            timeout_seconds=20, qps_interval_seconds=1, backoff_base_seconds=3, backoff_max_seconds=40)
        resources.save_resource(0, "applications", "a", {"name":"test", "app_key":"test",
            "app_secret":"synthetic-only", "request_policy":policy.model_dump()})
        resources.save_resource(1, "applications", "a", {"name":"rename", "app_key":"test"})
        def no_network(*args): raise AssertionError("network must not be used")
        client = resources.application_client("a", transport=no_network)
        for name, value in policy.model_dump().items(): assert getattr(client, name) == value
        assert resources.list()["applications"][0]["request_policy"] == policy.model_dump()
        assert "synthetic-only" not in str(resources.list())
    finally: store.close()


def test_old_application_defaults_and_rollback_capability(tmp_path):
    from jev_workspace.core.kingdee.source_reader import protect_secret
    from jev_workspace.collection.repository import KEY
    store = KingdeeStore(tmp_path / "sqlite.db")
    try:
        state = {"schema":1,"revision":1,"tasks":{},"applications":{"a":{
            "app_key":"test","root_department_id":"1","protected_secret":protect_secret("test")}}}
        store.put_setting(KEY, state)
        client = Resources(store).application_client("a", transport=lambda *a: {})
        for name, value in DingTalkRequestPolicy().model_dump().items(): assert getattr(client,name)==value
        capability = "collection_dingtalk_request_policy_v1"
        assert capability not in collection_capabilities(json.dumps(state))
        state["applications"]["a"]["request_policy"] = {"max_retry":2}
        assert capability in collection_capabilities(json.dumps(state))
        state["applications"]["a"]["request_policy"] = {"max_retry":100}
        with pytest.raises(ValueError): collection_capabilities(json.dumps(state))
    finally: store.close()
