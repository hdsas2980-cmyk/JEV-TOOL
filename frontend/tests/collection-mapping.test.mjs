import test from 'node:test';
import assert from 'node:assert/strict';
import {columnsFromRows,fieldRow,mappingDefault} from '../src/collection/schema-editor.js';
const base={name:' Value ',source_field:'value',type:'integer',nullable:false,max_length:'255'};
test('legacy mapping serialization stays unchanged without opt-in rules',()=>{
 assert.deepEqual(columnsFromRows([base]),[{name:'Value',source_field:'value',type:'integer',nullable:false}]);
});
test('explicit conversion and default value survive editor roundtrip',()=>{
 assert.deepEqual(columnsFromRows([{...base,conversion:'coerce',default_enabled:true,default_value:'9223372036854775807'}])[0],{name:'Value',source_field:'value',type:'integer',nullable:false,conversion:'coerce',default_enabled:true,default_value:'9223372036854775807'});
 assert.equal(mappingDefault({...base,default_value:'12'}),12);
 assert.equal(mappingDefault({...base,type:'boolean',default_value:'false'}),false);
 assert.equal(mappingDefault({...base,type:'text',default_value:'  x  '}),'  x  ');
});
test('unsafe numbers and unknown boolean defaults require explicit correction',()=>{
 for(const value of ['1.2','9223372036854775807',''])assert.throws(()=>mappingDefault({...base,default_value:value}),/整数/);
 assert.throws(()=>mappingDefault({...base,type:'boolean',default_value:'yes'}),/布尔/);
});
test('new mapping controls are labeled and escape default text',()=>{
 const html=fieldRow({...base,conversion:'coerce',default_enabled:true,default_value:'<img onerror="x">'});
 assert.match(html,/aria-label="类型转换"/);assert.match(html,/aria-label="启用空值默认值"/);
 assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<img/);
});


test('run confirmation reflects the source and selected target, not a DingTalk-only assumption',async()=>{
 const {collectionRunMessage}=await import('../src/collection/model.js');
 const release={version:3,definition:{name:'Database pull',source:{kind:'database.reader'},sink:{connection_ref:'target',table:'Facts'}}};
 const message=collectionRunMessage(release,{targets:[{id:'target',name:'业务目标',database:'ProjectData'}]});
 assert.match(message,/只读查询来源数据库/);assert.match(message,/ProjectData \/ Facts/);assert.match(message,/实际采集并写入/);assert.doesNotMatch(message,/钉钉/);
 assert.throws(()=>collectionRunMessage({...release,definition:{...release.definition,source:{kind:'unknown'}}}),/不支持/);
});


test('destination business key survives serialization without changing legacy columns',()=>{
 const value=columnsFromRows([{...base,unique_key:true}])[0];
 assert.equal(value.unique_key,true);
 assert.equal(columnsFromRows([{...base,unique_key:false}])[0].unique_key,undefined);
 assert.match(fieldRow({...base,unique_key:true}),/aria-label="目标唯一键"[^>]*checked/);
});
test('business key nullable and default rules fail visibly before requests',()=>{
 for(const patch of [{nullable:true},{default_enabled:true,default_value:'1'}])
  assert.throws(()=>columnsFromRows([{...base,unique_key:true,...patch}]),/不能允许空值或使用默认值/);
});
test('portable composite key length and count are checked',()=>{
 const key={...base,unique_key:true,type:'text',max_length:'225'};
 assert.equal(columnsFromRows([key])[0].max_length,225);
 assert.throws(()=>columnsFromRows([{...key,max_length:'226'}]),/900字节/);
 assert.throws(()=>columnsFromRows([key,{...base,unique_key:true}]),/900字节/);
 assert.throws(()=>columnsFromRows(Array.from({length:9},(_,i)=>({...base,name:'K'+i,unique_key:true}))),/8个字段/);
});
