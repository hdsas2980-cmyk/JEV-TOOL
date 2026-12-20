"""No network or production connections; exercise the admin HTTP contract."""

from copy import deepcopy
from shutil import copyfile
from types import SimpleNamespace

import pytest
from test_org_delivery import route, task

from jev_workspace import organizations as orgs
from jev_workspace.core.integrations.configuration import IntegrationConfig
from jev_workspace.core.integrations.org_routing import resolve_route
from jev_workspace.integration_credentials import KEY_NAME, PREFIX, credential

URL = "/v1/integration/organizations"


def catalog(client):
    r = client.get(URL)
    assert r.status_code == 200, r.text
    return r.json()


def create(client, code):
    r = client.post(
        URL,
        json={
            "name": "厂区" + code,
            "code": code,
            "revision": catalog(client)["revision"],
        },
    )
    assert r.status_code == 200, r.text
    return r.json()["items"][-1]["id"]


def connection(client, kind, ids, config):
    data = catalog(client)
    path = f"/v1/integration/{kind}s/" + config["id"]
    r = client.put(
        path,
        json={
            "config": config,
            "password": "synthetic-only",
            "independent": True,
            "organization_ids": ids,
            "organization_revision": data["revision"],
        },
    )
    assert r.status_code == 200, r.text
    assert "password_encrypted" not in r.text
    return path, r.json()


@pytest.fixture
def managed(admin):
    ids = [create(admin, code) for code in ["01", "02"]]
    source = connection(
        admin,
        "source",
        ids,
        {
            "id": "fixture",
            "name": "NX",
            "username": "reader",
            "server": "db.invalid",
            "database": "NX",
            "port": 1433,
        },
    )
    targets = []
    for oid, code in zip(ids, ["01", "02"]):
        binding = route(code)["binding"]
        binding["id"] = binding.pop("profile_id")
        targets.append(
            connection(
                admin,
                "target",
                [oid],
                dict(binding, name="target " + code, username="tester"),
            )
        )
    service = admin.app.state.kingdee_service
    config = task(True).to_dict()
    snap = orgs.snapshot(service.store, ids)
    config["target_options"].update(
        organization_ids=ids, source_binding=snap["source_binding"]
    )
    return service, ids, source, targets, config


def test_org_revision_uniqueness_and_delete(admin):
    old = catalog(admin)
    oid = create(admin, "Ab")
    assert (
        admin.post(
            URL, json={"name": "B", "code": "02", "revision": old["revision"]}
        ).status_code
        == 409
    )
    for code in ["ab", "ALL"]:
        assert (
            admin.post(
                URL,
                json={
                    "name": "B",
                    "code": code,
                    "revision": catalog(admin)["revision"],
                },
            ).status_code
            == 409
        )
    assert (
        admin.delete(
            URL + "/" + oid, params={"revision": catalog(admin)["revision"]}
        ).status_code
        == 200
    )
    assert not catalog(admin)["items"]


def test_organization_switch_references_and_safe_delivery(admin, managed):
    service, ids, _, _targets, data = managed
    config = IntegrationConfig.from_dict(data)
    selected, _ = resolve_route(config, "02", service.targets)
    assert selected.target_account == "ledger-02"
    data["_release"] = {"published": True, "draft": deepcopy(data), "revision": 1}
    service.store.put_setting("integration-config:" + data["id"], data)
    c = catalog(admin)
    assert [len(o["references"]) for o in c["items"]] == [2, 2]
    assert (
        admin.delete(URL + "/" + ids[0], params={"revision": c["revision"]}).status_code
        == 409
    )
    update = {
        "name": "new",
        "code": "02",
        "source_id": "fixture",
        "target_id": "target-01",
        "revision": c["revision"],
    }
    assert admin.put(URL + "/" + ids[1], json=update).status_code == 409
    assert (
        admin.put(URL + "/" + ids[1], json=dict(update, target_id="")).status_code
        == 200
    )
    with pytest.raises(ValueError, match="连接"):
        resolve_route(config, "02", service.targets)
    assert service.store.setting("integration-config:" + data["id"]) == data


def test_organization_required_and_no_forged_routes(admin, managed):
    _service, ids, _, _, config = managed
    config.update(enabled=False, status="saved")
    for value in [None, {}, [None], ids * 2, ids[::-1]]:
        config["target_options"]["organization_ids"] = value
        r = admin.post("/v1/integration/tasks", json=config)
        assert r.status_code == 409, r.text
    del config["target_options"]["organization_ids"]
    assert admin.post("/v1/integration/tasks", json=config).status_code == 409
    config["target_options"]["organization_ids"] = ids
    r = admin.post("/v1/integration/tasks", json=config)
    assert r.status_code == 200, r.text
    assert r.json()["target_options"]["organization_ids"] == ids
    assert all(len(o["references"]) == 1 for o in catalog(admin)["items"])


