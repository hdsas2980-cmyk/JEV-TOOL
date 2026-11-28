import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {isDateValue,httpRequest,requestEncoding,rankingTables} from '../src/gateway/g5.js';
import {parameterDefault,logSearchParams,documentationExamples,gatewayDocs} from '../src/gateway/g3.js';
import {endpointPayload} from '../src/gateway/model.js';

for(const value of ['2024-02-29','0001-01-01','9999-12-31'])test('valid ISO date '+value,()=>assert.equal(isDateValue(value),true));
for(const value of ['2023-02-29','1900-02-29','0000-01-01','2026-13-01','2026-11-31','2026-1-01','2026-11-25T00:00:00Z',' 2026-11-25',20261125,null])test('invalid date '+value,()=>assert.equal(isDateValue(value),false));
test('date editor default validates exact format',()=>{
 assert.equal(parameterDefault({type:'date',_defaultEnabled:true,_defaultText:'2024-02-29'}),'2024-02-29');
 assert.throws(()=>parameterDefault({type:'date',_defaultEnabled:true,_defaultText:'2023-02-29'}));
});
const form={method:'POST',request_format:'form',path:'g5/form',parameters:[],private:false,name:'表单',source_id:'src',group_id:'default',sql:'SELECT 1'};
test('form request percent encoding, blank, zero, false',()=>{
 const request=httpRequest(form,{s:'中文 + % &=',empty:'',n:0,b:false},{Authorization:'Bearer placeholder'});
 assert.equal(request.path,'/g/g5/form');assert.ok(request.options.headers['Content-Type'].startsWith('application/x-www-form-urlencoded'));
 assert.deepEqual(Object.fromEntries(new URLSearchParams(request.options.body)),{s:'中文 + % &=',empty:'',n:'0',b:'false'});
 assert.equal(request.options.headers.Authorization,'Bearer placeholder');assert.equal(requestEncoding(form),'application/x-www-form-urlencoded');
});
for(const value of [null,[],{}])test('form refuses implicit null/container '+JSON.stringify(value),()=>assert.throws(()=>httpRequest(form,{s:value})));
test('GET and JSON retain previous wire behavior',()=>{
 assert.equal(httpRequest({...form,method:'GET'},{s:'a+b'}).path,'/g/g5/form?s=a%2Bb');
 const request=httpRequest({...form,request_format:'json'},{n:0,s:null});assert.equal(request.options.body,'{"n":0,"s":null}');
 assert.equal(request.options.headers['Content-Type'],'application/json');
 assert.equal(endpointPayload(form).request_format,'form');
});
test('docs generate form rather than JSON examples',()=>{
 const endpoint={...form,parameters:[{name:'b',type:'boolean',default:false},{name:'d',type:'date',default:'2024-02-29'}]};
 const examples=documentationExamples(endpoint,'http://localhost');assert.ok(examples.curl.includes('application/x-www-form-urlencoded'));assert.match(examples.curl,/b=false/);assert.match(examples.python,/data=values/);assert.ok(examples.python.includes('str(value).lower'));
 const docs=gatewayDocs([endpoint],'http://localhost');assert.match(docs,/YYYY-MM-DD/);assert.match(docs,/2024/);
});
test('scope and IP remain literal bound log filters',()=>{
 const params=new URLSearchParams(logSearchParams({scope:'http',client_ip:"' OR 1=1"}));assert.equal(params.get('scope'),'http');assert.equal(params.get('client_ip'),"' OR 1=1");
});
test('rankings show honest empty states and escape all labels',()=>{
 assert.equal((rankingTables().match(/无匹配记录/g)||[]).length,4);
 const html=rankingTables({apps:[{key:'<script>',total:2}],duration:[{key:'<img>',avg_duration_ms:12.5}]},x=>x);
 assert.ok(!html.includes('<script>'));assert.ok(!html.includes('<img>'));assert.match(html,/12.5 ms/);assert.match(html,/&lt;script&gt;/);
});
test('UI isolates HTTP and preview, displays audit health and direct IP',()=>{
 const view=fs.readFileSync(new URL('../src/gateway/workspace.js',import.meta.url),'utf8');
 assert.match(view,/logFilters:{scope:"http"}/);assert.match(view,/log-client_ip/);assert.match(view,/日志来源/);assert.match(view,/不改写HTTP结果/);assert.match(view,/不信任转发头/);assert.ok(view.includes('p.audit?.dropped'));
});
