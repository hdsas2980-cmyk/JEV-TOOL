import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,writeFile,access} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {spawn} from 'node:child_process';
import {DesktopReadSession} from '../src/read-session.mjs';

test('Python stdio interoperability: isolated installation, repeated reads and no service startup',async()=>{
 const repo=fileURLToPath(new URL('../../..',import.meta.url));
 const executable=join(repo,'backend','.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
 const root=await mkdtemp(join(tmpdir(),'jev-desktop-read-'));
 await writeFile(join(root,'jev.env'),'JEV_STORAGE_ENGINE=sqlite\nJEV_STORAGE_TARGET=sqlite\nJEV_DEPLOYMENT_PROFILE=development\n','utf8');
 const prefixArgs=['-X','utf8','-c',`import sys;sys.path.insert(0,${JSON.stringify(join(repo,'backend','src'))});from jev_workspace.cli import main;main()`];
 const children=[];const session=new DesktopReadSession({executable:resolve(executable),root,prefixArgs,
  spawnProcess:(...args)=>{const child=spawn(...args);children.push(child);return child;},timeoutMs:20000});
 const timings=[];
 try{
  for(let i=0;i<6;i++){
   const began=performance.now();const settings=await session.read('settings');const data=await session.read('data-status');
   timings.push(Math.round((performance.now()-began)*10)/10);
   assert.equal(settings.config_file,join(root,'jev.env'));assert.equal(data.engine,'sqlite');assert.ok(Array.isArray(settings.items));
  }
  assert.equal(children.length,1);
  await assert.rejects(access(join(root,'.jev-service.json')));
  console.log('READ_SESSION_OBSERVATIONS '+JSON.stringify({installation:'isolated-empty',pairs:6,helpers:children.length,pair_ms:timings,real_gui:false}));
 }finally{
  const closed=children.map(child=>new Promise(resolve=>{if(child.exitCode!==null||child.signalCode!==null)resolve();else child.once('exit',resolve);}));
  session.close();await Promise.all(closed);
 }
});
