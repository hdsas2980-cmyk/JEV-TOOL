import test from 'node:test';
import assert from 'node:assert/strict';
import {targetRequirement,targetCanMap,targetPickerItems,targetRequiredActive} from '../src/target-field-model.js';
import {syncTargetFields,mappingChecks,localIssues} from '../src/editor-model.js';
const field=(extra={})=>({path:'Model.FCustom',available:true,mapping_supported:true,scope:'header',...extra});
test('historical required flags and form-required advice are not API required evidence',()=>{
 for(const f of [field({required:true}),field({requirement:{level:'recommended',hard_required:false}}),field({source:'legacy_protocol_hint',requirement:{level:'interface_required',hard_required:true}})])assert.equal(targetRequirement(f).required,false);
});
test('five requirement states retain distinct labels',()=>{
 const labels=['interface_required','conditional_required','recommended','optional','unknown'].map(level=>targetRequirement(field({requirement:{level,hard_required:level==='interface_required'}})).label);
 assert.equal(new Set(labels).size,5);
});
test('unresolved and unsupported fields remain visible but unselectable',()=>{
 const fields=[field(),field({path:null,observation_id:'duplicate',mapping_supported:false}),field({path:'Model.Binary',mapping_supported:false,mapping_limitation:'二进制'}),field({path:'Model.Hidden',ui:{new_visible:false}})];
 const items=targetPickerItems(fields);
 assert.equal(items.length,4);assert.deepEqual(items.map(i=>i.disabled),[false,true,true,false]);assert.ok(items[2].description.includes('二进制'));assert.equal(targetCanMap(fields[3]),true);
});
test('refresh preserves all existing mapping data including explicit conversion',()=>{
 const config={mappings:[{target:'Model.FCustom',scope:'header',target_type:'decimal',required:true,expression:{kind:'constant',value:2}}]};
 const before=structuredClone(config);
 const catalog={fields:[field({value_type:'text',required:false,requirement:{level:'recommended',hard_required:false}})]};
 assert.deepEqual(syncTargetFields(config,catalog),{added:0,updated:0});assert.deepEqual(config,before);
});
test('a required field in collection B is not activated by collection A',()=>{
 const f=field({path:'Model.B[].Code',scope:'detail',collection_paths:['Model.B[]'],requirement:{level:'interface_required',hard_required:true}});
 const config={mappings:[{target:'Model.A[].Code',scope:'detail',expression:{kind:'constant',value:'A'}}]};
 assert.equal(targetRequiredActive(f,config.mappings),false);assert.equal(mappingChecks(config,{fields:[f]}).required,0);assert.equal(syncTargetFields(config,{fields:[f]}).added,0);
});
test('GroupSave protocol hints explicitly identify missing target evidence',()=>{
 const item=targetPickerItems([field({path:'NewParameter',available:null,source:'legacy_protocol_hint'})])[0];
 assert.equal(item.disabled,false);assert.ok(!item.description.includes('未验证协议提示'));assert.ok(item.description.includes('按业务选择'));
});

test('unverified operation hints do not reject additional user parameter paths',()=>{
 const config={mappings:[{target:'ExtensionParameter',expression:{kind:'constant',value:'x'}}]};
 const type={field_authority:'unverified_hints',fields:[field({path:'FNumber',source:'legacy_protocol_hint'})]};
 assert.ok(!localIssues(config,{type}).some(issue=>issue.message.includes('不属于当前目标')));
});

test('target definitions are read-only; conversion is not a target-type selector',async()=>{
 const {readFile}=await import('node:fs/promises');
 const source=await readFile(new URL('../src/mapping-view.js',import.meta.url),'utf8');
 assert.ok(!source.includes('data-path="mappings/${i}/target"'));
 assert.ok(!source.includes('data-path="mappings/${i}/scope"'));
 assert.ok(source.includes('目标类型'));
 assert.ok(source.includes('!valueType?'));
 assert.ok(source.includes('第${i+1}行值转换'));
});

test('task nonempty conversion check is shown separately from target requirement',async()=>{
 const {readFile}=await import('node:fs/promises');
 const source=await readFile(new URL('../src/mapping-view.js',import.meta.url),'utf8');
 assert.ok(source.includes('本任务的空值检查，不代表目标接口必填'));
 assert.ok(source.includes('第${i+1}行任务非空检查'));
});
