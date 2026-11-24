// Native modal dialogs sit above document.body regardless of z-index.
// The host must also belong to the active modal's subtree to avoid browser inertness.
const layers = new WeakMap();
export function activeDialog(doc = document) {
  return [...doc.querySelectorAll('dialog[open]')].at(-1) || doc.body;
}

export function notificationHost(doc = document) {
  let host = layers.get(doc);
  if (!host) {
    host = doc.createElement('div');
    host.id = 'jev-notification-layer';
    host.className = 'jev-notification-layer';
    host.setAttribute('popover', 'manual');
    layers.set(doc, host);
    const Observer = doc.defaultView?.MutationObserver;
    // Keep the same message nodes when editors replace their dialog contents,
    // and move them back to the next active dialog/body after a modal closes.
    if (Observer) new Observer(() => mountLayer(doc, host)).observe(doc.body, {
      childList: true, subtree: true, attributes: true, attributeFilter: ['open'],
    });
  }
  mountLayer(doc, host, false);
  if (typeof host.showPopover !== 'function') return host;
  // Move above a dialog opened since the previous notification; never take focus.
  if (host.matches(':popover-open')) host.hidePopover();
  host.showPopover();
  return host;
}

function mountLayer(doc, host, show = true) {
  const parent = activeDialog(doc);
  if (host.parentNode !== parent) parent.append(host);
  if (show && typeof host.showPopover === 'function' && !host.matches(':popover-open')) host.showPopover();
}

export function feedbackTone(message, error = false) {
  if (error) return 'error';
  if (/正在|未保存|请先|尚未|已选择|已填入|草稿/.test(message)) return 'info';
  if (/通过|成功|完成|已保存|已读取|已返回|已核对/.test(message)) return 'success';
  return 'info';
}
