"""Incomplete editing is durable, but never changes executable publication."""
import pytest
from jev_workspace.core.integrations.configuration import IntegrationConfig, IntegrationConfigurations
from jev_workspace.core.integrations.task_draft import normalize_task_draft

BASE = "/v1/integration/tasks"

def token(value):
    return {"expected_version": value["version"], "expected_revision": value["revision"]}

def test_empty_draft_roundtrip_and_execution_isolation(admin):
    payload = {"id": "unfinished", "name": "", "mappings": [{"target": "", "expression": {"kind": "field", "value": ""}}],
               "editor_state": {"step": "mapping", "filter_text": "s.code = ", "filter_dirty": True}}
    response = admin.post(BASE, json=payload)
    assert response.status_code == 200, response.text
    draft = response.json()
    assert draft["editor_state"] == payload["editor_state"]
    assert draft["mappings"][0]["expression"] == payload["mappings"][0]["expression"]
    assert draft["published_version"] is None
    assert admin.get(BASE + "/unfinished").json() == draft
    repo = IntegrationConfigurations(admin.app.state.kingdee_service.store)
    assert repo.get_draft("unfinished") == draft
    assert repo.get("unfinished") is None
    assert any(v["id"] == "unfinished" for v in admin.get(BASE).json()["items"])
    assert admin.get("/v1/integration/execution/tasks").json()["items"] == []
    assert admin.post(BASE + "/unfinished/publish", json=token(draft)).status_code == 409
    assert admin.post(BASE + "/unfinished/status", json=dict(token(draft), status="enabled")).status_code == 409
    assert admin.put(BASE + "/unfinished", json=draft).json() == draft
    changed = admin.put(BASE + "/unfinished", json=dict(draft, name="Continue later")).json()
    assert changed["revision"] == draft["revision"] + 1 and changed["published_version"] is None
    assert admin.put(BASE + "/unfinished", json=dict(draft, name="stale edit")).status_code == 409

def test_incomplete_edit_preserves_enabled_publication(admin, config):
    repo = admin.app.state.kingdee_service.configurations
    published = IntegrationConfig.from_dict(dict(config, enabled=True, status="enabled", version=8)).to_dict()
    repo.store.put_setting("integration-config:" + config["id"], published)
    old = admin.get(BASE + "/" + config["id"]).json()
    payload = dict(old, source_entities=[], target_account="", mappings=[{"target":"", "expression":{"kind":"field","value":""}}])
    response = admin.put(BASE + "/" + config["id"], json=payload)
    assert response.status_code == 200, response.text
    draft = response.json()
    assert draft["published_version"] == 8 and draft["enabled"]
    assert repo.get(config["id"]) == published
    assert admin.post(BASE + "/" + config["id"] + "/publish", json=token(draft)).status_code == 409
    assert repo.get(config["id"]) == published

def test_unparsed_filter_cannot_publish_old_ast(admin, config):
    response = admin.post(BASE, json=dict(config, editor_state={"step":"filters", "filter_text":"s.code =", "filter_dirty":True}))
    assert response.status_code == 200, response.text
    draft = response.json()
    with pytest.raises(ValueError, match="筛选"):
        IntegrationConfig.from_dict(draft)
    result = admin.post(BASE + "/" + config["id"] + "/publish", json=token(draft))
    assert result.status_code == 409 and "筛选" in result.text

def test_step_only_is_not_business_change(admin, config):
    repo = admin.app.state.kingdee_service.configurations
    published = IntegrationConfig.from_dict(dict(config, status="saved", version=3)).to_dict()
    repo.store.put_setting("integration-config:" + config["id"], published)
    old = repo.get_draft(config["id"])
    draft = repo.save_draft(dict(old, editor_state={"step":"mapping", "filter_text":"", "filter_dirty":False}))
    assert draft["editor_state"]["step"] == "mapping"
    assert not draft["has_unpublished_changes"]
    assert draft["published_version"] == 3

@pytest.mark.parametrize("patch", [{"mappings":[None]}, {"source_entities":{}}, {"target_options":[]}, {"editor_state":[]},
    {"mappings":[{"expression":{"args":None}}]}, {"version":True}, {"target_actions":"Save"}])
def test_invalid_shapes_are_client_errors(admin, patch):
    response = admin.post(BASE, json=dict({"id":"bad-shape"}, **patch))
    assert response.status_code in (400, 422), response.text
    assert admin.app.state.kingdee_service.configurations.get_draft("bad-shape") is None

def test_release_metadata_cannot_be_forged_in_partial_draft():
    value = normalize_task_draft({"id":"partial", "_release":{"published":True}, "enabled":True, "published_version":9})
    assert "_release" not in value and "published_version" not in value
    assert value["enabled"] is False

def test_partial_draft_can_be_completed_then_published(admin, config, monkeypatch):
    monkeypatch.setattr("jev_workspace.management.validate_publication", lambda *_: None)
    draft = admin.post(BASE, json={"id":config["id"]}).json()
    completed = admin.put(BASE + "/" + config["id"], json=dict(config, version=draft["version"], revision=draft["revision"])).json()
    response = admin.post(BASE + "/" + config["id"] + "/publish", json=token(completed))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["published_version"] == 1 and not result["has_unpublished_changes"]
    assert not result["enabled"]
    assert admin.app.state.kingdee_service.configurations.get(config["id"]) is not None
