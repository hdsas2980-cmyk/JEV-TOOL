import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {previewRequest,renderDingTalkPreview} from '../src/collection/dingtalk-preview-model.js';

test('preview requests one user and day, no sink or task execution parameters',()=>{
 const body=previewRequest({user_id:' person ',work_date:'2026-12-01'},3,'office');
 assert.deepEqual(body,{expected_revision:3,application_ref:'office',user_id:'person',work_date:'2026-12-01',confirm:true});
 for(const user_id of ['', 'a b','a,b','a，b','x'.repeat(129)])assert.throws(()=>previewRequest({user_id,work_date:'2026-12-01'},3,'office'));
 assert.throws(()=>previewRequest({user_id:'a',work_date:'bad'},3,'office'));
 assert.throws(()=>previewRequest({user_id:'a',work_date:'2026-12-01'},3,''));
});
test('preview renders three safe columns and empty result caveat',()=>{
 const html=renderDingTalkPreview({record_count:1,has_more:true,message:'<script>no</script>',samples:[{source:{userId:'<masked>'},parsed:{payload:'<object>'},target:{payloadJson:'<text>'}}]});
 assert.match(html,/来源字段/);assert.match(html,/适配器记录/);assert.match(html,/目标行/);assert.match(html,/本次不翻页/);
 assert.doesNotMatch(html,/<script>|<masked>/);assert.match(html,/&lt;masked&gt;/);
 assert.match(renderDingTalkPreview({record_count:0,samples:[],message:''}),/没有可展示的记录/);
});
test('preview can close while reading and discards stale results without saving draft',()=>{
 const code=readFileSync(new URL('../src/collection/editor.js',import.meta.url),'utf8');
 const preview=code.slice(code.indexOf('export function openDingTalkPreview'),code.indexOf('export async function archiveCollectionDraft'));
 assert.match(preview,/AbortController/);assert.match(preview,/if\(!dialog.isConnected\)return/);
 assert.match(preview,/controller.abort/);assert.match(preview,/event.stopPropagation/);
 assert.doesNotMatch(preview,/setBusy|\/tasks|\/publish|\/run|\/initialize/);
 assert.match(code,/data-dingtalk-preview/);
});

test('preview status distinguishes pending, success and error and clears parent validation',()=>{
 const code=readFileSync(new URL('../src/collection/editor.js',import.meta.url),'utf8');
 const css=readFileSync(new URL('../src/collection/styles.css',import.meta.url),'utf8');
 assert.ok(code.includes("output.textContent='';openDingTalkPreview"));
 assert.ok(code.includes("status('正在读取首批样例…','neutral')"));
 assert.ok(code.includes("status('读取完成，未保存记录。','success')"));
 assert.ok(code.includes('status(error.message)'));
 assert.match(css,/output\[data-tone="success"\]/);
});
