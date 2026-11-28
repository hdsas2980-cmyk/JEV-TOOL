import {runInNewContext} from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {recoveryMode, releasePayload, renderCommandReview} from '../src/command-recovery-model.js';

const review = {task_id:'task-1', command_id:'kdx-123', source_record_id:'5400', review_token:'a'.repeat(64),
  can_release_verified:true, can_release_manual:false, released:false, mapping_version:'13', status:'saved',
  document_type:'material_group', form_id:'BD_MATERIAL', kingdee_fid:'1066662', kingdee_bill_no:'1',
  target:{account_id:'original-account', base_url:'http://target.invalid/K3Cloud'}, kingdee_document_exists:false,
  query_status:'not_found', query_label:'原目标已不存在', claim_count:2, request_key_count:1, reason:'可以解除'};

test('verified release requires reason and explicit unchecked acknowledgement',()=>{
  assert.equal(recoveryMode(review),'verified_absent');
  assert.throws(()=>releasePayload(review,{reason:'已删除原目标'}),/确认/);
  assert.throws(()=>releasePayload(review,{reason:' ',confirmedAbsent:true}),/处理原因/);
  assert.deepEqual(releasePayload(review,{reason:' 已删除原目标 ',confirmedAbsent:true}),{
    review_token:review.review_token,mode:'verified_absent',reason:'已删除原目标',confirmation_command_id:'kdx-123',confirmed_absent:true});
  const html=renderCommandReview(review);
  assert.match(html,/原账套/); assert.match(html,/原命令ID/); assert.match(html,/1066662/);
  assert.match(html,/不自动重投/); assert.doesNotMatch(html,/<input[^>]* checked/);
});

test('manual release needs typed exact command id and is not verified',()=>{
  const unknown={...review,can_release_verified:false,can_release_manual:true,kingdee_document_exists:null};
  assert.throws(()=>releasePayload(unknown,{reason:'已人工核实不存在',confirmedAbsent:true,commandId:'wrong'}),/命令ID/);
  assert.equal(releasePayload(unknown,{reason:'已人工核实不存在',confirmedAbsent:true,commandId:'kdx-123'}).mode,'manual');
  const html=renderCommandReview(unknown); assert.match(html,/系统尚未证明/);assert.match(html,/recovery-command/);
});

test('existing, busy and retired commands cannot be released',()=>{
  for(const value of [{...review,released:true},{...review,can_release_verified:false}]){
    assert.equal(recoveryMode(value),null);assert.throws(()=>releasePayload(value),/不能解除/);
    assert.doesNotMatch(renderCommandReview(value),/name="recovery-confirm"/);
  }
});

test('all command metadata and audit reasons are escaped',()=>{
  const html=renderCommandReview({...review,reason:'<script>bad</script>',target:{account_id:'<img onerror=bad>'},
    release:{reason:'<svg onload=bad>',mode:'manual',evidence_id:'ev-1'}});
  assert.doesNotMatch(html,/<script|<svg|<img/);assert.match(html,/&lt;script&gt;/);assert.match(html,/非系统验证/);
});

test('record actions select exact command, not latest source record',()=>{
  const main=readFileSync(new URL('../src/main.js',import.meta.url),'utf8');
  assert.match(main,/data-command-review="' \+ escapeHtml\(item.command_id/);
  assert.match(main,/openCommandRecovery\(state.executionTask, commandReview.dataset.commandReview/);
  const dialog=readFileSync(new URL('../src/command-recovery.js',import.meta.url),'utf8');
  assert.match(dialog,/review = null;/);assert.match(dialog,/重新核查金蝶/);
  assert.doesNotMatch(dialog,/external-executions|triggerTask|\.dispatch\(/);
});

function dialogHarness({pendingQuery=false}={}){
  const nodes={body:{innerHTML:''},feedback:{textContent:''},submit:{hidden:false,textContent:''},reason:{value:'导航回归，仅测试虚拟接口'},confirm:{checked:true},command:{value:'kdx-123'}};
  const buttons=['close','refresh','release'].map(action=>({dataset:{recoveryAction:action},disabled:false}));
  const listeners={};let queryResolve,releaseResolve;const calls=[];
  const dialog={isConnected:false,open:false,innerHTML:'',className:'',setAttribute(){},
    querySelector(selector){return selector.includes('body')?nodes.body:selector.includes('feedback')?nodes.feedback:selector.includes('recovery-reason')?nodes.reason:selector.includes('recovery-confirm')?nodes.confirm:selector.includes('recovery-command')?nodes.command:nodes.submit;},
    querySelectorAll(){return buttons;},addEventListener(name,fn){listeners[name]=fn;},showModal(){this.open=true;},close(){this.open=false;listeners.close?.();},remove(){this.isConnected=false;}};
  const context={document:{createElement:()=>dialog,body:{append:d=>{d.isConnected=true;}}},AbortController,icon:()=>'',makeDialogWindow(){},notify(){},recoveryMode:()=> 'verified',releasePayload:()=>({reason:'test'}),renderCommandReview:()=> 'review-result',api:{integration:{
    reviewCommand(_task,_command,options){calls.push(['query',options]);return pendingQuery?new Promise(resolve=>{queryResolve=resolve;}):Promise.resolve({can_release_verified:true});},
    releaseCommand(){calls.push(['release']);return new Promise(resolve=>{releaseResolve=resolve;});}
  }}};
  const source=readFileSync(new URL('../src/command-recovery.js',import.meta.url),'utf8').replace(/^import .*;\r?\n/gm,'').replace('export function openCommandRecovery','function openCommandRecovery');
  runInNewContext(source,context);context.openCommandRecovery('task','command');
  return {dialog,nodes,buttons,calls,click:action=>listeners.click({target:{closest:()=>({dataset:{recoveryAction:action}})}}),resolveQuery:()=>queryResolve?.({can_release_verified:true}),resolveRelease:()=>releaseResolve?.({})};
}
test('closing an in-flight read aborts it and ignores its late result',async()=>{
  const h=dialogHarness({pendingQuery:true});assert.equal(h.buttons[0].disabled,false);h.click('close');assert.equal(h.dialog.open,false);assert.equal(h.calls[0][1].signal.aborted,true);h.resolveQuery();await new Promise(resolve=>setImmediate(resolve));assert.equal(h.nodes.body.innerHTML,'');assert.equal(h.calls.length,1);
});
test('a submitted release cannot be visually canceled, but closes after completion',async()=>{
  const h=dialogHarness();await new Promise(resolve=>setImmediate(resolve));h.click('release');assert.equal(h.buttons[0].disabled,true);h.click('close');assert.equal(h.dialog.open,true);assert.equal(h.calls.filter(x=>x[0]==='release').length,1);h.resolveRelease();await new Promise(resolve=>setImmediate(resolve));h.click('close');assert.equal(h.dialog.open,false);
});
