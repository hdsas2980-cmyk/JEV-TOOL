import { api } from './api.js';
import { icon, makeDialogWindow } from './ui.js';
import { notify } from './component-library.js';
import { recoveryMode, releasePayload, renderCommandReview } from './command-recovery-model.js';
import './command-recovery.css';

export function openCommandRecovery(taskId, commandId, onReleased = () => {}) {
  if (!taskId || !commandId) return;
  const dialog = document.createElement('dialog');
  dialog.className = 'command-recovery-dialog';
  dialog.setAttribute('aria-labelledby', 'command-recovery-title');
  dialog.innerHTML = `<header class="recovery-header"><div><h2 id="command-recovery-title">命令核查与解除</h2><p>按原命令核查金蝶，不执行业务写入</p></div><button type="button" class="icon-action" data-recovery-action="close" aria-label="关闭">${icon('close',18)}</button></header><div class="recovery-body" aria-live="polite"></div><footer class="recovery-footer"><button type="button" class="button secondary" data-recovery-action="close">返回执行记录</button><span class="recovery-feedback" role="status"></span><button type="button" class="button secondary" data-recovery-action="refresh">重新核查金蝶</button><button type="button" class="button primary" data-recovery-action="release" hidden>解除本条限制</button></footer>`;
  document.body.append(dialog);
  makeDialogWindow(dialog, {handle: '.recovery-header'});
  const body = dialog.querySelector('.recovery-body');
  const feedback = dialog.querySelector('.recovery-feedback');
  const submit = dialog.querySelector('[data-recovery-action="release"]');
  let review = null;
  let busy = false;
  let operation = '';
  let queryController = null;
  function setBusy(value) {
    busy = value;
    dialog.setAttribute('aria-busy', String(value));
    dialog.querySelectorAll('button, input, textarea').forEach(node => { node.disabled = value && (node.dataset.recoveryAction !== 'close' || operation === 'release'); });
  }
  function close() { if (operation === 'release' && busy) { feedback.textContent='正在保存解除记录，请等待结果后再返回。'; return; } queryController?.abort(); dialog.close(); }
  async function refresh() {
    if (busy) return;
    operation = 'query';
    queryController = new AbortController();
    review = null;
    submit.hidden = true;
    feedback.textContent = '正在核查原目标…';
    setBusy(true);
    try {
      const result = await api.integration.reviewCommand(taskId, commandId, {signal:queryController.signal});
      if (!dialog.isConnected) return;
      review = result;
      body.innerHTML = renderCommandReview(review);
      submit.hidden = !recoveryMode(review);
      submit.textContent = recoveryMode(review) === 'manual' ? '人工确认并解除' : '解除本条限制';
      feedback.textContent = review.released ? '已解除，未自动重投。' : '核查完成，未修改任何目标数据。';
    } catch (error) { if(dialog.isConnected && error.name!=='AbortError')feedback.textContent = error.message; }
    finally { setBusy(false); operation=''; }
  }
  async function release() {
    if (busy || !review) return;
    let payload;
    try {
      payload = releasePayload(review, {
        reason: dialog.querySelector('[name="recovery-reason"]')?.value,
        confirmedAbsent: dialog.querySelector('[name="recovery-confirm"]')?.checked,
        commandId: dialog.querySelector('[name="recovery-command"]')?.value,
      });
    } catch (error) { feedback.textContent = error.message; return; }
    operation = 'release';
    setBusy(true);
    feedback.textContent = '重新核查并保存解除留痕…';
    try {
      const result = await api.integration.releaseCommand(taskId, commandId, payload);
      review = {...review, released: true, release: result, claim_count: 0, request_key_count: 0,
        reason: '本条重投限制已解除。历史记录保留，未自动向金蝶重投。'};
      body.innerHTML = renderCommandReview(review);
      submit.hidden = true;
      feedback.textContent = '已解除。可由原调用方再次触发任务。';
      notify('本条限制已解除，未自动重投。', 'success');
      onReleased(result);
    } catch (error) {
      // A timeout may have committed. Require a GET readback, never blind retry.
      review = null;
      submit.hidden = true;
      feedback.textContent = `${error.message} 请点击“重新核查金蝶”确认当前状态。`;
    } finally { setBusy(false); operation=''; }
  }
  dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
  dialog.addEventListener('close', () => dialog.remove(), {once: true});
  dialog.addEventListener('click', event => {
    const action = event.target.closest('[data-recovery-action]')?.dataset.recoveryAction;
    if (action === 'close') close();
    if (action === 'refresh') refresh();
    if (action === 'release') release();
  });
  dialog.showModal();
  refresh();
  return dialog;
}
