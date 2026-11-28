"""Read-only same-scope final audit. Unique inode bytes are NOT allocated-cluster measurement."""
import hashlib,importlib.util,json,os,sqlite3,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend/src'))
from jev_workspace.releases.store import ReleaseStore,digest
OUT=ROOT/'artifacts/gateway-g5-launcher-20261125'
before=json.loads((OUT/'storage-before.json').read_text(encoding='utf-8-sig'))
mutable=json.loads((OUT/'legacy-mutable-before.json').read_text(encoding='utf-8-sig'))
changed=[p for p,h in mutable.items() if not Path(p).is_file() or digest(Path(p))!=h]
assert not changed,changed
files=[];dirs=[]
for row in before['rows']:
 folder=ROOT/'backend/dist'/row['release'];assert folder.is_dir();dirs.append(row['release'])
 files.extend(p for p in (folder/'jev-workspace').rglob('*') if p.is_file())
identities={};logical=0
for p in files:
 s=p.stat();identities[(s.st_dev,s.st_ino)]=s.st_size;logical+=s.st_size
store=ReleaseStore(ROOT/'backend/release-store');inventory=store.inventory();verified=[]
for version in inventory['versions']:verified.append(store.verify(version['release_id']))
final='release-20261125-171947';manifest=store.manifest(final)
spec=importlib.util.spec_from_file_location('release_identity',ROOT/'backend/packaging/release_identity.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
source=module.source_state(ROOT);assert source['source_hash']==manifest['source']['source_hash']
launcher=ROOT/'launcher/dist/Jev.Launcher';settings=json.loads((launcher/'launcher.settings.json').read_text(encoding='utf-8-sig'))
assert final in settings['controller'];assert digest(Path(settings['controller']))==settings['controller_sha256'];assert digest(Path(settings['controller_manifest']))==settings['controller_manifest_sha256']
prepare=json.loads((OUT/'actual-exe-prepare.json').read_text())['checks'][1];data=store.root/'profiles/gateway-qa/data'
assert digest(data/'g5-preservation.sqlite3')==prepare['preservation_sha256'];assert digest(data/'jev.env')==prepare['env_sha256']
backups=[]
for folder in (store.root/'backups/gateway-qa').iterdir():
 if (folder/'g5-preservation.sqlite3').exists():
  with sqlite3.connect((folder/'g5-preservation.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
   assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
   assert db.execute('SELECT value FROM evidence').fetchall()==[('preserve across code switches',)]
  backups.append({'snapshot':folder.name,'logical_data_equal':True,'sqlite_backup_hash':digest(folder/'g5-preservation.sqlite3')})
report={'at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'scope':'same original 30 bundle trees; unique (device,inode) file-size sum, not allocated clusters or free-space delta','original_directories_retained':len(dirs),'old_nonshared_files_verified':len(mutable),'old_nonshared_changed':changed,'original_files_now':len(files),'original_logical_bytes_now':logical,'original_unique_inode_bytes_before':before['unique_inode_bytes'],'original_unique_inode_bytes_now':sum(identities.values()),'same_scope_unique_byte_saving':before['unique_inode_bytes']-sum(identities.values()),'store_storage':inventory['storage'],'registered_versions_verified':len(verified),'final_release':final,'content_hash':manifest['content_hash'],'source_hash_verified':source['source_hash'],'source_files_pinned':len(source['files']),'launcher_bytes':sum(p.stat().st_size for p in launcher.rglob('*') if p.is_file()),'launcher_files':len(list(launcher.rglob('*'))),'new_build_scratch_removed':not (ROOT/'backend/build'/final).exists(),'preservation_marker_and_env_unchanged':True,'switch_snapshots_verified':backups}
assert report['same_scope_unique_byte_saving']>=before['potential_immutable_saving_bytes']*.8
(OUT/'storage-final.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False))
