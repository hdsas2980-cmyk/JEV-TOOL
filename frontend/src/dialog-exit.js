// Route Esc through the same cancel event as browser Back, including Shadow DOM dialogs.
const bound = new WeakSet();
export function bindDialogEscape(dialog) {
  if (bound.has(dialog)) return;
  bound.add(dialog);
  dialog.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing || !dialog.open || dialog.inert) return;
    // A nested confirmation owns its own Escape. Never dismiss its parent as well.
    const layer = event.target.closest?.('dialog, [role="dialog"]');
    if (layer && layer !== dialog) return;
    event.preventDefault(); event.stopPropagation();
    if (dialog.dispatchEvent(new Event('cancel', {cancelable: true}))) dialog.close();
  });
}
