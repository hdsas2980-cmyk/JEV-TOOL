import {createDialogClose} from './shared/dialog-close.js';
import { makeDialogWindow } from './ui.js';
import { notify } from './component-library.js';
import {clone,esc,expressionText,confirmationRows,confirmationText,applyConfirmationReview} from './editor-model.js';
import {icon,suspendParent} from './ui.js';
import {openExpression} from './expression-editor.js';

function reviewDialog(parent,title,body,apply){
  return new Promise(resolve=>{
    const resume=suspendParent(parent),dlg=document.createElement('dialog');dlg.className='review-dialog';makeDialogWindow(dlg);dlg.setAttribute('aria-label',title);
    dlg.innerHTML=`<div class="review-shell"><header class="editor-head"><h2>${esc(title)}</h2><button type="button" class="icon-close" data-close aria-label="关闭">${icon('close')}</button></header><div class="review-content">${body}</div><footer class="editor-foot"><span class="editor-feedback" role="status"></span><div class="editor-actions"><button type="button" class="button secondary" data-close>取消</button><button type="button" class="button primary" data-apply>应用到草稿</button></div></footer></div>`;
    let done=false;const finish=value=>{if(done)return;done=true;dlg.close();dlg.remove();resume();resolve(value);};
    const dismiss=createDialogClose(dlg,{finish:()=>finish(null)});
    dlg.addEventListener('input',()=>{dlg.dataset.dirty='true';});dlg.addEventListener('change',()=>{dlg.dataset.dirty='true';});
    dlg.addEventListener('cancel',e=>{e.preventDefault();void dismiss();});
    dlg.addEventListener('click',async e=>{if(e.target.closest('[data-close]'))void dismiss();if(e.target.closest('[data-apply]')){try{finish(await apply(dlg));notify('已应用到草稿；尚未保存任务配置。','success');}catch(error){dlg.querySelector('[role="status"]').textContent=error.message;notify(error.message,'error');}}});
    document.body.append(dlg);dlg.showModal();
  });
}
export function openConfirmationReview(parent,config){
  const rows=confirmationRows(config);
  return reviewDialog(parent,'业务确认清单',`<p class="notice">由业务负责人逐项核实后勾选并填写依据；撤销勾选会恢复门禁。这里只修改草稿，保存后仍须检查并显式启用，不会替您确认业务事实。</p><div class="confirmation-review-list">${rows.map((row,i)=>`<section class="confirmation-review-row"><label><input type="checkbox" data-confirm="${i}" ${row.confirmed?'checked':''}><strong>${esc(confirmationText(row))}</strong></label>${row.revised_item?`<details><summary>查看已被修订的历史条款</summary><p>${esc(typeof row.item==='string'?row.item:JSON.stringify(row.item))}</p></details>`:''}<label class="editor-field"><span>确认依据（勾选后必填）</span><textarea data-evidence="${i}" rows="2" placeholder="填写核对方式、结果或业务确认记录">${esc(row.evidence||'')}</textarea></label>${row.confirmed_at?`<small>上次保存确认：${esc(row.confirmed_at)}</small>`:''}</section>`).join('')||'<p class="editor-empty">当前没有待确认项或已确认记录。</p>'}</div>`,dlg=>{
    const result=rows.map((row,i)=>({...row,confirmed:dlg.querySelector(`[data-confirm="${i}"]`).checked,evidence:dlg.querySelector(`[data-evidence="${i}"]`).value.trim()}));
    if(result.some(row=>row.confirmed&&!row.evidence))throw new Error('每项已确认事项都需要填写确认依据，不能空白解除门禁。');
    const next=clone(config);applyConfirmationReview(next,result);return next.target_options;
  });
}
export async function openSharedContext(parent,config,options){
  const shared=clone(config.target_options?.shared_context||{constants:{},variables:{}});shared.constants??={};shared.variables??={};
  const rows=[...Object.entries(shared.constants).map(([name,item])=>({name,kind:'constants',readonly:true,...item})),...Object.entries(shared.variables).map(([name,item])=>({name,kind:'variables',...item}))];
  const promise=reviewDialog(parent,'共享变量',`<div class="editor-section-head"><div><h3>任务共享变量</h3><p>变量可引用来源字段或其他共享值；删除、循环和失效引用均会参与检查。数字、文本等常量直接在表达式中手写，不在这里定义。</p></div><div class="editor-section-head-side"><button type="button" class="button secondary" data-add-shared="variables">新增变量</button></div></div>${shared.constants&&Object.keys(shared.constants).length?'<p class="notice">历史共享常量仅只读兼容展示；请在“目标系统账套全局参数”目录或表达式文本中使用，不再新增共享常量。</p>':''}<div data-shared-rows></div>`,dlg=>{
    capture(dlg);const result={constants:{},variables:{}};const names=new Set();
    for(const row of rows){if(!/^[\p{L}_][\p{L}\p{N}_]*$/u.test(row.name))throw new Error('共享名称须以文字或下划线开头，仅含文字、数字、下划线。');if(names.has(row.name))throw new Error(`共享名称重复：${row.name}`);names.add(row.name);
      if(row.kind==='variables'){if(!row.expression?.trim())throw new Error(`变量 ${row.name} 的表达式不能为空。`);result.variables[row.name]={type:row.type||'text',expression:row.expression};}
      else {let value=row.value??'';if(['integer','decimal'].includes(row.type)){if(String(value).trim()===''||!Number.isFinite(Number(value)))throw new Error(`常量 ${row.name} 需要有效数字。`);value=Number(value);if(row.type==='integer'&&!Number.isSafeInteger(value))throw new Error(`常量 ${row.name} 需要安全整数。`);}if(row.type==='boolean'){if(!['true','false'].includes(String(value)))throw new Error(`常量 ${row.name} 请填写 true 或 false。`);value=String(value)==='true';}result.constants[row.name]={type:row.type||'text',value};}
    }return result;
  });
  const dlg=document.querySelector('.review-dialog:last-of-type');
  function capture(d){d.querySelectorAll('[data-shared-index]').forEach(node=>{rows[Number(node.dataset.sharedIndex)][node.dataset.key]=node.value;});}
  function render(){dlg.querySelector('[data-shared-rows]').innerHTML=rows.map((row,i)=>`<section class="shared-review-row"><label class="editor-field"><span>${row.kind==='variables'?'变量':'历史共享常量'}名称</span><input data-shared-index="${i}" data-key="name" value="${esc(row.name)}" ${row.readonly?'readonly':''}></label><label class="editor-field"><span>类型</span><select data-shared-index="${i}" data-key="type" ${row.readonly?'disabled':''}>${[['text','文本'],['integer','整数'],['decimal','小数'],['boolean','布尔'],['date','日期'],['datetime','日期时间']].map(([value,label])=>`<option value="${value}" ${row.type===value?'selected':''}>${label}</option>`).join('')}</select></label><label class="editor-field"><span>${row.kind==='variables'?'表达式':'历史值'}</span><input data-shared-index="${i}" data-key="${row.kind==='variables'?'expression':'value'}" value="${esc(row.kind==='variables'?row.expression:row.value)}" ${row.readonly?'readonly':''}></label><div class="editor-actions">${row.kind==='variables'?`<button type="button" class="button secondary" data-shared-expression="${i}">编辑表达式</button>`:''}${row.readonly?'':'<button type="button" class="button secondary" data-remove-shared="'+i+'">删除</button>'}</div></section>`).join('')||'<p class="editor-empty">尚未定义共享变量。</p>';}
  dlg.addEventListener('click',async e=>{capture(dlg);const add=e.target.closest('[data-add-shared]');if(add){rows.push({name:'',kind:'variables',type:'text',value:'',expression:''});render();}const remove=e.target.closest('[data-remove-shared]');if(remove && !rows[Number(remove.dataset.removeShared)]?.readonly){rows.splice(Number(remove.dataset.removeShared),1);render();}const edit=e.target.closest('[data-shared-expression]');if(edit){const i=Number(edit.dataset.sharedExpression);let raw=rows[i].expression||'';const result=await openExpression({parent:dlg,title:'编辑共享变量表达式',text:rows[i].expression||'',...options,onParsed:(_node,text)=>{raw=text;}});if(result){rows[i].expression=raw;render();}}});render();return promise;
}
