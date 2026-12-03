import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {parseQueryParameters,queryDefinition,querySignature,sqlSource,sqlDraft,sqlConfirmation} from '../src/collection/sql-query-model.js';
import {editorSnapshot} from '../src/collection/draft-workflow.js';
const values={name:'query',source_ref:'source',sql:'SELECT id,label FROM Facts WHERE id>=:minimum',sql_parameters:JSON.stringify([{name:'minimum',type:'integer',value:'9007199254740993'}]),sql_result_columns:JSON.stringify([{name:'id',type:'integer',nullable:false,max_length:2048},{name:'label',type:'text',nullable:false,max_length:80}]),key_fields:'["id"]',mode:'full',batch_size:'2',naive_utc_offset_minutes:'480',acknowledge_polling_limits:true,invocation:'manual',target_ref:'target',target_table:'QueryRows'};
const metadata=v=>({fingerprint:'a'.repeat(64),confirmedQuery:querySignature(v.source_ref,queryDefinition(v))});
test('SQL definition is actually bound into source; target and publication remain separate',()=>{
 const draft=sqlDraft(values,metadata(values),[{name:'Id',source_field:'id',type:'integer'}]);
 assert.equal(draft.source.query.sql,values.sql);assert.equal(draft.source.query.parameters[0].value,'9007199254740993');
 assert.equal(draft.source.table,undefined);assert.equal(draft.sink.table,'QueryRows');assert.equal(draft.execution.invocation,'manual');
 assert.equal(draft.published,undefined);
});
test('changed SQL, parameter, connection, or output type invalidates prior metadata',()=>{
 const proof=metadata(values);
 for(const changed of [{sql:values.sql+' '},{source_ref:'different'},{sql_parameters:'[{"name":"minimum","type":"integer","value":"2"}]'},{sql_result_columns:values.sql_result_columns.replace('integer','text')}]){
  if(changed.sql){assert.doesNotThrow(()=>sqlSource({...values,...changed},proof));continue;}
  assert.throws(()=>sqlSource({...values,...changed},proof),/重新确认/);
 }
 assert.throws(()=>sqlSource({...values,sql:values.sql+' AND id>1'},proof),/重新确认/);
});
test('source result fields cannot infer a key; explicit composite keys drive incremental order',()=>{
 assert.throws(()=>sqlSource({...values,key_fields:'[]'},metadata(values)),/分页唯一键/);
 assert.throws(()=>sqlSource({...values,mode:'incremental',watermark:'missing'},metadata(values)),/水位/);
 const v={...values,mode:'incremental',watermark:'id'};
 assert.deepEqual(sqlSource(v,metadata(v)).cursor_fields,['id']);
 assert.match(sqlConfirmation.notice,/完整结果/);assert.doesNotMatch(sqlConfirmation.notice,/不读取业务记录/);
});
test('parameters retain whitespace and exact integers; ambiguous or undeclared types fail',()=>{
 assert.equal(parseQueryParameters('[{"name":"label","type":"string","value":"  keep  "}]')[0].value,'  keep  ');
 assert.equal(parseQueryParameters('[{"name":"enabled","type":"boolean","value":"false"}]')[0].value,false);
 for(const text of ['{}','[{"name":"__jev_key","type":"integer","value":"1"}]','[{"name":"x","type":"raw_sql","value":"SELECT"}]','[{"name":"x","type":"integer","value":"1"},{"name":"X","type":"integer","value":"2"}]'])assert.throws(()=>parseQueryParameters(text));
});
test('unconfirmed result types and missing polling acknowledgement cannot become executable sources',()=>{
 assert.throws(()=>queryDefinition({...values,sql_result_columns:'[]'}),/逐项确认/);
 assert.throws(()=>queryDefinition({...values,sql_result_columns:'[{"name":"id","type":"unconfirmed"}]'}),/逐项确认/);
 assert.throws(()=>sqlSource({...values,acknowledge_polling_limits:false},metadata(values)),/轮询/);
});
test('SQL editor shares the gateway component and source-stage Enter does not hijack its newline',async()=>{
 const editor=await readFile(new URL('../src/collection/sql-query-editor.js',import.meta.url),'utf8');
 const workflow=await readFile(new URL('../src/collection/draft-workflow.js',import.meta.url),'utf8');
 assert.match(editor,/shared\/sql\/sql-editor.js/);assert.match(editor,/referencedTables/);assert.match(editor,/editor\?\.destroy/);
 assert.match(workflow,/!event.target.closest\('\.cm-editor'\)/);
 assert.match(editor,/confirmedQuery:querySignature/);
});
test('query checkpoints retain text only, never metadata receipts or executable publication',()=>{
 const form={querySelectorAll:selector=>selector==='[name]'?Object.entries({...values,read_method:'sql'}).map(([name,value])=>({name,value,type:'text'})):[]};
 const saved=editorSnapshot(form,'database.reader',null,null,['id','label']);
 assert.equal(saved.values.read_method,'sql');assert.equal(saved.values.sql,values.sql);
 assert.equal(saved.source_confirmation,undefined);assert.equal(saved.schema_fingerprint,undefined);
});

test('shared mapping editor no longer seeds retired event fields and SQL hint is source-neutral',async()=>{
 const {readFile}=await import('node:fs/promises');
 const mapping=await readFile(new URL('../src/collection/schema-editor.js',import.meta.url),'utf8');
 assert.doesNotMatch(mapping,/name:'EventId'|source_field:'eventId'/);
 const editor=await readFile(new URL('../src/collection/sql-query-editor.js',import.meta.url),'utf8');
 assert.match(editor,/placeholderText:/);assert.doesNotMatch(editor,/dbo\.Warehouse/);
});
