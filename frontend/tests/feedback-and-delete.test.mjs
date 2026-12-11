import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {runInNewContext} from 'node:vm';
import test from 'node:test';
import {activeDialog, notificationHost, feedbackTone} from '../src/feedback-layer.js';
import {api} from '../src/api.js';

const main=await readFile(new URL('../src/main.js',import.meta.url),'utf8');
const component=await readFile(new URL('../src/component-library.js',import.meta.url),'utf8');

test('通知宿主属于活动模态窗，重绘和关闭后恢复同一组通知',()=>{
  let host=null,raised=0,hidden=0,onMutation;
  const parent=()=>({append(value){host=value;value.parentNode=this;value.open=false;}});
  const modal=parent(),body=parent();let dialogs=[modal];
  const doc={body,querySelectorAll:()=>dialogs,
    defaultView:{MutationObserver:class {constructor(callback){onMutation=callback;}observe(){}}},
    createElement:()=>({open:false,setAttribute(){},matches(){return this.open;},showPopover(){this.open=true;raised++;},hidePopover(){this.open=false;hidden++;}})};
  assert.equal(activeDialog(doc),modal);
  const layer=notificationHost(doc);
  assert.equal(layer.parentNode,modal);
  assert.equal(notificationHost(doc),layer);
  assert.equal(raised,2);assert.equal(hidden,1);
  layer.parentNode=null;layer.open=false;onMutation();
  assert.equal(host,layer);assert.equal(layer.parentNode,modal);assert.equal(layer.open,true);
  dialogs=[];onMutation();assert.equal(layer.parentNode,body);
  dialogs=[modal];layer.showPopover=undefined;
  assert.equal(notificationHost(doc),layer);assert.equal(layer.parentNode,modal);
});

test('错误通知不自动消失，通知与确认复用组件库',()=>{
  assert.ok(component.includes('const host = notificationHost()'));
  assert.ok(component.includes('appendTo: host'));
  assert.ok(component.includes('appendTo: layer.element'));
  assert.ok(component.includes('createConfirmationLayer(title)'));
  assert.ok(component.includes('layer.dispose()'));
  assert.ok(component.includes('messageStyles'));
  assert.ok(component.includes('data-feedback-styles'));
  assert.ok(component.includes("tone === 'error' || String(message).length > 160 ? 0"));
  assert.equal(feedbackTone('测试失败',true),'error');
  assert.equal(feedbackTone('检查通过。'),'success');
  assert.equal(feedbackTone('正在测试连接…'),'info');
  assert.equal(feedbackTone('有未保存修改'),'info');
});

