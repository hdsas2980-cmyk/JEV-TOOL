import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {databasePreviewSource,renderDatabasePreview} from '../src/collection/database-preview-model.js';
const meta={namespace:'dbo',table:'Facts',fingerprint:'a'.repeat(64)};
const values={source_ref:'reader',namespace:'dbo',source_table:'Facts',key_fields:'["id"]',columns:['id','label'],mode:'incremental',watermark:'changed',batch_size:1000,naive_utc_offset_minutes:480};
test('preview reads first five by key without task cursor or target',()=>{
 const s=databasePreviewSource(values,meta);assert.equal(s.mode,'full');assert.equal(s.batch_size,5);assert.deepEqual(s.cursor_fields,[]);assert.equal(s.sink,undefined);assert.equal(s.schema_fingerprint,meta.fingerprint);
 assert.throws(()=>databasePreviewSource(values,null));assert.throws(()=>databasePreviewSource({...values,columns:['label']},meta));
});
test('three-column typed row preview escapes values and declares optional target',()=>{
 const html=renderDatabasePreview({record_count:1,message:'<script>no</script>',samples:[{source:{label:'<masked>'},parsed:{label:'<masked>'},target:null}]});
 assert.match(html,/来源行/);assert.match(html,/类型化记录/);assert.match(html,/目标行/);assert.match(html,/未提供目标结构/);assert.doesNotMatch(html,/<script>|<masked>/);
 assert.match(renderDatabasePreview({record_count:0,samples:[],message:''}),/没有可展示/);
});
test('preview is explicitly confirmed and closing cannot alter task progress',()=>{
 const code=readFileSync(new URL('../src/collection/database-editor.js',import.meta.url),'utf8');
 const preview=code.slice(code.indexOf('export function openDatabasePreview'));
 assert.match(preview,/确认读取样例/);assert.match(preview,/AbortController/);assert.match(preview,/if\(!dialog.isConnected\)return/);assert.doesNotMatch(preview,/setBusy|\/tasks|\/progress|\/initialize/);assert.match(code,/data-row-preview/);
});
