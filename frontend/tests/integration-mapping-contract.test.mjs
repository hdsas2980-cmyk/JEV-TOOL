import test from 'node:test';
import assert from 'node:assert/strict';
import {expressionText,filterText,targetDefaultState,detectTargetDefaults,unmappedTargetFields,localIssues} from '../src/editor-model.js';
const field=value=>({kind:'field',value});
const constant=value=>({kind:'constant',value});
const node=(kind,value,...args)=>({kind,value,args});
test('NX style uses infix conditions and only precedence parentheses',()=>{
 const a=node('comparison','eq',field('WMMG.ReportStatus'),constant(1));
 const b=node('comparison','eq',field('WMMG.pmgID'),constant(''));
 const c=node('comparison','gt',field('WMMG.kdCode2'),constant(0));
 assert.equal(filterText([a,node('function','或者',b,c)]),"WMMG.ReportStatus = 1 并且 (WMMG.pmgID = '' 或者 WMMG.kdCode2 > 0)");
 assert.equal(expressionText(node('function','条件取值',b,constant(0),field('WMMG.kdCode2'))),"条件取值(WMMG.pmgID = '', 0, WMMG.kdCode2)");
 assert.equal(filterText([]),'');
});
test('arithmetic right branches, unary and quotes remain lossless',()=>{
 assert.equal(expressionText(node('function','sub',field('a'),node('function','sub',field('b'),field('c')))),'a - (b - c)');
 assert.equal(expressionText(node('function','div',field('a'),node('function','mul',field('b'),field('c')))),'a / (b * c)');
 assert.equal(expressionText(node('function','取负',node('function','add',field('a'),field('b')))),'-(a + b)');
 assert.equal(expressionText(constant("a'\\b")),"'a\\'\\\\b'");
});
test('defaults require explicit live evidence; false and zero are valid',()=>{
 for(const value of [null,undefined,'','  ',{},[]])assert.equal(targetDefaultState({available:true,metadata_default:value}).allowed,false);
 for(const value of [false,0,'False','0'])assert.equal(targetDefaultState({available:true,metadata_default:value,default_evidence:{api_omission_allowed:true,source:"target.operation"}}).allowed,true);
 assert.equal(targetDefaultState({metadata_default:0}).allowed,false);
 assert.equal(targetDefaultState({available:false,metadata_default:0}).allowed,false);
 assert.equal(targetDefaultState({available:true,metadata_default:0,deprecated_path:'new'}).allowed,false);
});
test('detect defaults only checks eligible blank mappings; preserves expressions and cancelability',()=>{
 const type={fields:['a','b','c'].map(path=>({path,available:true,metadata_default:false,default_evidence:{api_omission_allowed:true,source:"target.operation"}}))};
 const config={mappings:[{target:'a',expression:field('')},{target:'b',expression:constant(null)},{target:'c',expression:field('source.code')},{target:'unknown',expression:field('')}]};
 assert.deepEqual(detectTargetDefaults(config,type),{selected:1,preserved:2});
 assert.equal(config.mappings[0].use_target_default,true);
 assert.equal(config.mappings[1].use_target_default,undefined);
 config.mappings[0].use_target_default=false;
 assert.equal(config.mappings[0].use_target_default,false);
 assert.deepEqual(unmappedTargetFields(config,{fields:[...type.fields,{path:'parent',label:'父级'},{path:'old',available:false}]}).map(f=>f.path),['parent']);
});
test('legacy invalid default remains visible but cannot pass local checks',()=>{
 const config={mappings:[{target:'GroupFieldKey',use_target_default:true}],target_options:{}};
 assert.ok(localIssues(config,{type:{fields:[{path:'GroupFieldKey'}]}}).some(issue=>issue.message.includes('未确认目标默认值')));
 assert.equal(config.mappings[0].use_target_default,true);
});


test('target mapping does not impose a material-group parent-specific workflow',async()=>{
 const {readFile}=await import('node:fs/promises');
 const source=await readFile(new URL('../src/task-editor.js',import.meta.url),'utf8');
 assert.ok(!source.includes("draft.target_type==='material_group'&&!draft.mappings.some(row=>row.target==='FParentId')"));
});

test('unknown API omission is warned without inventing a local prohibition',()=>{
 for(const evidence of [undefined,{}, {api_omission_allowed:true}])
  assert.equal(targetDefaultState({available:true,metadata_default:0,default_evidence:evidence}).allowed,true);
});

test('target can explicitly forbid omitted fields',()=>{
 assert.equal(targetDefaultState({available:true,metadata_default:0,default_evidence:{api_omission_allowed:false}}).allowed,false);
 assert.match(targetDefaultState({available:true,metadata_default:0}).reason,/尚未确认/);
});
