import '../../src/styles.css';
import '../../src/collection/styles.css';
import {openTargetBackup} from '../../src/collection/backup-editor.js';
let writes=0;
window.fetch=async(path,options={})=>{
 if(path!=='/v1/collection/targets/test/backup')throw new Error('Unexpected fixture request');
 if(options.method==='POST'){
  const value=JSON.parse(options.body);if(value.expected_revision!==4||!value.confirm)throw new Error('Confirmation missing');
  document.querySelector('#test-status').textContent='提交次数：'+(++writes);
  return new Response(JSON.stringify({id:'isolated-test-backup',verified:true}));
 }
 return new Response(JSON.stringify({name:'测试目标',engine:'sqlite',database:'BusinessFacts',revision:4,
  message:'仅备份所选目标库全部表。不包含核心配置、身份或其他目标库；不自动恢复。'}));
};
document.querySelector('#open').onclick=()=>openTargetBackup('test');
