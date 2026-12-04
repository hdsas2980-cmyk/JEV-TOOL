import {openConnectionEditor} from '../../src/connection-editor.js';
import {openNewTaskEditor} from '../../src/task-editor.js';
import '../../src/styles.css';
import '../../src/collection/styles.css';
import {openCollectionDraft,openCollectionResource,openDingTalkPreview} from '../../src/collection/editor.js';
const data={permissions:{owner:true},resources:{revision:1,applications:[{id:'sample',name:'钉钉办公应用',root_department_id:'1',request_policy:{}}],targets:[{id:'target',name:'采集测试目标'}]},tasks:{revision:1,items:[]}};
let calls=0;
window.fetch=async(path,options={})=>{
 const body=JSON.parse(options.body||'{}');document.querySelector('#evidence').textContent='隔离请求 '+(++calls)+' '+path;
 if(path==='/v1/integration/catalog')return new Response(JSON.stringify({types:[],functions:[],variables:[]}));
 if(['/v1/integration/sources','/v1/integration/targets'].includes(path))return new Response(JSON.stringify({items:[]}));
 if(path==='/v1/collection/people/dingtalk')return new Response(JSON.stringify({department_id:body.department_id||'1',departments:body.department_id?[]:[{id:'2',name:'研发部'}],items:body.cursor?[{id:'person-3',name:'测试成员三'}]:[{id:'person-1',name:'测试成员一'},{id:'person-2',name:'测试成员二'}],next_cursor:body.cursor?null:50,persisted:false,message:'仅本部门当前页，不代表完整权限。'}));
 if(path==='/v1/collection/source-contract')return new Response(JSON.stringify({validated:true,source_confirmation:'synthetic-confirmation',expires_in:300,message:'已确认固定来源结构。'}));
 if(path==='/v1/collection/preview/dingtalk')return new Response(JSON.stringify({record_count:0,samples:[],has_more:false,persisted:false,message:'隔离空样例；未调用真实钉钉。'}));
 return new Response(JSON.stringify({detail:'隔离页禁止保存或执行真实任务'}),{status:422});
};
document.querySelector('#ordinary').onclick=()=>openCollectionResource(data,'applications',data.resources.applications[0],()=>{});
document.querySelector('#wizard').onclick=()=>openCollectionDraft(data,null,()=>{});
document.querySelector('#preview').onclick=()=>openDingTalkPreview(1,'sample');

document.querySelector('#connection').onclick=()=>openConnectionEditor('source',{id:'test-source',name:'隔离来源连接',server:'database.invalid',database:'Synthetic',port:1433,username:'read-only'},()=>{},{readOnly:true});
document.querySelector('#integration-wizard').onclick=()=>openNewTaskEditor(()=>{});
