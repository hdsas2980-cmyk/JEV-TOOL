import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {endpointPayload} from '../src/gateway/model.js';
import {gatewayDocs} from '../src/gateway/g3.js';
import {queryResultHtml, resultSelection, responseContract} from '../src/gateway/g6.js';

const set=(index,rows=[],truncated=false)=>({index,columns:['name'],rows,row_count:rows.length,truncated});
const result={result_sets:[set(1,[{name:'仓库一'}]),set(2,[],true),set(3)],row_count:1,truncated:true,committed:false,duration_ms:12,trace_id:'safe'};

test('multi flag survives payload whitelist while UI selection does not',()=>{
 const payload=endpointPayload({name:'a',multiple_queries:true,resultSet:2,result:result,sql:'SELECT 1; SELECT 2'});
 assert.equal(payload.multiple_queries,true);assert.ok(!('resultSet' in payload));assert.ok(!('result' in payload));
 assert.ok(!('multiple_queries' in endpointPayload({name:'old'})));
});
test('result selection clamps to existing result and defaults after new run',()=>{
 assert.equal(resultSelection(result,1).current.index,2);
 assert.equal(resultSelection(result,99).index,2);assert.equal(resultSelection(result,-1).index,0);
 assert.equal(resultSelection(result,NaN).index,0);assert.equal(resultSelection(result).index,0);
 assert.equal(resultSelection(null).sets.length,0);assert.equal(resultSelection({error:'bad'}).sets.length,0);
});
test('multi result tabs expose selected, per set rows, total and keyboard relationships',()=>{
 const html=queryResultHtml(result,'table',1);
 assert.equal((html.match(/role="tab"/g)||[]).length,3);assert.match(html,/共 1 行/);
 assert.match(html,/result-tab-1" role="tab" aria-selected="true"/);
 assert.match(html,/aria-labelledby="result-tab-1"/);assert.match(html,/总行数预算已用完/);
 assert.ok(!html.includes('仓库一'));assert.match(html,/按 SQL 顺序分配/);
});
test('empty and truncated are distinct; single response remains tab free',()=>{
 assert.match(queryResultHtml(result,'table',2),/没有匹配数据/);
 const single={...set(1,[{name:'one'}]),duration_ms:0};const html=queryResultHtml(single);
 assert.ok(!html.includes('role="tab"'));assert.match(html,/one/);
});
test('JSON mode renders the whole response, not only active set',()=>{
 const html=queryResultHtml(result,'json',2);assert.match(html,/result_sets/);assert.match(html,/仓库一/);
 assert.ok(!html.includes('role="tab"'));
});
test('error branch never renders previous partial sets',()=>{
 const html=queryResultHtml({...result,error:'第二条失败'});assert.match(html,/role="alert"/);assert.ok(!html.includes('仓库一'));assert.ok(!html.includes('执行成功'));
});
test('all database fields and error text stay escaped',()=>{
 const html=queryResultHtml({result_sets:[{...set(1,[{'<column>':'<value>'}]),columns:['<column>']}],row_count:1,duration_ms:1});
 assert.ok(!html.includes('<column>'));assert.match(html,/&lt;column&gt;/);assert.match(html,/&lt;value&gt;/);
 assert.match(queryResultHtml({error:'<failure>'}),/&lt;failure&gt;/);
});
test('controlled DML response still shows committed count',()=>{
 assert.match(queryResultHtml({committed:true,affected_rows:2,row_count:2,duration_ms:5}),/已提交 2 行变更/);
});
test('docs expose opt in response contract and aggregate budgets per endpoint',()=>{
 const endpoint={name:'multi',path:'g6/multi',method:'GET',mode:'query',multiple_queries:true,max_rows:50,parameters:[]};
 for(const format of ['markdown','html']){
  const docs=gatewayDocs([endpoint,{...endpoint,name:'single',multiple_queries:false}],'http://localhost',format);
  assert.match(docs,/result_sets/);assert.match(docs,/50 行上限/);assert.match(docs,/不返回部分结果/);assert.match(docs,/保持原响应结构/);
 }
 assert.match(responseContract({mode:'command'}),/失败回滚/);
});
test('editor opts in, sends parse flag, clears stale success and supports keyboard tabs',()=>{
 const text=fs.readFileSync(new URL('../src/gateway/workspace.js',import.meta.url),'utf8');
 assert.match(text,/multiple_queries:false/);assert.match(text,/id="ep-multiple"/);
 assert.match(text,/multiple_queries:state.draft.multiple_queries/);
 assert.match(text,/state.result=null;state.resultSet=0/);assert.match(text,/ArrowLeft.*ArrowRight.*Home.*End/);
 assert.match(text,/state.draft.multiple_queries=false/);
});

test('result labels separate ordinal from row count for accessible reading',()=>{
 assert.match(queryResultHtml(result),/结果 1<span> · 1 行/);
});
