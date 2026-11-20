import { provideGlobalConfig } from 'element-plus/es/components/config-provider/index.mjs';
import { ElMessage } from 'element-plus/es/components/message/index.mjs';
import { ElMessageBox } from 'element-plus/es/components/message-box/index.mjs';
import zhCn from 'element-plus/es/locale/lang/zh-cn.mjs';
import 'element-plus/es/components/message/style/css.mjs';
import 'element-plus/es/components/message-box/style/css.mjs';
import './element-theme.css';

provideGlobalConfig({ locale: zhCn }, { provide() {} }, true);

const messageTypes = new Set(['success', 'warning', 'info', 'error']);

export function notify(message, tone = 'info') {
  ElMessage({
    message: String(message ?? ''),
    type: messageTypes.has(tone) ? tone : 'info',
    duration: 3600,
    grouping: true,
    showClose: true,
  });
}

export async function confirmAction({
  title = '请确认',
  message,
  confirmText = '确认',
  cancelText = '取消',
  tone = 'warning',
} = {}) {
  try {
    await ElMessageBox.confirm(String(message ?? ''), title, {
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
