import test from 'node:test';
import assert from 'node:assert/strict';
import {saveHostSettings,displayError} from '../ui/settings-save.js';
function fixture({status={status:'running',pid:42},stop={status:'stopped',pid:null},start={status:'running',pid:43},answer=true,fail}={}){
 const calls=[];let committed=false;
 const api={refresh:async()=>calls.push('refresh'),status:async()=>{calls.push('status');return status;},stop:async()=>{calls.push('stop');if(fail==='stop')throw Error('拒绝停止其他进程');return stop;},saveSettings:async payload=>{calls.push('save');if(fail==='save')throw Error('配置已变化');if(fail==='blocked')return {blocked:true,message:'数据库身份不一致'};return {revision:'new',payload};},start:async()=>{calls.push('start');if(fail==='start')throw Error('端口被占用');return start;}};
 return {calls,get committed(){return committed;},run:(values={JEV_HOST:'0.0.0.0'})=>saveHostSettings({api,payload:{expected_revision:'old',values},confirm:async()=>{calls.push('confirm');return answer;},onSaved:()=>{committed=true;calls.push('committed');}})};
}
test('running LAN change requires confirmation and confirmed stop, saves then starts',async()=>{const f=fixture();assert.equal((await f.run()).saved,true);assert.deepEqual(f.calls,['refresh','status','confirm','stop','save','committed','start']);});
test('cancel retains edit without stop or write',async()=>{const f=fixture({answer:false});assert.deepEqual(await f.run(),{cancelled:true});assert.deepEqual(f.calls,['refresh','status','confirm']);});
test('stopped network change does not start a previously stopped service',async()=>{const f=fixture({status:{status:'stopped',pid:null}});await f.run({JEV_PORT:'8767'});assert.deepEqual(f.calls,['refresh','status','save','committed']);});
test('deployment profile change requires restart even without host or port change',async()=>{const f=fixture();await f.run({JEV_DEPLOYMENT_PROFILE:'development'});assert.deepEqual(f.calls,['refresh','status','confirm','stop','save','committed','start']);});
test('non-network settings do not interrupt service or demand confirmation',async()=>{const f=fixture();await f.run({JEV_JWT_TTL_SECONDS:'900'});assert.deepEqual(f.calls,['save','committed']);});
for(const status of [{status:'starting',pid:42},{status:'drifted',pid:42},{status:'unmanaged',pid:null},{status:'stopped',pid:42}])test('unknown/conflicting state blocks network write '+JSON.stringify(status),async()=>{const f=fixture({status});await assert.rejects(f.run(),/状态异常/);assert.deepEqual(f.calls,['refresh','status']);});
for(const stop of [{status:'stopping',pid:42},{status:'stopped',pid:42},{status:'unknown',pid:null}])test('unconfirmed stop never saves or starts '+JSON.stringify(stop),async()=>{const f=fixture({stop});await assert.rejects(f.run(),/未确认停止/);assert.equal(f.calls.includes('save'),false);assert.equal(f.committed,false);});
test('stop error does not save or start',async()=>{const f=fixture({fail:'stop'});await assert.rejects(f.run(),/拒绝停止/);assert.equal(f.calls.includes('save'),false);});
test('save failure preserves unsaved input and does not auto restart',async()=>{const f=fixture({fail:'save'});await assert.rejects(f.run(),/服务已停止，但设置未保存/);assert.equal(f.committed,false);assert.equal(f.calls.includes('start'),false);});
test('start failure acknowledges saved revision, not unsaved changes',async()=>{const f=fixture({fail:'start'});await assert.rejects(f.run(),/设置已保存，但服务未确认启动/);assert.equal(f.committed,true);});
test('start still initializing is not a successful restart',async()=>{const f=fixture({start:{status:'starting',pid:43}});await assert.rejects(f.run(),/未确认启动/);assert.equal(f.committed,true);});
test('Electron IPC prefix is removed from user-visible message',()=>{assert.equal(displayError(Error("Error invoking remote method 'jev:saveSettings': Error: 请先停止服务")),'请先停止服务');});
for(const accepted of [true,false])test(`copied settings prompt before one atomic save, confirmed=${accepted}`,async()=>{
 const calls=[];const settings={needs_review:true,config_file:'data/jev.env',items:[{key:'JEV_HOST',value:'0.0.0.0'},{key:'JEV_PORT',value:'8766'},{key:'JEV_DEPLOYMENT_PROFILE',value:'production'}]};
 const payload={expected_revision:'copy',values:{JEV_PORT:'8888',JEV_STORAGE_PASSWORD:'never-display'}};
 const api={saveSettings:async edit=>{calls.push('save');assert.deepEqual(edit,{...payload,accept_external:true});return {revision:'new'};}};
 const result=await saveHostSettings({api,payload,settings,confirm:async(_,text)=>{calls.push('confirm');assert.match(text,/生产.*0\.0\.0\.0:8888/);assert.doesNotMatch(text,/never-display/);return accepted;}});
 assert.deepEqual(calls,accepted?['confirm','save']:['confirm']);assert.ok(accepted?result.saved:result.cancelled);
});
test('blocked connection change does not commit or restart',async()=>{
 const f=fixture({fail:'blocked'});
 await assert.rejects(f.run({JEV_STORAGE_HOST:'other'}),/数据库身份不一致/);
 assert.equal(f.committed,false);assert.deepEqual(f.calls,['save']);
});
