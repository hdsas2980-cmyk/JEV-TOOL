// Explicit real-Runtime test. Uses the real global lease; never bypasses another installation.
import assert from 'node:assert/strict';
import {mkdtemp,writeFile,rm,readFile,mkdir} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,dirname,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {spawn} from 'node:child_process';
import {createServer} from 'node:net';
import {DesktopHostSession} from '../src/host-session.mjs';
import {DesktopReadSession} from '../src/read-session.mjs';
const repo=fileURLToPath(new URL('../../..',import.meta.url));
const report=resolve(process.argv[2]);
const root=await mkdtemp(join(tmpdir(),'jev-desktop-owned-runtime-'));
const executable=join(repo,'backend','.venv','Scripts','python.exe');
const prefixArgs=['-X','utf8','-c',`import sys;sys.path.insert(0,${JSON.stringify(join(repo,'backend','src'))});from jev_workspace.cli import main;main()`];
const children=[],checks=[];let host,reader;
const pickPort=()=>new Promise((yes,no)=>{const probe=createServer();probe.on('error',no);probe.listen(0,'127.0.0.1',()=>{const port=probe.address().port;probe.close(()=>yes(port));});});
const closed=child=>child.exitCode!==null||child.signalCode!==null?Promise.resolve():new Promise(r=>child.once('close',r));
const spawnProcess=(...args)=>{const child=spawn(...args);children.push(child);return child;};
let failure;
try{
 const port=await pickPort();await writeFile(join(root,'jev.env'),`JEV_CONFIG_VERSION=2\nJEV_HOST=127.0.0.1\nJEV_PORT=${port}\nJEV_DEPLOYMENT_PROFILE=development\nJEV_STORAGE_ENGINE=sqlite\nJEV_STORAGE_TARGET=sqlite\nJEV_OCR_WARMUP=false\nJEV_BACKUP_ENABLED=false\n`);
 host=new DesktopHostSession({executable,root,prefixArgs,spawnProcess});await host.ready;
 reader=new DesktopReadSession({executable,root,prefixArgs,spawnProcess});
 const second=new DesktopHostSession({executable,root,prefixArgs,spawnProcess});await assert.rejects(second.ready);checks.push('second desktop rejected by real machine lease');
 const before=await reader.read('status');assert.equal(before.status,'stopped');
 const start=await host.execute('start');assert.equal(start.status,'running');assert.ok(start.pid>0);assert.equal(new URL(start.url).port,String(port));checks.push('owned Runtime reaches healthy running state');
 await assert.rejects(host.finish());checks.push('close refused while Runtime is live');
 const stopped=await host.execute('stop');assert.equal(stopped.status,'stopped');assert.equal(stopped.pid,null);checks.push('normal stop confirms owned Runtime exited');
 const settings=await reader.read('settings'),nextPort=await pickPort();
 await host.execute('save-settings',{expected_revision:settings.revision,values:{JEV_PORT:String(nextPort)}});
 const secondStart=await host.execute('start');assert.equal(secondStart.status,'running');assert.equal(new URL(secondStart.url).port,String(nextPort));checks.push('restart reloads newly saved host configuration without inherited env drift');
 assert.equal((await host.execute('stop')).status,'stopped');
 await host.finish();reader.close();await Promise.all(children.map(closed));checks.push('normal exit leaves no owned helper or Runtime');
 const ownedIndex=children.length;
 host=new DesktopHostSession({executable,root,prefixArgs,spawnProcess});await host.ready;
 reader=new DesktopReadSession({executable,root,prefixArgs,spawnProcess});
 assert.equal((await host.execute('start')).status,'running');
 children[ownedIndex].stdin.end();await closed(children[ownedIndex]);
 let afterFailure;const deadline=Date.now()+15000;
 do{afterFailure=await reader.read('status');if(afterFailure.status==='stopped')break;await new Promise(r=>setTimeout(r,100));}while(Date.now()<deadline);
 assert.equal(afterFailure.status,'stopped');assert.equal(afterFailure.pid,null);checks.push('broken host pipe closes Job and leaves no orphaned owned Runtime');
 reader.close();await Promise.all(children.map(closed));
 await mkdir(dirname(report),{recursive:true});await writeFile(report,JSON.stringify({passed:checks.length,checks,fixture_only:false,isolated_installation:true,ports:[port,nextPort],remote_business_calls:false},null,2));
}catch(error){failure=error;await mkdir(dirname(report),{recursive:true});await writeFile(report,JSON.stringify({passed:checks.length,checks,failed:error.message},null,2));}
finally{
 // EOF only terminates this host's Job children, never discovers/kills unrelated services.
 for(const child of children)if(child.exitCode===null&&child.signalCode===null)child.stdin.end();
 reader?.close();await Promise.all(children.map(closed));
 if(failure){try{const log=await readFile(join(root,'.logs','service.log'),'utf8');await writeFile(report+'.service.log',log);}catch{}}
 assert.equal(dirname(root),resolve(tmpdir()));await rm(root,{recursive:true,force:true});
}
if(failure)throw failure;
