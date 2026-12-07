"""Private host protocol tests use fakes; Windows Job tests own toy children only."""
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from jev_workspace.desktop_host import HostController, RuntimeJob, serve


class FakeLease:
    def release(self): self.released = True


class FakeJob:
    self_assigned = False
    def assign_self(self): self.self_assigned = True
    def close(self): self.closed = True


class Controller:
    root = Path.cwd()
    def __init__(self): self.calls = []
    def dispatch(self, action, payload=None):
        self.calls.append((action,payload))
        if action == "status":return {"status":"stopped","pid":None,"root":str(self.root)}
        return {"done":action}


def run(text, controller=None):
    output=io.StringIO();controller=controller or Controller();lease=FakeLease()
    code=serve(controller.root,io.StringIO(text),output,controller=controller,
               lease_factory=lambda:lease,job_factory=FakeJob,parent_watch=lambda:None)
    return code,[json.loads(row) for row in output.getvalue().splitlines()],controller,lease


def test_hello_writes_and_close_keep_single_root_and_release_lease():
    code,rows,controller,lease=run('{"id":1,"action":"save-settings","payload":{"values":{}}}\n{"id":2,"action":"close"}\n')
    assert code==0 and rows[0]["result"]["host_protocol"]==1
    assert rows[-1]["result"]=={"closed":True} and lease.released
    assert controller.calls==[("save-settings",{"values":{}}),("status",None)]


@pytest.mark.parametrize("payload", [
    {"id":1,"action":"eval"},{"id":1,"action":"collection-test"},
    {"id":1,"action":"settings","root":"other"},{"id":True,"action":"settings"},
    {"id":1,"action":[]},{"id":"secret","action":"settings"},None,
])
def test_unknown_actions_cannot_rebind_or_invoke_code(payload):
    code,rows,controller,_=run(json.dumps(payload)+'\n')
    assert code==0 and not rows[1]["ok"] and "secret" not in str(rows)
    assert controller.calls==[]  # EOF never discovers/stops another controller's Runtime.


def test_close_is_refused_until_stopped_and_errors_are_sanitized():
    class Running(Controller):
        def dispatch(self,action,payload=None):
            if action=="status":return {"status":"running","pid":123}
            raise ValueError("password-private")
    _,rows,_,_=run('{"id":1,"action":"close"}\n{"id":2,"action":"start"}\n',Running())
    assert not rows[1]["ok"] and not rows[2]["ok"]
    assert "password-private" not in str(rows)


def test_mutex_failure_never_creates_job_or_dispatches():
    def fail():raise ValueError("private-path")
    def forbidden():raise AssertionError("must not create job")
    output=io.StringIO();controller=Controller()
    assert serve(controller.root,io.StringIO(),output,controller=controller,lease_factory=fail,job_factory=forbidden)==2
    assert not controller.calls and "private-path" not in output.getvalue()


def test_persistent_host_does_not_inherit_stale_configuration(tmp_path,monkeypatch):
    (tmp_path/'jev.env').write_text('JEV_PORT=18771\n')
    host=HostController(tmp_path)
    seen=[]
    def dispatch(root,action,payload):
        from jev_workspace.core.deployment.environment import load_environment_file
        load_environment_file(root/'jev.env');seen.append(os.environ.get('JEV_PORT'))
        return {}
    monkeypatch.setattr('jev_workspace.desktop_control.dispatch',dispatch)
    monkeypatch.setenv('JEV_PORT','wrong-inherited-port')
    host.dispatch('start')
    (tmp_path/'jev.env').write_text('JEV_PORT=18772\n')
    host.dispatch('start')
    assert seen==['18771','18772'] and os.environ['JEV_PORT']=='wrong-inherited-port'


def test_cli_host_session_cannot_mix_service_or_other_control(tmp_path):
    from jev_workspace.cli import main
    for flag in ['--desktop-read-session','--control','--desktop-control']:
        args=['--root',str(tmp_path),'--desktop-host-session',flag]
        if flag!='--desktop-read-session':args+=['status']
        with pytest.raises(SystemExit) as result:main(args)
        assert result.value.code==2


