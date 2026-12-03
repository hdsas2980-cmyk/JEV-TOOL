import '../../src/styles.css';
import '../../src/collection/styles.css';
import {openRetiredCollectionCleanup} from '../../src/collection/retirement-editor.js';
let writes=0;
window.fetch=async (path,options={})=>{
 if(path!=='/v1/collection/maintenance/retired-mqtt')throw new Error('Unexpected fixture request');
 if(options.method==='POST'){
  const body=JSON.parse(options.body);
  if(!body.confirm||body.fingerprint!=='a'.repeat(64))throw new Error('Invalid confirmation');
  writes++;
  document.querySelector('#test-status').textContent='模拟确认提交次数：'+writes+'；真实数据变更：0';
  return new Response(JSON.stringify({archive_id:'isolated-test-archive',removed_task_count:2,target_rows_deleted:false}));
 }
 return new Response(JSON.stringify({fingerprint:'a'.repeat(64),has_retired_data:true,affected_accounts:1,mqtt:{tasks:['a','b'],brokers:['broker'],checkpoints:['draft'],run_count:7}}));
};
document.querySelector('#open').onclick=()=>openRetiredCollectionCleanup(()=>{});
