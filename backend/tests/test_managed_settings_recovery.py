"""Managed settings use isolated catalog fixtures, never real service ports."""

import pytest
from fastapi import HTTPException
from test_release_store import bundle

from jev_workspace.desktop_control import dispatch
from jev_workspace.releases.configuration import accept_configuration
from jev_workspace.releases.controller import ReleaseController
from jev_workspace.releases.store import ReleaseError, digest
from jev_workspace.settings_api import (
    SettingsUpdate,
    configuration_view,
    read_config,
    save_configuration,
)


@pytest.fixture
def managed(tmp_path):
    controller = ReleaseController(tmp_path / "store")
    controller.store.register(bundle(tmp_path), "r1")
    profile = controller.create_profile("production", "r1", 18765)
    return controller, controller.data(profile)


def save(root, values, desktop=True):
    view = configuration_view(root / "jev.env", desktop=desktop)
    return save_configuration(root / "jev.env", SettingsUpdate(expected_revision=view["revision"], values=values), desktop=desktop)


@pytest.mark.parametrize("values", [
    {"JEV_DEPLOYMENT_PROFILE": "development"},
    {"JEV_JWT_TTL_SECONDS": "600"},
    {"JEV_COOKIE_SECURE": "true"}, {"JEV_JWT_TTL_SECONDS": "900"},
    {"JEV_JWT_TTL_SECONDS": "3600"}, {"JEV_BACKUP_ENABLED": "true"},
])
def test_authorized_save_updates_hash_and_keeps_identity(managed, values):
    controller, root = managed
    before = controller.profile("production")
    (root / "sqlite.db").write_bytes(b"business-data-not-touched")
    save(root, values)
    after = controller.profile("production")
    assert after["config_hash"] == digest(root / "jev.env")
    assert after["revision"] == before["revision"] + 1
    for key in ("test_only", "release_id", "content_hash", "host", "port"):
        assert before[key] == after[key]
    assert (root / "sqlite.db").read_bytes() == b"business-data-not-touched"
    assert controller.status("production")["status"] == "stopped"


def test_web_cannot_write_host_env_and_desktop_can(managed):
    controller, root = managed
    with pytest.raises(HTTPException):
        save(root, {"JEV_JWT_TTL_SECONDS": "900"}, desktop=False)
    assert controller.profile("production")["config_hash"] == digest(root / "jev.env")
    view = dispatch(root, "settings")
    dispatch(root, "save-settings", {"expected_revision": view["revision"], "values": {"JEV_COOKIE_SECURE": "false"}})
    assert controller.status("production")["status"] == "stopped"


def test_stopped_port_edit_updates_env_and_identity(managed):
    controller, root = managed
    before = controller.profile("production")
    save(root, {"JEV_PORT": "18889"})
    after = controller.profile("production")
    assert after["port"] == 18889
    assert after["revision"] == before["revision"] + 1
    assert after["config_hash"] == digest(root / "jev.env")
    assert controller.status("production")["status"] == "stopped"


@pytest.mark.parametrize("change", [{"JEV_PORT": "18889"}, {"JEV_DEPLOYMENT_PROFILE": "development"}])
def test_running_deployment_edit_restores_env_and_identity(managed, monkeypatch, change):
    from jev_workspace.releases.store import ReleaseError
    controller, root = managed
    before = (root / "jev.env").read_bytes()
    profile = controller.profile("production")
    def occupied(*args):
        raise ReleaseError("请先停止服务")
    monkeypatch.setattr(type(controller), "require_stopped", occupied)
    with pytest.raises(HTTPException, match="409"):
        save(root, change)
    assert (root / "jev.env").read_bytes() == before
    assert controller.profile("production") == profile


def test_failed_profile_commit_rolls_back_env(managed, monkeypatch):
    controller, root = managed
    before, profile = (root / "jev.env").read_bytes(), controller.profile("production")
    monkeypatch.setattr(ReleaseController, "save", lambda *args: (_ for _ in ()).throw(OSError("disk failure")))
    with pytest.raises(OSError):
        save(root, {"JEV_BACKUP_ENABLED": "true"})
    assert (root / "jev.env").read_bytes() == before
    assert controller.profile("production") == profile


def test_external_edit_not_silently_accepted_and_can_recover(managed):
    controller, root = managed
    path = root / "jev.env"
    path.write_text(path.read_text(encoding="utf-8").replace("JEV_DEPLOYMENT_PROFILE=production", "JEV_DEPLOYMENT_PROFILE=development").replace("JEV_DEV_AUTO_LOGIN=false", "JEV_DEV_AUTO_LOGIN=true"), encoding="utf-8")
    assert controller.status("production")["status"] == "drifted"
    assert controller.status("production")["can_accept_configuration"]
    with pytest.raises(HTTPException, match="hash漂移"):
        save(root, {"JEV_BACKUP_ENABLED": "true"})
    with pytest.raises(ReleaseError, match="已变化"):
        accept_configuration(path, "0" * 64)
    dispatch(root, "accept-settings", {"expected_revision": digest(path)})
    assert controller.status("production")["status"] == "stopped"


