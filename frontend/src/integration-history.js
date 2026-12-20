const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const show = value => value == null || value === '' ? '—' : esc(value);
const stateText=value=>({saved:'已保存',submitted:'已提交',audited:'已审核',success:'成功',failed:'失败',unknown:'待核',disabled:'未执行',sending:'发送中',queued:'排队中',received:'已受理',completed:'已完成'}[value]||value);
const empty = text => `<div class="state-panel"><h2>${text}</h2></div>`;

export function renderIntegrationRecords(data) {
  const items = Array.isArray(data?.items) ? data.items : [];
  if (!items.length) return empty('暂无投递记录');
  return `<div class="table-wrap"><table class="data-table integration-history-table"><thead><tr><th>投递时间 / 命令 ID</th><th>来源记录</th><th>执行状态</th><th>目标单据</th><th>耗时 / 错误</th><th>操作</th></tr></thead><tbody>${items.map(item => {
    const timing = item.performance?.total?.ms ?? item.performance?.total_ms;
    const action = {insert:'新增', update:'更新', delete:'删除', save:'保存', submit:'提交', audit:'审核', unaudit:'反审核', withdraw:'撤销提交'}[item.operation] || '';
    const reverse = op => item.failed_operation === op ? item.status : item[`kingdee_${op}_status`];
    const stages = [['撤销提交',reverse('withdraw')], ['反审核',reverse('unaudit')], ['删除',reverse('delete')], ['保存',item.kingdee_save_status], ['提交',item.kingdee_submit_status], ['审核',item.kingdee_audit_status]]
      .filter(([,value]) => value).map(([label,value]) => `${label}：${esc(stateText(value))}`).join(' · ');
    return `<tr><td>${show(item.created_at)}<code>${show(item.command_id)}</code></td>
      <td>${item.org_code?`<strong>组织 ${esc(item.org_code)}</strong>`:''}<code>${show(item.source_record_id)}</code>${item.batch_id?`<small>批次 ${esc(item.batch_id)}</small>`:''}${item.source_document_no ? `<small>${esc(item.source_document_no)}</small>` : ''}</td>
      <td><span class="state-pill ${item.status==='failed'?'error-text':item.status==='unknown'?'warning-text':''}">${action ? action + ' · ' : ''}${show(stateText(item.status))}</span>${stages ? `<small>${stages}</small>` : ''}</td>
      <td>编号：${show(item.kingdee_bill_no)}<small>内码：${show(item.kingdee_fid)}</small></td>
      <td>${Number.isFinite(timing) ? `${esc(timing)} ms` : '—'}${item.error_code ? `<small class="error-text">${esc(item.error_code)}</small>` : ''}${item.error_message ? `<small class="error-text">${esc(item.error_message)}</small>` : ''}</td>
      <td>${item.command_id ? `<button type="button" class="table-action" data-command-review="${esc(item.command_id)}">核查目标状态</button>` : '—'}</td></tr>`;
  }).join('')}</tbody></table></div>`;
}

export function integrationLogTaskId(item) {
  // Outbox config_id is an object type, not a task ID. Accept only task-owned records.
  if (item.kind === 'outbox' && typeof item.source_system === 'string' && item.source_system.startsWith('nx-task:')) {
    return item.source_system.slice('nx-task:'.length);
  }
  return item.kind === 'readonly_run' ? item.config_id || '' : '';
}
