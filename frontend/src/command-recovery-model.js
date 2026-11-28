const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const field = (name, value) => `<div><dt>${esc(name)}</dt><dd>${esc(value ?? '未取得')}</dd></div>`;

export function recoveryMode(review) {
  if (!review || review.released) return null;
  if (review.can_release_verified) return 'verified_absent';
  if (review.can_release_manual) return 'manual';
  return null;
}

export function releasePayload(review, {reason = '', confirmedAbsent = false, commandId = ''} = {}) {
  const mode = recoveryMode(review);
  if (!mode) throw new Error('当前命令不能解除，请重新核查。');
  if (reason.trim().length < 4 || reason.trim().length > 1000) throw new Error('请填写4～1000字处理原因。');
  if (!confirmedAbsent) throw new Error('请先确认已在原账套核实目标不存在。');
  if (mode === 'manual' && commandId.trim() !== review.command_id) throw new Error('请输入上方完整命令ID，确认仅解除这一条。');
  return {review_token: review.review_token, mode, reason: reason.trim(),
    confirmation_command_id: review.command_id, confirmed_absent: true};
}

export function renderCommandReview(review) {
  const mode = recoveryMode(review);
  const exists = review.kingdee_document_exists;
  const tone = review.released ? 'success' : exists === true ? 'blocked' : mode === 'verified_absent' ? 'ready' : 'unknown';
  const label = review.released ? '已解除' : exists === true ? '目标仍存在' : mode === 'verified_absent' ? '目标不存在' : '待核查';
  const release = review.release;
  return `<section class="recovery-outcome recovery-${tone}"><strong>${label}</strong><p>${esc(review.reason)}</p></section>
    <dl class="recovery-details">
      ${field('来源记录', review.source_record_id)}${field('原发布版本 / 历史结果', `v${review.mapping_version} · ${review.status}`)}
      <div class="recovery-wide"><dt>原命令ID</dt><dd><code>${esc(review.command_id)}</code></dd></div>
      ${field('目标类型 / 表单', `${review.document_type} / ${review.form_id}`)}${field('原目标内码 / 编码', `${review.kingdee_fid ?? '未取得'} / ${review.kingdee_bill_no ?? '未取得'}`)}
      ${field('原账套', review.target?.account_id)}${field('原连接', review.target?.profile_id)}
      <div class="recovery-wide"><dt>原目标服务</dt><dd>${esc(review.target?.base_url || '原命令未记录连接快照，请人工核实')}</dd></div>
    </dl>
    <div class="recovery-meta"><span>${esc(review.query_label)} · ${esc(review.checked_at ? new Date(review.checked_at).toLocaleString('zh-CN', {hour12: false}) : '尚未执行目标查询')}</span><span>${esc(review.claim_count)} 个占位 / ${esc(review.request_key_count)} 个幂等键</span></div>
    ${release ? `<section class="recovery-receipt"><strong>解除留痕</strong><p>${esc(release.reason)}</p><small>${esc(release.released_at)} · ${esc(release.mode === 'manual' ? '管理员人工确认（非系统验证）' : '已验证目标不存在')} · ${esc(release.evidence_id)}</small></section>` : ''}
    ${mode ? `<section class="recovery-controls"><h3>${mode === 'manual' ? '人工核实后解除' : '解除本条重投限制'}</h3>
      ${mode === 'manual' ? '<p class="recovery-warning">系统尚未证明目标不存在。请自行核对上方原账套、内码和编码；误解除可能导致重复创建。人工确认将单独留痕，不标记为系统核查通过。</p>' : ''}
      <label class="editor-field"><span>处理原因</span><textarea name="recovery-reason" rows="2" minlength="4" maxlength="1000" placeholder="例如：已在原账套删除缺少上级字段的分组，需要按已发布映射重新投递" required></textarea></label>
      ${mode === 'manual' ? '<label class="editor-field"><span>输入原命令ID确认范围</span><input name="recovery-command" autocomplete="off" spellcheck="false" required></label>' : ''}
      <label class="recovery-confirm"><input type="checkbox" name="recovery-confirm" required><span>我已核实原目标不存在；仅解除此命令限制，不自动重投。</span></label>
    </section>` : ''}
    <p class="recovery-boundary">历史记录和任务发布版本不变。下次触发仍执行来源校验、映射校验和目标编码查重。</p>`;
}
