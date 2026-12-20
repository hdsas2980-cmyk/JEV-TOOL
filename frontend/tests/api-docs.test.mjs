import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {apiDocs, apiExample, apiAudience, apiCredential, integrationTriggerFields, integrationCommandFields, executeTokenExample, fieldRows, canDebug} from '../src/api-docs.js';
import {renderRequestReference, renderResponseReference} from '../src/api-reference-dialog.js';
const entries = Object.values(apiDocs).flatMap(doc => doc.entries);
const get = id => entries.find(entry => entry.id === id);
const origin = 'http://127.0.0.1:8766';

test('覆盖29个唯一接口（运行参数迁至GUI）（旧考勤管理和外部接口全部移除），单一对象契约，不混合请求响应', () => {
  assert.equal(new Set(entries.map(entry => entry.method+' '+entry.path)).size, 29);
  for (const entry of entries) {
    assert.equal(Array.isArray(entry), false);assert.ok(entry.name && entry.summary);
    assert.ok(entry.statuses.length && entry.responseFields.length && entry.scenarios.length);
    assert.equal(entry.path.includes('?'), false);
    for (const field of entry.requestFields) assert.ok(['path','query','body','form'].includes(field.location), entry.id+':'+field.name);
    assert.ok(entry.responseFields.every(field => field.location === undefined));
    for (const scene of entry.scenarios) {
      const ex = apiExample(entry, scene.id);
      assert.ok(ex.curl.startsWith('curl --request '+entry.method));
      for (const res of ex.responses) if (!res.binary) assert.deepEqual(JSON.parse(JSON.stringify(res.body)), res.body);
      if (ex.request.body) assert.deepEqual(JSON.parse(JSON.stringify(ex.request.body)), ex.request.body);
    }
  }
});
test('NX令牌同步接口只返回状态，不回显令牌',()=>{
  const status=get('integration-nx-token-status'),refresh=get('integration-nx-token-refresh');
  assert.equal(status.path,'/v1/integration/sources/{source_id}/nx-token-sync');
  assert.equal(refresh.method,'POST');assert.match(refresh.notes.join(' '),/有效期重叠/);
  assert.equal(refresh.responseFields.some(field=>field.name==='access_token'),false);
});

