import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {validateArray,arrayTypes,arrayExample,arrayHint,wireValues,arrayContract} from '../src/gateway/arrays.js';
import {parameterDefault,documentationExamples,gatewayDocs} from '../src/gateway/g3.js';
import {sampleValues,endpointPayload,parameterSchema} from '../src/gateway/model.js';
import {httpRequest} from '../src/gateway/g5.js';
for(const [type] of arrayTypes)test(type+' default/sample/wire roundtrip',()=>{
 const values=arrayExample(type),p={name:'items',type,required:true,default:values};
 assert.deepEqual(parameterDefault(p),values);
 assert.deepEqual(parameterDefault({...p,_defaultText:JSON.stringify(values)}),values);
 assert.deepEqual(endpointPayload({parameters:[p]}).parameters[0].default,values);
 assert.deepEqual(sampleValues([{name:'items',type}]),{items:values});
 assert.match(arrayHint(p),/2 项/);
 for(const endpoint of [{method:'GET'},{method:'POST',request_format:'form'},{method:'POST',request_format:'json'}]){
  const cfg={...endpoint,path:'arrays',parameters:[p]},request=httpRequest(cfg,{items:values});
  const actual=endpoint.method==='GET'?JSON.parse(new URL(request.path,'http://local').searchParams.get('items')):endpoint.request_format==='form'?JSON.parse(new URLSearchParams(request.options.body).get('items')):JSON.parse(request.options.body).items;
  assert.deepEqual(actual,values);
  const docs=documentationExamples(cfg,'http://local');
  if(endpoint.method==='GET'||endpoint.request_format==='form')assert.match(docs.python,/json.dumps\(value/);
  assert.match(gatewayDocs([{...cfg,name:'arrays'}],'http://local'),/单键JSON数组/);
  assert.match(gatewayDocs([{...cfg,name:'arrays'}],'http://local','html'),/单键JSON数组/);
 }
});
for(const value of [[],null,{},'1,2',[null],[true],[[1]],[{}],new Array(101).fill(1)])test('invalid array '+JSON.stringify(value),()=>assert.throws(()=>validateArray('array_integer',value)));
for(const [type,value] of [['array_integer',[9007199254740992]],['array_integer',['9223372036854775808']],['array_integer',['-9223372036854775809']],['array_integer',['1.0']],['array_integer',[' 1']],['array_number',['1e39']],['array_number',['1e-39']],['array_number',['1'.repeat(39)]],['array_number',['NaN']],['array_number',[' 1']],['array_date',['2023-02-29']],['array_date',['0000-01-01']],['array_string',['x'.repeat(4001)]],['array_string',[1]],['array_string',['\ud800']]])test('invalid element '+type+JSON.stringify(value),()=>assert.throws(()=>validateArray(type,value),/第1项/));
test('precision and whitespace preserved',()=>{
 assert.deepEqual(validateArray('array_integer',['-9223372036854775808','9223372036854775807']),['-9223372036854775808','9223372036854775807']);
 assert.deepEqual(validateArray('array_number',['12345678901234567890.123456789012345678']),['12345678901234567890.123456789012345678']);
 assert.deepEqual(validateArray('array_string',['','  x  ',"'); DROP TABLE t;--"]),['','  x  ',"'); DROP TABLE t;--"]);
 assert.doesNotThrow(()=>validateArray('array_string',['😀'.repeat(4000)]));
});
test('optional/default/errors and byte budgets',()=>{
 assert.throws(()=>parameterDefault({name:'a',type:'array_integer',required:false}),/默认值/);
 assert.equal(parameterDefault({name:'a',type:'array_integer',required:true}),null);
 assert.throws(()=>parameterDefault({type:'array_integer',_defaultEnabled:true,_defaultText:'[1,]'}),/JSON/);
 assert.match(arrayHint({type:'array_integer',_defaultEnabled:true,_defaultText:'[1,"bad"]'}),/第2项/);
 assert.throws(()=>validateArray('array_string',Array(8).fill('中'.repeat(3000))),/64,000/);
 const parameters=Array.from({length:6},(_,i)=>({name:'a'+i,type:'array_integer'}));
 assert.throws(()=>wireValues({parameters},Object.fromEntries(parameters.map(p=>[p.name,Array(100).fill(1)]))),/500/);
});
test('undeclared arrays not silently comma encoded; scalar JSON strings untouched',()=>{
 assert.throws(()=>httpRequest({method:'GET',path:'x',parameters:[]},{x:[1,2]}));
 assert.deepEqual(wireValues({parameters:[{name:'x',type:'string'}]},{x:'[1,2]'}),{x:'[1,2]'});
 assert.match(arrayContract,/900/);
});
test('UI keeps existing editor and adds four choices, hint and default JSON serialization',()=>{
 const source=fs.readFileSync(new URL('../src/gateway/workspace.js',import.meta.url),'utf8');
 assert.match(source,/\.\.\.arrayTypes/);assert.match(source,/JSON.stringify\(p.default\)/);
 assert.match(source,/data-array-hint/);assert.match(source,/hint.textContent=arrayHint/);
});

test('parse infers arrays while preserving explicit definitions',()=>{
 const inferred=parameterSchema(['ids','prices','days','words'],[],{ids:[1,2],prices:[1.25],days:['2024-02-29'],words:['a']});
 assert.deepEqual(inferred.map(p=>p.type),['array_integer','array_number','array_date','array_string']);
 assert.deepEqual(parameterSchema(['ids'],[{name:'ids',type:'array_number',default:['1.2']}],{ids:[1,2]}),[{name:'ids',type:'array_number',default:['1.2']}]);
});
