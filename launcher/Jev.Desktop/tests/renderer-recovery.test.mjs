import test from 'node:test';
import assert from 'node:assert/strict';
import {RendererRecovery} from '../src/renderer-recovery.mjs';
function fixture(choice='wait'){
 const actions=[],errors=[];let busy=false;
 const recovery=new RendererRecovery({prompt:async reason=>{actions.push(['prompt',reason]);return choice;},
  assertIdle:()=>{if(busy)throw Error('write outcome pending');},reload:async()=>actions.push(['reload']),
  exit:async()=>{actions.push(['exit']);return {exited:true};},onError:async error=>errors.push(error.message)});
 return {recovery,actions,errors,setBusy:()=>{busy=true;}};
}
test('renderer failure defers without stopping or restarting the business service',async()=>{
 const f=fixture();assert.deepEqual(await f.recovery.failed('crashed'),{deferred:true});assert.deepEqual(f.actions,[['prompt','crashed']]);
});
test('reload is explicit and does not replay a host action',async()=>{
 const f=fixture('reload');assert.deepEqual(await f.recovery.failed('unresponsive'),{reloaded:true});assert.deepEqual(f.actions,[['prompt','unresponsive'],['reload']]);
});
test('pending host write refuses reload and retains shell with visible error',async()=>{
 const f=fixture('reload');f.setBusy();assert.deepEqual(await f.recovery.failed('crashed'),{retained:true});assert.equal(f.errors[0],'write outcome pending');assert.equal(f.actions.length,1);
});
test('failure exit uses the same confirmed-stop lifecycle instead of unconditional quit',async()=>{
 const f=fixture('exit');assert.deepEqual(await f.recovery.failed('crashed'),{exited:true});assert.deepEqual(f.actions,[['prompt','crashed'],['exit']]);
});
test('late recovery dialog cannot overwrite an already recovered page',async()=>{
 const f=fixture('reload');let answer;f.recovery.prompt=()=>new Promise(resolve=>answer=resolve);
 const result=f.recovery.failed('unresponsive');f.recovery.recovered();answer('reload');assert.deepEqual(await result,{recovered:true});assert.deepEqual(f.actions,[]);
});
test('repeated renderer events share one recovery dialog; later failures can reopen',async()=>{
 const f=fixture();let answer,count=0;f.recovery.prompt=()=>{count++;return new Promise(resolve=>answer=resolve);};
 const first=f.recovery.failed('crashed'),second=f.recovery.failed('unresponsive');assert.equal(first,second);assert.equal(count,1);answer('wait');await first;
 const next=f.recovery.failed('crashed');assert.equal(count,2);answer('wait');await next;
});
test('stop or reload failure never claims exit and remains recoverable',async()=>{
 for(const action of ['exit','reload']){const f=fixture(action);f.recovery[action]=async()=>{throw Error('not confirmed');};assert.deepEqual(await f.recovery.failed('crashed'),{retained:true});assert.deepEqual(f.errors,['not confirmed']);}
});
