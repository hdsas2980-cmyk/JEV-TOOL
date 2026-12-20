import {moduleActionDocs,moduleActionReference} from '../gateway/module-actions.js';
import {icon,makeDialogWindow} from '../ui.js';
import {esc} from '../editor-model.js';

export function openModuleReference(action){
  if(!action)return;
  const dialog=document.createElement('dialog');
  dialog.className='json-preview-dialog api-example-dialog';
  dialog.setAttribute('aria-label',action.title);
  makeDialogWindow(dialog,{size:'large'});
  dialog.innerHTML=`<div class="json-preview-shell"><header class="editor-head"><h2>${esc(action.title)}</h2><button type="button" class="icon-close" data-close aria-label="关闭">${icon('close')}</button></header>
    <div class="api-example-body">${moduleActionReference(action,location.origin)}</div>
    <footer class="editor-foot"><button type="button" class="button secondary" data-download>下载说明</button><button type="button" class="button primary" data-close>关闭</button></footer></div>`;
  dialog.querySelector('table')?.classList.add('data-table','module-params');
  dialog.querySelectorAll('[data-close]').forEach(node=>node.addEventListener('click',()=>dialog.close()));
  dialog.addEventListener('close',()=>dialog.remove(),{once:true});
  dialog.querySelector('[data-download]').addEventListener('click',()=>{
    const link=document.createElement('a');
    link.download=`jev-${action.id.replaceAll('.','-')}.md`;
    link.href=URL.createObjectURL(new Blob([moduleActionDocs(action,location.origin)],{type:'text/markdown;charset=utf-8'}));
    link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  });
  document.body.append(dialog);dialog.showModal();
}
