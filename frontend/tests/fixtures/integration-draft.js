import '../../src/styles.css';
import '../../src/element-theme.css';
import {api} from '../../src/api.js';
import {openTaskEditor,openNewTaskEditor} from '../../src/task-editor.js';
const base={name:'',target_system:'kingdee',target_type:'material_group',source_id:'',source_database:'',target_account:'',target_profile_id:'',execution_mode:'manual',schedule:'',enabled:false,status:'saved',published_version:null,has_unpublished_changes:true,source_entities:[],joins:[],filters:[],mappings:[],target_actions:['Save'],target_options:{},version:1,revision:1,remark:'',detail_entity:''};
const key='jev-isolated-incomplete-draft-review';
const defaults={a:{...base,id:'a',name:'物料组待完成配置',mappings:[{target:'Model.SubHeadEntity.FCurrentUnitId.FNumber',scope:'header',target_type:'text',expression:{kind:'field',value:'s.unit'}},{target:'',expression:{kind:'field',value:''},scope:'header',target_type:'text'}],editor_state:{step:'mapping',filter_text:'s.code = ',filter_dirty:true}},b:{...base,id:'b',name:'供参考的另一任务',remark:'独立任务内容'}};
let data=JSON.parse(localStorage.getItem(key)||'null')||defaults;
const clone=value=>structuredClone(value);
const group={code:'material_group',label:'存货组',fields:[{path:'Model.FNumber',label:'编码',scope:'header',value_type:'text',required:true},{path:'Model.FName',label:'名称',scope:'header',value_type:'text',required:true}],action_chains:[['Save']]};
const units={code:'unit',label:'计量单位',fields:[{path:'Model.SubHeadEntity.FCurrentUnitId.FNumber',label:'当前单位',scope:'header',value_type:'text'}]};
const save=async value=>{if(document.querySelector('#fail').checked)throw Error('保存失败，请重试；当前填写仍保留。');const next={...clone(value),revision:(data[value.id]?.revision||0)+1};data[next.id]=next;localStorage.setItem(key,JSON.stringify(data));document.querySelector('#result').textContent='已保存 '+next.id;return clone(next);};
Object.assign(api.integration,{task:async id=>clone(data[id]),catalog:async()=>({types:[group,units],functions:[],business_parameters:[]}),sources:async()=>({items:[]}),targets:async()=>({items:[]}),dependencies:async()=>({issues:[],shared_nodes:[]}),targetFields:async()=>clone(group),createTask:save,save:async(id,value)=>save(value),parseExpression:async()=>{throw Error('筛选表达式尚未填写完整');}});
// The production editor and controls are real; persistence and catalogs are fixture-only.
document.querySelector('#a').onclick=()=>openTaskEditor('a');document.querySelector('#b').onclick=()=>openTaskEditor('b');document.querySelector('#new').onclick=()=>openNewTaskEditor();
