import {makeDialogWindow,icon,applyActionIcons} from '../ui.js';
import {confirmAction} from '../component-library.js';
import {esc} from '../editor-model.js';
import {createBusyControls} from './busy-controls.js';

// Shared dialog lifecycle. Module-specific form content is supplied by its owner.
export function createManagedDialog({title,content,className='managed-dialog'}) {
  const dialog=document.createElement('dialog');dialog.className=className;
  dialog.setAttribute('aria-label',title);
  dialog.innerHTML='<header class="editor-head"><h2>'+esc(title)+'</h2><button type="button" class="icon-close" data-close aria-label="关闭" title="关闭">'+icon('close')+'</button></header>'+content;
  let busy=false,confirming=false;
  const lockControls=createBusyControls(dialog);
  dialog.addEventListener('input',()=>{dialog.dataset.dirty='true';});
  dialog.addEventListener('change',()=>{dialog.dataset.dirty='true';});
  const close=async()=>{
    if(busy||confirming)return;
    confirming=true;
    try{
      if(dialog.dataset.dirty!=='true'||await confirmAction({title:'放弃未保存修改',message:'当前编辑内容尚未保存。返回后将丢弃这些修改。',confirmText:'放弃修改',cancelText:'继续编辑',tone:'warning'}))dialog.close();
    }finally{confirming=false;}
  };
  dialog.addEventListener('cancel',event=>{event.preventDefault();void close();});
  dialog.addEventListener('click',event=>{if(event.target.closest('[data-close]')){event.preventDefault();void close();}});
  dialog.addEventListener('close',()=>dialog.remove(),{once:true});
  document.body.append(dialog);makeDialogWindow(dialog);applyActionIcons(dialog);dialog.showModal();
  return {dialog,setBusy(value){busy=Boolean(value);lockControls(busy);}};
}
