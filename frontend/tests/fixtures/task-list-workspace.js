// Real workspace renderer with only deterministic, non-business API fixtures.
import {api} from '../../src/api.js';
import {connections,tasks} from './task-list-data.js';
window.fetch=async()=>{throw Error('隔离验收不允许访问业务接口');};
api.session=async()=>({authenticated:true,role:'admin',username:'隔离验收'});
api.status=async()=>({ready:true});
Object.assign(api.integration,{
 tasks:async()=>({items:structuredClone(tasks)}),
 sources:async()=>({items:structuredClone(connections.sources)}),
 targets:async()=>({items:structuredClone(connections.targets)}),
 logs:async()=>({items:[]}),
});
location.hash='#integration/tasks';
await import('../../src/main.js');
