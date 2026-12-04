import { bindDialogEscape } from './dialog-exit.js';
import { esc } from './editor-model.js';

import {Plus, RefreshCw, Pencil, Check, X, Copy, Pause, Play, Link, Database, List, Search, ArrowLeft, ArrowRight, Folder, Settings, Clock, ScanLine, Printer, LockKeyhole, Maximize, Minimize, Info, Trash2} from 'lucide';

// Shared local SVG icon library; no CDN, remote fonts, or runtime network request.
const icons={add:Plus,refresh:RefreshCw,edit:Pencil,check:Check,close:X,copy:Copy,pause:Pause,play:Play,link:Link,database:Database,list:List,search:Search,back:ArrowLeft,arrow:ArrowRight,folder:Folder,settings:Settings,clock:Clock,scan:ScanLine,print:Printer,lock:LockKeyhole,expand:Maximize,minimize:Minimize,restore:Copy,info:Info,delete:Trash2};
export function icon(name,size=20){
  const nodes=(icons[name]||icons.list).map(([tag,attrs])=>`<${tag} ${Object.entries(attrs).map(([key,value])=>`${key}="${esc(value)}"`).join(' ')}/>`).join('');
  return `<svg class="ui-icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${nodes}</svg>`;
}
export function toggleDialogMaximized(dialog, force) {
  if (!dialog) return false;
  const maximize = force === undefined ? !dialog.classList.contains('maximized') : Boolean(force);
  if (maximize) {
    if (!dialog.dataset.preMaximized) {
      dialog.dataset.preMaximized = JSON.stringify({
        left: dialog.style.left,
        top: dialog.style.top,
        right: dialog.style.right,
        bottom: dialog.style.bottom,
        margin: dialog.style.margin,
        width: dialog.style.width,
        height: dialog.style.height,
        maxWidth: dialog.style.maxWidth,
        maxHeight: dialog.style.maxHeight,
      });
    }
    dialog.classList.add('maximized');
    dialog.style.left = '0px';
    dialog.style.top = '0px';
    dialog.style.right = '0px';
    dialog.style.bottom = '0px';
    dialog.style.margin = '0px';
    dialog.style.width = '100vw';
    dialog.style.height = '100vh';
    dialog.style.maxWidth = '100vw';
    dialog.style.maxHeight = '100vh';
    return true;
  }
  dialog.classList.remove('maximized');
  let previous = {};
  try { previous = JSON.parse(dialog.dataset.preMaximized || '{}'); } catch {}
  for (const key of ['left','top','right','bottom','margin','width','height','maxWidth','maxHeight']) {
    dialog.style[key] = previous[key] || '';
  }
  delete dialog.dataset.preMaximized;
  if (dialog.dataset.left && dialog.dataset.top) {
    dialog.style.left = `${dialog.dataset.left}px`;
    dialog.style.top = `${dialog.dataset.top}px`;
    dialog.style.margin = '0px';
  }
  return false;
}

