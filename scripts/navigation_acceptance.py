"""Start a snapshot-only navigation review. No business dispatch, migrations or credential changes."""
from __future__ import annotations
import argparse, json, os, socket, subprocess, sys, time
from datetime import datetime
from pathlib import Path
import httpx
from command_recovery_acceptance import clone
from runtime_layout import runtime_executable
ROOT=Path(__file__).resolve().parents[1]
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--port',type=int,default=18892)
    parser.add_argument('--exe',type=Path)
    parser.add_argument('--stage-package',action='store_true',help='Hardlink immutable package into the isolated root for GUI acceptance')
    args=parser.parse_args()
    with socket.socket() as probe:
        assert probe.connect_ex(('127.0.0.1',args.port))!=0,'port already in use; nothing stopped'
    root=ROOT/'backend/artifacts'/('navigation-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    clone(args.source.resolve(),root,args.port)
    if args.stage_package:
        assert args.exe and args.exe.is_file(),'--stage-package requires a built executable'
        bundle=args.exe.resolve().parent
        sys.path.insert(0,str(ROOT/'backend/src'))
        from jev_workspace.releases.store import immutable
        for row in json.loads((bundle/'SHA256SUMS.json').read_text(encoding='utf-8-sig')):
            if immutable(row['path']):
                target=root/row['path'];target.parent.mkdir(parents=True,exist_ok=True)
                assert not target.exists(),'Never overwrite isolated runtime files'
                os.link(bundle/row['path'],target)
        (root/'BUILD-IDENTITY.json').write_bytes((bundle/'BUILD-IDENTITY.json').read_bytes())
        args.exe=runtime_executable(root)
    env={k:v for k,v in os.environ.items() if not k.startswith(('JEV_','NX_','DINGTALK_','PYTHONPATH','PYTHONHOME'))}
    env.update(PYTHONPATH=str(ROOT/'backend/src'),PYTHONIOENCODING='utf-8')
    command=[str(args.exe)] if args.exe else [sys.executable,'-m','jev_workspace']
    command+=['--root',str(root),'--host','127.0.0.1','--port',str(args.port),'--frontend',str(args.exe.parent/'frontend' if args.exe else ROOT/'frontend/dist')]
    with (root/'server.log').open('wb') as log:
        proc=subprocess.Popen(command,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
    report={'root':str(root),'source':str(args.source.resolve()),'pid':proc.pid,'port':args.port,'real_business_dispatch_performed':False,'executable':str(args.exe) if args.exe else sys.executable}
    (ROOT/'backend/artifacts/navigation-qa-path.txt').write_text(str(root),encoding='utf-8')
    with httpx.Client(base_url=f'http://127.0.0.1:{args.port}',trust_env=False,timeout=60) as client:
        for _ in range(100):
            assert proc.poll() is None,'isolated server exited'
            try:
                response=client.get('/v1/workspace/session')
                if response.status_code==200:break
            except httpx.TransportError:pass
            time.sleep(.25)
        else:raise RuntimeError('startup timeout')
        assert response.json()['authenticated']
        tasks=client.get('/v1/integration/tasks');tasks.raise_for_status()
        (root/'tasks-before.json').write_text(json.dumps(tasks.json(),ensure_ascii=False,indent=2),encoding='utf-8')
        report['tasks']=len(tasks.json().get('items',[]))
    (root/'runtime.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
