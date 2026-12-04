import {request} from '../api.js';
import {dialogShell} from './dialog.js';
import {confirmAction} from '../component-library.js';
export async function openTargetBackup(identifier){
 const {dialog,setBusy}=dialogShell('备份采集目标库','<div class="collection-form"><p class="wide" data-scope>正在读取备份范围…</p><p class="wide collection-hint" data-note></p><output class="wide" role="status"></output><footer class="wide"><button type="button" class="button secondary" data-close>返回</button><button type="button" class="button primary" data-backup disabled>确认备份</button></footer></div>');
 const output=dialog.querySelector('output'), button=dialog.querySelector('[data-backup]');
 const path='/v1/collection/targets/backup?identifier='+encodeURIComponent(identifier);
 let scope,pending=false;
 try{
  scope=await request(path);if(!dialog.isConnected)return;
  dialog.querySelector('[data-scope]').textContent=scope.name+' · '+scope.engine+' · '+scope.database;
  dialog.querySelector('[data-note]').textContent=scope.message;
  button.disabled=false;
 }catch(error){if(dialog.isConnected)output.textContent=error.message;return;}
 button.onclick=async()=>{
  if(pending)return;pending=true;
  try{
   if(!await confirmAction({title:'确认备份目标库',message:'将备份 '+scope.database+' 的全部表。不会自动恢复、切换连接或备份其他目标库。',confirmText:'开始备份',cancelText:'返回核对'}))return;
   setBusy(true);output.textContent='正在备份并校验…';
   const result=await request(path,{method:'POST',body:JSON.stringify({expected_revision:scope.revision,confirm:true})});
   output.dataset.tone='success';output.textContent='备份已校验：'+result.id+'。此备份仅包含所选目标库。';
   button.dataset.completed='true';
  }catch(error){output.dataset.tone='error';output.textContent=error.message;}
  finally{pending=false;if(dialog.isConnected){setBusy(false);if(button.dataset.completed==='true')button.disabled=true;}}
 };
}
