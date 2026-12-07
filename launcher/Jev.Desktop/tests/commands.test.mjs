import test from 'node:test';
import assert from 'node:assert/strict';
import {EventEmitter} from 'node:events';
import {resolve} from 'node:path';
import {DesktopCommands} from '../src/commands.mjs';
import {NavigationCache,NavigationEpoch} from '../src/navigation-cache.mjs';
function fixture(options={}){
 const calls=[];let child;
 const commands=new DesktopCommands({executable:resolve('jev-runtime.exe'),root:resolve('.'),spawnProcess:(...args)=>{
  calls.push(args);child=new EventEmitter();child.stdout=new EventEmitter();child.stderr=new EventEmitter();child.stdin=new EventEmitter();
  child.stdin.end=text=>child.input=text;child.kill=()=>{throw new Error('Never kill a write helper');};return child;
 },...options});
 return {commands,calls,get child(){return child;},reply(value){child.stdout.emit('data',Buffer.from(JSON.stringify(value)));child.emit('close',value.ok?0:1);}};
}
test('fixed controller and stdin payload never use shell or put secrets on command line',async()=>{
 const f=fixture();const p=f.commands.execute('save-settings',{values:{password:'SyntheticSecret'}});
 assert.equal(f.commands.busy,true);assert.throws(()=>f.commands.assertCanExit());
 assert.equal(f.calls[0][2].shell,false);assert.equal(f.calls[0][2].windowsHide,true);
 assert.ok(!JSON.stringify(f.calls).includes('SyntheticSecret'));assert.match(f.child.input,/SyntheticSecret/);
 f.reply({ok:true,result:{revision:1}});assert.deepEqual(await p,{revision:1});assert.equal(f.commands.busy,false);f.commands.assertCanExit();
});
test('concurrent writes are rejected and errors never echo raw backend details',async()=>{
 const f=fixture();const p=f.commands.execute('start');await assert.rejects(f.commands.execute('stop'));
 f.reply({ok:false,error:'SyntheticSecret'});await assert.rejects(p,error=>!error.message.includes('SyntheticSecret'));
});
test('timeout keeps operation slot and exit protection until real child closes',async()=>{
 const f=fixture({timeoutMs:10});const p=f.commands.execute('data-backup');
 await assert.rejects(p,/尚未确认/);assert.equal(f.commands.busy,true);assert.throws(()=>f.commands.assertCanExit());
 await assert.rejects(f.commands.execute('data-backup'));assert.equal(f.calls.length,1);
 f.reply({ok:true,result:{id:'backup'}});assert.equal(f.commands.busy,false);
});
test('invalid methods and payloads never spawn a child',async()=>{
 const f=fixture();for(const action of ['collection-test','eval','spawn','__proto__'])await assert.rejects(f.commands.execute(action,{}));
 await assert.rejects(f.commands.execute('start',{root:'elsewhere'}));await assert.rejects(f.commands.execute('save-settings',[]));
 await assert.rejects(f.commands.execute('save-settings',{x:'a'.repeat(65536)}));assert.equal(f.calls.length,0);
});
test('oversize output fails closed without killing an active write',async()=>{
 const f=fixture();const p=f.commands.execute('stop');f.child.stdout.emit('data',Buffer.alloc(2*1024*1024+1));
 await assert.rejects(p,/尚未确认/);assert.equal(f.commands.busy,true);f.child.emit('close',0);assert.equal(f.commands.busy,false);
});
test('cache coalesces reads, preserves callers copy, expires and invalidates after writes',async()=>{
 let count=0,time=0;const cache=new NavigationCache(async()=>({n:++count}),{clock:()=>time,ttlMs:100});
 const [a,b]=await Promise.all([cache.load('settings'),cache.load('settings')]);assert.equal(count,1);a.n=99;assert.equal(b.n,1);
 assert.equal((await cache.load('settings')).n,1);time=101;assert.equal((await cache.load('settings')).n,2);
 cache.invalidate();assert.equal((await cache.load('settings')).n,3);await assert.rejects(cache.load('auth-reset'));
});
test('stale reads after invalidation cannot overwrite fresh cache',async()=>{
 let old;let n=0;const cache=new NavigationCache(()=>++n===1?new Promise(r=>old=r):Promise.resolve({n}));
 const first=cache.load('settings');await Promise.resolve();cache.invalidate();assert.equal((await cache.load('settings')).n,2);
 old({n:1});await first;assert.equal((await cache.load('settings')).n,2);
});
test('rapid navigation never displays completion from a previous page',()=>{
 const epoch=new NavigationEpoch();const old=epoch.enter(),current=epoch.enter();assert.equal(old(),false);assert.equal(current(),true);
 epoch.cancel();assert.equal(current(),false);
});

test('allowlisted stop-required error is actionable without exposing raw details',async()=>{
 const f=fixture();const work=f.commands.execute('save-settings',{values:{JEV_HOST:'0.0.0.0'}});
 f.reply({ok:false,error_code:'service_must_stop',error:'SyntheticSecret'});
 await assert.rejects(work,error=>error.message.includes('必须先停止服务')&&!error.message.includes('SyntheticSecret'));

});
