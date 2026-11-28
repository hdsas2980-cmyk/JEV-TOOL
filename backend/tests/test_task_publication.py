"""Isolated publication lifecycle; no real Kingdee writes."""

import threading
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi import HTTPException

from jev_workspace.core.integrations.configuration import (
    IntegrationConfig,
    execution_setting,
)
from jev_workspace.core.integrations.readonly_tasks import SQLiteReadonlyTasks
from jev_workspace.core.kingdee.mapping import fingerprint

URL = "/v1/integration/tasks/api-roundtrip"


def token(v):
    return {"expected_version": v["version"], "expected_revision": v["revision"]}


def legacy(admin, config, enabled=True):
    value = IntegrationConfig.from_dict(
        dict(
            config,
            enabled=enabled,
            status="enabled" if enabled else "saved",
            version=15,
        )
    ).to_dict()
    admin.app.state.kingdee_service.store.put_setting(
        "integration-config:api-roundtrip", value
    )
    return value


def allow_validation(monkeypatch):
    monkeypatch.setattr(
        "jev_workspace.management.validate_publication", lambda *_: None
    )


def test_old_read_is_non_mutating(admin, config):
    before = legacy(admin, config)
    repo = admin.app.state.kingdee_service.configurations
    draft = admin.get(URL).json()
    assert draft["version"] == draft["published_version"] == draft["revision"] == 15
    assert not draft["has_unpublished_changes"] and draft["enabled"]
    assert repo.get(config["id"]) == before
    assert repo.store.setting(repo.PREFIX + config["id"]) == before


def test_forty_saves_do_not_publish_disable_or_invalidate_plans(admin, config):
    before = legacy(admin, config)
    service = admin.app.state.kingdee_service
    draft = admin.get(URL).json()
    expected = {"integration-config:api-roundtrip": fingerprint(before)}
    for i in range(40):
        response = admin.put(URL, json=dict(draft, remark=f"draft-{i}"))
        assert response.status_code == 200, response.text
        draft = response.json()
        assert draft["version"] == draft["published_version"] == 15
        assert draft["revision"] == 16 + i and draft["enabled"]
        assert service.configurations.get(config["id"]) == before
        assert SQLiteReadonlyTasks(service.store)._settings_match(expected)
        service._assert_trigger_version(config["id"], 15)
    assert draft["has_unpublished_changes"]
    assert admin.put(URL, json=draft).json() == draft
    assert admin.get(URL + "/published").json() == before


def test_publish_advances_once_and_preserves_enabled(admin, config, monkeypatch):
    before = legacy(admin, config)
    allow_validation(monkeypatch)
    draft = admin.put(URL, json=dict(admin.get(URL).json(), remark="ready")).json()
    response = admin.post(URL + "/publish", json=token(draft))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["version"] == result["published_version"] == 16
    assert (
        result["enabled"]
        and not result["has_unpublished_changes"]
        and result["published_at"]
    )
    assert admin.post(URL + "/publish", json=token(result)).json() == result
    assert admin.get(URL + "/published").json() == dict(
        before, version=16, remark="ready"
    )
    assert admin.post(URL + "/publish", json=token(draft)).status_code == 409


def test_new_requires_publish_and_separate_enable(admin, config, monkeypatch):
    allow_validation(monkeypatch)
    draft = admin.post("/v1/integration/tasks", json=config).json()
    assert draft["published_version"] is None and draft["has_unpublished_changes"]
    repo = admin.app.state.kingdee_service.configurations
    assert repo.get(config["id"]) is None and repo.list() == []
    assert admin.get("/v1/integration/execution/tasks").json()["items"] == []
    assert (
        admin.post(
            URL + "/status", json=dict(token(draft), status="enabled")
        ).status_code
        == 409
    )
    assert admin.post(URL + "/discard-draft", json=token(draft)).status_code == 409
    published = admin.post(URL + "/publish", json=token(draft)).json()
    assert published["published_version"] == 1 and not published["enabled"]
    enabled = admin.post(
        URL + "/status", json=dict(token(published), status="enabled")
    ).json()
    assert enabled["enabled"] and enabled["version"] == 1
    assert (
        admin.post(URL + "/status", json=dict(token(enabled), status="enabled")).json()
        == enabled
    )
    disabled = admin.post(
        URL + "/status", json=dict(token(enabled), status="disabled")
    ).json()
    assert not disabled["enabled"] and disabled["version"] == 1


