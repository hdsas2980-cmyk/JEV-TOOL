import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

import {endpointPayload, editorProblem} from '../src/gateway/model.js';
import {dialectFor, quoteIdentifier} from '../src/gateway/sql-support.js';
import {formatSql} from '../src/gateway/sql-format.js';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const workspace=fs.readFileSync(path.join(root,'src/gateway/workspace.js'),'utf8');

test('MySQL editor uses its own dialect, quoting and formatter',()=>{
  assert.equal(quoteIdentifier('order`line','mysql'),'`order``line`');
  assert.ok(dialectFor('mysql'));
  const formatted=formatSql('select `id` from `warehouse` where `id`=:id','mysql');
  assert.match(formatted,/SELECT/);assert.match(formatted,/:id/);assert.match(formatted,/`warehouse`/);
});

test('endpoint payload includes only structured G7 native contracts',()=>{
  const value={name:'x',path:'x',source_id:'s',sql:'select 1',conditions:[{parameter:'p',field:'t.p',operator:'='}],result_fields:[{source:'id',target:'value'}],cache_ttl_seconds:30,failure_alert_threshold:2,transform_plugin:'evil',enabled:true};
  const payload=endpointPayload(value);
  assert.deepEqual(payload.conditions,value.conditions);
  assert.deepEqual(payload.result_fields,value.result_fields);
  assert.equal(payload.cache_ttl_seconds,30);assert.equal(payload.failure_alert_threshold,2);
  assert.equal('transform_plugin' in payload,false);assert.equal('enabled' in payload,false);
});

test('advanced UI exposes MySQL TLS, safe conditions, transforms, cache and alerts',()=>{
  for(const text of ['MySQL TLS CA 路径','/*JEV_WHERE*/','结构化结果字段','HTTP响应缓存（秒）','连续失败告警阈值','不接受XML模板','ack-alert'])assert.ok(workspace.includes(text),text);
  assert.ok(workspace.includes("conditions:state.draft.conditions||[]"));
  assert.ok(!workspace.includes('transform_plugin'));
});

test('new bounded fields default to zero for older endpoint drafts',()=>{
  const draft={name:'x',path:'x',group_id:'g',source_id:'s',max_rows:10,parameters:[],sql:'select 1'};
  assert.equal(editorProblem(draft,'save'),null);
  assert.equal(editorProblem({...draft,cache_ttl_seconds:301},'save').id,'ep-cache-ttl');
  assert.equal(editorProblem({...draft,failure_alert_threshold:21},'save').id,'ep-alert-threshold');
});
