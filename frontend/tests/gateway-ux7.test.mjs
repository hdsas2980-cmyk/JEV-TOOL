import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {EditorState} from '@codemirror/state';
import {CompletionContext} from '@codemirror/autocomplete';
import {sql} from '@codemirror/lang-sql';
import {dialectFor,statementAt,referencePaths,contextualSchemaCompletion} from '../src/gateway/sql-support.js';
const tables=[{schema:'dbo',name:'WMMG'},{schema:'dbo',name:'OTHER'}];
const columns={'dbo.WMMG':[{name:'warehouse_code',type:'varchar'}],'dbo.OTHER':[{name:'other_only',type:'int'}]};
function complete(text,pos=text.length){const state=EditorState.create({doc:text,extensions:[sql({dialect:dialectFor('sqlserver')})]});return contextualSchemaCompletion(()=>({driver:'sqlserver',tables,columns}))(new CompletionContext(state,pos,true));}
test('statement boundaries exclude quoted and commented semicolons',()=>{
 const text="SELECT ';' /* ; */ FROM OTHER; SELECT * FROM WMMG WHERE ";
 assert.equal(statementAt(text,text.length).text,' SELECT * FROM WMMG WHERE ');
 assert.deepEqual(referencePaths("SELECT 'FROM OTHER' /* JOIN OTHER */ FROM [dbo].[WMMG] w",'sqlserver'),[['dbo','WMMG']]);
});
test('completion current table, not previous statement fields',()=>{
 const text='SELECT * FROM OTHER; SELECT * FROM WMMG WHERE ';
 const r=complete(text);assert(r.options.some(x=>x.label==='warehouse_code'));assert(!r.options.some(x=>x.label==='other_only'));assert.equal(r.from,text.length);
});
test('alias uses current statement even when same alias exists before',()=>{
 const text='SELECT a.other_only FROM OTHER a; SELECT a. FROM WMMG a';
 const r=complete(text,text.lastIndexOf('a.')+2);assert(r.options.some(x=>x.label==='warehouse_code'));assert(!r.options.some(x=>x.label==='other_only'));
});
test('switching FROM updates context immediately and unknown table has no old columns',()=>{
 assert(complete('SELECT * FROM OTHER WHERE ').options.some(x=>x.label==='other_only'));
 assert(!complete('SELECT * FROM missing WHERE ').options.some(x=>x.label==='other_only'||x.label==='warehouse_code'));
});
test('UI has unsaved connection test, draft-preserving groups, server search and shared geometry',()=>{
 const source=fs.readFileSync(new URL('../src/gateway/workspace.js',import.meta.url),'utf8'),css=fs.readFileSync(new URL('../src/gateway/styles.css',import.meta.url),'utf8');
 for(const fragment of ['/sources/test-draft','管理接口分组','data-rename-group','catalog?q=','request!==searchRequest','permission-section','config-bottom-row'])assert(source.includes(fragment),fragment);
 assert(css.includes('grid-template-columns:var(--gateway-side-width) minmax(0,1fr)'));assert(css.includes('.sql-code,.screen-expanded .sql-code{height:auto;flex:1 1 0;min-height:0}'));
 assert(source.indexOf('permission-section')<source.indexOf('<div class="workbench">'));
});

test('parameter position does not mix schema candidates',()=>{assert.equal(complete('SELECT * FROM WMMG WHERE warehouse_code = :'),null);});
