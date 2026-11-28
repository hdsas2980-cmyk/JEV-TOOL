"""Run the isolated gateway UX acceptance candidate, never a production deployment.

Usage: backend/.venv/Scripts/python.exe scripts/gateway_acceptance_runtime.py
Development-only, loopback-only. Seed data is explicitly labelled as verification data.
"""
import os
import argparse
import shutil
from pathlib import Path
import secrets
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend' / 'src'))
for key in list(os.environ):
    if key.startswith(('JEV_', 'DINGTALK_', 'NX_')):
        del os.environ[key]
os.environ['JEV_ADMIN_PASSWORD'] = secrets.token_urlsafe(30)
os.environ['JEV_ATTENDANCE_SCHEDULER_ENABLED'] = 'false'
from jev_workspace.app import create_app
from jev_workspace.config import Settings
import uvicorn

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--port',type=int,default=8879)
parser.add_argument('--scenario',choices=['ready','disabled','corrupt','frontend-fault','editor-fault'],default='ready')
args=parser.parse_args()
runtime = ROOT / 'artifacts' / 'gateway-20261125' / ('runtime' if args.scenario=='ready' else args.scenario)
frontend = ROOT / 'frontend' / 'dist'
if args.scenario in {'frontend-fault','editor-fault'}:
    frontend=runtime/'frontend'
    shutil.copytree(ROOT/'frontend'/'dist',frontend,dirs_exist_ok=True,ignore=shutil.ignore_patterns('workspace-*.js' if args.scenario=='frontend-fault' else 'sql-editor-*.js'))
sandbox = runtime / 'gateway' / 'sandbox'
sandbox.mkdir(parents=True, exist_ok=True)
with sqlite3.connect(sandbox / 'acceptance.db') as db:
    db.executescript('''CREATE TABLE IF NOT EXISTS warehouses (
        code TEXT PRIMARY KEY,name TEXT NOT NULL,organization TEXT NOT NULL,active INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS units(code TEXT PRIMARY KEY,name TEXT NOT NULL,precision INTEGER NOT NULL);
    ''')
    db.executemany('INSERT OR IGNORE INTO warehouses VALUES(?,?,?,?)', [
        ('QA-001','验收 · 原料仓','隔离测试组织',1),('QA-002','验收 · 成品仓','隔离测试组织',1),
        ('QA-003','验收 · 中转仓','隔离测试组织',1),('QA-004','验收 · 停用仓','隔离测试组织',0)])
    db.executemany('INSERT OR IGNORE INTO units VALUES(?,?,?)', [('QA-PC','验收 · 件',0),('QA-KG','验收 · 千克',3)])
if args.scenario=='corrupt':
    (runtime/'gateway'/'gateway.sqlite3').write_bytes(b'intentional isolated acceptance corruption')
app = create_app(Settings(root=runtime, host='127.0.0.1', port=args.port,
    deployment_profile='development', dev_auto_login=True, warmup_ocr=False,
    frontend_dir=frontend, gateway_enabled=args.scenario!='disabled', gateway_allow_writes=args.scenario=='ready'))
uvicorn.run(app, host='127.0.0.1', port=args.port, access_log=False)
