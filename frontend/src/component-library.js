import {getNotificationPosition,isProgressNotice} from './notification-preferences.js';
import { provideGlobalConfig } from 'element-plus/es/components/config-provider/index.mjs';
import { ElMessage } from 'element-plus/es/components/message/index.mjs';
import { ElMessageBox } from 'element-plus/es/components/message-box/index.mjs';
import zhCn from 'element-plus/es/locale/lang/zh-cn.mjs';
import 'element-plus/es/components/message/style/css.mjs';
import 'element-plus/es/components/message-box/style/css.mjs';
import './element-theme.css';
import baseStyles from 'element-plus/theme-chalk/base.css?inline';
import iconStyles from 'element-plus/theme-chalk/el-icon.css?inline';
import badgeStyles from 'element-plus/theme-chalk/el-badge.css?inline';
import messageStyles from 'element-plus/theme-chalk/el-message.css?inline';
import themeStyles from './element-theme.css?inline';
import { createConfirmationLayer, notificationHost, feedbackTone } from './feedback-layer.js';

provideGlobalConfig({ locale: zhCn }, { provide() {} }, true);

const messageTypes = new Set(['success', 'warning', 'info', 'error']);

export function notify(message, tone = 'info') {
  if (!String(message ?? '').trim() || isProgressNotice(message,tone)) return;
  const host = notificationHost();
  host.dataset.position = getNotificationPosition();
  // Notifications can be mounted inside the gateway's ShadowRoot. Global CSS
  // does not cross that boundary; keep the component's own styles with its host.
  if (!host.querySelector('[data-feedback-styles]')) {
    const style = document.createElement('style');style.dataset.feedbackStyles='true';
    style.textContent=baseStyles+'\n'+iconStyles+'\n'+badgeStyles+'\n'+messageStyles+'\n'+themeStyles;host.prepend(style);
  }
  return ElMessage({
    message: String(message ?? ''),
    type: messageTypes.has(tone) ? tone : 'info',
    appendTo: host,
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
  const layer = createConfirmationLayer(title);
  try {
    const confirmation = ElMessageBox.confirm(String(message ?? ''), title, {
      appendTo: layer.element,
      type: tone,
      confirmButtonText: confirmText,
      cancelButtonText: cancelText,
      autofocus: false,
      closeOnPressEscape: false,
      closeOnClickModal: false,
      distinguishCancelAndClose: true,
    });
    layer.onCancel(() => layer.element.querySelector('.el-message-box__btns button')?.click());
    await confirmation;
    return true;
  } catch {
    return false;
  } finally {
    layer.dispose();
  }
}
