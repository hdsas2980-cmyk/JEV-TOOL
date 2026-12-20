import '../../src/styles.css';
import '../../src/element-theme.css';
import {api} from '../../src/api.js';
import {openNewTaskEditor,openTaskEditor} from '../../src/task-editor.js';
import {openConnectionEditor} from '../../src/connection-editor.js';
import {installHelpTips} from '../../src/shared/help-tips.js';

installHelpTips(document);
const source={id:'source-sample',name:'来源示例',server:'db.invalid',port:1433,database:'ExampleSource',username:'fixture',password_saved:false};
const target={system:'kingdee',id:'target-sample',name:'目标示例',base_url:'https://erp.invalid',account_id:'demo-account',username:'fixture',password_saved:true};
const type={code:'warehouse',label:'仓库',profile_id:target.id,account_id:target.account_id,action_chains:[['Save']],fields:[{path:'Model.FNumber',label:'仓库编码',scope:'header',value_type:'text',available:true}]};
const task={id:'test-task',name:'示例集成任务',source_id:source.id,source_database:source.database,target_profile_id:target.id,target_account:target.account_id,target_type:type.code,target_system:'kingdee',target_actions:['Save'],execution_mode:'manual',published_version:null,has_unpublished_changes:true,revision:1,version:1,enabled:false,source_entities:[{schema:'dbo',name:'SourceTable',alias:'S',kind:'table',key:'RecordID',version_column:''}],joins:[],mappings:[{target:'Model.FNumber',target_type:'text',scope:'header',expression:{kind:'field',value:'S.Code'},required:false,use_target_default:false}],filters:[],target_options:{trigger_selector:'record_id',route_review:{form_id:'BD_STOCK'}},remark:'',detail_entity:''};
Object.assign(task.target_options,{organization_ids:['one'],source_binding:{server:source.server,port:source.port,database:source.database},org_routes:[{org_code:'01',binding:{profile_id:target.id,account_id:target.account_id,system:target.system,base_url:target.base_url}}]});
const copy=value=>structuredClone(value),persisted={};
const calls=window.fixtureCalls={save:0,publish:0,validate:0,connectionSave:0};
const save=async value=>{calls.save++;calls.lastSaved=copy(value);persisted[value.id]={...copy(value),revision:2,published_version:null,has_unpublished_changes:true};return copy(persisted[value.id]);};
Object.assign(api.integration,{
  task:async id=>copy(persisted[id]||task),catalog:async()=>({types:[type],trigger_selectors:[{code:'record_id',label:'按 RecordID 触发'},{code:'business_no',label:'按业务编号触发'}]}),
  organizations:async()=>({items:[{id:"one",code:"01",name:"优品",source_id:source.id,target_id:target.id},{id:"two",code:"02",name:"智能",source_id:source.id,target_id:"second-target"}]}),
  sources:async()=>({items:[source]}),targets:async()=>({items:[target,{...target,id:'second-target',name:'智能连接',account_id:'second-account'}]}),
  sourceTables:async()=>({items:[task.source_entities[0]]}),sourceColumns:async()=>({items:[{name:'RecordID'},{name:'Code'}],key_candidates:[{columns:'RecordID'}]}),
  targetOrganizations:async()=>({items:[{number:'100',name:'示例组织'}]}),targetFields:async()=>copy(type),dependencies:async()=>({issues:[],shared_nodes:[]}),
  parseExpression:async()=>({check:{status:'error',message:'示例：表达式缺少右侧值。'}}),
  validate:async()=>{calls.validate++;return {valid:false,errors:[],issues:[{step:'mapping',field:'map-0',message:'示例：当前目标字段不允许此值。'}]};},
  createTask:save,save:async (_id,value)=>save(value),publish:async()=>{calls.publish++;throw Error('Mock publication must not be reached');},
  testTarget:async()=>{throw Error('示例：目标连接无法访问，请检查服务地址和凭据。');},
  discoverDatabases:async()=>({items:Array.from({length:21},(_,i)=>'ExampleSource'+i)}),discoverAccounts:async()=>({items:Array.from({length:21},(_,i)=>({account_id:target.account_id+(i||''),number:String(i+1),name:'示例账套'+i}))}),
  saveSource:async()=>{calls.connectionSave++;},saveTarget:async()=>{calls.connectionSave++;},
});
document.querySelector('#new-task').onclick=()=>openNewTaskEditor();
document.querySelector('#sample-task').onclick=()=>openTaskEditor(task.id);
document.querySelector('#source-modal').onclick=()=>openConnectionEditor('source');
document.querySelector('#target-modal').onclick=()=>openConnectionEditor('target');
