import {renderSyncWorkspace} from '../src/collection/sync-workspace.js';
import test from 'node:test';
import assert from 'node:assert/strict';
import {databaseConnection,databaseDraft,suggestedColumns,usableKeys,databasePollingNotice} from '../src/collection/database-model.js';
import {renderCollection} from '../src/collection/model.js';
import {parseRoute} from '../src/navigation.js';
const metadata={namespace:'dbo',table:'Facts',fingerprint:'a'.repeat(64),unique_keys:[['id'],['label']],columns:[{name:'id',type:'bigint',nullable:false},{name:'changed',type:'datetime2',datetime_precision:6,nullable:false},{name:'label',type:'varchar',length:80,nullable:false}]};
const values={name:'Read',source_ref:'reader',source_table:'Facts',namespace:'dbo',mode:'incremental',key_fields:'["id"]',watermark:'changed',columns:['id','changed','label'],batch_size:500,naive_utc_offset_minutes:480,acknowledge_polling_limits:true,invocation:'schedule',interval_seconds:600,target_ref:'out',target_table:'Copy'};
test('database navigation and source card do not route to DingTalk',()=>{assert.equal(parseRoute('#collection/databases').module,'sync');const html=renderSyncWorkspace({permissions:{owner:true},adapters:{items:[{id:'database.reader',can_create:true}]}});assert.match(html,/collection-database-new/);assert.doesNotMatch(html,/新建钉钉草稿/);assert.match(renderCollection({},'databases'),/数据库来源/);});
test('typed database metadata and composite cursor retain source-specific fields',()=>{assert.deepEqual(usableKeys(metadata),[['id']]);const columns=suggestedColumns(metadata,values.columns);assert.deepEqual(columns.map(c=>c.type),['integer','timestamp','text']);const d=databaseDraft(values,metadata,columns);assert.deepEqual(d.source.cursor_fields,['changed','id']);assert.equal(d.sink.write_mode,'upsert');assert.equal(d.source.schema_fingerprint,metadata.fingerprint);assert.equal(d.execution.interval_seconds,600);assert.equal(d.source.kind,'database.reader');});
test('metadata confirmation, key coverage and polling acknowledgement fail closed',()=>{assert.throws(()=>databaseDraft(values,null,[]),/发现/);assert.throws(()=>databaseDraft({...values,acknowledge_polling_limits:false},metadata,[]),/确认/);assert.throws(()=>databaseDraft({...values,columns:['label']},metadata,[]),/唯一键/);assert.throws(()=>databaseDraft({...values,key_fields:'["label"]'},metadata,[]),/唯一索引/);assert.match(databasePollingNotice,/不是CDC/);});
test('unsupported field length and precision never silently truncate mappings',()=>{assert.throws(()=>suggestedColumns({...metadata,columns:[{name:'v',type:'varchar',length:10000}]},['v']),/长度/);assert.throws(()=>suggestedColumns({...metadata,columns:[{name:'v',type:'decimal',precision:38,scale:12}]},['v']),/精度/);});
test('database task exposes progress and copy instead of MQTT session controls',()=>{const draft=databaseDraft(values,metadata,suggestedColumns(metadata,values.columns));const html=renderSyncWorkspace({permissions:{owner:true},tasks:{items:[{id:'x',draft,draft_revision:1,releases:[{version:1,definition:draft}]}]}});assert.match(html,/collection-database-progress/);assert.match(html,/collection-database-copy/);assert.match(html,/表读取/);assert.doesNotMatch(html,/collection-mqtt-copy/);});

// Regression contract for invalidating metadata; exercised interactively as well.
test('changing source clears stale watermark and success copy before rediscovery',async()=>{
 const {readFileSync}=await import('node:fs');
 const code=readFileSync(new URL('../src/collection/database-editor.js',import.meta.url),'utf8');
 const invalidate=code.slice(code.indexOf('const invalidate='),code.indexOf('form.elements.namespace.oninput'));
 const state={columns:{textContent:''},elements:{key_fields:{innerHTML:'old'},watermark:{innerHTML:'old'}},querySelector(){return this.columns;}};
 const output={textContent:'已读取字段与唯一索引。'};let synced=false;
 const run=new Function('form','output','sync',`let metadata={},sequence=0,reading=true; ${invalidate};invalidate();return {metadata,sequence,reading};`);
 assert.deepEqual(run(state,output,()=>{synced=true;}),{metadata:null,sequence:1,reading:false});
 assert.match(state.elements.watermark.innerHTML,/重新发现/);
 assert.match(state.elements.key_fields.innerHTML,/发现唯一索引/);
 assert.match(output.textContent,/来源已变化/);assert.ok(synced);
 assert.match(code,/watermark.disabled=!metadata/);
});

test('SQLite source request contains only file identity, never stale network credentials',()=>{
 const values={name:'Local',engine:'sqlite',file_path:'C:/data/source.db',host:'127.0.0.1',database:'Old',port:'1433',username:'sa',password:'old',tls_mode:'local-encrypted',tls_ca:'ca'};
 assert.deepEqual(databaseConnection(values),{name:'Local',engine:'sqlite',file_path:'C:/data/source.db'});
 assert.deepEqual(databaseConnection({...values,engine:'mssql',tls_ca:''}),{name:'Local',engine:'mssql',host:'127.0.0.1',port:1433,database:'Old',username:'sa',password:'old',tls_mode:'local-encrypted',tls_ca:'',tls_server_name:''});
});

test('SQLite database source list shows file path and no credential rotation',()=>{
 const html=renderCollection({resources:{databases:[{id:'local',name:'本地来源',engine:'sqlite',file_path:'C:/data/source.db',database:'main'}]}},'databases');
 assert.match(html,/C:\/data\/source.db/);assert.match(html,/本机文件（只读）/);
 assert.doesNotMatch(html,/collection-credential-rotate/);assert.doesNotMatch(html,/MQTT/);
});
