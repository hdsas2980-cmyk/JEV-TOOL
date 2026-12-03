import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,writeFile,readFile,access} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {spawn} from 'node:child_process';
import {DesktopReadSession} from '../src/read-session.mjs';
import {DesktopCommands} from '../src/commands.mjs';
import {NavigationCache} from '../src/navigation-cache.mjs';

test('real Python host settings save uses revision protection and refreshes navigation without Runtime',async()=>{
 const repo=fileURLToPath(new URL('../../..',import.meta.url));
 const executable=join(repo,'backend','.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
 const root=await mkdtemp(join(tmpdir(),'jev-desktop-write-'));
 const config=join(root,'jev.env');
 await writeFile(config,'JEV_CONFIG_VERSION=2\nJEV_HOST=127.0.0.1\nJEV_PORT=18776\nJEV_DEPLOYMENT_PROFILE=development\nJEV_STORAGE_ENGINE=sqlite\n','utf8');
 const prefixArgs=['-X','utf8','-c',`import sys;sys.path.insert(0,${JSON.stringify(join(repo,'backend','src'))});from jev_workspace.cli import main;main()`];
 const children=[];
 const session=new DesktopReadSession({executable,root,prefixArgs,spawnProcess:(...args)=>{const child=spawn(...args);children.push(child);return child;}});
 const cache=new NavigationCache(action=>session.read(action));
 const commands=new DesktopCommands({executable,root,prefixArgs,onSettled:()=>cache.invalidate()});
 try{
  const first=await cache.load('settings');
  assert.ok(!first.items.some(item=>item.key.startsWith('JEV_COLLECTION_')));
  const saved=await commands.execute('save-settings',{expected_revision:first.revision,values:{JEV_PORT:'18777'}});
  assert.notEqual(saved.revision,first.revision);assert.equal(saved.restart_required,true);
  const current=await cache.load('settings');assert.equal(current.revision,saved.revision);
  assert.equal(current.items.find(item=>item.key==='JEV_PORT').value,'18777');
  const before=await readFile(config);
  await assert.rejects(commands.execute('save-settings',{expected_revision:first.revision,values:{JEV_PORT:'18778'}}));
  assert.deepEqual(await readFile(config),before);assert.equal(commands.busy,false);
  await assert.rejects(access(join(root,'.jev-service.json')));await assert.rejects(access(join(root,'JEV_SC.db')));
 }finally{
  const closed=children.map(child=>new Promise(resolve=>{if(child.exitCode!==null||child.signalCode!==null)resolve();else child.once('exit',resolve);}));
  session.close();await Promise.all(closed);
 }
});
