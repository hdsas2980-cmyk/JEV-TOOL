const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const field = (name, value) => `<div><dt>${esc(name)}</dt><dd>${esc(value ?? '未取得')}</dd></div>`;

export function renderCommandReview(review) {
  const action = {insert:'新增', update:'更新', delete:'删除', save:'保存', submit:'提交', audit:'审核', unaudit:'反审核', withdraw:'撤销提交'}[review.operation];
  const exists = review.kingdee_document_exists;
  const tone = exists === null ? 'unknown' : 'ready';
  return `<section class="recovery-outcome recovery-${tone}"><strong>${esc(review.query_label || '查询状态未知')}</strong></section>
    <dl class="recovery-details">
      ${field('来源记录', review.source_record_id)}${field('发布版本 / 投递结果', `v${review.mapping_version ?? '—'} · ${action ? action + ' · ' : ''}${review.status ?? '—'}`)}
      <div class="recovery-wide"><dt>命令 ID</dt><dd><code>${esc(review.command_id)}</code></dd></div>
      ${field('目标类型 / 表单', `${review.document_type ?? '—'} / ${review.form_id ?? '—'}`)}${field('目标内码 / 编码', `${review.kingdee_fid ?? '未取得'} / ${review.kingdee_bill_no ?? '未取得'}`)}
      ${field('原账套', review.target?.account_id)}${field('原连接', review.target?.profile_id)}
      <div class="recovery-wide"><dt>目标服务</dt><dd>${esc(review.target?.base_url || '未记录')}</dd></div>
    </dl>
    <div class="recovery-meta">${esc(review.checked_at ? new Date(review.checked_at).toLocaleString('zh-CN', {hour12: false}) : '未执行目标查询')}</div>`;
}
