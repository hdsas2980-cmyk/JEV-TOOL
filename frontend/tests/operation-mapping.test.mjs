import test from 'node:test';
import assert from 'node:assert/strict';
import {targetDirectorySummary,targetFieldPriority,addTargetMappings} from '../src/target-field-model.js';
import {createPickerSelection} from '../src/picker-selection.js';
import {targetDefaultState,detectTargetDefaults,syncTargetFields} from '../src/editor-model.js';
const field=(path,extra={})=>({path,scope:'header',value_type:'text',available:true,mapping_supported:true,...extra});
test('355 observed fields are not 355 operation parameters or mappings',()=>{
 const catalog={metadata_field_count:355,fields:[field('FNumber'),field('FName'),field('FParentId')]};
 const task={mappings:[]};assert.equal(targetDirectorySummary(catalog,[]).available,3);
 assert.equal(syncTargetFields(task,catalog).added,0);assert.deepEqual(task.mappings,[]);
});
test('multi-select only selects enabled visible items; selection survives filtering',()=>{
 const items=[{value:'a'},{value:'b',disabled:true},{value:'c'}],s=createPickerSelection(items,{multiple:true});
 s.selectVisible(items.slice(0,2));assert.deepEqual(s.result(),[items[0]]);s.toggle('c');assert.equal(s.result().length,2);
 s.clearVisible(items.slice(0,2));assert.deepEqual(s.result(),[items[2]]);s.toggle('b');assert.deepEqual(s.result(),[items[2]]);
});
test('bulk add preserves existing mappings and prevents case-insensitive duplicates',()=>{
 const original={target:'Model.Code',expression:{kind:'constant',value:'kept'},target_type:'text'};
 const task={mappings:[structuredClone(original)]};assert.equal(addTargetMappings(task,[field('model.code'),field('Model.Name'),field('Model.Name'),field('Model.Blob',{mapping_supported:false})]),1);
 assert.deepEqual(task.mappings[0],original);assert.equal(task.mappings.length,2);
});
test('required and business-needed priority is separate from optional fields',()=>{
 assert.equal(targetFieldPriority(field('Code',{requirement:{level:'interface_required',hard_required:true}})),0);
 assert.equal(targetFieldPriority(field('Org',{requirement:{level:'business_required'}})),1);
 assert.equal(targetFieldPriority(field('Note')),3);
});
test('documented target-generated defaults do not invent values or replace expressions',()=>{
 const f=field('GroupFieldKey',{default_evidence:{kind:'target_rule',api_omission_allowed:true,operation_source:'Kingdee.WebAPI'}});
 assert.equal(targetDefaultState(f).allowed,true);
 const task={mappings:[{target:'GroupFieldKey',expression:{kind:'constant',value:'Chosen'}}]};
 assert.deepEqual(detectTargetDefaults(task,{fields:[f]}),{selected:0,preserved:1});assert.equal(task.mappings[0].expression.value,'Chosen');
});


test('mapping markup keeps target paths/types read-only and preserves editor event hooks',async()=>{
 const {readFile}=await import('node:fs/promises');
 const view=await readFile(new URL('../src/mapping-view.js',import.meta.url),'utf8');
 assert.match(view,/data-edit-expression=/);assert.match(view,/data-mapping-row=/);
 assert.doesNotMatch(view,/data-path="mappings\/\$\{i\}\/(target|scope)"/);
 assert.match(view,/\!valueType\?/); // Unknown conversion only, never overwrite known target type.
 assert.match(view,/mappingRequirementDisplay/);assert.match(view,/mapping-nullability/);assert.match(view,/<th>允许为空<\/th>/);assert.doesNotMatch(view,/调整填写要求|data-path=\"mappings\/\$\{i\}\/required/);
 assert.doesNotMatch(view,/未验证协议|不是目标操作契约|无已确认默认值|约束待核对/);
});