export function makeDialogWindow(dialog,{handle='.editor-head',kind='ordinary',size='medium'}={}){
  if(!dialog || dialog.dataset.windowReady==='true') return dialog;
  dialog.dataset.windowReady='true';
  dialog.classList.add('jev-dialog');dialog.dataset.dialogKind=kind;dialog.dataset.dialogSize=size;
  const decorate=()=>{
    const head=dialog.querySelector(handle);if(!head)return;
    head.classList.add('jev-dialog-head');
    for(const extra of head.querySelectorAll('[data-connection-action="collapse"]'))extra.hidden=true;
    const heading=head.querySelector('h2');if(heading&&!dialog.getAttribute('aria-label')&&!dialog.getAttribute('aria-labelledby'))dialog.setAttribute('aria-label',heading.textContent);
    if(!head.querySelector('[data-maximize],[data-action="maximize"],[data-connection-action="maximize"],[data-dialog-expand]')){
      const expand=document.createElement('button');expand.type='button';expand.className='icon-close';expand.dataset.dialogExpand='true';
      expand.onclick=()=>{toggleDialogMaximized(dialog);syncExpand();};
      const close=head.querySelector('.icon-close,[data-close]');(close?.parentElement||head).insertBefore(expand,close||null);
    }
    syncExpand();
  };
  const syncExpand=()=>{for(const button of dialog.querySelectorAll('[data-dialog-expand]')){const expanded=dialog.classList.contains('maximized');button.setAttribute('aria-label',expanded?'还原窗口':'最大化窗口');button.title=button.getAttribute('aria-label');button.innerHTML=icon(expanded?'minimize':'expand',18);}};
  // Some modules render their content after constructing the window. Decorate at
  // each show, without replacing their business handlers or unsaved-edit policy.
  const observer=new MutationObserver(()=>{const head=dialog.querySelector(handle);if(head&&!head.classList.contains('jev-dialog-head'))decorate();});observer.observe(dialog,{childList:true,subtree:true});
  const show=dialog.showModal.bind(dialog);let opener;
  dialog.showModal=()=>{decorate();opener=dialog.getRootNode().activeElement||document.activeElement;show();const input=[...dialog.querySelectorAll('input:not([type=hidden]),select,textarea')].find(node=>!node.disabled&&node.getClientRects().length);input?.focus({preventScroll:true});};
  dialog.addEventListener('close',()=>{if(opener?.isConnected&&!opener.inert)opener.focus({preventScroll:true});});
  dialog.addEventListener('click',event=>{if(event.target===dialog){const r=dialog.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom){dialog.querySelector(handle)?.focus?.();}}});

  bindDialogEscape(dialog);
  dialog.addEventListener('show',()=>{
    if(dialog.dataset.left && !dialog.classList.contains('maximized')){
      dialog.style.left=`${dialog.dataset.left}px`;
      dialog.style.top=`${dialog.dataset.top}px`;
      dialog.style.margin='0';
    }
  });
  const header=()=>dialog.querySelector(handle);
  let drag=null;
  dialog.addEventListener('pointerdown',(event)=>{
    const target=event.target;
    const head=target.closest(handle);
    if(!head || dialog.classList.contains('maximized') || target.closest('button,input,select,textarea,a')) return;
    const rect=dialog.getBoundingClientRect();
    dialog.style.margin='0';
    dialog.style.left=`${rect.left}px`;
    dialog.style.top=`${rect.top}px`;
    dialog.dataset.left=String(Math.round(rect.left));
    dialog.dataset.top=String(Math.round(rect.top));
    drag={x:event.clientX,y:event.clientY,left:rect.left,top:rect.top};
    head.setPointerCapture?.(event.pointerId);
    dialog.classList.add('is-dragging');
  });
  dialog.addEventListener('pointermove',(event)=>{
    if(!drag) return;
    const width=dialog.offsetWidth,height=dialog.offsetHeight;
    const left=Math.max(8,Math.min(window.innerWidth-width-8,drag.left+event.clientX-drag.x));
    const top=Math.max(8,Math.min(window.innerHeight-height-8,drag.top+event.clientY-drag.y));
    dialog.style.left=`${left}px`;dialog.style.top=`${top}px`;
    dialog.dataset.left=String(Math.round(left));dialog.dataset.top=String(Math.round(top));
  });
  const stop=()=>{drag=null;dialog.classList.remove('is-dragging');};
  dialog.addEventListener('pointerup',stop);dialog.addEventListener('pointercancel',stop);
  dialog.addEventListener('close',()=>{dialog.classList.remove('is-dragging');drag=null;});
  return dialog;
}

