import {installHelpTips} from './shared/help-tips.js';
if(typeof document!=='undefined')installHelpTips(document);
import {createPickerSelection} from './picker-selection.js';
import { activateDialog } from './feedback-layer.js';
import { bindDialogEscape } from './dialog-exit.js';
import { esc } from './editor-model.js';

import {Plus, RefreshCw, Pencil, Check, X, Copy, Pause, Play, Link, Database, List, Search, ArrowLeft, ArrowRight, Folder, Settings, Clock, ScanLine, Printer, LockKeyhole, Maximize, Minimize, Info, Trash2, Eye, EyeOff, Code2, Download, Upload, FileText, TriangleAlert} from 'lucide';

// Shared local SVG icon library; no CDN, remote fonts, or runtime network request.
const icons={add:Plus,refresh:RefreshCw,edit:Pencil,check:Check,close:X,copy:Copy,pause:Pause,play:Play,link:Link,database:Database,list:List,search:Search,back:ArrowLeft,arrow:ArrowRight,folder:Folder,settings:Settings,clock:Clock,scan:ScanLine,print:Printer,lock:LockKeyhole,expand:Maximize,minimize:Minimize,restore:Copy,info:Info,delete:Trash2,eye:Eye,eyeOff:EyeOff,api:Code2,download:Download,upload:Upload,file:FileText,alert:TriangleAlert};
export function icon(name,size=20){
  const nodes=(icons[name]||icons.list).map(([tag,attrs])=>`<${tag} ${Object.entries(attrs).map(([key,value])=>`${key}="${esc(value)}"`).join(' ')}/>`).join('');
  return `<svg class="ui-icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${nodes}</svg>`;
}
// Icon and editable text are one control; the wrapper owns its visual focus.
export function searchField({label,placeholder=label,value='',id='',data='',className=''}){
  const attribute=/^[a-z][a-z0-9-]*$/.test(data)?` data-${data}`:'';
  return `<label class="jev-search${className?` ${esc(className)}`:''}">${icon('search',16)}<input type="search" class="jev-search__input" aria-label="${esc(label)}" placeholder="${esc(placeholder)}" value="${esc(value)}"${id?` id="${esc(id)}"`:''}${attribute}></label>`;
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
  dialog.classList.add('jev-dialog','jev-controls');dialog.dataset.dialogKind=kind;dialog.dataset.dialogSize=size;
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
  dialog.showModal=()=>{decorate();opener=dialog.getRootNode().activeElement||document.activeElement;show();activateDialog(dialog);const input=[...dialog.querySelectorAll('input:not([type=hidden]),select,textarea')].find(node=>!node.disabled&&node.getClientRects().length);input?.focus({preventScroll:true});};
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
export function openPicker({title,items=[],value='',empty='当前目录没有可选项。',parent=null,allowEmpty=false,multiple=false,filters=[],initialFilter='all'}){
  return new Promise(resolve=>{
    const resume=suspendParent(parent),dlg=document.createElement('dialog'),selection=createPickerSelection(items,{multiple,value});
    dlg.className='choice-dialog';makeDialogWindow(dlg,{size:multiple?'medium':'small'});dlg.setAttribute('aria-label',title);
    let done=false,activeFilter=initialFilter,visible=[];
    dlg.innerHTML=`<div class="choice-shell"><header class="editor-head"><h2>${esc(title)}</h2><button type="button" class="icon-close" data-close aria-label="关闭选择器">${icon('close')}</button></header><div class="choice-search">${searchField({label:'检索可选项',placeholder:'搜索名称、编码或说明'})}<span class="muted" data-count></span></div>${multiple?`<div class="choice-batch-toolbar">${filters.length?`<div class="choice-filters" role="group" aria-label="字段分类">${filters.map(f=>`<button type="button" class="button secondary" data-filter="${esc(f.value)}">${esc(f.label)}</button>`).join('')}</div>`:''}<button type="button" class="button secondary" data-select-visible>全选可添加项</button><button type="button" class="button secondary" data-clear-visible>取消当前选择</button></div>`:''}<div class="choice-results" role="listbox" aria-label="可选项" ${multiple?'aria-multiselectable="true"':''}></div><footer class="editor-foot"><span class="muted" data-selection-hint></span><div class="editor-actions">${allowEmpty&&!multiple?'<button type="button" class="button secondary" data-clear>清除选择</button>':''}<button type="button" class="button secondary" data-close>取消</button><button type="button" class="button primary" data-apply>确认选择</button></div></footer></div>`;
    const finish=result=>{if(done)return;done=true;dlg.close();dlg.remove();resume();resolve(result);};
    const render=()=>{
      const term=dlg.querySelector('input').value.trim().toLowerCase(),filter=filters.find(f=>f.value===activeFilter);
      visible=items.filter(i=>(!filter?.matches||filter.matches(i))&&`${i.label} ${i.value} ${i.description||''} ${i.group||''}`.toLowerCase().includes(term));
      dlg.querySelector('[data-count]').textContent=`${visible.length} / ${items.length} 项`;
      dlg.querySelectorAll('[data-filter]').forEach(b=>{b.setAttribute('aria-pressed',String(b.dataset.filter===activeFilter));});
      dlg.querySelector('.choice-results').innerHTML=visible.length?visible.map(i=>`<button type="button" role="option" aria-selected="${selection.selected.has(String(i.value))}" class="choice-item ${selection.selected.has(String(i.value))?'selected':''}" data-value="${esc(i.value)}" ${i.disabled?'disabled aria-disabled="true"':''}><div><strong>${esc(i.label||i.value)}</strong><small>${esc(i.description||i.group||'')}</small></div><code>${esc(i.value)}</code>${icon('check',16)}</button>`).join(''):`<div class="editor-empty">${esc(term?'没有匹配项。':empty)}</div>`;
      const result=selection.result(),count=multiple?result.length:Number(Boolean(result));
      dlg.querySelector('[data-apply]').disabled=!count;
      dlg.querySelector('[data-apply]').textContent=multiple?`添加 ${count} 项`:'确认选择';
      dlg.querySelector('[data-selection-hint]').textContent=multiple?`已选 ${count} 项`:'单击选中，双击或确认应用';
      if(multiple){const eligible=visible.filter(i=>!i.disabled);dlg.querySelector('[data-select-visible]').disabled=!eligible.length;dlg.querySelector('[data-clear-visible]').disabled=!eligible.some(i=>selection.selected.has(String(i.value)));}
    };
    dlg.addEventListener('input',render);
    dlg.addEventListener('click',e=>{
      if(e.target.closest('[data-close]'))return finish(null);
      if(e.target.closest('[data-clear]'))return finish({value:'',label:'未设置'});
      const filter=e.target.closest('[data-filter]');if(filter){activeFilter=filter.dataset.filter;render();return;}
      if(e.target.closest('[data-select-visible]')){selection.selectVisible(visible);render();return;}
      if(e.target.closest('[data-clear-visible]')){selection.clearVisible(visible);render();return;}
      const row=e.target.closest('[data-value]');if(row&&!row.disabled){selection.toggle(row.dataset.value);render();return;}
      if(e.target.closest('[data-apply]'))finish(selection.result());
    });
    dlg.addEventListener('dblclick',e=>{const row=e.target.closest('[data-value]');if(!multiple&&row&&!row.disabled)finish(items.find(i=>!i.disabled&&String(i.value)===row.dataset.value)||null);});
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
