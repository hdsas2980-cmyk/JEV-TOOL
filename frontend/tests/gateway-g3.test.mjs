import fs from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';
import {parameterDefault, serializedParameter, mappingReferences, logSearchParams, gatewayDocs, documentationExamples, logTrend} from '../src/gateway/g3.js';
import {endpointPayload, editorProblem, sampleValues} from '../src/gateway/model.js';
const endpoint={id:'one',name:'仓库',path:'test/warehouses',method:'POST',source_id:'local',group_id:'default',sql:'SELECT :active',private:true,enabled:false,parameters:[{name:'active',type:'integer',required:true,default:0}],description:'说明'};
for(const [type,text,expected] of [['integer','0',0],['boolean','false',false],['string','', ''],['string','  ','  '],['number','0.25',0.25]])test(`explicit ${type} default ${JSON.stringify(text)} survives`,()=>{
  const p={name:'x',type,required:true,_defaultEnabled:true,_defaultText:text};assert.equal(parameterDefault(p),expected);assert.equal(serializedParameter(p).default,expected);assert.equal(endpointPayload({...endpoint,parameters:[p]}).parameters[0].default,expected);
});
for(const [type,text] of [['integer',''],['integer','1.5'],['integer','9007199254740993'],['number','NaN'],['number','Infinity'],['number','0xff'],['boolean','0'],['boolean','False']])test(`reject ${type} invalid default ${text}`,()=>assert.throws(()=>parameterDefault({type,_defaultEnabled:true,_defaultText:text})));
test('disable default strips transient UI and null remains disabled',()=>{
  assert.equal(parameterDefault({type:'integer',default:3,_defaultEnabled:false}),null);
  const p=endpointPayload({...endpoint,parameters:[{...endpoint.parameters[0],_defaultEnabled:false,_defaultText:'bad'}]}).parameters[0];assert.equal(p.default,null);assert.ok(!('_defaultText' in p));
});
test('typed default has field-level editor error and sample does not mutate definition',()=>{
  const p={name:'active',type:'integer',required:true,_defaultEnabled:true,_defaultText:'no'};assert.equal(editorProblem({...endpoint,max_rows:10,parameters:[p]},'save').id,'param-default-0');
  const before=structuredClone(endpoint.parameters);sampleValues(endpoint.parameters);assert.deepEqual(endpoint.parameters,before);
});
test('mapping foreign ids does not auto-select same-looking local ids',()=>{
  assert.deepEqual(mappingReferences({format:'jev-gateway-v1',endpoints:[endpoint,{...endpoint,id:'two'}]}),{sources:['local'],groups:['default']});
  assert.throws(()=>mappingReferences({format:'java',endpoints:[endpoint]}));assert.throws(()=>mappingReferences({format:'jev-gateway-v1',endpoints:[]}));
});
test('logs query bound and local dates converted UTC',()=>{
  const p=new URLSearchParams(logSearchParams({query:"' OR 1=1",status:'success',from:'2026-11-25T10:00:00+08:00'},2));assert.equal(p.get('query'),"' OR 1=1");assert.equal(p.get('start'),'2026-11-25T02:00:00.000Z');assert.equal(p.get('page'),'2');assert.throws(()=>logSearchParams({from:'bad'}));assert.throws(()=>logSearchParams({from:'2026-11-26',to:'2026-11-25'}));
});
test('selected docs contain only chosen interfaces and never mutate publish state',()=>{
  const before=structuredClone(endpoint);const text=gatewayDocs([endpoint],'http://localhost:8878');assert.ok(text.includes('共 1 个接口'));assert.ok(text.includes('requests.post'));assert.ok(text.includes('JEV_JWT'));assert.ok(text.includes('未上线'));assert.deepEqual(endpoint,before);assert.throws(()=>gatewayDocs([],'http://localhost'));
});
test('html documents escape content and provide no executable scripts',()=>{
  const text=gatewayDocs([{...endpoint,name:'<script>alert(1)</script>',description:'<img src=x onerror=alert(1)>',parameters:[{name:'q',type:'string',default:"'</pre><script>bad</script>",description:'a|b'}]}],'http://localhost','html');assert.ok(!text.includes('<script>'));assert.ok(!text.includes('<img'));assert.ok(text.includes('&lt;script&gt;'));assert.ok(text.includes('Python'));
});
test('markdown escapes tables, code fences and shell quote defaults',()=>{
  const text=gatewayDocs([{...endpoint,description:'<script>evil</script>\n# title',parameters:[{name:'q',type:'string',default:"it's ``` tricky",description:'a|b'}]}],'http://localhost');assert.ok(text.includes('a\\|b'));assert.ok(text.includes('&lt;script&gt;'));assert.ok(text.includes('````bash'));assert.ok(text.includes("'\"'\"'"));
});
test('GET curl has encoded values and Python explicit auth',()=>{
  const ex=documentationExamples({...endpoint,method:'GET',private:false},'http://localhost');assert.ok(ex.curl.includes('?active=0'));assert.ok(ex.curl.includes('Authorization: Bearer $JEV_JWT'));assert.ok(ex.python.includes('params=values'));assert.ok(ex.python.includes('Authorization'));
});
test('real trend empty boundary and escaped SVG labels',()=>{
  assert.ok(!logTrend([]).includes('<svg'));const value=logTrend([{hour:'2026-11-25T01:00:00Z',total:4,success:3,errors:1}]);assert.ok(value.includes('4次 / 成功3'));assert.ok(value.includes('<circle'));assert.ok(value.includes('UTC'));
});

test('execute/save never silently add missing test values or drop unknown keys',()=>{
  const view=fs.readFileSync(new URL('../src/gateway/workspace.js',import.meta.url),'utf8');
  assert.match(view,/async function parseDraft\(fillExamples=false\)/);
  assert.match(view,/if\(fillExamples\)\{/);
  assert.match(view,/await parseDraft\(name==='parse'\)/);
});