def test_recovery_refuses_running_service_or_forbidden_identity(managed, monkeypatch):
    _controller, root = managed
    path = root / "jev.env"
    path.write_text(path.read_text(encoding="utf-8") + "\n# external edit\n", encoding="utf-8")
    monkeypatch.setattr(ReleaseController, "state", lambda *args: {"pid": 42})
    with pytest.raises(ReleaseError, match="停止"):
        accept_configuration(path, digest(path))
    monkeypatch.setattr(ReleaseController, "state", lambda *args: None)
    path.write_text(path.read_text(encoding="utf-8") + "JEV_WORKSPACE_ROOT=C:/elsewhere\n", encoding="utf-8")
    with pytest.raises(ReleaseError, match="身份"):
        accept_configuration(path, digest(path))


def test_test_only_policy_is_not_relaxed(tmp_path):
    controller = ReleaseController(tmp_path / "store")
    controller.store.register(bundle(tmp_path), "r1")
    profile = controller.create_profile("qa", "r1", 18765, test_only=True)
    root = controller.data(profile)
    before = (root / "jev.env").read_bytes()
    with pytest.raises(HTTPException):
        save(root, {"JEV_GATEWAY_ALLOW_WRITES": "true"})
    assert (root / "jev.env").read_bytes() == before


def test_internal_storage_switch_updates_managed_hash(managed):
    from jev_workspace.data_management import _write_internal_setting
    controller, root = managed
    _write_internal_setting(root / "jev.env", "JEV_STORAGE_ENGINE", "mysql")
    assert controller.profile("production")["config_hash"] == digest(root / "jev.env")
    assert read_config(root / "jev.env")[1]["JEV_STORAGE_ENGINE"] == "mysql"


@pytest.mark.parametrize("modern", [False, True])
def test_lan_save_running_rolls_back_then_stopped_synchronizes_identity(tmp_path, monkeypatch, modern):
    from jev_workspace.desktop_errors import desktop_error
    from jev_workspace.releases.store import atomic_json
    store = tmp_path / "install" / ".installation" if modern else tmp_path / "store"
    if modern:
        atomic_json(store / "installation.json", {"format": "jev-installation-v2"})
    controller = ReleaseController(store)
    controller.store.register(bundle(tmp_path), "r1")
    profile = controller.create_profile("production", "r1", 18765)
    root = controller.data(profile)
    original_env = (root / "jev.env").read_bytes()
    import sqlite3
    with sqlite3.connect(root / "sqlite.db") as db:
        db.execute("CREATE TABLE retained_task (name TEXT)")
        db.execute("INSERT INTO retained_task VALUES ('keep-me')")
    original_db = (root / "sqlite.db").read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(ReleaseController, "state", lambda *args: {"pid": 42})
        with pytest.raises(HTTPException) as failed:
            save(root, {"JEV_HOST": "0.0.0.0"})
        assert desktop_error(failed.value)["error_code"] == "service_must_stop"
        assert (root / "jev.env").read_bytes() == original_env
        assert controller.profile("production") == profile
    save(root, {"JEV_HOST": "0.0.0.0"})
    after = controller.profile("production")
    assert after["host"] == "0.0.0.0"
    assert after["config_hash"] == digest(root / "jev.env")
    assert read_config(root / "jev.env")[1]["JEV_HOST"] == "0.0.0.0"
    assert after["revision"] == profile["revision"] + 1
    assert controller.status("production")["status"] == "stopped"
    assert (root / "sqlite.db").read_bytes() == original_db


@pytest.mark.parametrize("actual", ["development", None])
def test_status_uses_live_mode_not_installation_flag_or_saved_mode(managed, monkeypatch, actual):
    controller, _ = managed
    profile = controller.profile("production")
    state = profile | {"status": "running", "pid": 42, "release_content_hash": profile["content_hash"],
                       "frontend": str(controller.store.payload("r1") / "frontend")}
    if actual:
        state["deployment_profile"] = actual
    monkeypatch.setattr(controller, "state", lambda _: state)
    monkeypatch.setattr("jev_workspace.process_control._ready", lambda _: True)
    result = controller.status("production")
    assert result["status"] == "running"
    assert result["profile"]["deployment_profile"] == actual
    assert not result["profile"]["test_only"]
    assert controller.profile("production") == profile


