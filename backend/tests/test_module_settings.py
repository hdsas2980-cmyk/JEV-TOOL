import hashlib
import json
import pytest
from fastapi import HTTPException
from jev_workspace.config import Settings
from jev_workspace.core.kingdee.storage import KingdeeStore
from jev_workspace.module_settings import RECORD, activate_modules, migrate_modules, module_view, save_modules, _decode
from jev_workspace.settings_api import SettingsUpdate


def edit(store, path, values, expected=None):
    return save_modules(store, SettingsUpdate(expected_revision=expected or module_view(store)["revision"], values=values), config_file=path)


def test_legacy_migration_is_once_and_preserves_host_file(tmp_path):
    path=tmp_path/'jev.env';path.write_text('JEV_GATEWAY_ENABLED=true\nJEV_ATTENDANCE_RECORD_INTERVAL_SECONDS=7200\nJEV_DINGTALK_APP_SECRET=private-legacy-value\n')
    raw=path.read_bytes();store=KingdeeStore(tmp_path/'sqlite.db')
    try:
        record=migrate_modules(store,path)
        assert 'private-legacy-value' not in json.dumps(record)
        assert record['migration']['env_sha256']==hashlib.sha256(raw).hexdigest()
        assert path.read_bytes()==raw
        edit(store,path,{'JEV_GATEWAY_ENABLED':'false'})
        path.write_text('JEV_GATEWAY_ENABLED=true\nJEV_ATTENDANCE_RECORD_INTERVAL_SECONDS=9000\n')
        config, effective=activate_modules(store,Settings(root=tmp_path,gateway_enabled=True))
        assert not config.gateway_enabled
        assert 'JEV_DINGTALK_APP_SECRET' not in effective
        values, _ = _decode(store.setting(RECORD))
        assert values['JEV_DINGTALK_APP_SECRET']=='private-legacy-value'
        assert values['JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS']=='7200'
    finally:store.close()


def test_cross_connection_cas_and_secret_blank_preservation(tmp_path):
    path=tmp_path/'jev.env';path.write_text('JEV_DINGTALK_APP_KEY=private-key\n')
    raw=path.read_bytes()
    one=KingdeeStore(tmp_path/'sqlite.db');two=KingdeeStore(tmp_path/'sqlite.db')
    try:
        migrate_modules(one,path);old=module_view(two)['revision']
        edit(one,path,{'JEV_OCR_THREADS':'3'})
        with pytest.raises(HTTPException) as error:edit(two,path,{'JEV_OCR_WARMUP':'true'},old)
        assert error.value.status_code==409
        before=one.setting(RECORD)['values']['JEV_DINGTALK_APP_KEY']
        with pytest.raises(HTTPException) as retired:
            edit(two,path,{'JEV_DINGTALK_APP_KEY':''})
        assert retired.value.status_code == 422
        assert one.setting(RECORD)['values']['JEV_DINGTALK_APP_KEY']==before
        assert path.read_bytes()==raw
    finally:one.close();two.close()


@pytest.mark.parametrize('key',['JEV_HOST','JEV_PORT','JEV_ADMIN_PASSWORD','JEV_API_KEY','JEV_DEPLOYMENT_PROFILE','JEV_DEV_AUTO_LOGIN','JEV_STORAGE_TARGET','JEV_BACKUP_ENABLED'])
def test_web_rejects_host_configuration(admin,app,key):
    before=app.state.settings.config_file.read_bytes()
    assert admin.get('/v1/workspace/settings').status_code == 410
    payload={'revision':'0'*64}
    response=admin.put('/v1/workspace/settings',json={'expected_revision':payload['revision'],'values':{key:'changed'}})
    assert response.status_code==410
    assert app.state.settings.config_file.read_bytes()==before


