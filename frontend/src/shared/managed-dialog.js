import {makeDialogWindow,icon,applyActionIcons} from '../ui.js';
import {createDialogClose} from './dialog-close.js';
import {esc} from '../editor-model.js';
import {createBusyControls} from './busy-controls.js';

// Shared dialog lifecycle. Module-specific form content is supplied by its owner.
export function createManagedDialog({title,content,className='managed-dialog',kind='ordinary',size='medium'}) {
  const dialog=document.createElement('dialog');dialog.className=className;
  dialog.setAttribute('aria-label',title);
  dialog.innerHTML='<header class="editor-head"><h2>'+esc(title)+'</h2><button type="button" class="icon-close" data-close aria-label="关闭" title="关闭">'+icon('close')+'</button></header>'+content;
  let busy=false;
  const lockControls=createBusyControls(dialog);
  dialog.addEventListener('input',()=>{dialog.dataset.dirty='true';});
  dialog.addEventListener('change',()=>{dialog.dataset.dirty='true';});
  const close=createDialogClose(dialog,{isBusy:()=>busy});
  dialog.addEventListener('cancel',event=>{event.preventDefault();void close();});
  dialog.addEventListener('click',event=>{if(event.target.closest('[data-close]')){event.preventDefault();void close();}});
  dialog.addEventListener('close',()=>dialog.remove(),{once:true});
  const footer=dialog.querySelector('footer');
  if(footer&&!footer.querySelector('[data-close]')){const cancel=document.createElement('button');cancel.type='button';cancel.className='button secondary';cancel.dataset.close='true';cancel.textContent='关闭';footer.prepend(cancel);}
  document.body.append(dialog);makeDialogWindow(dialog,{kind,size});applyActionIcons(dialog);dialog.showModal();
  return {dialog,setBusy(value){busy=Boolean(value);lockControls(busy);}};
}
