import {request} from '../api.js';
import {confirmAction} from '../component-library.js';
import {dialogShell} from './dialog.js';

export async function openRetiredCollectionCleanup(onSaved) {
 const {dialog,setBusy}=dialogShell('清理已退役来源','<div class="collection-form"><p class="wide" data-summary>正在核对退役范围…</p><p class="wide">原始配置将归档到当前核心数据库，清理与归档在同一事务中完成。不会连接来源或目标，不删除目标表，不影响其他采集任务。归档不会自动恢复或重新执行。</p><output class="wide" role="status"></output><footer class="wide"><button class="button primary" data-cleanup disabled>归档并清理</button></footer></div>');
 const output=dialog.querySelector('output'),button=dialog.querySelector('[data-cleanup]');
 try {
  const preview=await request('/v1/collection/maintenance/retired-mqtt');
  if(!dialog.isConnected)return;
  const data=preview.mqtt;
  dialog.querySelector('[data-summary]').textContent='任务 '+data.tasks.length+' 项，连接 '+data.brokers.length+' 项，编辑暂存 '+data.checkpoints.length+' 项，执行记录 '+data.run_count+' 条。涉及 '+preview.affected_accounts+' 个账户的授权变更后，这些账户需重新登录。';
  button.disabled=!preview.has_retired_data;
  output.dataset.tone='neutral';
  if(!preview.has_retired_data)output.textContent='没有需要清理的旧来源配置。';
  button.onclick=async()=>{
   if(!await confirmAction({title:'确认清理已退役来源',message:'旧任务、连接、暂存、运行和会话元数据将退出活动配置；原始状态保留在核心数据库内的不可变归档。目标数据不变。',confirmText:'归档并清理',tone:'warning'}))return;
   if(!dialog.isConnected)return;
   setBusy(true);output.dataset.tone='neutral';output.textContent='正在归档并清理…';
   try {
    const result=await request('/v1/collection/maintenance/retired-mqtt',{method:'POST',body:JSON.stringify({fingerprint:preview.fingerprint,confirm:true})});
    output.dataset.tone='success';output.textContent='已清理 '+result.removed_task_count+' 个旧任务。归档编号：'+result.archive_id+'。目标数据未删除。';
    setBusy(false);button.disabled=true;button.onclick=null;onSaved();
   }catch(error){setBusy(false);output.dataset.tone='error';output.textContent=error.message;}
  };
 }catch(error){output.dataset.tone='error';output.textContent=error.message;}
}
