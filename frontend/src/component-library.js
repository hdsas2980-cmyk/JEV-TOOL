import { provideGlobalConfig } from 'element-plus/es/components/config-provider/index.mjs';
import { ElMessage } from 'element-plus/es/components/message/index.mjs';
import { ElMessageBox } from 'element-plus/es/components/message-box/index.mjs';
import zhCn from 'element-plus/es/locale/lang/zh-cn.mjs';
import 'element-plus/es/components/message/style/css.mjs';
import 'element-plus/es/components/message-box/style/css.mjs';
import './element-theme.css';
import { activeDialog, notificationHost, feedbackTone } from './feedback-layer.js';

provideGlobalConfig({ locale: zhCn }, { provide() {} }, true);

const messageTypes = new Set(['success', 'warning', 'info', 'error']);

export function notify(message, tone = 'info') {
  if (!String(message ?? '').trim()) return;
  return ElMessage({
    message: String(message ?? ''),
    type: messageTypes.has(tone) ? tone : 'info',
    appendTo: notificationHost(),
    duration: tone === 'error' || String(message).length > 160 ? 0 : 3600,
    grouping: true,
    showClose: true,
  });
}

export function notifyFeedback(message, error = false) {
  return notify(message, feedbackTone(message, error));
}

// Replace browser-native validation bubbles; notify once for each submit attempt.
let validationNoticePending = false;
let validationNotice = null, validationInput = null;
const dismissValidationNotice = () => { validationNotice?.close?.(); validationNotice = null; validationInput = null; };
const reconcileValidationNotice = () => { if (validationInput?.validity?.valid || validationInput?.isConnected === false) dismissValidationNotice(); };
document.addEventListener('input', reconcileValidationNotice);
document.addEventListener('change', reconcileValidationNotice);
document.addEventListener('close', event => { if (event.target.contains?.(validationInput)) dismissValidationNotice(); }, true);
document.addEventListener('invalid', event => {
  event.preventDefault();
  if (validationNoticePending) return;
  validationNoticePending = true;
  const input = event.target;
  const label = input.labels?.[0]?.textContent?.trim() || input.getAttribute('aria-label') || '当前字段';
  dismissValidationNotice();
  validationInput = input;
  validationNotice = notify(label + '：' + (input.validationMessage || '请检查必填项与输入格式。'), 'error');
  input.focus();
  queueMicrotask(() => { validationNoticePending = false; });
}, true);

export async function confirmAction({
  title = '请确认',
  message,
  confirmText = '确认',
  cancelText = '取消',
  tone = 'warning',
} = {}) {
  try {
    await ElMessageBox.confirm(String(message ?? ''), title, {
      appendTo: activeDialog(),
      type: tone,
      confirmButtonText: confirmText,
      cancelButtonText: cancelText,
      autofocus: false,
      closeOnClickModal: false,
      distinguishCancelAndClose: true,
    });
    return true;
  } catch {
    return false;
  }
}
