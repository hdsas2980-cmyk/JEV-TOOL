import test from 'node:test';
import assert from 'node:assert/strict';
import {draftSavePayload,mappingTargetDisplay,localIssues} from '../src/editor-model.js';
const unit={fields:[{path:'Model.SubHeadEntity.FCurrentUnitId.FNumber',label:'当前单位'}]};
const group={field_authority:'target',fields:[{path:'Model.FNumber',label:'编码',required:true}]};
test('partial draft preserves empty mappings and unparsed filter text',()=>{
 const config={id:'draft',name:'',mappings:[{target:'',expression:{kind:'field',value:''}}],filters:[],version:1};
 const value=draftSavePayload(config,{step:'mapping',filterText:'s.code = ',filterDirty:true});
 assert.deepEqual(value.mappings,config.mappings);assert.deepEqual(value.editor_state,{step:'mapping',filter_text:'s.code = ',filter_dirty:true});
 assert.equal(config.editor_state,undefined);
});
test('current target shows Chinese description and separate technical path',()=>{
 const result=mappingTargetDisplay({target:'model.fnumber'},group,[unit]);
 assert.equal(result.label,'编码');assert.equal(result.warning,'');assert.equal(result.field,group.fields[0]);
});
test('stale object mapping keeps a known label but cannot masquerade as current field',()=>{
 const row={target:'Model.SubHeadEntity.FCurrentUnitId.FNumber',expression:{kind:'field',value:'s.unit'}};
 const before=structuredClone(row),result=mappingTargetDisplay(row,group,[unit,group]);
 assert.equal(result.label,'当前单位');assert.match(result.warning,/不属于当前/);assert.equal(result.field,undefined);assert.deepEqual(row,before);
});
test('unknown and unavailable fields explain resolution instead of repeating path',()=>{
 assert.equal(mappingTargetDisplay({target:'Model.X'},group).label,'未识别目标字段');
 assert.equal(mappingTargetDisplay({target:''},group).label,'选择目标字段');
 assert.match(mappingTargetDisplay({target:'Model.FNumber'},{fields:[{...group.fields[0],available:false}]}).warning,/不可用/);
});
test('old object mappings are local issues, not deleted from draft save',()=>{
 const config={id:'draft',mappings:[{target:unit.fields[0].path,expression:{kind:'field',value:'s.unit'}}]};
 assert.ok(localIssues(config,{type:group}).some(issue=>issue.step==='mapping'&&issue.message.includes('当前目标')));
 assert.equal(draftSavePayload(config).mappings.length,1);
});

test('current technical-only label uses descriptive catalog label without losing validity',()=>{
 const type={fields:[{path:unit.fields[0].path,label:unit.fields[0].path}]};
 const result=mappingTargetDisplay({target:unit.fields[0].path},type,[unit]);
 assert.equal(result.label,'当前单位');assert.equal(result.field,type.fields[0]);assert.equal(result.warning,'');
});

test('editor save never runs publish validation or requires filter parsing',async()=>{
 const {readFile}=await import('node:fs/promises');const source=await readFile(new URL('../src/task-editor.js',import.meta.url),'utf8');
 const action=source.slice(source.indexOf("if(action==='save'||action==='save-close')"),source.indexOf("if(action==='publish'||action==='discard-draft')"));
 assert.ok(action.includes('draftSavePayload'));assert.ok(action.includes("if(saved&&action==='save-close')closeEditor()"));
 assert.ok(!action.includes('parseFilters('));assert.ok(!action.includes('showIssues('));
 assert.ok(source.includes("draft.editor_state?.step||startStep"));
 assert.ok(source.includes("querySelectorAll('button, input, select, textarea')"));
});