export function suspendParent(parent){
  if(!parent?.open) return ()=>{};
  const focus=document.activeElement; parent.inert=true; parent.classList.add('child-open');
  return ()=>{parent.inert=false;parent.classList.remove('child-open'); if(parent.open && focus?.isConnected) focus.focus({preventScroll:true});};
}
export function openPicker({title,items=[],value='',empty='当前目录没有可选项。',parent=null,allowEmpty=false}){
  return new Promise(resolve=>{
    const resume=suspendParent(parent), dlg=document.createElement('dialog');
    dlg.className='choice-dialog';
    makeDialogWindow(dlg,{size:'small'}); dlg.setAttribute('aria-label',title);
    let selected=String(value); let done=false;
    dlg.innerHTML=`<div class="choice-shell"><header class="editor-head"><h2>${esc(title)}</h2><button type="button" class="icon-close" data-close aria-label="关闭选择器">${icon('close')}</button></header><div class="choice-search"><label>${icon('search')}<input type="search" aria-label="检索可选项" placeholder="搜索名称、编码或说明"></label><span class="muted" data-count></span></div><div class="choice-results" role="listbox" aria-label="可选项"></div><footer class="editor-foot"><span class="muted">单击选中，双击或确认应用</span><div class="editor-actions">${allowEmpty?'<button type="button" class="button secondary" data-clear>清除选择</button>':''}<button type="button" class="button secondary" data-close>取消</button><button type="button" class="button primary" data-apply>确认选择</button></div></footer></div>`;
    const finish=result=>{if(done)return;done=true;dlg.close();dlg.remove();resume();resolve(result);};
    const render=()=>{
      const term=dlg.querySelector('input').value.trim().toLowerCase();
      const rows=items.filter(i=>`${i.label} ${i.value} ${i.description||''} ${i.group||''}`.toLowerCase().includes(term));
      dlg.querySelector('[data-count]').textContent=`${rows.length} 项`;
      dlg.querySelector('.choice-results').innerHTML=rows.length? rows.map(i=>`<button type="button" role="option" aria-selected="${selected===String(i.value)}" class="choice-item ${selected===String(i.value)?'selected':''}" data-value="${esc(i.value)}"><div><strong>${esc(i.label||i.value)}</strong><small>${esc(i.description||i.group||'')}</small></div><code>${esc(i.value)}</code>${icon('check',16)}</button>`).join(''):`<div class="editor-empty">${esc(term?'没有匹配项。':empty)}</div>`;
      dlg.querySelector('[data-apply]').disabled=!items.some(i=>String(i.value)===selected);
    };
    dlg.addEventListener('input',render);
    dlg.addEventListener('click',e=>{
      if(e.target.closest('[data-close]'))return finish(null);
      if(e.target.closest('[data-clear]'))return finish({value:'',label:'未设置'});
      const row=e.target.closest('[data-value]');if(row){selected=row.dataset.value;dlg.querySelectorAll('[data-value]').forEach(item=>{const active=item.dataset.value===selected;item.classList.toggle('selected',active);item.setAttribute('aria-selected',String(active));});dlg.querySelector('[data-apply]').disabled=false;}
      if(e.target.closest('[data-apply]'))finish(items.find(i=>String(i.value)===selected) || null);
    });
    dlg.addEventListener('dblclick',e=>{const row=e.target.closest('[data-value]');if(row)finish(items.find(i=>String(i.value)===row.dataset.value)||null);});
    dlg.addEventListener('cancel',e=>{e.preventDefault();finish(null);});
    document.body.append(dlg);render();dlg.showModal();dlg.querySelector('input').focus();
  });
}

// Apply the same local icon vocabulary to module actions without replacing labels/listeners.
export function applyActionIcons(root) {
  const actions={refresh:'refresh','collection-backup-plan':'clock','collection-public-receipts':'list','collection-edit':'edit','collection-resource-edit':'edit',
    'collection-resource-delete':'delete','collection-archive':'delete','collection-principal-edit':'edit',
    'collection-principal-archive':'delete','collection-new':'add','collection-database-new':'add',
    'collection-resource-new':'add','collection-principal-new':'add','collection-publish':'check',
    'collection-run':'play','collection-cancel':'pause','collection-database-copy':'copy',
    'collection-archives':'folder','collection-database-progress':'list','collection-table-ddl':'database',
    'collection-application-test':'check','collection-database-test':'check','collection-target-test':'check'};
  for(const button of root.querySelectorAll('button[data-action]')) {
    const name=actions[button.dataset.action];
    if(!name||button.querySelector('.ui-icon'))continue;
    button.insertAdjacentHTML('afterbegin',icon(name,16));
    button.classList.add('with-action-icon');
  }
}
