import {createManagedDialog} from './shared/managed-dialog.js';
import {belongsToTask,esc,renderTaskLogRows} from './task-log-format.js';

export function openTaskLogs({taskId,taskName,load}){
  const title='采集记录 · '+taskName;
  const {dialog}=createManagedDialog({title,className:'task-log-dialog',kind:'ordinary',size:'large',content:'<div class="task-log-content"><p class="task-log-meta"><code>'+esc(taskId)+'</code><span data-task-log-count role="status">正在读取记录…</span></p><div class="table-wrap"><table class="data-table"><thead><tr><th>时间</th><th>类型</th><th>状态</th><th>记录编号</th><th>结果</th></tr></thead><tbody data-task-log-rows><tr><td colspan="5" class="task-log-empty">正在读取…</td></tr></tbody></table></div><p class="task-log-error" role="alert" hidden></p></div>'});
  void Promise.resolve().then(load).then(result=>{
    if(!dialog.isConnected)return;
    const items=Array.isArray(result?.items)?result.items:[];
    const taskItems=items.filter(item=>belongsToTask(item,taskId));
    dialog.querySelector('[data-task-log-rows]').innerHTML=renderTaskLogRows(taskItems,taskId);
    dialog.querySelector('[data-task-log-count]').textContent=`${taskItems.length} 条`;
  }).catch(error=>{
    if(!dialog.isConnected)return;
    dialog.querySelector('[data-task-log-rows]').innerHTML='<tr><td colspan="5" class="task-log-empty">记录读取失败。</td></tr>';
    const message=dialog.querySelector('.task-log-error');message.hidden=false;message.textContent=error?.message||'读取失败，请稍后重试。';
    dialog.querySelector('[data-task-log-count]').textContent='读取失败';
  });
  return dialog;
}
