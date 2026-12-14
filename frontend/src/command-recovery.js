import { api } from './api.js';
import { icon, makeDialogWindow } from './ui.js';
import { renderCommandReview } from './command-recovery-model.js';
import './command-recovery.css';

export function openCommandReview(taskId, commandId) {
  if (!taskId || !commandId) return;
  const dialog = document.createElement('dialog');
  dialog.className = 'command-recovery-dialog';
  dialog.setAttribute('aria-labelledby', 'command-recovery-title');
  dialog.innerHTML = `<header class="recovery-header"><h2 id="command-recovery-title">核查目标状态</h2><button type="button" class="icon-action" data-recovery-action="close" aria-label="关闭">${icon('close',18)}</button></header><div class="recovery-body"></div><footer class="recovery-footer"><button type="button" class="button secondary" data-recovery-action="close">返回执行记录</button><span class="recovery-feedback" role="status"></span><button type="button" class="button secondary" data-recovery-action="refresh">重新核查</button></footer>`;
  document.body.append(dialog);
  makeDialogWindow(dialog, {handle: '.recovery-header'});
  const body = dialog.querySelector('.recovery-body');
  const feedback = dialog.querySelector('.recovery-feedback');
  const refreshButton = dialog.querySelector('[data-recovery-action="refresh"]');
  let queryController;
  async function refresh() {
    if (refreshButton.disabled) return;
    queryController = new AbortController();
    refreshButton.disabled = true;
    feedback.textContent = '正在查询…';
    try {
      const result = await api.integration.reviewCommand(taskId, commandId, {signal: queryController.signal});
      if (!dialog.open) return;
      body.innerHTML = renderCommandReview(result);
      feedback.textContent = '';
    } catch (error) {
      if (dialog.open && error.name !== 'AbortError') feedback.textContent = error.message;
    } finally { refreshButton.disabled = false; }
  }
  function close() { queryController?.abort(); dialog.close(); }
  dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
  dialog.addEventListener('close', () => dialog.remove(), {once: true});
  dialog.addEventListener('click', event => {
    const action = event.target.closest('[data-recovery-action]')?.dataset.recoveryAction;
    if (action === 'close') close();
    if (action === 'refresh') refresh();
  });
  dialog.showModal();
  refresh();
  return dialog;
}