def test_validation_failure_preserves_both(admin, config, monkeypatch):
    before = legacy(admin, config)
    draft = admin.put(URL, json=dict(admin.get(URL).json(), remark="unfinished")).json()

    def fail(*_):
        raise HTTPException(409, "isolated invalid mapping")

    monkeypatch.setattr("jev_workspace.management.validate_publication", fail)
    assert admin.post(URL + "/publish", json=token(draft)).status_code == 409
    assert (
        admin.get(URL).json() == draft
        and admin.get(URL + "/published").json() == before
    )


def test_stale_and_missing_revision_rejected(admin, config):
    draft = admin.post("/v1/integration/tasks", json=config).json()
    newer = admin.put(URL, json=dict(draft, remark="newer")).json()
    assert admin.put(URL, json=dict(draft, remark="old window")).status_code == 409
    missing = dict(newer)
    missing.pop("revision")
    assert admin.put(URL, json=missing).status_code == 409
    for suffix in ("publish", "discard-draft", "copy"):
        assert admin.post(URL + "/" + suffix, json=token(draft)).status_code == 409
    assert admin.delete(URL, params=token(draft)).status_code == 409
    assert admin.get(URL).json() == newer


def test_status_does_not_publish_pending_draft(admin, config, monkeypatch):
    before = legacy(admin, config)
    allow_validation(monkeypatch)
    draft = admin.put(
        URL, json=dict(admin.get(URL).json(), name="Not published")
    ).json()
    result = admin.post(
        URL + "/status", json=dict(token(draft), status="disabled")
    ).json()
    assert (
        result["version"] == 15
        and result["has_unpublished_changes"]
        and result["name"] == "Not published"
    )
    running = admin.get(URL + "/published").json()
    assert running["name"] == before["name"] and not running["enabled"]
    assert admin.put(URL, json=draft).status_code == 409


def test_discard_restores_without_bump(admin, config):
    before = legacy(admin, config)
    draft = admin.put(URL, json=dict(admin.get(URL).json(), name="Discard me")).json()
    result = admin.post(URL + "/discard-draft", json=token(draft)).json()
    assert (
        result["name"] == before["name"]
        and result["version"] == 15
        and result["enabled"]
    )
    assert not result["has_unpublished_changes"]
    assert admin.post(URL + "/discard-draft", json=token(result)).json() == result
    assert admin.get(URL + "/published").json() == before


def test_copy_is_unpublished_delete_archives_both(admin, config):
    before = legacy(admin, config)
    draft = admin.put(
        URL, json=dict(admin.get(URL).json(), remark="copy this draft")
    ).json()
    response = admin.post(URL + "/copy", json=token(draft))
    assert response.status_code == 200, response.text
    copied = response.json()
    assert (
        copied["published_version"] is None
        and copied["version"] == copied["revision"] == 1
        and not copied["enabled"]
    )
    assert copied["remark"] == "copy this draft"
    assert admin.delete(URL, params=token(draft)).status_code == 200
    archived = admin.app.state.kingdee_service.store.settings(
        "integration-deleted-config:api-roundtrip:"
    )[0]["config"]
    assert execution_setting("integration-config:api-roundtrip", archived) == before
    assert archived["_release"]["draft"]["remark"] == "copy this draft"
    assert admin.put(URL, json=draft).status_code == 409


def test_csrf_and_cannot_forge_publication(admin, config):
    draft = admin.post("/v1/integration/tasks", json=config).json()
    for suffix in ("publish", "discard-draft"):
        assert (
            admin.post(
                URL + "/" + suffix, json=token(draft), headers={"X-JEV-CSRF": ""}
            ).status_code
            == 403
        )
        assert (
            admin.post(
                URL + "/" + suffix, json=dict(token(draft), published=True)
            ).status_code
            == 422
        )
    forged = dict(
        draft, remark="new", published_version=99, _release={"published": True}
    )
    response = admin.put(URL, json=forged)
    assert response.status_code == 200 and response.json()["published_version"] is None
    assert admin.app.state.kingdee_service.configurations.get(config["id"]) is None


def test_direct_save_cannot_bypass_publication(admin, config):
    legacy(admin, config)
    draft = admin.put(URL, json=dict(admin.get(URL).json(), remark="pending")).json()
    with pytest.raises(ValueError, match="发布控制"):
        admin.app.state.kingdee_service.configurations.save(draft)


def test_cross_writer_cas_rejects_one(admin, config, monkeypatch):
    legacy(admin, config)
    repo = admin.app.state.kingdee_service.configurations
    draft = repo.get_draft(config["id"])
    original = repo.store.compare_and_put_setting
    barrier = threading.Barrier(2)

    def concurrent(*args):
        barrier.wait(timeout=5)
        return original(*args)

    monkeypatch.setattr(repo.store, "compare_and_put_setting", concurrent)

    def save(i):
        try:
            return repo.save_draft(dict(draft, remark=str(i)))
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, (1, 2)))
    assert sum(v is not None for v in results) == 1
    assert repo.get(config["id"])["remark"] == ""


