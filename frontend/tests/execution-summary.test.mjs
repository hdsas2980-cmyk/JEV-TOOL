import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import test from 'node:test';
import {executionSourceSummary, executionTargetSummary} from '../src/execution-summary.js';

test('集成服务和集成执行同时可见且保留原配置入口', async () => {
  const main = await readFile(new URL('../src/main.js', import.meta.url), 'utf8');
  const definitions = await readFile(new URL('../src/navigation.js', import.meta.url), 'utf8');
  assert.match(definitions, /title: '集成服务'/);
  assert.match(definitions, /title: '集成执行'/);
  const {modules}=await import('../src/navigation.js');
  assert.ok(!modules.integration.hidden&&!modules.execution.hidden);
  assert.ok(modules.system.hidden);
  for (const label of ['API接口', '来源链接', '目标链接', '任务列表', '联调留痕']) assert.ok(definitions.includes(label));
  assert.ok(main.includes('executionSourceSummary(task)'));
  assert.ok(main.includes('executionTargetSummary(task)'));
});

test('执行摘要展示全部来源表别名主键及目标账套动作链', () => {
  const task = {
    source: {id:'yp', name:'YP来源', database:'YP'},
    source_entities: [{schema:'dbo', name:'UNITGROUP', alias:'g', key:'RecordID'}, {schema:'dbo', name:'Detail', alias:'d', key:'ID'}],
    target: {id:'kd', name:'金蝶测试', system:'kingdee', account:'account-1', type:'unit_group', form_id:'BD_UNITGROUP'},
    target_actions: ['Save', 'Submit']
  };
  const source = executionSourceSummary(task), target = executionTargetSummary(task);
  for (const text of ['YP来源', '数据库：YP', 'dbo.UNITGROUP', '别名：g', '主键：RecordID', 'dbo.Detail', '别名：d']) assert.ok(source.includes(text), text);
  for (const text of ['金蝶测试', 'kingdee', 'account-1', 'unit_group', 'BD_UNITGROUP', 'Save → Submit']) assert.ok(target.includes(text), text);
});

test('来源目标长标识可换行且不被状态列挤占', async () => {
  const css = await readFile(new URL('../src/styles.css', import.meta.url), 'utf8');
  assert.ok(css.includes('.execution-task-table th:nth-child(2) { width: 7%; }'));
  assert.ok(css.includes('white-space: normal; overflow-wrap: anywhere;'));
});

test('摘要安全转义且明确显示未配置和失效连接', () => {
  const source = executionSourceSummary({source:{id:'<img>', connection_available:false}, source_entities:[{name:'<script>', key:'"ID"'}]});
  assert.doesNotMatch(source, /<img>|<script>/);
  assert.ok(source.includes('&lt;img&gt;') && source.includes('&quot;ID&quot;'));
  assert.ok(source.includes('来源连接不存在'));
  assert.ok(executionSourceSummary({}).includes('未配置来源实体'));
  const target = executionTargetSummary({target:{account:'<secret>', connection_available:false}, target_actions:['<Save>']});
  assert.ok(target.includes('&lt;secret&gt;') && target.includes('&lt;Save&gt;'));
  assert.ok(target.includes('目标连接不存在'));
  assert.ok(executionTargetSummary({}).includes('未配置目标连接'));
});