test('每个编辑器的操作提示使用统一组件库，输入和重绘不重复弹消息',async()=>{
  for(const file of ['task-editor.js','connection-editor.js','review-dialogs.js']){
    const text=await readFile(new URL('../src/'+file,import.meta.url),'utf8');
    assert.ok(text.includes("from './component-library.js'"),file);
    assert.ok(!text.includes('window.alert(') && !text.includes('window.confirm('));
  }
  const expression=await readFile(new URL('../src/expression-editor.js',import.meta.url),'utf8');
  assert.ok(expression.includes('data-expression-feedback role="status"'));
  assert.doesNotMatch(expression, /\bnotify\(/);
  const task=await readFile(new URL('../src/task-editor.js',import.meta.url),'utf8');
  const connection=await readFile(new URL('../src/connection-editor.js',import.meta.url),'utf8');
  assert.ok(task.includes('feedback(ui.feedback,ui.feedbackError,true)'));
  assert.ok(task.includes("feedback('有未保存修改',false,true)"));
  assert.ok(connection.includes("setFeedback('有未保存修改',false,true)"));
  assert.ok(connection.includes('value?.ok===false||value?.success===false'));
});

test('删除客户端使用DELETE和当前配置版本，不调用目标业务接口',async()=>{
  const previous=globalThis.fetch;let sent;
  globalThis.fetch=async(url,options)=>{sent={url,options};return new Response(JSON.stringify({deleted:true}),{status:200});};
  try{
    assert.equal((await api.integration.deleteTask('task-test',8,12)).deleted,true);
    assert.equal(sent.url,'/v1/integration/tasks/task-test?expected_version=8&expected_revision=12');
    assert.equal(sent.options.method,'DELETE');
    assert.equal(sent.options.credentials,'same-origin');
  }finally{globalThis.fetch=previous;}
});

function deletionHarness({confirmed=true,error=null}={}){
  const calls=[];
  const state={data:{items:[{id:'task-test',name:'删除测试'}]},executionTask:'task-test',executionTaskVersion:8,executionQuery:{}};
  const source=main.slice(main.indexOf('async function handleTaskOperation('),main.indexOf('async function selectExecutionTask('));
  const context={state,confirmAction:async options=>{calls.push(['confirm',options]);return confirmed;},
    api:{integration:{deleteTask:async(id,version)=>{calls.push(['delete',id,version]);if(error)throw Error(error);}}},
    toast:(...args)=>calls.push(['notify',...args]),reloadCurrentPage:()=>async()=>calls.push(['reload']),loadModule:async()=>calls.push(['reload'])};
  runInNewContext(source,context);
  return {calls,state,run:context.handleTaskOperation,button:{disabled:false,dataset:{taskAction:'delete',taskId:'task-test',taskVersion:'8'}}};
}

test('连接编辑器必填和数字范围检查在调用接口前完成',async()=>{
  const text=await readFile(new URL('../src/connection-editor.js',import.meta.url),'utf8');
  const source=text.slice(text.indexOf('function read('),text.indexOf('function result('));
  let focused=0;
  const input={value:'',type:'text',required:true,validity:{valid:false},validationMessage:'请填写此字段',labels:[{textContent:'用户名'}],dataset:{connectionField:'username'},focus(){focused++;}};
  const context={kind:'source',draft:{},dialog:{querySelectorAll:()=>[input]}};
  runInNewContext(source,context);
  assert.throws(()=>context.read(),/用户名.*请填写/);assert.equal(focused,1);
  input.validity.valid=true;input.value='  ';
  assert.throws(()=>context.read(),/用户名/);
  input.value='tester';assert.equal(context.read().username,'tester');
});

test('表单原生校验转换为组件通知，同一轮提交只显示一次',()=>{
  const source=component.slice(component.indexOf('let validationNoticePending'),component.indexOf('export async function confirmAction'));
  let handler,scheduled,focused=0,prevented=0;const notices=[];
  const context={document:{addEventListener:(name,callback)=>{if(name==='invalid')handler=callback;}},notify:(...args)=>notices.push(args),queueMicrotask:callback=>{scheduled=callback;}};
  runInNewContext(source,context);
  const event={preventDefault(){prevented++;},target:{labels:[{textContent:'字段名'}],validationMessage:'必填',focus(){focused++;}}};
  handler(event);handler(event);assert.equal(notices.length,1);assert.equal(prevented,2);assert.equal(focused,1);
  scheduled();handler(event);assert.equal(notices.length,2);
});

test('取消删除不发送请求，确认后刷新并清理已删除任务选择',async()=>{
  const canceled=deletionHarness({confirmed:false});await canceled.run(canceled.button);
  assert.equal(canceled.calls.length,1);assert.equal(canceled.button.disabled,false);
  const accepted=deletionHarness();await accepted.run(accepted.button);
  assert.equal(accepted.calls[0][0],'confirm');
  assert.match(accepted.calls[0][1].message,/删除测试.*task-test/);
  assert.deepEqual(accepted.calls[1],['delete','task-test',8]);
  assert.equal(accepted.state.executionTask,'');assert.equal(accepted.button.disabled,false);
  assert.ok(accepted.calls.some(call=>call[0]==='reload'));
  assert.ok(main.includes('aria-label="删除任务"'));
});

test('删除冲突显示错误，不假报成功或移除列表',async()=>{
  const h=deletionHarness({error:'版本已改变'});await h.run(h.button);
  assert.equal(h.state.executionTask,'task-test');assert.equal(h.button.disabled,false);
  assert.ok(h.calls.some(call=>call[0]==='notify'&&call[1]==='版本已改变'&&call[2]==='error'));
  assert.ok(!h.calls.some(call=>call[0]==='reload'));
});


test('字段修正、条件必填解除或关闭表单后仅清理对应校验通知',()=>{
 const source=component.slice(component.indexOf('let validationNoticePending'),component.indexOf('export async function confirmAction'));
 const handlers={};let closed=0;let scheduled;
 runInNewContext(source,{document:{addEventListener:(name,fn)=>handlers[name]=fn},notify:()=>({close:()=>closed++}),queueMicrotask:fn=>{scheduled=fn;}});
 const input={labels:[],getAttribute:()=>'',validationMessage:'必填',validity:{valid:false},isConnected:true,focus(){}};
 const event={target:input,preventDefault(){}};
 handlers.invalid(event);scheduled();handlers.input();assert.equal(closed,0);
 input.validity.valid=true;handlers.change();assert.equal(closed,1);
 input.validity.valid=false;handlers.invalid(event);scheduled();
 handlers.close({target:{contains:node=>node===input}});assert.equal(closed,2);
 handlers.invalid(event);scheduled();input.isConnected=false;handlers.input();assert.equal(closed,3);
});