def test_metadata_timestamp_alone_no_release(admin, config):
    config["target_options"]["target_metadata_review"] = {
        "checked_at": "old",
        "fields": [{"key": "FNumber"}],
    }
    legacy(admin, config)
    old = admin.get(URL).json()
    changed = deepcopy(old)
    changed["target_options"]["target_metadata_review"]["checked_at"] = "new"
    assert admin.put(URL, json=changed).json() == old


def test_publish_waits_for_inflight_execution(admin, config, monkeypatch):
    legacy(admin, config)
    allow_validation(monkeypatch)
    draft = admin.put(URL, json=dict(admin.get(URL).json(), remark="next")).json()
    service = admin.app.state.kingdee_service
    started = threading.Event()

    def publish():
        started.set()
        return admin.post(URL + "/publish", json=token(draft))

    with ThreadPoolExecutor(max_workers=1) as pool:
        with service._dispatch_lock.reader():
            future = pool.submit(publish)
            assert started.wait(2) and not future.done()
            assert service.configurations.get(config["id"])["version"] == 15
        assert future.result(timeout=5).status_code == 200


def test_publish_real_gate_rejects_invalid_mapping_without_write(admin, config):
    before = legacy(admin, config)
    config = admin.get(URL).json()
    config["mappings"] = []
    response = admin.put(URL, json=config)
    assert response.status_code == 200, response.text
    draft = response.json()
    assert admin.post(URL + "/publish", json=token(draft)).status_code in (400, 409)
    assert admin.get(URL + "/published").json() == before
    assert admin.get(URL).json() == draft


def test_enable_rechecks_published_not_invalid_draft(admin, config, monkeypatch):
    from jev_workspace import management

    before = legacy(admin, config, enabled=False)
    draft = admin.put(URL, json=dict(admin.get(URL).json(), mappings=[])).json()
    observed = []

    def check(_request, value):
        observed.append(value)
        assert value["mappings"] == before["mappings"]

    monkeypatch.setattr(management, "validate_publication", check)
    response = admin.post(URL + "/status", json=dict(token(draft), status="enabled"))
    assert response.status_code == 200, response.text
    assert observed and response.json()["has_unpublished_changes"]
    assert admin.get(URL + "/published").json()["mappings"] == before["mappings"]


def test_failed_atomic_publish_keeps_both_snapshots(admin, config, monkeypatch):
    legacy(admin, config)
    allow_validation(monkeypatch)
    draft = admin.put(URL, json=dict(admin.get(URL).json(), remark="pending")).json()
    before = admin.app.state.kingdee_service.store.setting(
        "integration-config:api-roundtrip"
    )

    def fail(*_):
        raise ValueError("concurrent writer conflict")

    monkeypatch.setattr(
        admin.app.state.kingdee_service.store, "compare_and_put_setting", fail
    )
    assert admin.post(URL + "/publish", json=token(draft)).status_code == 409
    assert (
        admin.app.state.kingdee_service.store.setting(
            "integration-config:api-roundtrip"
        )
        == before
    )


def test_draft_preview_identifies_revision_and_never_reads_release(
    admin, config, monkeypatch
):
    legacy(admin, config)
    draft = admin.put(
        URL, json=dict(admin.get(URL).json(), remark="preview draft")
    ).json()

    def preview(config, **_):
        assert config.remark == "preview draft"
        return {"target_written": False}

    monkeypatch.setattr(
        admin.app.state.kingdee_service, "preview_configuration", preview
    )
    response = admin.post(URL + "/preview", json={})
    assert (
        response.status_code == 200
        and response.json()["configuration_scope"] == "draft"
    )
    assert response.json()["draft_revision"] == draft["revision"]


@pytest.mark.parametrize(
    "module,name",
    [
        ("material_category", "upgrade_material_category_task_config"),
        ("single_unit_contract", "upgrade_single_unit_task_config"),
        ("unit_conversion", "upgrade_unit_group_task_config"),
        ("unit_conversion", "upgrade_unit_task_config"),
        ("new_data_testing", "activate_new_data_testing"),
        ("warehouse_flags", "upgrade_warehouse_flags"),
    ],
)
def test_old_offline_migrations_cannot_bypass_release(module, name):
    from importlib import import_module

    fn = getattr(import_module("jev_workspace.core.integrations." + module), name)
    with pytest.raises(ValueError, match="发布控制"):
        fn(
            {"_release": {"published": True}},
            *([{}] if module == "warehouse_flags" else []),
        )
