import {installHelpTips} from './shared/help-tips.js';
if(typeof document!=='undefined')installHelpTips(document);
import {createPickerSelection} from './picker-selection.js';
import { activateDialog } from './feedback-layer.js';
import { bindDialogEscape } from './dialog-exit.js';
import { esc } from './editor-model.js';

import {Minus, Square, Plus, RefreshCw, Pencil, Check, X, Copy, Pause, Play, Link, Database, List, Search, ArrowLeft, ArrowRight, Folder, Settings, Clock, ScanLine, Printer, LockKeyhole, Maximize, Minimize, Info, Trash2, Eye, EyeOff, Code2, Download, Upload, FileText, TriangleAlert} from 'lucide';

// Shared local SVG icon library; no CDN, remote fonts, or runtime network request.
const icons={dock:Minus,window:Square,add:Plus,refresh:RefreshCw,edit:Pencil,check:Check,close:X,copy:Copy,pause:Pause,play:Play,link:Link,database:Database,list:List,search:Search,back:ArrowLeft,arrow:ArrowRight,folder:Folder,settings:Settings,clock:Clock,scan:ScanLine,print:Printer,lock:LockKeyhole,expand:Maximize,minimize:Minimize,restore:Copy,info:Info,delete:Trash2,eye:Eye,eyeOff:EyeOff,api:Code2,download:Download,upload:Upload,file:FileText,alert:TriangleAlert};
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
  if(kind==='drawer'){
    // A side sheet participates in modal focus management, never in window docking or drag.
    const show=dialog.showModal.bind(dialog);
    let opener;
    dialog.showModal=()=>{
      opener=dialog.getRootNode().activeElement;
      show();activateDialog(dialog);
      dialog.querySelector('input:not([type=hidden])')?.focus({preventScroll:true});
    };
    dialog.addEventListener('close',()=>{if(opener?.isConnected)opener.focus({preventScroll:true});},true);
    dialog.addEventListener('click',event=>{
      if(event.target===dialog&&event.clientX<dialog.getBoundingClientRect().left)dialog.querySelector('[data-close]')?.click();
    });
    bindDialogEscape(dialog);
    return dialog;
  }
  const header=()=>dialog.querySelector(handle);
  const keyBase=dialog.id||[...dialog.classList].join('.')+':'+size;
  let key,drag,opener,ignoreClose=0,modalDock=false;
  const expanded=()=>dialog.classList.contains('maximized');
  const maximized=()=>expanded()||dialog.classList.contains('jev-fullscreen');
  const position=(x,y)=>{
    if(!dialog.open||maximized()||dialog.dataset.minimized||!Number.isFinite(x)||!Number.isFinite(y))return;
    const clamp=(n,max)=>Math.round(Math.max(0,Math.min(n,max)));
    const left=clamp(x,innerWidth-dialog.offsetWidth),top=clamp(y,innerHeight-dialog.offsetHeight);
    Object.assign(dialog.style,{left:`${left}px`,top:`${top}px`,margin:'0'});
    Object.assign(dialog.dataset,{left:String(left),top:String(top)});
  };
  const fit=()=>position(Number(dialog.dataset.left),Number(dialog.dataset.top));
  const observer=new ResizeObserver(fit);
  function remember(){
    const {left,top}=dialog.dataset;
    try{localStorage.setItem(key,JSON.stringify({left,top,max:expanded()}));}catch{}
  }
  function sync(){
    const full=dialog.classList.contains('jev-fullscreen');
    for(const button of header()?.querySelectorAll('[data-window-control]')||[]){
      const [text,glyph]={dock:['最小化窗口','dock'],expand:expanded()?['还原窗口','restore']:['最大化窗口','window'],full:full?['退出全屏','minimize']:['全屏','expand']}[button.dataset.windowControl];
      button.title=text;button.setAttribute('aria-label',text);button.innerHTML=icon(glyph,17);
      button.hidden=full&&button.dataset.windowControl!=='full';
    }
  }
  const fullscreen=value=>{dialog.classList.toggle('jev-fullscreen',value);sync();fit();};
  // Keep form nodes, handlers and dirty state. Top-level windows become non-modal
  // while docked; child pickers must not release their suspended parent.
  function minimize(){
    if(dialog.dataset.minimized)return;
    const root=dialog.getRootNode();
    modalDock=[...root.querySelectorAll('dialog:modal')].some(x=>x!==dialog);
    const restore=document.createElement('button');restore.type='button';restore.className='jev-window-dock';
    restore.textContent='还原 · '+(header().querySelector('h2')?.textContent||'窗口');
    restore.onclick=e=>{e.stopPropagation();dialog.restoreWindow();};
    dialog.dataset.minimized='true';dialog.append(restore);
    if(!modalDock){ignoreClose++;dialog.close();dialog.show();}
    restore.focus();
  }
  const show=dialog.showModal.bind(dialog);
  dialog.restoreWindow=()=>{
    if(!dialog.dataset.minimized)return;
    if(!modalDock){ignoreClose++;dialog.close();show();}
    delete dialog.dataset.minimized;dialog.querySelector('.jev-window-dock')?.remove();
    activateDialog(dialog);fit();header()?.querySelector('button')?.focus();
  };
  function decorate(){
    const head=header();if(!head||head.querySelector('[data-window-control]'))return;
    head.classList.add('jev-dialog-head');
    const heading=head.querySelector('h2');if(heading&&!dialog.getAttribute('aria-label')&&!dialog.getAttribute('aria-labelledby'))dialog.setAttribute('aria-label',heading.textContent);
    const close=head.querySelector('.icon-close:not([data-action="collapse"]),[data-close],[data-recovery-action="close"]');
    const controls=document.createElement('span');controls.className='jev-window-actions';
    for(const action of ['dock','expand','full']){
      if(action==='dock'&&head.querySelector('[data-action="collapse"]'))continue;
      const button=document.createElement('button');button.type='button';button.className='icon-close';button.dataset.windowControl=action;
      button.onclick=e=>{
        e.stopPropagation();
        if(action==='dock')return minimize();
        if(action==='full')return fullscreen(!dialog.classList.contains('jev-fullscreen'));
        toggleDialogMaximized(dialog);fit();sync();remember();
      };
      controls.append(button);
    }
    (close?.parentElement||head).insertBefore(controls,close||null);sync();
  }
  new MutationObserver(decorate).observe(dialog,{childList:true,subtree:true});
  dialog.showModal=()=>{
    if(dialog.dataset.minimized)return dialog.restoreWindow();
    key='jev.dialog.v1.'+(dialog.dataset.windowKey||keyBase);
    let saved;try{saved=JSON.parse(localStorage.getItem(key));}catch{}
    if(typeof saved?.max==='boolean'&&saved.max!==expanded())toggleDialogMaximized(dialog,saved.max);
    delete dialog.dataset.left;delete dialog.dataset.top;
    if(!expanded())Object.assign(dialog.style,{left:'',top:'',margin:''});
    decorate();sync();opener=dialog.getRootNode().activeElement||document.activeElement;show();activateDialog(dialog);
    if(Number.isFinite(Number(saved?.left))&&Number.isFinite(Number(saved?.top))){
      dialog.dataset.left=saved.left;dialog.dataset.top=saved.top;fit();
    }
    observer.observe(dialog);window.addEventListener('resize',fit);
    const input=[...dialog.querySelectorAll('input:not([type=hidden]),select,textarea')].find(node=>!node.disabled&&node.getClientRects().length);input?.focus({preventScroll:true});
  };
  dialog.addEventListener('close',event=>{
    if(ignoreClose){ignoreClose--;event.stopImmediatePropagation();return;}
    observer.disconnect();window.removeEventListener('resize',fit);drag=null;dialog.classList.remove('is-dragging','jev-fullscreen');
    delete dialog.dataset.minimized;dialog.querySelector('.jev-window-dock')?.remove();
    if(opener?.isConnected&&!opener.inert)opener.focus({preventScroll:true});
  },true);
  dialog.addEventListener('keydown',event=>{
    if(event.key!=='Escape'||event.isComposing||!dialog.classList.contains('jev-fullscreen'))return;
    event.preventDefault();event.stopImmediatePropagation();fullscreen(false);
  },true);
  bindDialogEscape(dialog);
  dialog.addEventListener('pointerdown',event=>{
    const head=event.target.closest(handle);
    if(!head||event.button!==0||maximized()||event.target.closest('button,input,select,textarea,a'))return;
    const rect=dialog.getBoundingClientRect();
    drag={id:event.pointerId,x:event.clientX,y:event.clientY,left:rect.left,top:rect.top};
    head.setPointerCapture(event.pointerId);dialog.classList.add('is-dragging');
  });
  dialog.addEventListener('pointermove',event=>{
    if(drag?.id===event.pointerId)position(drag.left+event.clientX-drag.x,drag.top+event.clientY-drag.y);
  });
  const stop=()=>{if(drag){drag=null;dialog.classList.remove('is-dragging');remember();}};
  for(const name of ['pointerup','pointercancel','lostpointercapture'])dialog.addEventListener(name,stop);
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
