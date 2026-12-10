import test from 'node:test';
import assert from 'node:assert/strict';
import {filterTasks,taskFilterOptions,taskSourceKey,taskTargetKey} from '../src/task-list-model.js';
const tasks=[
 {id:'b',name:'存货组同步',source_id:'nx',source_database:'DB1',target_type:'material_group',target_profile_id:'kd-a',target_account:'account1',source_entities:[{name:'WMMG'}]},
 {id:'a',name:'物料同步',source_id:'nx',source_database:'DB2',target_type:'material',target_profile_id:'kd-a',source_entities:[{name:'WMM',alias:'materials',schema:'dbo'}]},
 {id:'other',name:'备用存货组',source_id:'other-nx',source_database:'DB1',target_type:'material_group',target_profile_id:'kd-b',target_account:'account1'},
 {id:'draft',name:'未完成任务',source_id:'',target_type:'material',source_entities:[],target_options:{password:'not-searchable'}},
];
const labels={material_group:'存货组',material:'存货档案'};
const connections={sources:[{id:'nx',name:'NX 主连接'},{id:'other-nx',name:'备用来源'}],targets:[{id:'kd-a',name:'金蝶主链接'},{id:'kd-b',name:'金蝶备用链接'}]};
const ids=(filters)=>filterTasks(tasks,filters,labels,connections).map(task=>task.id);

test('filters preserve server creation order and never mutate tasks',()=>{
 const snapshot=structuredClone(tasks);
 assert.deepEqual(filterTasks(tasks),tasks);assert.notEqual(filterTasks(tasks),tasks);assert.deepEqual(tasks,snapshot);
});
test('source groups by source link ID across databases, not by database name',()=>{
 assert.equal(taskSourceKey(tasks[0]),taskSourceKey(tasks[1]));
 assert.notEqual(taskSourceKey(tasks[0]),taskSourceKey(tasks[2]));
 assert.deepEqual(ids({source:taskSourceKey(tasks[0])}),['b','a']);
});
test('target groups by target link ID across objects, not by object or account',()=>{
 assert.equal(taskTargetKey(tasks[0]),taskTargetKey(tasks[1]));
 assert.notEqual(taskTargetKey(tasks[0]),taskTargetKey(tasks[2]));
 assert.deepEqual(ids({target:taskTargetKey(tasks[0])}),['b','a']);
 assert.deepEqual(ids({target:taskTargetKey(tasks[2])}),['other']);
});
test('source, target and query combine, clearing restores all tasks',()=>{
 assert.deepEqual(ids({source:taskSourceKey(tasks[0]),target:taskTargetKey(tasks[0]),query:'存货 WMMG'}),['b']);
 assert.deepEqual(ids({source:taskSourceKey(tasks[0]),target:taskTargetKey(tasks[2])}),[]);
 assert.deepEqual(ids({source:'',target:'',query:''}),['b','a','other','draft']);
});
test('search includes explicit link and object names, aliases and account IDs and ignores case',()=>{
 for(const query of ['wmmg','NX 主连接 存货组','ACCOUNT1 WMMG'])assert.deepEqual(ids({query}),['b']);
 for(const query of ['db2 Materials','金蝶主链接 dbo','存货档案 dbo','kd-a dbo'])assert.deepEqual(ids({query}),['a']);
});
test('drafts without links remain filterable even if they have a target object',()=>{
 const options=taskFilterOptions(tasks,connections);
 assert.ok(options.sources.some(o=>o.label==='未绑定来源链接'));assert.ok(options.targets.some(o=>o.label==='未绑定目标链接'));
 assert.deepEqual(ids({source:taskSourceKey(tasks[3]),target:taskTargetKey(tasks[3])}),['draft']);
});
test('options deduplicate links by ID, display names and disambiguate name collisions',()=>{
 const options=taskFilterOptions([...tasks,tasks[0]],connections);
 assert.equal(options.sources.length,3);assert.equal(options.targets.length,3);
 assert.equal(options.sources.find(o=>o.value===taskSourceKey(tasks[0])).label,'NX 主连接');
 assert.equal(options.targets.find(o=>o.value===taskTargetKey(tasks[0])).label,'金蝶主链接');
 const duplicates=taskFilterOptions(tasks,{targets:connections.targets.map(t=>({...t,name:'金蝶'}))});
 assert.ok(duplicates.targets.some(o=>o.label==='金蝶 · kd-b'));
 assert.ok(taskFilterOptions(tasks).targets.some(o=>o.label==='kd-a'));
});
test('search excludes configuration and treats special characters literally',()=>{
 for(const query of ['not-searchable','[','<script>'])assert.equal(ids({query}).length,0);
});
test('stale selections do not silently broaden the result',()=>{
 assert.deepEqual(ids({source:'deleted'}),[]);assert.deepEqual(ids({target:'deleted'}),[]);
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
