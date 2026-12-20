import test from 'node:test';
import assert from 'node:assert/strict';
import {filterTasks,taskFilterOptions} from '../src/task-list-model.js';
const catalog={organizations:[{id:'p',name:'优品',code:'01'},{id:'s',name:'智能',code:'02'}]};
const task=(id,...organization_ids)=>({id,target_type:'material',source_entities:[{name:'WMM',alias:'item'}],target_options:{organization_ids,password:'never-search'}});
const tasks=[task('both','p','s'),task('one','s'),task('empty')];
const select=(organization='',query='')=>filterTasks(tasks,{organization,query},{material:'物料'},catalog).map(t=>t.id);
test('multi-org tasks match either selection without duplication',()=>{
 assert.deepEqual(select('s'),['both','one']);assert.deepEqual(select('p'),['both']);
});
test('unbound is distinct from all or removed org',()=>{
 assert.deepEqual(select('unbound'),['empty']);assert.deepEqual(select('gone'),[]);assert.deepEqual(select(),['both','one','empty']);
});
test('search organization name, literal code and source descriptions',()=>{
 assert.deepEqual(select('s','优品 01 物料 wmm'),['both']);assert.deepEqual(select('','02 ITEM'),['both','one']);
});
test('password and arbitrary user regex are never searched',()=>{
 for(const q of ['never-search','[','<script>'])assert.deepEqual(select('',q),[]);
});
test('options deduplicate and include code',()=>{
 assert.deepEqual(taskFilterOptions(tasks,catalog).organizations.map(r=>r.label),['优品 · 01','智能 · 02','未选择组织']);
});
test('filter preserves server order, never mutates drafts',()=>{
 const old=structuredClone(tasks);select('s');assert.deepEqual(old,tasks);assert.notEqual(filterTasks(tasks),tasks);
});
test('legacy form bridge does not restyle Element Plus inner inputs',async()=>{
 const {readFile}=await import('node:fs/promises');
 const css=await readFile(new URL('../src/shared/form-controls.css',import.meta.url),'utf8');
 assert.match(css,/:not\(\.el-input__inner\):not\(\.el-select__input\)/);
 for(const selector of css.split('{').map(part=>part.slice(part.lastIndexOf('}')+1))){
   if(selector.includes(':not(.el-input__inner)'))assert.ok(selector.includes(':not(.el-select__input)'));
 }
});


test('未发布、已启用和已停用不混淆，启用任务仍可有新草稿',()=>{
 const input=[{id:'A',published_version:1,enabled:true,has_unpublished_changes:true},{id:'B',published_version:1,enabled:false},{id:'C',published_version:null}];
 const ids=status=>filterTasks(input,{status}).map(t=>t.id);
 assert.deepEqual(ids('draft'),['A','C']);assert.deepEqual(ids('disabled'),['B']);assert.deepEqual(ids('enabled'),['A']);
});
