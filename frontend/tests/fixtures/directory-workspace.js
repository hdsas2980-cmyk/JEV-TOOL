// Real JEV workspace, no runtime, no stored secrets, no remote API.
import {api} from '../../src/api.js';
import {deriveOrganizations} from '../../src/org-routes.js';
import {tasks} from './task-list-data.js';
window.fetch=async()=>{throw Error('禁止访问业务接口');};
api.session=async()=>({authenticated:true,role:'admin',username:'隔离验收'});
api.status=async()=>({ready:true});
const sources=[
 {id:'hidden-source',name:'YP-Cloud',server:'127.0.0.1',port:1433,database:'YP',password_saved:true},
 {id:'s2',name:'YP',server:'127.0.0.1',port:1433,database:'YP_Review',password_saved:false},
];
const targets=[
 {id:'hidden-target',name:'YP-01-Cloud',base_url:'https://erp-yp.example.invalid/K3Cloud/',account_id:'hidden-account',system:'kingdee',password_saved:true},
 {id:'t2',name:'ZN-02-Cloud',base_url:'https://erp-zn.example.invalid/K3Cloud/',account_id:'other-account',system:'kingdee',password_saved:false},
];
const names=['采购入库 · 关联采购订单','存货档案（YP）','物料组（YP）','采购入库','采购订单（YP）','供应商','计量单位','计量组','仓库同步'];
const references=Array.from({length:1000},(_,i)=>({id:`task-${i}`,name:names[i]||`测试任务 ${i+1}`,scope:i%2?'发布版':'草稿'}));
references.push({id:'task-0',scope:'发布版',name:'采购入库 · 原流程'});
const items=[
 {id:'hidden-org',name:'优品',code:'01',source_id:sources[0].id,target_id:targets[0].id,references},
 {id:'hidden-second',name:'智能',code:'02',source_id:sources[0].id,target_id:targets[1].id,references:[]},
];
window.fixture={sources,targets,items,saved:[]};
Object.assign(api.integration,{
 catalog:async()=>({types:[]}),
 task:async id=>{
   window.openedTask=id;
   const saved=window.fixture.saved.findLast(r=>r.id===id);if(saved)return structuredClone(saved);
   const config={id,name:references.find(r=>r.id===id)?.name||'示例任务',target_system:'kingdee',target_type:'',source_id:'',source_database:'',target_account:'',target_profile_id:'',execution_mode:'manual',schedule:'',published_version:null,has_unpublished_changes:true,enabled:false,status:'draft',remark:'',detail_entity:'',source_entities:[],joins:[],filters:[],mappings:[],target_options:{},target_actions:['Save'],version:1};
   if(id!=='task-1'){
     const {options,...fields}=deriveOrganizations([items[0].id],{organizations:items,sources,targets});
     Object.assign(config,fields);Object.assign(config.target_options,options);
     if(id==='task-0'||id==='task-999')config.source_database='OUTDATED';
   }
   return config;
 },
 save:async(id,config)=>{window.fixture.saved.push(structuredClone(config));return {...config,revision:2};},
 dependencies:async()=>({issues:[],shared_nodes:[]}),sourceTables:async()=>({items:[]}),targetOrganizations:async()=>({items:[]}),
 sources:async()=>({items:sources}),targets:async()=>({items:targets}),
 organizations:async()=>({items,revision:'fixture'}),
 connection:async(kind,id)=>(kind==='source'?sources:targets).find(r=>r.id===id),
 nxTokenSyncStatus:async()=>({}),tasks:async()=>location.hash.includes('organizations')?{items:await Promise.all(references.slice(0,1000).map(r=>api.integration.task(r.id)))}:({items:tasks.map((t,i)=>({...t,id:i===2?'x'.repeat(64):t.id,target_options:{organization_ids:i===0?items.map(o=>o.id):i===1?[items[0].id]:[]},initial_push_available:i<2,enabled:i===0}))}),
 dispatchRecords:async()=>({items:['01','02'].map((org_code,i)=>({org_code,batch_id:'MMV-7-20261217-01',command_id:`test-command-${org_code}`,created_at:'2026-12-17 19:20',source_record_id:'7',operation:'insert',status:i?'failed':'saved',kingdee_fid:i?null:'90001',kingdee_save_status:i?'failed':'success'}))}),logs:async()=>({items:[]})
});
location.hash='#integration/sources';
await import('../../src/main.js');
