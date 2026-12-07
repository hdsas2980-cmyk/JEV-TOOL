// Real workspace renderer with only deterministic, non-business API fixtures.
import {api} from '../../src/api.js';
const tasks=[{id:'material-group',name:'存货组同步',source_id:'NX来源',source_database:'业务库',target_type:'material_group',target_account:'测试账套',source_entities:[{name:'WMMG'}],target_actions:['Save'],version:1,revision:1,published_version:1,enabled:false,created_at:'2026-12-05T02:00:00Z',created_at_source:'first_modified'},
{id:'material',name:'物料同步',source_id:'NX来源',source_database:'资料库',target_type:'material',source_entities:[{name:'WMM'}],target_actions:['Save'],version:1,revision:1,published_version:1,enabled:false,created_at:'2026-12-04T02:00:00Z',created_at_source:'created'},
{id:'draft',name:'待配置任务',source_id:'',target_type:'',source_entities:[],target_actions:[],version:1,revision:1,published_version:null,enabled:false}];
window.fetch=async()=>{throw Error('隔离验收不允许访问业务接口');};
api.session=async()=>({authenticated:true,role:'admin',username:'隔离验收'});
api.status=async()=>({ready:true});
Object.assign(api.integration,{tasks:async()=>({items:structuredClone(tasks)}),sources:async()=>({items:[]}),targets:async()=>({items:[]}),logs:async()=>({items:[]})});
location.hash='#integration/tasks';
await import('../../src/main.js');
