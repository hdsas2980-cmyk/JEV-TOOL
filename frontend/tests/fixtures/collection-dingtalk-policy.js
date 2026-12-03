import '../../src/styles.css';
import '../../src/collection/styles.css';
import {openCollectionResource} from '../../src/collection/editor.js';
const item={id:'test',name:'测试应用',app_key:'synthetic-app',root_department_id:'1',secret_configured:true,request_policy:{page_size:25,qps_interval_seconds:1}};
let writes=0;
window.fetch=async(path,options={})=>{
 if(path!=='/v1/collection/applications/test'||options.method!=='PUT')throw new Error('Unexpected fixture request');
 const body=JSON.parse(options.body);writes++;
 document.querySelector('#test-status').textContent=JSON.stringify({writes,definition:body.definition});
 return new Response(JSON.stringify({revision:2}));
};
document.querySelector('#open').onclick=()=>openCollectionResource({resources:{revision:1}},'applications',item,()=>{});
