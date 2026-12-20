import {issueButton} from './shared/field-issue.js';
import {createDialogClose} from './shared/dialog-close.js';
import { api } from './api.js';
import { esc } from './editor-model.js';
import { icon, searchField, makeDialogWindow, suspendParent } from './ui.js';

// Keep each divider position while navigating or reopening an expression in the workbench.
const directoryWidths=new Map();

function resizeDirectory(layout,mode){
  const divider=layout.querySelector('.expression-divider'),directory=layout.firstElementChild;
  let drag=null;
  const limits=()=>[Math.min(160,Math.floor(layout.clientWidth*.30)),Math.min(440,Math.floor(layout.clientWidth*.45))];
  const sync=()=>{
    if(!layout.clientWidth)return;
    const [min,max]=limits();
    divider.setAttribute('aria-valuemin',String(min));divider.setAttribute('aria-valuemax',String(max));
    divider.setAttribute('aria-valuenow',String(directory.offsetWidth));
    divider.setAttribute('aria-valuetext',`${directory.offsetWidth} 像素`);
  };
  function update(width){
    const [min,max]=limits();
    const value=Math.max(min,Math.min(max,Math.round(width)));
    directoryWidths.set(mode,value);layout.style.setProperty('--expression-directory-width',`${value}px`);sync();
  }
  if(directoryWidths.has(mode))layout.style.setProperty('--expression-directory-width',`${directoryWidths.get(mode)}px`);
  divider.addEventListener('pointerdown',event=>{
    if(event.button!==0||!event.isPrimary)return;
    drag={id:event.pointerId,x:event.clientX,width:directory.offsetWidth};
    divider.setPointerCapture(event.pointerId);event.preventDefault();divider.focus();
  });
  divider.addEventListener('pointermove',event=>{if(drag?.id===event.pointerId)update(drag.width+event.clientX-drag.x);});
  divider.addEventListener('lostpointercapture',event=>{if(drag?.id===event.pointerId)drag=null;});
  divider.addEventListener('keydown',event=>{
    const [min,max]=limits(),current=directory.offsetWidth;
    const width={ArrowLeft:current-16,ArrowRight:current+16,Home:min,End:max}[event.key];
    if(width!==undefined){event.preventDefault();update(width);}
  });
  const observer=new ResizeObserver(sync);observer.observe(layout);observer.observe(directory);sync();
  return ()=>observer.disconnect();
}