@pytest.mark.skipif(os.name!='nt',reason='Windows Job API')
def test_windows_job_kills_only_exact_owned_toy_process_handle():
    # No JEV, Codex or browser processes are assigned. Popen holds the toy handle.
    child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],creationflags=subprocess.CREATE_NO_WINDOW)
    job=RuntimeJob()
    try:
        job.assign(int(child._handle))
        assert child.poll() is None
        job.close()
        assert child.wait(timeout=10) is not None
    finally:
        job.close()
        if child.poll() is None:
            child.terminate();child.wait(timeout=10)


@pytest.mark.skipif(os.name!='nt',reason='Windows Job API')
def test_helper_job_is_inherited_by_its_owned_child_and_parent_exit_closes_both(tmp_path):
    # Only an isolated Python fixture helper and its toy child; no Runtime/ports.
    marker=tmp_path/'child.json'
    source=Path(__file__).parents[1]/'src'
    code="""import sys,subprocess,json,time,os
sys.path.insert(0,sys.argv[1])
from jev_workspace.desktop_host import RuntimeJob
job=RuntimeJob();job.assign_self()
child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'])
open(sys.argv[2],'w').write(json.dumps({'pid':child.pid}))
sys.stdin.readline()
"""
    helper=subprocess.Popen([sys.executable,'-c',code,str(source),str(marker)],stdin=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
    handle=None
    try:
        from ctypes import wintypes
        import ctypes
        k=ctypes.WinDLL('kernel32',use_last_error=True)
        k.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];k.OpenProcess.restype=wintypes.HANDLE
        k.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD];k.CloseHandle.argtypes=[wintypes.HANDLE]
        deadline=time.monotonic()+10
        while not marker.exists() and time.monotonic()<deadline:
            assert helper.poll() is None;time.sleep(.02)
        pid=json.loads(marker.read_text())['pid']
        handle=k.OpenProcess(0x100000,False,pid);assert handle
        helper.stdin.close();helper.wait(timeout=10)
        assert k.WaitForSingleObject(handle,10000)==0
    finally:
        if helper.poll() is None:helper.terminate();helper.wait(timeout=10)
        if handle:k.CloseHandle(handle)

@pytest.mark.parametrize('action,payload', [('start',{}),('close',{}),('settings',{}),('save-settings',None),('data-import',[])])
def test_host_protocol_rejects_wrong_payload_shape(action,payload):
    code,rows,controller,_=run(json.dumps({'id':1,'action':action,'payload':payload})+'\n')
    assert code==0 and rows[1]['ok'] is False and not controller.calls


def test_repeated_request_id_never_reexecutes_write():
    code,rows,controller,_=run('{"id":1,"action":"start"}\n{"id":1,"action":"start"}\n')
    assert code==0 and rows[1]['ok'] and not rows[2]['ok']
    assert controller.calls==[('start',None)]


def test_stop_refuses_live_runtime_outside_owned_job(tmp_path,monkeypatch):
    (tmp_path/'jev.env').write_text('JEV_PORT=18771\n')
    host=HostController(tmp_path);calls=[]
    def dispatch(root,action,payload):
        calls.append(action)
        return {'status':'running','pid':12345}
    monkeypatch.setattr('jev_workspace.desktop_control.dispatch',dispatch)
    with pytest.raises(ValueError,match='不属于'):host.dispatch('stop')
    assert calls==['status']


@pytest.mark.skipif(os.name!='nt',reason='Windows Job API')
def test_job_membership_never_treats_current_test_runner_as_owned():
    child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],creationflags=subprocess.CREATE_NO_WINDOW)
    job=RuntimeJob()
    try:
        job.assign(int(child._handle))
        assert job.contains_pid(child.pid)
        assert not job.contains_pid(os.getpid())
        assert not job.contains_pid(0)
    finally:
        job.close();child.wait(timeout=10)


@pytest.mark.parametrize("detail,code", [
    ("请先正常停止当前实例，再切换版本或配置；不会强制结束。", "service_must_stop"),
    ("开发环境只能监听本机回环地址。", "development_loopback_only"),
    ("SyntheticSecret", "operation_failed"),
])
def test_known_settings_errors_cross_host_as_codes_only(detail, code):
    from fastapi import HTTPException
    class Failing(Controller):
        def dispatch(self, action, payload=None):
            raise HTTPException(409, detail)
    _, rows, _, _ = run('{"id":1,"action":"save-settings","payload":{"values":{}}}\n', Failing())
    assert rows[1] == {"id": 1, "ok": False, "error_code": code}
    assert "SyntheticSecret" not in str(rows)