def test_local_desktop_status_uses_saved_mode_when_stopped(tmp_path):
    (tmp_path / "jev.env").write_text("JEV_DEPLOYMENT_PROFILE=development\nJEV_HOST=127.0.0.1\n")
    result = dispatch(tmp_path, "status")
    assert result["status"] == "stopped"
    assert result["profile"]["deployment_profile"] == "development"
    assert not result["profile"]["test_only"]


@pytest.fixture
def copied_install(tmp_path):
    from test_installation_layout import modern
    from jev_workspace.desktop_host import HostController
    c = modern(tmp_path)
    c.store.register(bundle(tmp_path), 'r1')
    profile = c.create_profile('production', 'r1', 18765)
    root = c.data(profile)
    path = root / 'jev.env'
    path.write_text('JEV_HOST="0.0.0.0"\nJEV_PORT="18886"\nJEV_DEPLOYMENT_PROFILE=production\n'
                    'JEV_STORAGE_PASSWORD="synthetic"\n', encoding='utf-8')
    return c, path, HostController(root).dispatch


@pytest.mark.parametrize('inline', [False, True])
def test_copied_data_adopts_endpoint_only_on_explicit_confirmation(copied_install, inline):
    c, path, call = copied_install
    original = c.profile('production')
    settings = call('settings')
    assert settings['needs_review'] and call('status')['stopped_confirmed']
    assert 'synthetic' not in str(settings)
    before = path.read_bytes()
    payload = {'expected_revision': settings['revision'], 'values': {'JEV_JWT_TTL_SECONDS': '600'}}
    with pytest.raises(HTTPException, match='hash漂移'):
        call('save-settings', payload)
    assert c.profile('production') == original and path.read_bytes() == before
    if inline:
        saved = call('save-settings', payload | {'accept_external': True})
        assert not saved['needs_review'] and read_config(path)[1]['JEV_JWT_TTL_SECONDS'] == '600'
    else:
        call('accept-settings', {'expected_revision': settings['revision']})
        assert path.read_bytes() == before
    assert not call('settings')['needs_review'] and call('status')['status'] == 'stopped'
    p = c.profile('production')
    assert (p['host'], p['port']) == ('0.0.0.0', 18886)
    assert p == original | {'host': '0.0.0.0', 'port': 18886, 'config_hash': digest(path),
                            'revision': original['revision'] + 1}
    assert read_config(path)[1]['JEV_STORAGE_PASSWORD'] == 'synthetic'
    assert next((c.store.root / 'backups/production').glob('*/jev.env')).read_bytes() == before
    call('save-settings', payload | {'expected_revision': digest(path)})
    assert call('status')['status'] == 'stopped'


@pytest.mark.parametrize('edit', ['JEV_WORKSPACE_ROOT=X:/other', 'JEV_HOST=localhost', 'JEV_FRONTEND_DIR=C:/other'])
def test_copied_data_cannot_override_identity_or_duplicate_keys(copied_install, edit):
    c, path, call = copied_install
    path.write_text(path.read_text() + edit + '\n')
    before, original = path.read_bytes(), c.profile('production')
    with pytest.raises(ReleaseError):
        call('accept-settings', {'expected_revision': digest(path)})
    with pytest.raises(HTTPException):
        call('save-settings', {'expected_revision': digest(path), 'accept_external': True,
                               'values': {'JEV_JWT_TTL_SECONDS': '600'}})
    assert path.read_bytes() == before and c.profile('production') == original


def test_copied_data_stale_and_invalid_edits_are_not_accepted(copied_install, monkeypatch):
    c, path, call = copied_install
    before, original = path.read_bytes(), c.profile('production')
    edit = {'expected_revision': digest(path), 'accept_external': True, 'values': {'JEV_PORT': '80'}}
    with pytest.raises(HTTPException, match='1024'):
        call('save-settings', edit)
    with pytest.raises(HTTPException, match='改变'):
        call('save-settings', edit | {'expected_revision': '0' * 64})
    monkeypatch.setattr(ReleaseController, 'state', lambda *args: {'pid': 42})
    with pytest.raises(HTTPException, match='停止'):
        call('save-settings', edit)
    assert path.read_bytes() == before and c.profile('production') == original


def test_copied_invalid_network_can_be_corrected_before_adoption(copied_install):
    c, path, call = copied_install
    path.write_text(path.read_text().replace('production', 'development'))
    with pytest.raises(ReleaseError):
        call('accept-settings', {'expected_revision': digest(path)})
    call('save-settings', {'expected_revision': digest(path), 'accept_external': True,
                           'values': {'JEV_HOST': '127.0.0.1'}})
    assert c.profile('production')['host'] == '127.0.0.1' and call('status')['status'] == 'stopped'