export function mountExpression(root,{text='',fields=[],variables=[],functions=[],globalValues=[],onChange=()=>{},onParsed=()=>{},onParseError=()=>{},filter=false,filterContext}={}){
  let revision=0,pending=null,disposed=false;
  const state={kind:'field',query:''};
  const openSourceGroups=new Set();
  const categories=filter?[['field','来源字段'],['variable','变量'],['function','函数']]:[['field','来源字段'],['variable','变量'],['function','函数'],['global','目标全局参数']];
  const operators=['=','<>','>','>=','<','<=','包含','不包含','并且','或者'];
  const directory=`<div class="expression-toolbar"><div class="segment-control" role="tablist" aria-label="表达式目录">${categories.map(([key,label])=>`<button type="button" role="tab" aria-selected="${key==='field'}" data-kind="${key}" class="${key==='field'?'active':''}">${label}</button>`).join('')}</div>${searchField({label:'检索表达式目录',placeholder:'搜索目录',data:'query',className:'expression-search'})}</div><div class="expression-results" role="region" aria-label="表达式可插入项"></div>`;
  const operatorsMarkup=`<div class="expression-operators" role="group" aria-label="运算符">${operators.map(op=>`<button type="button" data-insert-operator="${esc(op)}">${esc(op)}</button>`).join('')}</div>`;
  const textMarkup=`<section class="expression-text"><div class="editor-section-head expression-section-head"><div><h3>${filter?'WHERE 条件表达式':'填充表达式'}</h3></div><div class="editor-section-head-side"><button type="button" class="button secondary" data-parse>${icon('check',16)}解析检查</button></div></div><textarea class="expression-input" aria-label="${filter?'WHERE 条件表达式':'填充表达式'}" spellcheck="false" placeholder="双击目录项或单击运算符插入">${esc(text)}</textarea><div class="expression-result"><span data-expression-feedback role="status">${text?'待解析；原配置保持不变':filter?'没有附加筛选条件':'尚未配置填充表达式'}</span></div></section>`;
  root.innerHTML=`<div class="expression-filter-layout ${filter?'expression-filter-mode':'expression-mapping-mode'}"><aside class="expression-filter-directory">${directory}</aside><div class="expression-divider" role="separator" tabindex="0" aria-orientation="vertical" aria-label="调整表达式目录宽度" title="拖动调整宽度，也可使用左右方向键"></div><div class="expression-filter-editor">${operatorsMarkup}${textMarkup}</div></div>`;
  const disposeResize=resizeDirectory(root.firstElementChild,filter?'filter':'mapping');
  const area=root.querySelector('textarea'),feedback=root.querySelector('[data-expression-feedback]'),parseButton=root.querySelector('[data-parse]');
  const itemsFor=kind=>kind==='field'?fields:kind==='variable'?variables:kind==='function'?functions:globalValues;
  function renderItems(){
    const list=root.querySelector('.expression-results');
    const query=state.query.trim().toLowerCase();
    const isSource=state.kind==='field',isGlobal=state.kind==='global';
    const rows=itemsFor(state.kind).filter(item=>[item.label,item.value,item.name,item.description,item.signature,item.syntax,item.group,item.tableGroup].filter(Boolean).join(' ').toLowerCase().includes(query));
    const itemMarkup=item=>{
      const value=item.expression||item.value||item.name||'';
      const secondary=isSource?item.type:item.type||item.value_type||item.signature;
      return `<button type="button" class="expression-item${item.disabled?' disabled':''}" data-token="${esc(value)}" data-token-kind="${esc(state.kind)}" ${item.disabled?'disabled ':''}title="${esc(isGlobal?(item.label||''):(item.description||item.signature||value))} · 双击插入"><span><strong>${esc(item.label||item.name||value)}</strong>${!isGlobal&&secondary?`<small>${esc(secondary)}</small>`:''}</span>${!isGlobal&&!isSource?`<code>${esc(state.kind==='function'?`${value}()`:value)}</code>`:''}</button>`;
    };
    if(!rows.length){list.innerHTML='<div class="editor-empty">当前目录没有匹配项</div>';return;}
    if(!isSource&&!isGlobal){list.innerHTML=rows.map(itemMarkup).join('');return;}
    const groups=new Map();
    for(const item of rows){const key=item.group||(isSource?'来源字段':'全局参数');if(!groups.has(key))groups.set(key,{label:(isSource&&item.tableGroup)||key,items:[]});groups.get(key).items.push(item);}
    list.innerHTML=[...groups].map(([key,{label,items}])=>`<details class="expression-group${isSource?' expression-source-group':''}" ${isSource?`data-source-group="${esc(key)}"`:''} ${!isSource||query||openSourceGroups.has(key)?'open':''}><summary><span title="${esc(label)}">${esc(label)}</span><small>${items.length} 项</small></summary>${items.map(itemMarkup).join('')}</details>`).join('');
  }
  root.addEventListener('click',event=>{
    const group=event.target.closest('summary')?.closest('[data-source-group]');
    if(group&&!state.query.trim()){
      if(group.open)openSourceGroups.delete(group.dataset.sourceGroup);
      else openSourceGroups.add(group.dataset.sourceGroup);
    }
  });
  function insert(value,{insideFunction=false}={}){
    const start=area.selectionStart??area.value.length,end=area.selectionEnd??area.value.length;
    area.setRangeText(value,start,end,'end');
    if(insideFunction){const caret=start+value.length-1;area.setSelectionRange(caret,caret);}
    area.focus();revision++;onChange(area.value);setFeedback('表达式有未解析修改','warning');
  }
  function setFeedback(message,kind=''){
    if(kind==='error')feedback.replaceChildren(issueButton(message));else feedback.textContent=message;
    feedback.className=kind?`${kind}-text`:'';
    area.setAttribute('aria-invalid',String(kind==='error'));
  }
  function showCheck(check){
    setFeedback(check?.message||'语法检查通过',check?.status==='warning'?'warning':'success');
  }
  function parse(){
    if(pending)return pending;
    const raw=area.value.trim(),version=revision;
    if(!raw&&filter){onParsed(null,'');setFeedback('无附加条件');return Promise.resolve({node:null});}
    if(!raw){setFeedback('请先输入填充表达式。','error');return Promise.reject(new Error('请先输入填充表达式。'));}
    parseButton.disabled=true;setFeedback('正在检查…');
    pending=(async()=>{
      try{
        const result=await api.integration.parseExpression(raw,filter?filterContext:undefined);
        if(disposed||revision!==version)throw new Error('检查期间内容已改变，请重新检查。');
        const check=result.check||(filter?{status:'warning',message:'仅检查了语法；当前服务未返回筛选条件检查结果。'}:null);
        if(check?.status==='error')throw new Error(check.message);
        onParsed(result.node,area.value);
        showCheck(check);
        return {...result,check};
      }catch(error){if(!disposed&&revision===version){setFeedback(error.message,'error');onParseError(error.message);}throw error;}
      finally{pending=null;parseButton.disabled=false;}
    })();
    return pending;
  }
  function insertItem(item){
    if(!item||item.disabled)return;
    const kind=item.dataset.tokenKind,value=item.dataset.token;
    const selected=itemsFor(kind).find(candidate=>(candidate.expression||candidate.value||candidate.name||'')===value);
    selected?.onSelect?.();
    insert(kind==='function'?`${value}()`:kind==='field'?`[${value}]`:value,{insideFunction:kind==='function'});
  }
  root.addEventListener('dblclick',event=>insertItem(event.target.closest('[data-token]')));
  root.addEventListener('input',event=>{
    if(event.target===area){revision++;onChange(area.value);setFeedback('表达式有未解析修改','warning');}
    if(event.target.matches('[data-query]')){state.query=event.target.value;renderItems();}
  });
  root.addEventListener('click',event=>{
    const category=event.target.closest('[data-kind]');
    if(category){state.kind=category.dataset.kind;state.query='';root.querySelectorAll('[data-kind]').forEach(button=>{const active=button===category;button.classList.toggle('active',active);button.setAttribute('aria-selected',String(active));});const query=root.querySelector('[data-query]');query.value='';query.hidden=false;renderItems();return;}
    const item=event.target.closest('[data-token]');
    if(item){if(event.detail===0)insertItem(item);return;} // Native Enter/Space still activate focused items.
    const operator=event.target.closest('[data-insert-operator]');if(operator){insert(` ${operator.dataset.insertOperator} `);return;}
    if(event.target.closest('[data-parse]'))parse().catch(()=>{});
  });
  root.querySelector('[data-query]').hidden=false;renderItems();
  return {text:()=>area.value,parse,showCheck,dispose:()=>{disposed=true;disposeResize();}};
}
export async function openExpression(options){
  const {parent,title='编辑填充表达式'}=options, resume=suspendParent(parent);
  return new Promise(resolve=>{
    const dlg=document.createElement('dialog');dlg.className='expression-dialog';makeDialogWindow(dlg,{size:'large'});dlg.setAttribute('aria-label',title);
    dlg.innerHTML=`<div class="expression-dialog-shell"><header class="editor-head"><h2>${esc(title)}</h2><button class="icon-close" type="button" data-cancel aria-label="关闭表达式编辑器">${icon('close')}</button></header><div class="expression-host"></div><footer class="editor-foot"><div class="editor-actions"><button class="button secondary" type="button" data-cancel>取消</button><button class="button primary" type="button" data-apply>解析并应用</button></div></footer></div>`;
    document.body.append(dlg);const controller=mountExpression(dlg.querySelector('.expression-host'),{...options,onChange:text=>{dlg.dataset.dirty=String(text!==(options.text||''));options.onChange?.(text);},onParsed:options.onParsed});
    let closed=false;
    const close=value=>{if(closed)return;closed=true;controller.dispose();dlg.close();dlg.remove();resume();resolve(value);};
    const dismiss=createDialogClose(dlg,{finish:()=>close(null)});
    dlg.addEventListener('cancel',e=>{e.preventDefault();void dismiss();});
    dlg.addEventListener('click',async e=>{if(e.target.closest('[data-cancel]'))void dismiss();if(e.target.closest('[data-apply]')){const b=e.target.closest('button');b.disabled=true;try{const {node}=await controller.parse();if(node)close(node);}catch{}finally{b.disabled=false;}}});dlg.showModal();
  });
}
