import '../../src/styles.css';
import '../../src/collection/styles.css';
import {openSqlDatabaseDraft} from '../../src/collection/sql-query-editor.js';
const result=document.querySelector('#result');
let checkpoint=null;
const type={integer:'int',text:'varchar'};
const data={resources:{revision:1,databases:[{id:'source',name:'隔离SQLite来源',engine:'sqlite',database:'main'}],targets:[{id:'target',name:'隔离采集目标',engine:'sqlite',database:'JEV_SC'}]},tasks:{revision:1,items:[]},permissions:{owner:true}};
const definition={name:'SQL隔离验收',source:{kind:'database.reader',connection_ref:'source',query:{sql:'SELECT id, label, changed FROM Facts WHERE id >= :minimum',parameters:[{name:'minimum',type:'integer',value:'1'}],result_columns:[{name:'id',type:'integer',nullable:false,max_length:2048},{name:'label',type:'text',nullable:false,max_length:80},{name:'changed',type:'integer',nullable:false,max_length:2048}]},columns:['id','label','changed'],key_fields:['id'],cursor_fields:[],mode:'full',batch_size:2,naive_utc_offset_minutes:480,acknowledge_polling_limits:true},execution:{lifecycle:'finite',invocation:'manual'},sink:{connection_ref:'target',table:'QueryRows',write_mode:'upsert',table_schema:{table:'QueryRows',columns:[{name:'Id',source_field:'id',type:'integer',unique_key:true},{name:'Label',source_field:'label',type:'text',max_length:80}]}}};
window.fetch=async(url,options={})=>{
 const body=options.body?JSON.parse(options.body):null;let value;
 if(url.endsWith('/query/describe'))value={columns:(body.query.result_columns.length?body.query.result_columns:[{name:'id'},{name:'label'},{name:'changed'}]).map(c=>({name:c.name,type:type[c.type]||'unconfirmed',nullable:!!c.nullable,length:c.type==='text'?c.max_length:null})),fingerprint:'a'.repeat(64),query:true,requires_type_confirmation:!body.query.result_columns.length};
 else if(url.endsWith('/tables'))value={items:[{namespace:'main',table:'Facts',kind:'BASE TABLE'}]};
 else if(url.endsWith('/describe'))value={columns:[{name:'id',type:'int'},{name:'label',type:'varchar'},{name:'changed',type:'int'}]};
 else if(url==='/v1/collection/source-contract')value={validated:true,source_confirmation:'isolated-proof',expires_in:600,message:'隔离页面已核对；不连接真实数据库。'};
 else if(url==='/v1/collection/tasks'||url==='/v1/collection/tasks/existing'||url==='/v1/collection/checkpoints'){result.textContent=JSON.stringify({path:url,payload:body});value={saved:true};if(url==='/v1/collection/checkpoints'){checkpoint={id:'fixture-checkpoint',editor:body.editor};document.querySelector('#restore').disabled=false;}}
 else if(url==='/v1/collection/preview/database')value={record_count:0,samples:[],message:'隔离页面无业务记录。'};
 else throw Error('未预期的隔离页面请求：'+url);
 return {ok:true,status:200,text:async()=>JSON.stringify(value)};
};
document.querySelector('#open').onclick=()=>openSqlDatabaseDraft(data,null,()=>{});
document.querySelector('#edit').onclick=()=>openSqlDatabaseDraft(data,{id:'existing',draft_revision:1,draft:definition,releases:[]},()=>{});

document.querySelector('#restore').onclick=()=>openSqlDatabaseDraft(data,null,()=>{},checkpoint);
