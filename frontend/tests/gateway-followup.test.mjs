import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {EditorState} from '@codemirror/state';
import {CompletionContext} from '@codemirror/autocomplete';
import {sql, schemaCompletionSource, keywordCompletionSource} from '@codemirror/lang-sql';
import {dialectFor, tableKey, quoteIdentifier, quoteTable, schemaFor, referencedTables, parameterCompletion, completionSources} from '../src/gateway/sql-support.js';
import {formatSql} from '../src/gateway/sql-format.js';
import {createMetadataCache} from '../src/gateway/metadata-cache.js';
import {filterEndpoints, pageItems, filterLogs, selectExport} from '../src/gateway/model.js';

const tables=[{schema:'dbo',name:'warehouses'},{schema:'dbo',name:'units'},{schema:'audit',name:'warehouses'},{schema:'main',name:'验证 仓库'}];
const columns={'dbo.warehouses':[{name:'code',type:'nvarchar'},{name:'name',type:'nvarchar'}],'dbo.units':[{name:'precision',type:'int'}]};
function context(text,driver='sqlserver',pos=text.length){return new CompletionContext(EditorState.create({doc:text,extensions:[sql({dialect:dialectFor(driver)})]}),pos,true);}
const tick=()=>new Promise(resolve=>setImmediate(resolve));