@pytest.mark.parametrize("kind", ["source", "target"])
def test_repair_without_sync_and_rebind_guards(admin, managed, monkeypatch, kind):
    service, _ids, src, targets, data = managed
    path, detail = src if kind == "source" else targets[1]
    data["_release"] = {
        "published": True,
        "revision": 7,
        "draft": {"name": "bad draft", "target_options": {"org_routes": [{}]}},
    }
    key = "integration-config:" + data["id"]
    service.store.put_setting(key, data)
    create(admin, "03")
    body = {
        "config": detail,
        "independent": True,
        "password": "new-test-only",
        "expected_revision": detail["connection_revision"],
    }
    r = admin.put(path, json=body)
    assert r.status_code == 200, r.text
    assert service.store.setting(key) == data
    body["expected_revision"] = r.json()["connection_revision"]
    body["confirm_rebind"] = True
    detail.update(
        {"server": "other.invalid"} if kind == "source" else {"account_id": "other"}
    )
    with monkeypatch.context() as mp:
        mp.setattr(service.store, "unresolved_task_command", lambda *_: "waiting")
        assert admin.put(path, json=body).status_code == 409
    r = admin.put(path, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["paused_count"] == 1
    current = service.store.setting(key)
    assert (
        not current["enabled"]
        and current["_release"]["draft"] == data["_release"]["draft"]
    )
    with pytest.raises(ValueError, match="变化"):
        orgs.verify(service.store, IntegrationConfig.from_dict(data))


@pytest.mark.parametrize("kind", ["source", "target"])
def test_portable_secret_rejects_loss_tampering_and_wrong_role(
    tmp_path, kind, monkeypatch
):
    a, b = tmp_path / "original", tmp_path / "moved"
    a.mkdir()
    b.mkdir()
    store = SimpleNamespace(path=str(a / "sqlite.db"))
    other = SimpleNamespace(path=str(b / "sqlite.db"))
    enc = credential(store, kind, "synthetic-only")
    assert enc.startswith(PREFIX) and enc != credential(store, kind, "synthetic-only")
    with pytest.raises(ValueError, match="integration.key"):
        credential(other, kind, enc, decrypt=True)
    copyfile(a / KEY_NAME, b / KEY_NAME)
    assert credential(other, kind, enc, decrypt=True) == "synthetic-only"
    with pytest.raises(ValueError):
        credential(other, "source" if kind == "target" else "target", enc, decrypt=True)
    with pytest.raises(ValueError):
        credential(other, kind, enc[:-4] + "abcd", decrypt=True)
    (b / KEY_NAME).write_bytes(b"X" * 32)
    with pytest.raises(ValueError):
        credential(other, kind, enc, decrypt=True)


@pytest.mark.parametrize("kind", ["source", "target"])
def test_explicit_save_upgrades_readable_legacy_only(admin, managed, kind, monkeypatch):
    service, _, source, targets, _ = managed
    path, detail = source if kind == "source" else targets[0]
    store = service.store
    key = orgs.PREFIX[kind] + detail["id"]
    old = store.setting(key)
    old["password_encrypted"] = "synthetic-legacy"
    store.put_setting(key, old)
    r = admin.get(path)
    previous = r.json()
    payload = {
        "config": previous,
        "independent": True,
        "expected_revision": previous["connection_revision"],
    }

    from jev_workspace.core.kingdee.source_reader import protect_secret

    def unavailable(value, **kwargs):
        if value == "synthetic-legacy":
            raise ValueError("unavailable")
        return protect_secret(value, **kwargs)

    monkeypatch.setattr(
        "jev_workspace.core.kingdee.source_reader.protect_secret", unavailable
    )
    response = admin.put(path, json=payload)
    assert response.status_code == 400 and ".integration.key" in response.text
    assert store.setting(key) == old
    monkeypatch.setattr(
        "jev_workspace.core.kingdee.source_reader.protect_secret",
        lambda value, **kw: (
            "mocked-test"
            if value == "synthetic-legacy"
            else protect_secret(value, **kw)
        ),
    )
    assert admin.put(path, json=payload).status_code == 200
    saved = store.setting(key)["password_encrypted"]
    assert (
        saved.startswith(PREFIX)
        and credential(store, kind, saved, decrypt=True) == "mocked-test"
    )


def test_directory_is_not_necessary_to_repair_existing_connection(admin, monkeypatch):
    config = {
        "id": "isolated",
        "name": "source",
        "server": "nx.invalid",
        "port": 1433,
        "database": "NX",
        "username": "reader",
    }
    path = "/v1/integration/sources/isolated"
    revision = admin.put(path, json={"config": config, "password": "test-only"}).json()[
        "connection_revision"
    ]
    store = admin.app.state.kingdee_service.store
    read = store.setting

    def offline(key):
        assert key != orgs.KEY
        return read(key)

    monkeypatch.setattr(store, "setting", offline)
    assert (
        admin.put(
            path,
            json={
                "config": config,
                "expected_revision": revision,
                "independent": True,
                "password": "second-test",
            },
        ).status_code
        == 200
    )
