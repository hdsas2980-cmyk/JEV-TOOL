import test from 'node:test';
import assert from 'node:assert/strict';
import {filterTasks,taskFilterOptions,taskSourceKey,taskTargetKey} from '../src/task-list-model.js';
const tasks=[{id:'b',name:'存货组同步',source_id:'nx',source_database:'DB1',target_type:'material_group',target_account:'account1',source_entities:[{name:'WMMG'}]},
{id:'a',name:'物料同步',source_id:'nx',source_database:'DB2',target_type:'material',target_profile_id:'kingdee',source_entities:[{name:'WMM',alias:'materials',schema:'dbo'}]},
{id:'draft',name:'未完成任务',source_id:'',target_type:'',source_entities:[],target_options:{password:'not-searchable'}}];
const labels={material_group:'存货组',material:'存货档案'};
test('filters preserve server creation order and never mutate tasks',()=>{
 const snapshot=structuredClone(tasks);
 assert.deepEqual(filterTasks(tasks),tasks);assert.notEqual(filterTasks(tasks),tasks);assert.deepEqual(tasks,snapshot);
});
test('source filters include database to avoid same-connection ambiguity',()=>{
 assert.deepEqual(filterTasks(tasks,{source:taskSourceKey(tasks[0])}).map(t=>t.id),['b']);
 assert.notEqual(taskSourceKey(tasks[0]),taskSourceKey(tasks[1]));
});
test('source target and query combine, clearing restores all tasks',()=>{
 assert.deepEqual(filterTasks(tasks,{source:taskSourceKey(tasks[0]),target:taskTargetKey(tasks[0]),query:'存货 WMMG'},labels).map(t=>t.id),['b']);
 assert.equal(filterTasks(tasks,{source:taskSourceKey(tasks[0]),target:taskTargetKey(tasks[1])}).length,0);
 assert.equal(filterTasks(tasks,{source:'',target:'',query:''}).length,3);
});
test('search includes labels aliases account IDs and ignores case',()=>{
 for(const query of ['wmmg','ACCOUNT1','存货组'])assert.deepEqual(filterTasks(tasks,{query},labels).map(t=>t.id),['b']);
 for(const query of ['db2 Materials','kingdee','存货档案','dbo'])assert.deepEqual(filterTasks(tasks,{query},labels).map(t=>t.id),['a']);
});
test('drafts without connections remain filterable',()=>{
 const options=taskFilterOptions(tasks,labels);
 assert.ok(options.sources.some(o=>o.label==='未配置来源'));assert.ok(options.targets.some(o=>o.label==='未配置目标'));
 assert.deepEqual(filterTasks(tasks,{source:taskSourceKey(tasks[2]),target:taskTargetKey(tasks[2])}).map(t=>t.id),['draft']);
});
test('options deduplicate without losing database identity',()=>{
 const options=taskFilterOptions([...tasks,tasks[0]],labels);assert.equal(options.sources.length,3);assert.equal(options.targets.length,3);
});
test('search excludes configuration and treats special characters literally',()=>{
 for(const query of ['not-searchable','[','<script>'])assert.equal(filterTasks(tasks,{query}).length,0);
});
test('stale selections do not silently broaden the result',()=>{
 assert.equal(filterTasks(tasks,{source:'deleted'}).length,0);assert.equal(filterTasks(tasks,{target:'deleted'}).length,0);
 assert.deepEqual(taskFilterOptions([]),{sources:[],targets:[]});
});

test('legacy form bridge does not restyle Element Plus inner inputs',async()=>{
 const {readFile}=await import('node:fs/promises');
 const css=await readFile(new URL('../src/shared/form-controls.css',import.meta.url),'utf8');
 assert.match(css,/:not\(\.el-input__inner\):not\(\.el-select__input\)/);
 for(const selector of css.split('{').map(part=>part.slice(part.lastIndexOf('}')+1))){
   if(selector.includes(':not(.el-input__inner)'))assert.ok(selector.includes(':not(.el-select__input)'));
 }
});
