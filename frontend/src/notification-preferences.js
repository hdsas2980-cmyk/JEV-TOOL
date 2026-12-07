const positions = new Set(['top-left','top-center','top-right','bottom-left','bottom-center','bottom-right']);
let notificationPosition = 'top-right';
export function setNotificationPreferences(preferences = {}) {
  notificationPosition = positions.has(preferences.notification_position) ? preferences.notification_position : 'top-right';
}
export function getNotificationPosition() { return notificationPosition; }
// Busy details remain inline; warnings that explain a blocked action still matter.
export function isProgressNotice(message, tone = 'info') {
  return tone === 'progress' || (tone === 'info' && /^正在/.test(String(message).trim()) && !/失败|错误|异常|无法/.test(String(message)));
}
