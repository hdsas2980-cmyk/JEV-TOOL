"""All data lives in pytest tmp_path. Never load a real env or start services."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from jev_workspace.settings_api import SPECS, GROUPS, SettingsUpdate, configuration_view, save_configuration, settings_view, read_config, configuration_lock
from jev_workspace.desktop_control import dispatch
from jev_workspace.config import Settings


def test_web_and_gui_have_disjoint_owners(tmp_path):
    from jev_workspace.core.kingdee.storage import KingdeeStore
    from jev_workspace.module_settings import migrate_modules, module_view
    from jev_workspace.settings_api import HOST_SPECS, MODULE_SPECS, EDITABLE_MODULE_SPECS
    env=tmp_path/'jev.env';env.write_text('JEV_PORT=8890\nJEV_API_KEY=test-secret-not-exported\nJEV_GATEWAY_ENABLED=true\n',encoding='utf-8')
    store=KingdeeStore(tmp_path/'sqlite.db')
    try:
        migrate_modules(store, env)
        web=module_view(store);gui=dispatch(tmp_path,'settings')
        assert {x['key'] for x in web['items']} == set(EDITABLE_MODULE_SPECS)
        assert {x['key'] for x in gui['items']} == set(HOST_SPECS)
        assert not (set(MODULE_SPECS) & set(HOST_SPECS))
        assert 'test-secret-not-exported' not in json.dumps(web) + json.dumps(gui)
        assert next(x for x in gui['items'] if x['key']=='JEV_PORT')['value']=='8890'
        assert next(x for x in web['items'] if x['key']=='JEV_GATEWAY_ENABLED')['value']=='true'
    finally:
        store.close()


def test_gui_host_edit_keeps_legacy_module_values_but_cannot_edit_them(tmp_path):
    env=tmp_path/'jev.env';env.write_text('# preserved\nJEV_PORT=8890\nPRIVATE_EXTRA=keep\nJEV_DINGTALK_APP_SECRET=original\n',encoding='utf-8')
    first=dispatch(tmp_path,'settings')
    saved=dispatch(tmp_path,'save-settings',{'expected_revision':first['revision'],'values':{'JEV_PORT':'8891'}})
    assert read_config(env)[1]['JEV_PORT']=='8891' and 'PRIVATE_EXTRA=keep' in env.read_text()
    assert read_config(env)[1]['JEV_DINGTALK_APP_SECRET']=='original'
    with pytest.raises(HTTPException) as error:
        save_configuration(env,SettingsUpdate(expected_revision=first['revision'],values={'JEV_PORT':'8892'}),desktop=True)
    assert error.value.status_code==409
    with pytest.raises(HTTPException) as error:
        dispatch(tmp_path,'save-settings',{'expected_revision':saved['revision'],'values':{'JEV_GATEWAY_ENABLED':'true'}})
    assert error.value.status_code==422


def test_gui_tests_current_connection_values_without_writing_env(tmp_path,monkeypatch):
    env=tmp_path/'jev.env';env.write_text('JEV_STORAGE_TARGET=sqlite\nJEV_STORAGE_PASSWORD=saved-secret\n',encoding='utf-8')
    before=env.read_bytes();seen={}
    from jev_workspace import db_drivers
    monkeypatch.setattr(db_drivers,'test_target',lambda values:seen.update(values) or {'connected':True,'message':'ok'})
    config=dispatch(tmp_path,'settings')
    result=dispatch(tmp_path,'data-test',{'expected_revision':config['revision'],'values':{
        'JEV_STORAGE_TARGET':'mysql','JEV_STORAGE_HOST':'127.0.0.1','JEV_STORAGE_PORT':'3306',
        'JEV_STORAGE_DATABASE':'jev','JEV_STORAGE_USERNAME':'sa','JEV_STORAGE_PASSWORD':''}})
    assert result['connected'] is True and seen['JEV_STORAGE_TARGET']=='mysql'
    assert seen['JEV_STORAGE_PASSWORD']=='saved-secret' and env.read_bytes()==before


def test_gui_current_connection_test_rejects_stale_revision(tmp_path):
    env=tmp_path/'jev.env';env.write_text('JEV_STORAGE_TARGET=sqlite\n',encoding='utf-8')
    config=dispatch(tmp_path,'settings');env.write_text('JEV_STORAGE_TARGET=mysql\n',encoding='utf-8')
    with pytest.raises(HTTPException) as error:
        dispatch(tmp_path,'data-test',{'expected_revision':config['revision'],'values':{'JEV_STORAGE_TARGET':'sqlite'}})
    assert error.value.status_code==409


@pytest.mark.parametrize('values',[{'JEV_PORT':'0'},{'JEV_GATEWAY_ENABLED':'yes'},{'JEV_ADMIN_PASSWORD_HASH':'x'},{'JEV_API_KEY':'short'},{'JEV_DINGTALK_APP_SECRET':'x\nINJECT=1'},{'JEV_DINGTALK_APP_SECRET':'x"y'},{'JEV_HOST':'0.0.0.0'}])
def test_gui_uses_same_validation_and_failure_does_not_write(tmp_path,values):
    env=tmp_path/'jev.env';env.write_text('JEV_DEPLOYMENT_PROFILE=development\nJEV_HOST=127.0.0.1\n',encoding='utf-8');before=env.read_bytes()
    with pytest.raises(HTTPException):dispatch(tmp_path,'save-settings',{'expected_revision':hashlib.sha256(before).hexdigest(),'values':values})
    assert env.read_bytes()==before


def test_local_stop_does_not_use_cross_release_discovery(tmp_path,monkeypatch):
    from jev_workspace import process_control as pc
    (tmp_path/'jev.env').write_text('JEV_PORT=8890\n',encoding='utf-8');called=[]
    monkeypatch.setattr(pc,'_view',lambda root:{'status':'running'})
    monkeypatch.setattr(pc,'_stop',lambda root,timeout:called.append(root) or {'status':'stopped'})
    monkeypatch.setattr(pc,'_read_state',lambda root:None)
    monkeypatch.setattr(pc,'control_service',lambda *a,**kw:pytest.fail('cross-release control forbidden'))
    result=dispatch(tmp_path,'stop');assert result['status']=='stopped' and called==[tmp_path]


def test_gui_files_packaged_and_no_console_entry():
    root=Path(__file__).resolve().parents[2]
    entry=(root/'launcher/package.ps1').read_text(encoding='utf-8-sig')
    assert 'package-electron.ps1' in entry and 'Jev.Launcher.csproj' not in entry
    # Historical layouts remain verifiable, but are not the current release path.
    package=(root/'launcher/package-wpf-legacy.ps1').read_text(encoding='utf-8-sig')
    assert 'if (-not $HistoricalRollback)' in package
    assert '--self-contained true' in package and 'JevRootLauncherPath' in package
    assert "Join-Path $Bundle 'Jev.Launcher.exe'" in package
    assert "Join-Path $Output 'Jev.Launcher.exe'" in package
    assert 'JEV.vbs' not in package and 'shell.Run' not in package
    client=(root/'launcher/Jev.Launcher/LauncherClient.cs').read_text(encoding='utf-8')
    assert 'RedirectStandardInput=payload!=null' in client and 'CreateNoWindow=true' in client
    project=(root/'launcher/Jev.Launcher/Jev.Launcher.csproj').read_text(encoding='utf-8')
    assert '<OutputType>WinExe</OutputType>' in project and 'AppBinaryName="GUI/$(AssemblyName).dll"' in project
    build=(root/'backend/build-windows.ps1').read_text(encoding='utf-8')
    assert 'launcher\\package.ps1' in build and '"Jev.Launcher.exe"' in build
    assert "Where-Object { $_.Name -eq 'Set-JevProductionAcl.ps1' }" in build
    assert 'JEV-Service.ps1' not in build and '启动服务.cmd' not in build
    from jev_workspace.releases.store import immutable
    assert immutable('Jev.Launcher.exe') and immutable('GUI/Jev.Launcher.dll') and immutable('GUI/System.Windows.Forms.dll')
    assert immutable('Runtime/jev-runtime.exe') and immutable('Runtime/_internal/python3.dll')
    # Legacy releases remain verifiable in the store even though new packages no longer create these entries.
    assert immutable('GUI/Jev.Launcher.exe') and immutable('JEV.vbs') and immutable('jev-workspace.exe')
    assert not immutable('jev.env')


def test_configuration_lock_is_shared_between_processes(tmp_path):
    import subprocess,sys,os
    env=tmp_path/'jev.env';env.write_text('JEV_PORT=8890\n')
    script="from pathlib import Path;from jev_workspace.settings_api import configuration_lock;from fastapi import HTTPException;import sys\ntry:\n with configuration_lock(Path(sys.argv[1])):sys.exit(2)\nexcept HTTPException as e:sys.exit(0 if e.status_code==409 else 3)"
    with configuration_lock(env):
        result=subprocess.run([sys.executable,'-c',script,str(env)],env=os.environ.copy(),capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr.decode(errors='replace')
