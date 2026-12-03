import '../../src/styles.css';
import '../../src/collection/styles.css';
import {openCollectionDraft} from '../../src/collection/editor.js';
import {openDatabaseDraft} from '../../src/collection/database-editor.js';
const data={permissions:{owner:true},resources:{revision:1,applications:[{id:'sample',name:'钉钉测试应用'}],databases:[{id:'readonly',name:'只读测试来源'}],targets:[{id:'target',name:'测试目标库'}]},tasks:{revision:1,items:[]}};
let requests=0;window.fetch=async()=>{document.querySelector('#network-count').textContent='已拦截请求 '+(++requests);throw Error('隔离页面不执行网络或数据库操作');};
document.querySelector('#dingtalk').onclick=()=>openCollectionDraft(data,null,()=>{});
document.querySelector('#database').onclick=()=>openDatabaseDraft(data,null,()=>{});
