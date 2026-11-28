"""Normal stop/restart/persistence verification for an already-running isolated package."""
import argparse,hashlib,json,os,socket,sqlite3,subprocess,time
from pathlib import Path
import httpx
from runtime_layout import runtime_executable
ROOT=Path(__file__).resolve().parents[1]

def rows(root):
    with sqlite3.connect((root/'sqlite.db').as_uri()+'?mode=ro',uri=True) as db:
        return db.execute("SELECT name,value_json FROM kingdee_settings WHERE name LIKE 'integration-config:%' ORDER BY name").fetchall()

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    root=args.root.resolve();assert root.is_relative_to(ROOT/'backend/artifacts') and root.name.startswith('navigation-')
    runtime=json.loads((root/'runtime.json').read_text('utf-8'));port=runtime['port'];assert port!=8766
    exe=runtime_executable(root);env={k:v for k,v in os.environ.items() if not k.startswith(('JEV_','NX_','DINGTALK_','PYTHON'))}
    env_before=hashlib.sha256((root/'jev.env').read_bytes()).hexdigest();tasks=rows(root)
    assert tasks==rows(Path(runtime['source'])),'Task configuration differs before restart'
    def control(action):
        p=subprocess.run([str(exe),'--root',str(root),'--desktop-control',action],env=env,capture_output=True,text=True,encoding='utf-8',timeout=60,creationflags=subprocess.CREATE_NO_WINDOW)
        value=json.loads(p.stdout);assert p.returncode==0 and value['ok'],value
        assert Path(value['result']['data_root'])==root and value['result']['profile']['port']==port
        return value['result']
    def port_open():
        with socket.socket() as s:return s.connect_ex(('127.0.0.1',port))==0
    report={'root':str(root),'port':port,'real_business_writes':False}
    before=control('status');assert before['status']=='running';report['pid_before']=before['pid'];report['runtime_internal_path']=str(exe)
    report['stop']=control('stop')['status'];assert report['stop']=='stopped' and not port_open()
    try:
        restarted=control('start');assert restarted['status']=='running' and port_open();report['pid_after']=restarted['pid']
        with httpx.Client(base_url=f'http://127.0.0.1:{port}',trust_env=False,timeout=30) as client:
            assert client.get('/v1/workspace/session').json()['authenticated']
            task_result=client.get('/v1/integration/tasks');task_result.raise_for_status()
            assert len(task_result.json()['items'])==len(tasks)
            response=client.get('/');response.raise_for_status();assert '/assets/index-' in response.text
        report.update(task_configurations_preserved=rows(root)==tasks,frontend_available_after_restart=True,env_unchanged=env_before==hashlib.sha256((root/'jev.env').read_bytes()).hexdigest(),tasks=len(tasks))
        assert report['task_configurations_preserved'] and report['env_unchanged']
    finally:
        final=control('stop');report['final_status']=final['status'];report['port_closed']=not port_open()
        assert report['final_status']=='stopped' and report['port_closed']
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
