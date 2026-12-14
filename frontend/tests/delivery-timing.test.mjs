import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {integrationLogTaskId} from '../src/integration-history.js';

const source = readFileSync(new URL('../src/main.js', import.meta.url), 'utf8');
const functionSource = source.slice(source.indexOf('function renderLogTable('), source.indexOf('function renderUnavailable('));
const render = runInNewContext(functionSource + '\nrenderLogTable;', {
  state: {}, integrationLogTaskId, renderEmpty: () => 'empty', escapeHtml: String,
  showValue: (value, fallback) => value || fallback,
});

test('执行日志展示总耗时、等待和目标投递耗时', () => {
  const html = render({items: [{performance: {
    total: {ms: 123.45}, record_lock_wait: {ms: 1}, capacity_wait: {ms: 2},
    configuration_wait: {ms: 3}, target_dispatch: {ms: 90},
  }}]}, 'integration');
  assert.match(html, /总耗时 123.5 ms/);
  assert.match(html, /排队 6.0 ms/);
  assert.match(html, /目标投递 90.0 ms/);
});

test('历史日志没有计时数据时不编造零耗时', () => {
  const html = render({items: [{status: 'submitted'}]}, 'integration');
  assert.doesNotMatch(html, /总耗时|NaN/);
});
