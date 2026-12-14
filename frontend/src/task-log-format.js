export const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const statusLabels={queued:'排队中',running:'执行中',cancelling:'停止中',completed:'完成',cancelled:'已停止',failed:'失败',interrupted:'中断待核对',success:'成功',error:'失败'};

export function belongsToTask(item,taskId){return String(item.task_id||'')===taskId;}

export function renderTaskLogRows(items,taskId){
  const rows=(Array.isArray(items)?items:[]).filter(item=>belongsToTask(item,taskId)).map(item=>{
    const time=item.timestamp||item.updated_at||item.finished_at||item.started_at||item.created_at||'—';
    const record=item.run_id||item.id||'—';
    const status=item.status||'记录';
    const detail=item.message||item.detail||item.error_message||item.error_code||'—';
    const type=item.action||item.kind_label||item.kind||'执行记录';
    return `<tr><td><time>${esc(time)}</time></td><td>${esc(type)}</td><td><span class="state-pill">${esc(statusLabels[status]||status)}</span></td><td><code>${esc(record)}</code></td><td class="task-log-summary">${esc(detail)}</td></tr>`;
  }).join('');
  return rows||'<tr><td colspan="5" class="task-log-empty">该任务暂无执行记录。</td></tr>';
}
