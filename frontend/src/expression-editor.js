import {createDialogClose} from './shared/dialog-close.js';
import { api } from './api.js';
import { notify } from './component-library.js';
import { esc } from './editor-model.js';
import { icon, makeDialogWindow, suspendParent } from './ui.js';

export function mountExpression(root,{text='',fields=[],variables=[],functions=[],globalValues=[],onChange=()=>{},onParsed=()=>{},filter=false}={}){
  let revision=0,pending=false,disposed=false;
  const state={kind:'field',query:''};
  const categories=filter?[['field','来源字段'],['variable','变量'],['function','函数']]:[['field','来源字段'],['variable','变量'],['function','函数'],['global','目标系统账套全局参数']];
  const operators=['=','<>','>','>=','<','<=','包含','不包含','并且','或者'];
  const directory=`<div class="expression-toolbar"><div class="segment-control" role="tablist" aria-label="表达式目录">${categories.map(([key,label])=>`<button type="button" role="tab" aria-selected="${key==='field'}" data-kind="${key}" class="${key==='field'?'active':''}">${label}</button>`).join('')}</div><label class="expression-search">${icon('search',15)}<input data-query type="search" placeholder="检索字段、变量、函数或全局参数" aria-label="检索表达式目录"></label></div><div class="expression-results" role="listbox" aria-label="表达式可插入项"></div>`;
  const operatorsMarkup=`<div class="expression-operators" role="group" aria-label="运算符">${operators.map(op=>`<button type="button" data-insert-operator="${esc(op)}">${esc(op)}</button>`).join('')}<span>点击插入到光标</span></div>`;
  const textMarkup=`<section class="expression-text"><div class="editor-section-head expression-section-head"><div><h3>${filter?'WHERE 条件表达式':'填充表达式'}</h3><small class="muted">只检查表达式语法，不代表业务校验通过</small></div><div class="editor-section-head-side"><button type="button" class="button secondary" data-parse>${icon('check',16)}解析检查</button></div></div><textarea aria-label="${filter?'WHERE 条件表达式':'填充表达式'}" spellcheck="false" placeholder="点击目录或运算符插入，也可直接编辑表达式">${esc(text)}</textarea><div class="expression-result"><span data-expression-feedback role="status">${text?'待解析；原配置保持不变':filter?'没有附加筛选条件':'尚未配置填充表达式'}</span></div></section>`;
  root.innerHTML=`<div class="expression-filter-layout ${filter?'expression-filter-mode':'expression-mapping-mode'}"><aside class="expression-filter-directory">${directory}</aside><div class="expression-filter-editor">${operatorsMarkup}${textMarkup}</div></div>`;
  const area=root.querySelector('textarea'),feedback=root.querySelector('[data-expression-feedback]');
  const itemsFor=kind=>kind==='field'?fields:kind==='variable'?variables:kind==='function'?functions:globalValues;
  function renderItems(){
    const list=root.querySelector('.expression-results');
    const query=state.query.trim().toLowerCase();
    const rows=itemsFor(state.kind).filter(item=>`${item.label||''} ${item.value||item.name||''} ${item.description||''} ${item.signature||''} ${item.syntax||''}`.toLowerCase().includes(query));
    const itemMarkup=item=>{
      const value=item.value||item.name||'';
      return `<button type="button" role="option" class="expression-item${item.disabled?' disabled':''}" data-token="${esc(value)}" data-token-kind="${esc(state.kind)}" ${item.disabled?'disabled ':''}title="${esc(item.description||item.signature||'')}"><span><strong>${esc(item.label||item.name||value)}</strong><small>${esc(item.group||item.type||item.value_type||item.signature||item.description||'')}</small></span><code>${esc(state.kind==='function'?`${value}()`:value)}</code></button>`;
    };
    if(!rows.length){list.innerHTML='<div class="editor-empty">当前目录没有匹配项</div>';return;}
    if(state.kind!=='global'){list.innerHTML=rows.map(itemMarkup).join('');return;}
    const groups=new Map();
    for(const item of rows){const group=item.group||'受控全局参数';if(!groups.has(group))groups.set(group,[]);groups.get(group).push(item);}
    list.innerHTML=[...groups].map(([group,items])=>`<details class="expression-group" open><summary>${esc(group)}<small>${items.length} 项</small></summary>${items.map(itemMarkup).join('')}</details>`).join('');
  }
  function insert(value,{insideFunction=false}={}){
    const start=area.selectionStart??area.value.length,end=area.selectionEnd??area.value.length;
    area.setRangeText(value,start,end,'end');
    if(insideFunction){const caret=start+value.length-1;area.setSelectionRange(caret,caret);}
    area.focus();revision++;onChange(area.value);feedback.textContent='表达式有未解析修改';feedback.className='warning-text';
  }
  async function parse(){
    if(pending)return null;
    const raw=area.value.trim(),version=revision;
    if(!raw&&filter){onParsed(null,'');feedback.textContent='无附加条件';feedback.className='';notify('无附加筛选条件','info');return null;}
    if(!raw){feedback.textContent='请先输入填充表达式。';feedback.className='error-text';notify(feedback.textContent,'error');throw new Error(feedback.textContent);}
    pending=true;root.querySelector('[data-parse]').disabled=true;feedback.textContent='正在解析…';
    try{const result=await api.integration.parseExpression(raw);if(disposed||revision!==version)throw new Error('解析期间内容已改变，请重新检查。');onParsed(result.node,area.value);feedback.textContent='解析通过 · 仅验证语法和字段引用格式，尚未验证来源数据值或业务结果';feedback.className='success-text';notify(feedback.textContent,'success');return result.node;}
    catch(error){if(!disposed){feedback.textContent=error.message;feedback.className='error-text';notify(error.message,'error');}throw error;}
    finally{pending=false;if(root.isConnected)root.querySelector('[data-parse]').disabled=false;}
  }
  root.addEventListener('input',event=>{
    if(event.target===area){revision++;onChange(area.value);feedback.textContent='表达式有未解析修改';feedback.className='warning-text';}
    if(event.target.matches('[data-query]')){state.query=event.target.value;renderItems();}
  });
  root.addEventListener('click',event=>{
    const category=event.target.closest('[data-kind]');
    if(category){state.kind=category.dataset.kind;state.query='';root.querySelectorAll('[data-kind]').forEach(button=>{const active=button===category;button.classList.toggle('active',active);button.setAttribute('aria-selected',String(active));});const query=root.querySelector('[data-query]');query.value='';query.hidden=false;renderItems();return;}
    if(event.detail>1)return; // A double-click inserts a token only once.
    const item=event.target.closest('[data-token]');
    if(item){const kind=item.dataset.tokenKind,value=item.dataset.token;insert(kind==='function'?`${value}()`:kind==='field'?`[${value}]`:value,{insideFunction:kind==='function'});return;}
    const operator=event.target.closest('[data-insert-operator]');if(operator){insert(` ${operator.dataset.insertOperator} `);return;}
    if(event.target.closest('[data-parse]'))parse().catch(()=>{});
  });
  root.querySelector('[data-query]').hidden=false;renderItems();
  return {text:()=>area.value,parse,dispose:()=>{disposed=true;}};
}
export async function openExpression(options){
  const {parent,title='编辑填充表达式'}=options, resume=suspendParent(parent);
  return new Promise(resolve=>{
    const dlg=document.createElement('dialog');dlg.className='expression-dialog';makeDialogWindow(dlg,{size:'large'});dlg.setAttribute('aria-label',title);
    dlg.innerHTML=`<div class="expression-dialog-shell"><header class="editor-head"><h2>${esc(title)}</h2><button class="icon-close" type="button" data-cancel aria-label="关闭表达式编辑器">${icon('close')}</button></header><div class="expression-host"></div><footer class="editor-foot"><span>只修改当前填充表达式；取消保留原值</span><div class="editor-actions"><button class="button secondary" type="button" data-cancel>取消</button><button class="button primary" type="button" data-apply>解析并应用</button></div></footer></div>`;
    document.body.append(dlg);let result=null;const controller=mountExpression(dlg.querySelector('.expression-host'),{...options,onChange:text=>{dlg.dataset.dirty=String(text!==(options.text||''));options.onChange?.(text);},onParsed:(node,text)=>{result=node;options.onParsed?.(node,text);}});
    let closed=false;
    const close=value=>{if(closed)return;closed=true;controller.dispose();dlg.close();dlg.remove();resume();resolve(value);};
    const dismiss=createDialogClose(dlg,{finish:()=>close(null)});
    dlg.addEventListener('cancel',e=>{e.preventDefault();void dismiss();});
    dlg.addEventListener('click',async e=>{if(e.target.closest('[data-cancel]'))void dismiss();if(e.target.closest('[data-apply]')){const b=e.target.closest('button');b.disabled=true;try{await controller.parse();if(result)close(result);}catch{}finally{b.disabled=false;}}});dlg.showModal();
  });
}
