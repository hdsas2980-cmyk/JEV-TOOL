import test from 'node:test';
import assert from 'node:assert/strict';
import {EventEmitter} from 'node:events';
import {DesktopReadSession,helperEnvironment} from '../src/read-session.mjs';
import {resolve} from 'node:path';
function fixture(options={}){
 const children=[],calls=[];
 const spawnProcess=(...args)=>{
  calls.push(args);const child=new EventEmitter();child.stdout=new EventEmitter();child.stderr=new EventEmitter();child.stdin=new EventEmitter();
  child.requests=[];child.stdin.write=(text,callback)=>{child.requests.push(JSON.parse(text));callback?.();};
  child.exitCode=null;child.killed=false;child.kill=()=>{child.killed=true;};children.push(child);return child;
 };
 const session=new DesktopReadSession({executable:resolve('jev-runtime.exe'),root:resolve('.'),spawnProcess,...options});
 const respond=(child,id,result)=>child.stdout.emit('data',Buffer.from(JSON.stringify({id,ok:true,result})+'\n'));
 return {session,children,calls,respond};
}
test('thirty reads share one owned helper with no terminal or shell',async()=>{
 const f=fixture();
 try{for(let i=0;i<30;i++){const read=f.session.read('settings');f.respond(f.children[0],i+1,{revision:i});assert.deepEqual(await read,{revision:i});}
 assert.equal(f.calls.length,1);const options=f.calls[0][2];assert.equal(options.windowsHide,true);assert.equal(options.shell,false);
 assert.deepEqual(f.calls[0][1].slice(-1),['--desktop-read-session']);}finally{f.session.close();}
});
test('renderer-like arbitrary actions and relative paths are rejected',async()=>{
 const f=fixture();for(const action of ['start','stop','auth-reset','reveal-secret','__proto__'])await assert.rejects(f.session.read(action));
 assert.equal(f.calls.length,0);f.session.close();
 assert.throws(()=>new DesktopReadSession({executable:'relative.exe',root:resolve('.')}));
});
test('environment cannot inherit another JEV instance or Python configuration',()=>{
 assert.deepEqual(helperEnvironment({PATH:'path',JEV_PORT:'bad',NX_URL:'bad',DINGTALK_SECRET:'bad',PYTHONPATH:'bad',pythonhome:'bad'}),{PATH:'path'});
});
test('split UTF8 response and several frames preserve request identity',async()=>{
 const f=fixture();const first=f.session.read('settings'),second=f.session.read('data-status');
 const bytes=Buffer.from('{"id":1,"ok":true,"result":"钉钉"}\n{"id":2,"ok":true,"result":2}\n');
 for(let i=0;i<bytes.length;i++)f.children[0].stdout.emit('data',bytes.subarray(i,i+1));
 assert.equal(await first,'钉钉');assert.equal(await second,2);f.session.close();
});
test('a failed read does not reveal backend error details and session remains usable',async()=>{
 const f=fixture();const first=f.session.read('settings');const rejected=assert.rejects(first,error=>!error.message.includes('SECRET'));
 f.children[0].stdout.emit('data',Buffer.from('{"id":1,"ok":false,"error":"SECRET"}\n'));await rejected;
 const second=f.session.read('settings');f.respond(f.children[0],2,{});await second;assert.equal(f.children.length,1);f.session.close();
});
test('timeout stops only owned helper and next read starts a new helper',async()=>{
 const f=fixture({timeoutMs:15});await assert.rejects(f.session.read('settings'),/超时/);assert.equal(f.children[0].killed,true);
 const next=f.session.read('settings');f.respond(f.children[1],2,{ready:true});await next;assert.equal(f.children.length,2);f.session.close();
});
test('oversized unmatched and malformed output fail closed',async()=>{
 for(const payload of ['not-json\n','{"id":99,"ok":true,"result":{}}\n','x'.repeat(2*1024*1024+1)]){
  const f=fixture();const rejected=assert.rejects(f.session.read('settings'));f.children[0].stdout.emit('data',Buffer.from(payload));await rejected;assert.equal(f.children[0].killed,true);f.session.close();
 }
});
test('close rejects pending requests and no stale child can complete a new one',async()=>{
 const f=fixture();const rejected=assert.rejects(f.session.read('settings'));f.session.close();await rejected;
 assert.equal(f.children[0].killed,true);await assert.rejects(f.session.read('status'));f.respond(f.children[0],1,{late:true});
});
test('queue is bounded and process exits reject callers',async()=>{
 const f=fixture();const reads=Array.from({length:16},()=>assert.rejects(f.session.read('settings')));
 await assert.rejects(f.session.read('settings'),/繁忙/);f.children[0].exitCode=1;f.children[0].emit('exit',1);await Promise.all(reads);f.session.close();
});
