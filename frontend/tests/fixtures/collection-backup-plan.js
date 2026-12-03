import '../../src/styles.css';
import '../../src/collection/styles.css';
import {openCollectionBackupPlan} from '../../src/collection/backup-plan-editor.js';
const state={revision:1,policy:{revision:0,enabled:false,definition:{target_ids:[],interval_hours:24,daily_at:null},target_bindings:{}},targets:[{id:'a',name:'钉钉采集库',engine:'sqlite',database:'JEV_SC'},{id:'b',name:'工单采集库',engine:'mssql',database:'WorkOrders'}],runs:[],running:false,supported:true,next_due:null,binding_error:'请先选择至少一个采集目标并保存备份范围。',scheduler_error:'',scope:'核心库 + 所选目标库全部表 + 加密配置身份；逐库在线快照，不冻结其他模块或外部写入。',requirements:'MySQL需要本机mysqldump工具；SQL Server需要本机可读取服务器原生备份路径，当前不自动拉取远程服务器备份文件。',retention:'文件长期保留，不自动删除；显示最近50次运行。'};
const writes=[];let pending=0;
const result={id:'20261203T040000Z-1234abcd',verified:true,pair_manifest:'backups/20261203T040000Z-1234abcd/collection-target-pair.json',components:[{role:'core',engine:'sqlite',database:'sqlite.db',id:'20261203T040000Z-1234abcd'},{role:'target',target_id:'a',engine:'sqlite',database:'JEV_SC',id:'20261203T040001Z-1234abcd'}]};
window.fetch=async(path,options={})=>{
 let value=state;if(options.method&&options.method!=='GET'){const body=options.body?JSON.parse(options.body):null;writes.push({path,payload:body});document.querySelector('#requests').textContent=JSON.stringify(writes);
 if(path.endsWith('/verify'))value=result;
 else if(options.method==='PUT'){state.revision++;state.policy={...state.policy,revision:state.policy.revision+1,enabled:false,definition:body.definition};state.binding_error=body.definition.target_ids.length?'':'请先选择至少一个采集目标。';state.next_due=null;}
 else if(path.endsWith('/enable')){state.revision++;state.policy.enabled=body.enabled;state.next_due=body.enabled?'2026-12-04T18:30:00Z':null;}
 else if(path.endsWith('/run')){state.running=true;pending=2;state.runs.unshift({id:'test-run',status:'running',created_at:'2026-12-03T04:00:00Z',trigger:'manual',target_ids:state.policy.definition.target_ids,message:'隔离演示，无真实数据库写入'});value=state.runs[0];}
 else throw Error('Unexpected fixture write');
 }else if(state.running&&--pending<=0){state.running=false;state.runs[0]={...state.runs[0],status:'completed',message:'整组备份已校验；未执行恢复。',result};}
 return {ok:true,status:200,text:async()=>JSON.stringify(value)};
};
document.querySelector('#open').onclick=()=>openCollectionBackupPlan(()=>{});
