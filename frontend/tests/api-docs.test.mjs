import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {apiDocs, apiExample, apiAudience, apiCredential, integrationTriggerFields, integrationCommandFields, executeTokenExample} from '../src/api-docs.js';

test('NX 示例用固定 URL 且业务入参严格收敛为 task_id + record_id', () => {
  const entry = apiDocs.integration.entries.find(row => row[1] === '/v1/nx/integration/external-executions');
  const {request} = apiExample(entry);
  assert.equal(request.url, '/v1/nx/integration/external-executions?access_token={{access_token}}');
  assert.equal(request.headers.Authorization, undefined);
  assert.deepEqual(request.body, {task_id: '{{task_id}}', record_id: '{{record_id}}'});
  assert.equal(JSON.stringify(request).includes('request_id'), false);
  assert.equal(JSON.stringify(request).includes('idempotency_key'), false);
  assert.equal(JSON.stringify(request).includes('expected_task_version'), false);
  assert.equal(JSON.stringify(request).includes('$timestamp'), false);
});

test('参数说明覆盖两参数实际契约并区分 JEV 投递状态与目标实时状态', () => {
  assert.deepEqual(integrationTriggerFields.map(row => row.name), ['task_id', 'record_id']);
  assert.match(integrationTriggerFields.find(row => row.name === 'record_id').description, /字符串/);
  assert.match(integrationTriggerFields.find(row => row.name === 'task_id').description, /自动/);
  assert.match(integrationCommandFields.find(row => row.name === 'delivery_status').description, /不是目标对象/);
  assert.match(integrationCommandFields.find(row => row.name === 'kingdee_fid').description, /FID/);
  assert.match(integrationCommandFields.find(row => row.name === 'kingdee_status_verified').description, /false/);
});

test('外部目录只含换 Token、触发、查询，不混入管理目录', () => {
  const entries = apiDocs.integration.entries.filter(entry => apiAudience('integration', entry) === 'external');
  assert.deepEqual(entries.map(row => row[1]), ['/v1/auth/tokens', '/v1/nx/integration/external-executions', '/v1/nx/integration/commands']);
  const sources = apiDocs.integration.entries.find(row => row[1] === '/v1/integration/sources');
  assert.equal(apiCredential(sources), 'admin');
  assert.equal(apiAudience('integration', sources), 'management');
});

test('示例测试不能借用管理员 Cookie，也不能触发业务写入', async () => {
  let sent;
  await executeTokenExample('/v1/nx/integration/commands?task_id=sample-task&record_id=123', {method:'GET', headers:{'X-JEV-CSRF':'not-for-external'}}, 'sample-token', async (url, options) => {
    sent = {url, options}; return {ok:true, json:async () => ({status:'accepted'})};
  }, 'http://127.0.0.1:8766');
  assert.equal(sent.options.credentials, 'omit');
  assert.equal(sent.options.headers.get('X-JEV-CSRF'), null);
  assert.equal(sent.options.headers.get('Authorization'), null);
  assert.equal(new URL(sent.url).searchParams.get('access_token'), 'sample-token');
  await assert.rejects(executeTokenExample('/v1/nx/integration/external-executions', {}, 'sample-token', () => assert.fail('不得发起写请求'), 'http://127.0.0.1:8766'));
});

test('所有编辑/详情/选择弹窗标题区只有一个标题，不堆叠模块标签和说明', async () => {
  const names = ['main.js','task-editor.js','connection-editor.js','review-dialogs.js','expression-editor.js','ui.js'];
  let total = 0;
  for (const name of names) {
    const text = await readFile(new URL('../src/' + name, import.meta.url), 'utf8');
    for (const [header] of text.matchAll(/<header class="editor-head[^>]*>[\s\S]*?<\/header>/g)) {
      total++;
      assert.equal((header.match(/<h2\b/g) || []).length, 1, name);
      assert.doesNotMatch(header, /eyebrow|<p\b|<small\b/, name);
    }
  }
  assert.equal(total, 8);
});

test('API 页面为独立有界滚动区，不再用压缩的第二个网格行容纳接口表', async () => {
  const css = await readFile(new URL('../src/styles.css', import.meta.url), 'utf8');
  assert.match(css, /\.page\.api-doc-page\s*\{[^}]*height:\s*100%;[^}]*min-height:\s*0;[^}]*overflow:\s*hidden/s);
  assert.match(css, /\.api-doc-layout\s*\{[^}]*flex-direction:\s*column;[^}]*min-height:\s*0;[^}]*overflow:\s*auto/s);
  const main = await readFile(new URL('../src/main.js', import.meta.url), 'utf8');
  assert.match(main, /grouped \+ extraContent \+ '<\/div>', '', 'api-doc-page'/);
});