def test_new_values_apply_after_restart_not_on_save(tmp_path):
    path=tmp_path/'jev.env';path.write_text('')
    store=KingdeeStore(tmp_path/'sqlite.db')
    try:
        old,values=activate_modules(store,Settings(root=tmp_path))
        edit(store,path,{'JEV_GATEWAY_ENABLED':'true','JEV_OCR_THREADS':'3'})
        assert not old.gateway_enabled and values['JEV_OCR_THREADS']=='2'
        store.close();store=KingdeeStore(tmp_path/'sqlite.db')
        new,values=activate_modules(store,Settings(root=tmp_path))
        assert new.gateway_enabled and values['JEV_OCR_THREADS']=='3'
    finally:store.close()


def test_undecryptable_credentials_are_visible_and_disable_collection(tmp_path,monkeypatch):
    import jev_workspace.module_settings as modules
    path=tmp_path/'jev.env';path.write_text('')
    store=KingdeeStore(tmp_path/'sqlite.db')
    try:
        path.write_text('JEV_DINGTALK_APP_SECRET=foreign-secret\nJEV_ATTENDANCE_SCHEDULER_ENABLED=true\n')
        migrate_modules(store,path)
        monkeypatch.setattr(modules,'protect_secret',lambda *args,**kwargs: (_ for _ in ()).throw(ValueError('cannot decrypt')))
        view=module_view(store)
        assert view['unavailable_secrets']==['JEV_DINGTALK_APP_SECRET']
        _,effective=activate_modules(store,Settings(root=tmp_path))
        assert 'JEV_ATTENDANCE_SCHEDULER_ENABLED' not in effective
        assert 'JEV_DINGTALK_APP_SECRET' not in effective
    finally:store.close()


def test_collection_parameters_and_legacy_aliases_migrate(tmp_path, monkeypatch):
    for key in ('JEV_DINGTALK_APP_KEY', 'JEV_DINGTALK_APP_SECRET'):
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / 'jev.env'
    path.write_text('DINGTALK_CLIENT_ID=legacy-key\nJEV_NX_ATTENDANCE_BASE_URL=https://nx.example.test\nJEV_DINGTALK_QPS_INTERVAL_SECONDS=0.4\n', encoding='utf-8')
    store = KingdeeStore(tmp_path / 'sqlite.db')
    try:
        migrate_modules(store, path)
        _, values = activate_modules(store, Settings(root=tmp_path))
        assert 'JEV_DINGTALK_APP_KEY' not in values
        legacy, _ = _decode(store.setting(RECORD))
        assert legacy['JEV_DINGTALK_APP_KEY'] == 'legacy-key'
        assert 'JEV_NX_ATTENDANCE_BASE_URL' not in values
        assert legacy['JEV_DINGTALK_QPS_INTERVAL_SECONDS'] == '0.4'
        assert 'legacy-key' not in json.dumps(module_view(store))
        for value in ('NaN', 'inf', '-1', 'invalid'):
            with pytest.raises(HTTPException):
                edit(store, path, {'JEV_DINGTALK_QPS_INTERVAL_SECONDS': value})
    finally:
        store.close()


def test_notification_position_persisted_validated_and_activated(tmp_path):
    from types import SimpleNamespace
    from jev_workspace.jwt_api import ui_preferences
    path = tmp_path / 'jev.env'
    path.write_text('')
    store = KingdeeStore(tmp_path / 'sqlite.db')
    try:
        migrate_modules(store, path)
        view = module_view(store)
        item = next(item for item in view['items'] if item['key'] == 'JEV_UI_NOTIFICATION_POSITION')
        assert item['value'] == 'top-right'
        assert item['group'] == 'interface'
        edit(store, path, {'JEV_UI_NOTIFICATION_POSITION': 'bottom-left'})
        values, _ = _decode(store.setting(RECORD))
        assert values['JEV_UI_NOTIFICATION_POSITION'] == 'bottom-left'
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(module_effective=values)))
        assert ui_preferences(request) == {'notification_position': 'bottom-left'}
        with pytest.raises(HTTPException):
            edit(store, path, {'JEV_UI_NOTIFICATION_POSITION': 'bad-position'})
        assert path.read_text() == ''
    finally:
        store.close()