test('SQL dialect exposes actual keyword completion',()=>{
  assert(keywordCompletionSource(dialectFor('sqlserver'),true)(context('SEL')).options.some(x=>x.label==='SELECT'));
});
test('schema completion handles schema table names and a common FROM alias',()=>{
  const complete=schemaCompletionSource({dialect:dialectFor('sqlserver'),schema:schemaFor(tables,columns),defaultSchema:'dbo'});
  assert(complete(context('SELECT * FROM war')).options.some(x=>x.label==='warehouses'));
  assert(complete(context('SELECT w. FROM dbo.warehouses AS w','sqlserver',9)).options.some(x=>x.label==='code'));
  assert(complete(context('SELECT * FROM dbo.')).options.some(x=>x.label==='units'));
});
test('SQL references ignore strings comments and select schema with no cross-source fallback',()=>{
  const sql="SELECT 'FROM audit.warehouses' /* JOIN dbo.units */ FROM [dbo].[warehouses] w JOIN dbo.units u ON 1=1 -- FROM nope";
  assert.deepEqual(referencedTables(sql,tables,'sqlserver'),['dbo.warehouses','dbo.units']);
  assert.deepEqual(referencedTables('select * from warehouses',tables,'sqlserver'),['dbo.warehouses']);
  assert.deepEqual(referencedTables('select * from missing.warehouses',tables,'sqlserver'),[]);
  assert.deepEqual(referencedTables('select * from "验证 仓库"',tables,'sqlite'),['验证 仓库']);
});
test('metadata hint scan is bounded at eight tables',()=>{
  const many=Array.from({length:20},(_,i)=>({schema:'dbo',name:'t'+i}));
  assert.equal(referencedTables('SELECT * FROM t0 '+many.slice(1).map(t=>'JOIN '+t.name+' ON 1=1').join(' '),many,'sqlserver').length,8);
});
test('identifier insertion quotes safely rather than SQL-fragment concatenation',()=>{
  assert.equal(quoteIdentifier('a]b','sqlserver'),'[a]]b]');
  assert.equal(quoteIdentifier('a"b','sqlite'),'"a""b"');
  assert.equal(quoteTable(tables[0],'sqlserver'),'[dbo].[warehouses]');
  assert.equal(tableKey(tables[3]),'验证 仓库');
});
test('schema names cannot alter object prototypes',()=>{
  const s=schemaFor([{schema:'__proto__',name:'constructor'}],{});
  assert.equal(Object.getPrototypeOf(s),null);assert.deepEqual(s.__proto__.constructor,[]);
});
test('parameter suggestions keep colon and suppress strings/comments',()=>{
  const complete=parameterCompletion([{name:'active',type:'integer'}]);
  assert.equal(complete(context('SELECT * FROM t WHERE active=:ac')).options[0].displayLabel,':active');
  assert.equal(complete(context("SELECT ':ac'",'sqlserver',11)),null);
  assert.equal(complete(context('SELECT 1 -- :ac')),null);
});
for(const driver of ['sqlite','sqlserver'])test(`formatter preserves bindings, quoted text and comments (${driver})`,()=>{
  const text="select code,name from warehouses where active=:active and name=':literal' -- keep me";
  const result=formatSql(text,driver);
  assert.match(result,/SELECT/);assert.match(result,/:active/);assert.match(result,/'\:literal'/);assert.match(result,/-- keep me/);assert.match(result,/\n/);
});
test('formatter does not replace parameter values or damage MSSQL identifiers',()=>{
  const result=formatSql('select [warehouse name] from [dbo].[仓库] where [active]=:active','sqlserver');
  assert.match(result,/\[warehouse name\]/);assert.match(result,/\[仓库\]/);assert.match(result,/:active/);
});
test('metadata cache deduplicates concurrent loads and limits concurrency',async()=>{
  const waiting=[];let active=0,max=0,calls=0;
  const cache=createMetadataCache(key=>new Promise(resolve=>{calls++;active++;max=Math.max(max,active);waiting.push(()=>{active--;resolve([key]);});}));
  const a=cache.get('a'),again=cache.get('a'),b=cache.get('b'),c=cache.get('c');assert.equal(a,again);
  await tick();assert.equal(calls,2);waiting.shift()();await tick();assert.equal(calls,3);while(waiting.length)waiting.shift()();
  assert.deepEqual(await Promise.all([a,b,c]),[['a'],['b'],['c']]);assert.equal(max,2);assert.deepEqual(await cache.get('a'),['a']);assert.equal(calls,3);
});
test('source disposal discards delayed responses and drains queued requests',async()=>{
  let finish;const cache=createMetadataCache(()=>new Promise(r=>{finish=r;}),1);
  const a=cache.get('old'),b=cache.get('queued');await tick();cache.dispose();finish(['stale']);
  assert.deepEqual(await a,[]);assert.deepEqual(await b,[]);assert.deepEqual(await cache.get('old'),[]);
});
test('metadata failure can be retried without poisoning the cache',async()=>{
  let n=0;const cache=createMetadataCache(async()=>{if(!n++)throw new Error('metadata unavailable');return ['ok'];});
  await assert.rejects(cache.get('a'));await tick();assert.deepEqual(await cache.get('a'),['ok']);
});
test('API description search remains supported',()=>assert.equal(filterEndpoints([{name:'x',path:'x',description:'仓库'}],'仓库').length,1));
test('pagination handles zero rows, stale page and page boundaries',()=>{
  assert.deepEqual(pageItems([],9),{items:[],page:1,pages:1,total:0});
  const rows=Array.from({length:41},(_,i)=>i);assert.deepEqual(pageItems(rows,3).items,[40]);assert.equal(pageItems(rows,99).page,3);assert.equal(pageItems(rows,0).page,1);
});
const logs=[{endpoint:'warehouses',status:200,caller:'a',trace_id:'trace1',code:'ok',created_at:'2026-11-25T02:00:00Z'}, {endpoint:'units',status:401,caller:'unverified',trace_id:'trace2',code:'auth',created_at:'2026-11-25T03:00:00Z'}, {endpoint:'warehouses',status:503,caller:'a',trace_id:'trace3',code:'timeout',created_at:'2026-11-24T02:00:00Z'}];
test('log filters compose path/code/trace status caller and time',()=>{
  assert.equal(filterLogs(logs,{query:'TRACE1',caller:'a',status:'success'}).length,1);
  assert.equal(filterLogs(logs,{query:'auth',status:'client'}).length,1);
  assert.equal(filterLogs(logs,{query:'/g/warehouses'}).length,2);
  assert.equal(filterLogs(logs,{status:'server'}).length,1);
  assert.equal(filterLogs(logs,{from:'2026-11-25T02:30:00Z',to:'2026-11-25T03:30:00Z'}).length,1);
  assert.equal(filterLogs(logs,{query:'no-match'}).length,0);
});
test('selected export only selects requested API paths and keeps format contract',()=>{
  const payload={format:'jev-gateway-v1',endpoints:[{path:'a'},{path:'b'}],note:'no credentials'};
  assert.deepEqual(selectExport(payload,new Set(['2']),[{id:'1',path:'a'},{id:'2',path:'b'}]).endpoints,[{path:'b'}]);
  assert.equal(selectExport(payload,new Set(),[]),payload);
  assert.throws(()=>selectExport(payload,new Set(['missing']),[]));
});
test('enhanced editor is lazy, destroyed on exit, and retains a local fallback',()=>{
  const view=fs.readFileSync(new URL('../src/gateway/workspace.js',import.meta.url),'utf8');
  assert.match(view,/await import\('\.\/sql-editor.js'\)/);assert.match(view,/generation!==editorGeneration/);
  assert.match(view,/dispose\(\)\{state.disposed=true;destroyEditor\(\);resetCatalog\(\)/);
  assert.match(view,/增强编辑器加载失败/);assert.match(view,/generation!==catalogGeneration/);
  assert.match(view,/服务端查询保留的最近2000条/);
});

test('parameter position excludes SQL keywords and inserts after the existing colon',()=>{
  const ctx=context('SELECT 1 WHERE x=:ac');
  const results=completionSources({dialect:dialectFor('sqlserver'),schema:schemaFor(tables,columns)},[{name:'active'}]).map(source=>source(ctx)).filter(Boolean);
  assert.equal(results.length,1);assert.equal(results[0].from,ctx.pos-2);assert.equal(results[0].options[0].label,'active');
});

test('single table default offers unqualified columns and source reset removes them',()=>{
  const config={dialect:dialectFor('sqlserver'),schema:schemaFor(tables,columns),defaultSchema:'dbo',defaultTable:'warehouses'};
  const result=schemaCompletionSource(config)(context('SELECT co FROM warehouses','sqlserver',9));
  assert(result.options.some(x=>x.label==='code'));
  assert(!schemaCompletionSource({...config,schema:{},defaultTable:undefined})(context('SELECT co')).options.some(x=>x.label==='code'));
});

test('disposed metadata rejection cannot surface an error from the previous source',async()=>{
  let fail;const cache=createMetadataCache(()=>new Promise((resolve,reject)=>{fail=reject;}));
  const request=cache.get('old');await tick();cache.dispose();fail(new Error('old source'));
  assert.deepEqual(await request,[]);
});