test('OCR 接口测试与目录共用同一滚动页，不能在有界页后拼接第二个整页', async () => {
  const main = await readFile(new URL('../src/main.js', import.meta.url), 'utf8');
  assert.match(main, /return renderApiDocs\('ocr', renderOcrUpload\(data\)\);/);
  assert.doesNotMatch(main, /renderApiDocs\('ocr'\)\s*\+\s*pageFrame/);
});


test('接口说明同时列出Query和Bearer，命令查询示例保留两个独立参数', () => {
  for (const module of ['integration', 'ocr']) {
    assert.match(apiDocs[module].auth, /Authorization: Bearer/);
    assert.match(apiDocs[module].auth, /Query/);
  }
  const entry = apiDocs.integration.entries.find(row => row[1] === '/v1/nx/integration/commands');
  const {request} = apiExample(entry);
  const url = new URL(request.url, 'http://127.0.0.1:8766');
  assert.equal(url.searchParams.get('access_token'), '{{access_token}}');
  assert.equal(url.searchParams.get('task_id'), '{{task_id}}');
  assert.equal(url.searchParams.get('record_id'), '{{record_id}}');
  assert.equal(url.searchParams.get('command_id'), null);
  assert.equal((request.url.match(/\?/g)||[]).length, 1);
});

test('考勤目录区分管理采集与 NX 只读缓存接口', () => {
  const external = apiDocs.attendance.entries.filter(entry => apiAudience('attendance', entry) === 'external');
  assert.deepEqual(external.map(row => row[1]), [
    '/v1/auth/tokens',
    '/v1/nx/attendance/health',
    '/v1/nx/attendance/people?limit=100',
    '/v1/nx/attendance/records?work_date_from=2026-11-01&work_date_to=2026-11-01',
    '/v1/nx/attendance/sync-jobs/{job_id}',
  ]);
  const records = external.find(row => row[1].startsWith('/v1/nx/attendance/records'));
  const request = apiExample(records).request;
  const url = new URL(request.url, 'http://127.0.0.1:8766');
  assert.equal(url.searchParams.get('work_date_from'), '2026-11-01');
  assert.equal(url.searchParams.get('work_date_to'), '2026-11-01');
  assert.equal(url.searchParams.get('access_token'), '{{access_token}}');
  assert.equal((request.url.match(/\?/g) || []).length, 1);
  assert.match(apiDocs.attendance.entries.find(row => row[1].startsWith('/v1/attendance/logs'))[2], /1-500/);
});

test('考勤接口页面按外部调用和管理采集分组', async () => {
  const main = await readFile(new URL('../src/main.js', import.meta.url), 'utf8');
  assert.match(main, /\['integration','ocr','attendance','system'\]\.includes\(module\)/);
});

test('命令查询说明默认使用业务键且保留 command_id 精确追溯', async () => {
  const entry = apiDocs.integration.entries.find(row => row[1] === '/v1/nx/integration/commands');
  assert.match(entry[2], /task_id \+ record_id/);
  assert.match(entry[2], /command_id/);
  assert.match(entry[4], /不重读、校验或触发当前任务/);
  const example = apiExample(entry);
  assert.equal(example.response.body.lookup_mode, 'task_record');
  assert.equal(example.response.body.history_count, 1);
  const main = await readFile(new URL('../src/main.js', import.meta.url), 'utf8');
  assert.match(main, /超时后可按 task_id \+ record_id 重试或查询最新结果/);
  assert.doesNotMatch(main, /command_id 来自实际触发响应/);
});

test('目标独立读取明确区分来源身份与目标编码并说明只读边界', () => {
  const entry = apiDocs.integration.entries.find(row => row[1] === '/v1/nx/integration/commands');
  assert.match(entry[2], /task_id \+ target_id/);
  assert.match(entry[2], /task_id \+ target_number/);
  assert.match(entry[3], /target_data_json/);
  assert.match(entry[4], /不读取来源、不写入业务、不写回 NX/);
  assert.match(entry[4], /编码歧义409、读取失败502/);
  const example = apiExample(entry);
  assert.match(example.response.note, /不要同时传入/);
  assert.match(example.response.note, /delivery_status=not_applicable/);
});
