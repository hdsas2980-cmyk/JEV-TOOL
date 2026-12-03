"""Abnormal desktop-parent exit: own toy processes only, no JEV service or ports."""
import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

import pytest


@pytest.mark.skipif(os.name != 'nt', reason='Windows host parent wait')
def test_parent_exit_closes_owned_job_and_its_toy_child(tmp_path):
    marker = tmp_path / 'owned-processes.json'
    source = Path(__file__).parents[1] / 'src'
    helper_code = '''import sys,os,time,subprocess,json
sys.path.insert(0,sys.argv[1])
from jev_workspace.desktop_host import RuntimeJob,watch_parent
from jev_workspace.process_control import _process_identity
open(sys.argv[2]+'.step','w').write('pid='+str(os.getpid())+' parent='+str(os.getppid()))
job=RuntimeJob();job.assign_self();watch_parent()
child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
with open(sys.argv[2]+'.tmp','w') as stream:json.dump({str(pid):_process_identity(pid) for pid in (os.getpid(),child.pid)},stream)
os.replace(sys.argv[2]+'.tmp',sys.argv[2])
time.sleep(60)
'''
    parent_code = '''import sys,subprocess,time
child=subprocess.Popen([sys.executable,'-c',sys.argv[1],sys.argv[2],sys.argv[3]],stdout=subprocess.DEVNULL,stderr=open(sys.argv[4],'w'))
time.sleep(1)
open(sys.argv[4]+'.parent','w').write('helper='+str(child.pid)+' exit='+str(child.poll()))
sys.stdin.readline()
'''
    parent = subprocess.Popen([sys.executable,'-c',parent_code,helper_code,str(source),str(marker),str(tmp_path/'helper-error.log')],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    handles=[]
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD];kernel.WaitForSingleObject.restype=wintypes.DWORD
    kernel.TerminateProcess.argtypes=[wintypes.HANDLE,wintypes.UINT];kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    try:
        deadline=time.monotonic()+10
        while not marker.exists() and time.monotonic()<deadline:
            assert parent.poll() is None
            time.sleep(.02)
        from jev_workspace.process_control import _process_identity
        assert marker.exists(), (tmp_path/'helper-error.log').read_text()+' '+(tmp_path/'helper-error.log.parent').read_text()+' '+Path(str(marker)+'.step').read_text()
        identities=json.loads(marker.read_text())
        assert len(identities)==2
        for pid,identity in identities.items():
            assert identity and _process_identity(int(pid))==identity
            handle=kernel.OpenProcess(0x100001,False,int(pid));assert handle
            handles.append(handle)
        parent.stdin.close();parent.wait(timeout=10)
        assert all(kernel.WaitForSingleObject(handle,10000)==0 for handle in handles)
    finally:
        if parent.poll() is None:parent.terminate();parent.wait(timeout=10)
        # Only the already verified owned fixture handles; never discovery/name kill.
        for handle in handles:
            if kernel.WaitForSingleObject(handle,0)!=0:
                kernel.TerminateProcess(handle,9);kernel.WaitForSingleObject(handle,10000)
            kernel.CloseHandle(handle)