test('NX触发保持两字段请求，RecordID与业务单号显式互斥', () => {
  const ex = apiExample(get('integration-execute'));
  assert.deepEqual(ex.request.body, {task_id:'{{task_id}}',record_id:'{{record_id}}'});
  assert.deepEqual(integrationTriggerFields.map(x => x.name), ['task_id','record_id','business_no','org_code','org_codes','operation']);
  for (const operation of ['save','submit','audit','unaudit','withdraw','update','delete']) {
    const sample = apiExample(get('integration-execute'), operation);
    assert.equal(sample.request.body.operation, operation);
    assert.equal(sample.responses[0].body.operation, operation);
  }
  const business = apiExample(get('integration-execute'), 'business_no');
  assert.deepEqual(business.request.body, {task_id:'{{task_id}}',business_no:'{{business_no}}'});
  assert.equal(Object.hasOwn(business.request.body, 'record_id'), false);
  assert.match(get('integration-execute').notes.join(' '), /必须与任务定位方式一致/);
  assert.ok(integrationTriggerFields.every(x => x.type === (x.name==='org_codes'?'string[]':'string')));
  assert.match(integrationTriggerFields[0].description, /自动/);
  assert.match(integrationCommandFields.find(x => x.name === 'delivery_status').description, /不是目标对象/);
  assert.match(integrationCommandFields.find(x => x.name === 'kingdee_status_verified').description, /false/);
});
test('commands三场景互斥，切换时没有遗留参数', () => {
  const entry = get('integration-query');
  const keys = {batch_id:['batch_id'],branch:['batch_id','org_code'],command_id:['command_id'],target_id:['task_id','target_id'],target_number:['task_id','target_number']};
  assert.deepEqual(entry.requestFields.map(field => field.name).sort(),
    ['batch_id','command_id','org_code','target_id','target_number','task_id']);
  assert.deepEqual(entry.scenarios.map(scene => scene.id).sort(), Object.keys(keys).sort());
  for (const [mode, expected] of Object.entries(keys)) {
    const ex = apiExample(entry, mode), url = new URL(ex.request.url, origin);
    assert.deepEqual([...url.searchParams.keys()].filter(k => k !== 'access_token'), expected);
    assert.equal(ex.responses[0].body.lookup_mode, mode);
    const request = renderRequestReference(entry, ex);
    for (const name of expected) assert.match(request,new RegExp('<code>'+name+'</code>'));
    for (const name of entry.requestFields.map(field => field.name).filter(name => !expected.includes(name))) assert.equal(request.includes('<code>'+name+'</code>'),false);
    assert.doesNotMatch(request, /<code>delivery_status<\/code>|<code>target_data_json<\/code>/);
  }
  assert.match(renderResponseReference(entry), /target_data/);
  assert.match(renderResponseReference(entry), /HTTP状态/);
});
test('独立读取的缺失与失败不是同一种结果，保持来源身份边界', () => {
  const ex = apiExample(get('integration-query'),'target_number');
  for (const {body} of ex.responses.slice(0, 2)) {
    for (const key of ['command_id','delivery_status','nx_writeback_persisted','kingdee_status_verified']) assert.ok(!(key in body));
  }
  assert.equal(ex.responses[0].body.kingdee_query_status,'found');
  assert.equal(ex.responses[1].status,200);assert.equal(ex.responses[1].body.kingdee_document_exists,false);
  assert.equal(ex.responses[1].body.kingdee_query_status,'not_found');
  assert.ok(!('target_data' in ex.responses[1].body));
  const duplicate = apiExample(get('integration-execute')).responses.find(x => x.body.error_code === 'duplicate_number');
  assert.equal(duplicate.status,200);assert.equal(duplicate.body.success,false);
  assert.ok(!('kingdee_fid' in duplicate.body));
  assert.ok(ex.responses.some(x => x.status === 502));
  assert.match(get('integration-query').notes.join(' '), /没有对应历史不能证明金蝶目标不存在/);
  assert.match(get('integration-query').notes.join(' '), /有目标内码和原绑定时核对金蝶状态/);
});
test('鉴权仅支持Bearer JWT，请求示例只含占位符', () => {
  for (const module of ['integration','ocr']) {
    assert.match(apiDocs[module].auth,/用户名和密码/);assert.match(apiDocs[module].auth,/Authorization: Bearer/);
  }
  const ex=apiExample(get('integration-query'),'target_number','bearer');
  assert.equal(new URL(ex.request.url,origin).searchParams.get('access_token'),null);
  assert.equal(ex.request.headers.Authorization,'Bearer {{access_token}}');
  assert.match(ex.curl,/Authorization: Bearer/);assert.doesNotMatch(ex.curl,/Cookie/);
});
test('真实契约修正：版本、字段、日志上限与异步状态', () => {
  assert.deepEqual(apiExample(get('integration-copy')).request.body,{expected_version:12,expected_revision:18});
  assert.equal(apiExample(get('integration-delete')).request.body,null);
  assert.equal(new URL(apiExample(get('integration-delete')).request.url,origin).searchParams.get('expected_version'),'12');
  assert.equal(apiExample(get('logout')).responses[0].body.authenticated,false);
  assert.equal(apiExample(get('login')).responses[0].body.expires_at,undefined);
  for (const id of ['ocr-logs','ocr-template-logs']) {
    assert.match(get(id).requestFields[0].description,/1–500/);
    assert.equal(get(id).requestFields[0].defaultValue,100);
  }
  assert.ok(get('integration-preview').responseFields.some(x=>x.name==='run_id'));
  assert.ok(get('integration-inspection').responseFields.every(x=>!x.name.includes('inspection_id')));
});
test('OCR文件/Base64表单与binary响应明确区分', () => {
  const file = apiExample(get('ocr-recognize'),'file');
  assert.equal(file.request.body,null);assert.equal(file.request.headers['Content-Type'],undefined);
  assert.match(file.curl,/--form 'image=@sample.jpg'/);assert.match(file.curl,/--form-string/);
  const b64=apiExample(get('ocr-recognize'),'base64');
  assert.equal(b64.request.headers['Content-Type'],'application/x-www-form-urlencoded');
  assert.match(b64.curl,/--data-urlencode 'image=/);
  const binary=apiExample(get('ocr-normalize'),'binary');
  assert.equal(binary.responses[0].binary,true);assert.match(binary.curl,/--output 'normalized.jpg'/);
  assert.equal((apiExample(get('ocr-samples')).curl.match(/--form 'samples=@/g)||[]).length,2);
  assert.match(apiExample(get('integration-validate')).curl,/--data-binary '@task-config.json'/);
});
test('目录保持外部和管理员边界，管理写入无调试按钮', () => {
  assert.deepEqual(apiDocs.integration.entries.filter(e=>apiAudience('integration',e)==='external').map(e=>e.id),['login','integration-execute','integration-query']);
  assert.equal(apiCredential(get('integration-sources')),'admin');
  for (const e of entries.filter(e=>e.auth!=='token' || (e.method!=='GET' && e.debug!=='image'))) assert.equal(canDebug(e),false);
  assert.equal(canDebug(get('ocr-recognize')),true);
  assert.equal(canDebug(get('integration-query')),true);
  assert.equal(fieldRows([{name:'a / b',type:'string / integer',description:'sample'}])[1].type,'integer');
});
test('调试严控路径及方法，不发送Cookie/密钥/CSRF或重定向', async () => {
  let sent;
  const mock=async(url,options)=>{sent={url,options};return {ok:true,json:async()=>({ok:true})};};
  await executeTokenExample('/v1/nx/integration/commands?access_token=old&task_id=t&record_id=1',{method:'GET',headers:{Authorization:'old',Cookie:'admin','JEV-API-KEY':'key','X-JEV-CSRF':'csrf'}},'new',mock,origin);
  assert.equal(new URL(sent.url).searchParams.get('access_token'),null);
  assert.equal(sent.options.headers.get('Authorization'),'Bearer new');
  for(const h of ['Cookie','JEV-API-KEY','X-JEV-CSRF']) assert.equal(sent.options.headers.get(h),null);
  assert.equal(sent.options.credentials,'omit');assert.equal(sent.options.redirect,'error');
  await executeTokenExample('/v1/nx/integration/commands?access_token=old',{method:'GET'},'new',mock,origin,'bearer');
  assert.equal(new URL(sent.url).searchParams.has('access_token'),false);
  assert.equal(sent.options.headers.get('Authorization'),'Bearer new');
  for(const [url,method] of [['/v1/nx/integration/external-executions','POST'],['/v1/nx/integration/commands','POST'],['/v1/ocr/status','DELETE'],['/v1/ocr/template-samples/test','POST'],['https://elsewhere.invalid/v1/ocr/status','GET']]) await assert.rejects(executeTokenExample(url,{method},'token',()=>assert.fail('不应调用'),origin));
  await assert.rejects(executeTokenExample('/v1/nx/attendance/sync-jobs/job-example',{method:'GET'},'token',()=>assert.fail('已停用考勤接口不应调用'),origin));
});
test('接口目录不再混排大段请求响应，详情具备四个分区', async () => {
  const main=await readFile(new URL('../src/main.js',import.meta.url),'utf8');
  const ui=await readFile(new URL('../src/api-reference-dialog.js',import.meta.url),'utf8');
  const css=await readFile(new URL('../src/styles.css',import.meta.url),'utf8');
  assert.doesNotMatch(main, /<th>传出字段<\/th>|<th>业务参数 \/ 请求头<\/th>/);
  assert.doesNotMatch(css,/min-width: 1460px/);
  for(const label of ['请求','响应','示例','调试']) assert.ok(ui.includes("'"+label+"'"));
  assert.match(ui,/复制cURL/);assert.match(ui,/data-example-scenario/);
});
test('所有编辑/详情/选择弹窗标题区只有一个标题，不堆叠模块标签和说明', async () => {
  const names = ['main.js','api-reference-dialog.js','task-editor.js','connection-editor.js','review-dialogs.js','expression-editor.js','ui.js'];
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

test('JWT登录合约不再发行API-Key或查询参数凭据',()=>{
  const login=get('login');assert.equal(login.path,'/v1/auth/login');
  assert.deepEqual(login.requestFields.map(x=>x.name),['username','password']);
  assert.throws(()=>apiExample(get('integration-query'),'target_number','query'));
  for(const entry of entries){const ex=apiExample(entry);assert.equal(new URL(ex.request.url,origin).searchParams.has('access_token'),false);assert.equal(ex.request.headers['JEV-API-KEY'],undefined);}
});

test('public business examples use the gateway while admin operations stay internal',()=>{
 for(const id of ['integration-execute','integration-query','ocr-status','ocr-templates','ocr-recognize','ocr-normalize']){
  assert.ok(get(id).path.startsWith('/g/modules/'),id);
  assert.ok(get(id).notes.some(note=>note.includes('需要启用网关')));
 }
 assert.equal(get('ocr-reset').path,'/v1/workspace/ocr/template-parameters/reset');
});
test('new gateway read-only and image examples are allowed, business execution is never run by docs',async()=>{
 const mock=async()=>({ok:true,json:async()=>({ok:true})});
 for(const url of ['/g/modules/integration/commands','/g/modules/ocr/status','/g/modules/ocr/templates'])await executeTokenExample(url,{method:'GET'},'token',mock,origin);
 for(const url of ['/g/modules/ocr/recognitions','/g/modules/ocr/images/normalize'])await executeTokenExample(url,{method:'POST'},'token',mock,origin);
 await assert.rejects(executeTokenExample('/g/modules/integration/executions',{method:'POST'},'token',()=>assert.fail('不得执行业务投递'),origin));
});

test('external image debugger fetches templates through the same gateway entrance',async()=>{
 const source=await readFile(new URL('../src/api-reference-dialog.js',import.meta.url),'utf8');
 assert.match(source,/executeTokenExample\('\/g\/modules\/ocr\/templates'/);
 assert.doesNotMatch(source,/executeTokenExample\('\/v1\/ocr\/templates'/);
});

test('共享主数据原参重提，NX 按本次 success 判断',()=>{
 const start=apiExample(get('integration-execute'),'multi-org');
 assert.deepEqual(start.request.body.org_codes,['01','02']);
 assert.ok(!('batch_id' in start.request.body));
 assert.deepEqual(start.responses.map(x=>[x.status,x.body.success]),[[200,false],[200,true]]);
 assert.ok(start.responses.every(x=>x.body.message.includes('智能')));
});
