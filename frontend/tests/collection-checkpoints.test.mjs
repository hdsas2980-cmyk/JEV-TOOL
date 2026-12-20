import {renderSyncWorkspace} from '../src/collection/sync-workspace.js';
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {renderCheckpoints} from '../src/collection/checkpoint-model.js';
import {renderCollection} from '../src/collection/model.js';
const cp={id:'draft1',revision:4,editor:{kind:'database.reader',values:{name:'<script>bad</script>'},task_id:null}};
test('unfinished editor copies never expose publish/run/schedule actions',()=>{
 const html=renderCheckpoints([cp]);
 assert.match(html,/不可发布或执行/);assert.match(html,/继续编辑/);assert.match(html,/复制新配置/);assert.match(html,/删除暂存/);
 assert.doesNotMatch(html,/<script>|collection-publish|collection-run|collection-schedule/);assert.match(html,/&lt;script&gt;/);
});
test('empty checkpoints do not add redundant sections',()=>assert.equal(renderCheckpoints([]),''));
test('unnamed and existing task copies are explicit',()=>{
 assert.match(renderCheckpoints([{...cp,editor:{...cp.editor,values:{},task_id:'task'}}]),/未命名配置.*既有任务编辑副本/);
});
test('checkpoints appear on collection task page independently of runnable tasks',()=>{
 const html=renderSyncWorkspace({permissions:{owner:true},tasks:{items:[],checkpoints:[cp]},adapters:{items:[]}});
 assert.match(html,/未完成配置/);assert.match(html,/暂无同步任务/);
});
test('both source editors use shared source gate and checkpoint conversion',async()=>{
 const editor=await readFile(new URL('../src/collection/editor.js',import.meta.url),'utf8');
 const db=await readFile(new URL('../src/collection/database-editor.js',import.meta.url),'utf8');
 assert.equal((editor.match(/const saveDraft=attachDraftWorkflow/g)||[]).length,1);
 assert.match(db,/const saveDraft=attachDraftWorkflow/);
 const workflow=await readFile(new URL('../src/collection/draft-workflow.js',import.meta.url),'utf8');
 assert.match(workflow,/\/v1\/collection\/source-contract/);assert.match(workflow,/base_draft_revision/);
 assert.match(workflow,/checkpoint_id:checkpoint\?\.id\?\?null/);assert.match(workflow,/stage!=='target'/);
 assert.match(workflow,/reportValidity/);assert.doesNotMatch(workflow,/localStorage|sessionStorage/);
});

test('loading collection route renders safely with null data',()=>assert.doesNotThrow(()=>renderCollection(null)));
