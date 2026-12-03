import test from 'node:test';
import assert from 'node:assert/strict';
import {draftFromValues,renderCollection,collectionSourceLabel} from '../src/collection/model.js';
import {parseRoute,parentRoute} from '../src/navigation.js';

test('DingTalk draft contains no database source or platform token',()=>{
 const draft=draftFromValues({name:'日采集',application_ref:'office',people_scope:'all',window:'previous_day',invocation:'manual',connection_ref:'target'});
 assert.equal(draft.source.kind,'dingtalk.attendance');assert.deepEqual(draft.source.user_ids,[]);
 for(const k of ['table','sql','access_token','app_secret','broker_ref'])assert.equal(k in draft.source,false);
 assert.equal(draft.sink.table,'DingDingAttendanceRecordTable');assert.equal('interval_seconds' in draft.execution,false);
});
test('fixed dates and selected people round trip without implicit scheduling',()=>{
 const draft=draftFromValues({name:'补采',application_ref:'office',people_scope:'selected',user_ids:'a,b\nc',window:'fixed',date_from:'2026-11-30',date_to:'2026-11-30',invocation:'manual',connection_ref:'target'});
 assert.deepEqual(draft.source.user_ids,['a','b','c']);assert.equal(draft.source.date_from,'2026-11-30');
});
test('source cards display capability gates and escape untrusted names',()=>{
 const html=renderCollection({adapters:{items:[{id:'database.reader',title:'数据库',description:'只读来源',can_create:false}]},tasks:{items:[{id:'1',draft:{name:'<img onerror=evil>',source:{kind:'database.reader'},execution:{invocation:'manual'}},draft_revision:20,releases:[]}]}});
 assert.match(html,/新建任务/);assert.match(html,/disabled/);assert.match(html,/未发布/);assert.match(html,/r20/);assert.ok(!html.includes('<img'));assert.ok(!html.includes('collection-new'));
});
test('collection routes return safely and legacy attendance redirects to collection',()=>{
 assert.deepEqual(parseRoute('#collection/sources'),{module:'collection',context:'sources'});
 assert.deepEqual(parentRoute({module:'collection',context:'sources'}),{module:'collection',context:'apis'});
 assert.equal(parseRoute('#attendance').module,'collection');
});

test('publication and execution are separate and only published tasks can execute',()=>{
 const task={id:'a',draft:{name:'task',source:{kind:'dingtalk.attendance'},execution:{invocation:'manual'}},draft_revision:10,releases:[]};
 const data={adapters:{items:[{id:'dingtalk.attendance',can_publish:true}]},tasks:{items:[task]}};
 const draft=renderCollection(data);assert.match(draft,/collection-publish/);assert.doesNotMatch(draft,/collection-run/);
 task.releases=[{version:1,definition:task.draft}];const released=renderCollection(data);assert.match(released,/执行 v1/);assert.match(released,/data-action="collection-archive"/);
});
test('execution review exposes safe stop and escaped failure summaries',()=>{
 const html=renderCollection({runs:{items:[{id:'run',task_id:'t',version:1,status:'running',message:'<script>bad</script>'}]}},'runs');
 assert.match(html,/collection-cancel/);assert.match(html,/执行中/);assert.ok(!html.includes('<script>'));assert.equal(parentRoute({module:'collection',context:'runs'}).context,'tasks');
});

test('task action column reserves space for edit publish schedule and run',async()=>{
 const {readFile}=await import('node:fs/promises');
 const css=await readFile(new URL('../src/collection/styles.css',import.meta.url),'utf8');
 assert.match(css,/collection-actions-table td:last-child[^}]+overflow:visible/);
 assert.match(css,/collection-actions-table th:last-child[^}]+width:310px/);
});

test('legacy import is an explicit task action, not implicit on page entry',()=>{
 const html=renderCollection({});assert.match(html,/data-action="collection-legacy-import"/);assert.match(html,/导入旧考勤配置/);
});




test('typed destination editor preserves field metadata without source database UI',async()=>{
 const {fieldRow,columnsFromRows}=await import('../src/collection/schema-editor.js');
 assert.ok(!fieldRow({name:'<img>',source_field:'event'}).includes('<img>'));
 assert.deepEqual(columnsFromRows([{name:' Amount ',source_field:'amount',type:'decimal',nullable:false,max_length:'999'}]),[{name:'Amount',source_field:'amount',type:'decimal',nullable:false}]);
});





test('DingTalk terminal failure shows actionable safe summary without stop action',()=>{
 const html=renderCollection({runs:{items:[{id:'failed',task_id:'t',version:1,status:'failed',error_code:'dingtalk_permission',message:'钉钉接口权限不足；请核对考勤读取权限。',provider_error:{code:88,subcode:60011}}]}},'runs');
 assert.match(html,/失败/);assert.match(html,/钉钉接口权限不足/);assert.doesNotMatch(html,/collection-cancel/);
 assert.equal(parentRoute({module:'collection',context:'runs'}).context,'tasks');
});


test('run diagnostics wrap fully and show only bounded numeric provider codes',async()=>{
 const run={id:'failed',task_id:'t',version:1,status:'failed',error_code:'dingtalk_permission',message:'请核对完整处理建议',provider_error:{code:88,subcode:60011}};
 const html=renderCollection({runs:{items:[run]}},'runs');
 assert.match(html,/collection-runs-table/);assert.match(html,/平台代码 88 \/ 60011/);
 run.provider_error={code:'private-secret',subcode:'<img onerror=bad>'};
 const safe=renderCollection({runs:{items:[run]}},'runs');assert.doesNotMatch(safe,/private-secret|<img|平台代码/);
 const {readFile}=await import('node:fs/promises');
 const css=await readFile(new URL('../src/collection/styles.css',import.meta.url),'utf8');
 assert.match(css,/collection-runs-table td:nth-child\(4\)[^}]+white-space:normal[^}]+text-overflow:clip/);
});

test('collection panels constrain table scrolling to the narrow viewport',async()=>{
 const {readFile}=await import('node:fs/promises');
 const css=await readFile(new URL('../src/collection/styles.css',import.meta.url),'utf8');
 assert.match(css,/collection-page\{min-width:0;width:100%;box-sizing:border-box/);
 assert.match(css,/collection-page>\.panel,\.collection-page \.table-wrap\{min-width:0;max-width:100%/);
 assert.ok(css.includes('.app-shell:has(.collection-page){min-width:0}'));
});


test('retired protocols have no create edit or credential actions',()=>{
 const old={id:'old',draft_revision:1,draft:{name:'old',source:{kind:'mqtt.subscription'},execution:{}},releases:[]};
 const html=renderCollection({adapters:{items:[{id:'mqtt.subscription',can_create:true}]},tasks:{items:[old],retirement_pending:true}});
 assert.doesNotMatch(html,/collection-mqtt-new|collection-mqtt-copy|collection-sample|data-collection-id="old"/);
 assert.match(html,/collection-retired-cleanup/);
 assert.equal(parseRoute('#collection/brokers').context,'apis');
});

test('task source label distinguishes actual SQL and table modes without a new adapter',()=>{
 assert.equal(collectionSourceLabel({kind:'database.reader',query:{sql:'SELECT id FROM t'}}),'数据库 · SQL查询');
 assert.equal(collectionSourceLabel({kind:'database.reader',table:'t'}),'数据库 · 表读取');
 assert.equal(collectionSourceLabel({kind:'dingtalk.attendance'}),'钉钉考勤');
});
