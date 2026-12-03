import '../../src/styles.css';
import {mountGateway} from '../../src/gateway/workspace.js';
import actions from './gateway-business-actions.json';
let calls=0;
mountGateway(document.querySelector('#fixture'),{context:'apis',request:async path=>{
 if(path==='/v1/gateway/status')return {enabled:true,ready:true};
 if(path==='/v1/gateway/workspace')return {module_actions:actions,module_action_conflicts:[],sources:[],endpoints:[],groups:[],apps:[],alerts:[],access_policy:{enabled:false},capabilities:{sqlite:true,writes:false}};
 document.querySelector('#requests').textContent='业务请求 '+(++calls);throw Error('隔离页面不执行业务调用');
}});
