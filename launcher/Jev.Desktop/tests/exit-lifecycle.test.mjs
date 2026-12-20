import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {ExitLifecycle} from '../src/exit-lifecycle.mjs';
const root=resolve('isolated-install');const stopped={root,status:'stopped',pid:null};const running={root,status:'running',pid:123};
function fixture(states,{confirm=async()=>true,busy=false}={}){
 let reads=0;const actions=[];
 const lifecycle=new ExitLifecycle({root,readFresh:async()=>states[Math.min(reads++,states.length-1)],confirm,
  commands:{assertCanExit(){if(busy)throw new Error('write active');},async execute(action){actions.push(action);}}});
 return {lifecycle,actions,get reads(){return reads;}};
}
test('exit stops current owned runtime and rechecks confirmed stop',async()=>{
 const f=fixture([running,running,stopped]);assert.equal(await f.lifecycle.prepare(),true);assert.deepEqual(f.actions,['stop']);assert.equal(f.reads,3);
});
test('stopped and cancelled exits never stop unknown processes',async()=>{
 const f=fixture([stopped]);assert.equal(await f.lifecycle.prepare(),true);assert.deepEqual(f.actions,[]);
 const cancelled=fixture([running],{confirm:async()=>false});assert.equal(await cancelled.lifecycle.prepare(),false);assert.deepEqual(cancelled.actions,[]);
});
test('unconfirmed stopping or unreadable ownership keeps the shell alive',async()=>{
 for(const state of [{root,status:'stopping',pid:123},{root,status:'unknown',pid:123},{root:resolve('other-install'),status:'running',pid:123},{root,status:'stopped',pid:123}]){
  const f=fixture([state]);await assert.rejects(f.lifecycle.prepare());
 }
});
test('a write in progress blocks exit before reading or stopping',async()=>{
 const f=fixture([running],{busy:true});await assert.rejects(f.lifecycle.prepare());assert.equal(f.reads,0);assert.deepEqual(f.actions,[]);
});
test('multiple exit gestures share one confirmation and one stop',async()=>{
 let release,count=0;const f=fixture([running,running,stopped],{confirm:()=>{count++;return new Promise(resolve=>release=resolve);}});
 const first=f.lifecycle.prepare(),second=f.lifecycle.prepare();assert.equal(first,second);await Promise.resolve();release(true);
 assert.equal(await first,true);assert.equal(count,1);assert.deepEqual(f.actions,['stop']);
});
test('state is reread after confirmation rather than trusting cached stopped state',async()=>{
 const f=fixture([stopped,running,stopped]);assert.equal(await f.lifecycle.prepare(),true);assert.deepEqual(f.actions,['stop']);
});
test('only verified untagged installs can exit via graceful stop; drift is still refused',async()=>{
 const local={...running,status:'unbound'};
 const f=fixture([local,local,stopped]);assert.equal(await f.lifecycle.prepare(),true);assert.deepEqual(f.actions,['stop']);
 const other=fixture([{...running,status:'drifted'}]);await assert.rejects(other.lifecycle.prepare());assert.deepEqual(other.actions,[]);
});
