import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {runInNewContext} from 'node:vm';
import test from 'node:test';
import {api} from '../src/api.js';

const main=await readFile(new URL('../src/main.js',import.meta.url),'utf8');

test('通知固定宽度自动换行，内容不再建立滚动容器',async()=>{
  const css=await readFile(new URL('../src/element-theme.css',import.meta.url),'utf8');
  const content=css.slice(css.indexOf('.jev-notification-layer .el-message .el-message__content {')).split('}')[0];
  assert.match(css,/width: 480px/);
  assert.ok(css.includes('max-width: calc(100vw - 32px)'));
  assert.match(content,/line-height: 22px/);
  assert.match(content,/overflow-wrap: anywhere/);
  assert.match(content,/overflow: visible/);
  assert.ok(!content.includes('overflow-y: auto'));
  assert.ok(!content.includes('max-height:'));
});

test('任务复制调用独立管理接口并携带当前版本',async()=>{
  const previous=globalThis.fetch;let sent;
  globalThis.fetch=async(url,options)=>{sent={url,options};return new Response(JSON.stringify({id:'new-copy'}),{status:200});};
  try{
    assert.equal((await api.integration.copyTask('source-task',7)).id,'new-copy');
    assert.equal(sent.url,'/v1/integration/tasks/source-task/copy');
    assert.equal(sent.options.method,'POST');
    assert.deepEqual(JSON.parse(sent.options.body),{expected_version:7});
  }finally{globalThis.fetch=previous;}
});

function copyHarness({confirmed=true,error=null}={}){
  const calls=[];
  const state={data:{items:[{id:'source-task',name:'原任务'}]}};
  const source=main.slice(main.indexOf('async function handleTaskOperation('),main.indexOf('async function selectExecutionTask('));
  const context={state,confirmAction:async options=>{calls.push(['confirm',options]);return confirmed;},
    api:{integration:{copyTask:async(id,version)=>{calls.push(['copy',id,version]);if(error)throw Error(error);return {id:'new-copy',name:'原任务（副本）'};}}},
    toast:(...args)=>calls.push(['notify',...args]),reloadCurrentPage:()=>async()=>calls.push(['reload']),loadModule:async()=>calls.push(['reload'])};
  runInNewContext(source,context);
  return {calls,run:context.handleTaskOperation,button:{disabled:false,dataset:{taskAction:'copy',taskId:'source-task',taskVersion:'7'}}};
}

test('复制取消不请求；确认后提示副本默认停用并刷新',async()=>{
  const canceled=copyHarness({confirmed:false});await canceled.run(canceled.button);
  assert.equal(canceled.calls.length,1);assert.equal(canceled.button.disabled,false);
  const accepted=copyHarness();await accepted.run(accepted.button);
  assert.match(accepted.calls[0][1].message,/原任务.*默认停用/);
  assert.deepEqual(accepted.calls[1],['copy','source-task',7]);
  assert.ok(accepted.calls.some(call=>call[0]==='notify'&&call[1].includes('原任务（副本）')&&call[2]==='success'));
  assert.ok(accepted.calls.some(call=>call[0]==='reload'));
  assert.equal(accepted.button.disabled,false);
  assert.ok(main.includes('aria-label="复制任务"'));
});

test('复制错误不假报成功，重复点击不再次请求',async()=>{
  const failed=copyHarness({error:'原任务版本已改变'});await failed.run(failed.button);
  assert.ok(failed.calls.some(call=>call[0]==='notify'&&call[2]==='error'));
  assert.ok(!failed.calls.some(call=>call[0]==='reload'));
  assert.equal(failed.button.disabled,false);
  const pending=copyHarness();const first=pending.run(pending.button);await pending.run(pending.button);await first;
  assert.equal(pending.calls.filter(call=>call[0]==='copy').length,1);
});
