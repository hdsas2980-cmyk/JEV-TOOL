// Native modal dialogs sit above document.body regardless of z-index.
// The host must also belong to the active modal's subtree to avoid browser inertness.
const layers = new WeakMap();
const modalStacks = new WeakMap();
const observers = new WeakMap();

// Register actual show order, not DOM order. Gateway dialogs live in an open
// ShadowRoot and are invisible to document.querySelectorAll().
export function activateDialog(dialog) {
  const doc = dialog.ownerDocument;
  const stack = (modalStacks.get(doc) || []).filter(item => item !== dialog && item.open && item.isConnected);
  stack.push(dialog); modalStacks.set(doc, stack);
  const observer = observers.get(doc);
  if (observer) observer.observe(dialog.getRootNode(), {childList:true,subtree:true,attributes:true,attributeFilter:['open']});
  const host = layers.get(doc);
  if (host) mountLayer(doc, host);
}

export function activeDialog(doc = document) {
  const focused = deepActiveElement(doc)?.closest?.('dialog[open]');
  if (focused && !focused.inert) return focused;
  const stack = (modalStacks.get(doc) || []).filter(item => item.open && item.isConnected);
  modalStacks.set(doc, stack);
  const registered = stack.filter(item => !item.inert).at(-1);
  if (registered) return registered;
  const visit = root => {
    const found = [...root.querySelectorAll('dialog[open]')].filter(item => !item.inert);
    for (const node of root.querySelectorAll('*')) if (node.shadowRoot) found.push(...visit(node.shadowRoot));
    return found;
  };
  return visit(doc).at(-1) || doc.body;
}

export function deepActiveElement(doc = document) {
  let element = doc.activeElement;
  while (element?.shadowRoot?.activeElement) element = element.shadowRoot.activeElement;
  return element;
}

// An independent native top-layer host keeps Element Plus styles in light DOM,
// above ordinary/wizard dialogs, including moved/maximized Shadow DOM windows.
export function createConfirmationLayer(title, doc = document) {
  const owner = activeDialog(doc), opener = deepActiveElement(doc);
  const element = doc.createElement('dialog');
  element.className = 'jev-confirmation-layer';
  element.setAttribute('aria-label', title);
  let cancel = () => {}, disposed = false;
  const requestCancel = event => {event.preventDefault();event.stopPropagation();cancel();};
  element.addEventListener('cancel', requestCancel);
  element.addEventListener('keydown', event => {if(event.key === 'Escape' && !event.isComposing) requestCancel(event);});
  doc.body.append(element);element.showModal();activateDialog(element);
  const Observer = doc.defaultView?.MutationObserver;
  const observer = Observer && owner !== doc.body ? new Observer(() => {
    if (!owner.isConnected || !owner.open) cancel();
  }) : null;
  if(observer){observer.observe(doc.body,{childList:true,subtree:true});observer.observe(owner.getRootNode(),{childList:true,subtree:true,attributes:true,attributeFilter:['open']});}
  return {element, onCancel(handler){cancel=handler;}, dispose(){
    if(disposed)return;disposed=true;observer?.disconnect();element.close();element.remove();
    const host=layers.get(doc);if(host)mountLayer(doc,host);
    if(opener?.isConnected && !opener.closest('[inert]') && (owner === doc.body || owner.open)) opener.focus({preventScroll:true});
  }};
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
    if (Observer) {
      const observer = new Observer(() => mountLayer(doc, host));observers.set(doc, observer);
      const options = {childList:true,subtree:true,attributes:true,attributeFilter:['open']};
      observer.observe(doc.body, options);
      for(const dialog of modalStacks.get(doc) || []) if(dialog.isConnected) observer.observe(dialog.getRootNode(), options);
    }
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
