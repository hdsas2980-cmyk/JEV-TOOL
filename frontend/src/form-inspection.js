import {esc} from './editor-model.js';
import {icon, makeDialogWindow, searchField, suspendParent} from './ui.js';

export function selectFormFields(fields, term, kind) {
  const query=term.trim().toLowerCase();
  return fields.filter(f=>{
    if(kind==='required' && f.metadata_required!==true)return false;
    if(kind==='limited' && f.mapping_supported && !f.mapping_limitation)return false;
    if(kind==='references' && !f.reference_form)return false;
    if(kind==='detail' && f.scope!=='detail')return false;
    return [f.label,f.key,f.path,f.entity,f.reference_form].join(' ').toLowerCase().includes(query);
  });
}

function projection(field) {
  if(!field.mapping_supported)return '仅核对';
  if(field.primary_key_descriptor)return '内码';
  return ({reference_number:'引用编码',scalar:'普通值',explicit_conversion:'指定转换'})[field.codec]||'可组装';
}

// No document values, default values, connection parameters or credentials.
function exportReport(info) {
  const {form_id,inspected_at,digest,source,raw_fields,fields}=info;
  const data={form_id,inspected_at,digest,source,raw_fields,fields,write_verified:false};
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
  link.download=`${form_id}-fields.json`;link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);
}

export function showFormFields(parent, item, info) {
  const dialog=document.createElement('dialog');
  dialog.className='choice-dialog form-inspection';
  makeDialogWindow(dialog,{size:'large'});
  const fields=info.fields, count=Array.isArray(info.entities)?info.entities.length:info.entities;
  const groups=[['all','全部'],['required','表单必录'],['references','引用资料'],['detail','明细'],['limited','有组装限制']];
  dialog.innerHTML=`<div class="choice-shell">
    <header class="editor-head"><h2>${esc(item.label)} · ${esc(info.form_id)}</h2><button type="button" class="icon-close" data-close aria-label="关闭字段核对">${icon('close')}</button></header>
    <div class="choice-search">${searchField({label:'搜索目标字段',placeholder:'字段名称、路径或引用资料'})}
      <select aria-label="字段范围">${groups.map(([key,name])=>`<option value="${key}">${name} (${selectFormFields(fields,'',key).length})</option>`).join('')}</select>
      <span data-count></span></div>
    <div class="choice-results"><table><thead><tr><th>字段名称</th><th>报文路径 / 引用资料</th><th>表单必录</th><th>组装方式</th></tr></thead><tbody></tbody></table></div>
    <footer class="editor-foot"><span class="muted">连接账号 · ${count} 个实体 · ${info.raw_fields} 个原始字段<br>路径含内码及关联项，表单必录不等于接口必填。未验证写入。</span>
      <div class="editor-actions"><button class="button secondary" data-export>下载字段清单</button><button class="button primary" data-close>关闭</button></div></footer></div>`;
  const $=s=>dialog.querySelector(s);
  function render(){
    const visible=selectFormFields(fields,$('input').value,$('select').value);
    $('[data-count]').textContent=`${visible.length} / ${fields.length} 项`;
    $('tbody').innerHTML=visible.map(f=>`<tr><td>${esc(f.label||f.key||'未命名')}<small>${esc(f.entity||'')}</small></td>
      <td><code>${esc(f.path||f.key||'无对应路径')}</code><small>${esc(f.reference_form||'')}</small></td>
      <td>${f.metadata_required===true?'是':f.metadata_required===false?'否':'—'}</td>
      <td>${projection(f)}<small>${esc(f.mapping_limitation||'')}</small></td></tr>`).join('')||'<tr><td colspan="4">没有匹配的字段</td></tr>';
    $('.choice-results').scrollTop=0;
  }
  $('input').addEventListener('input',render);$('select').addEventListener('change',render);
  $('[data-export]').onclick=()=>exportReport(info);
  dialog.querySelectorAll('[data-close]').forEach(button=>button.onclick=()=>dialog.close());
  render();const resume=suspendParent(parent);
  dialog.addEventListener('close',()=>{dialog.remove();resume();},{once:true});
  document.body.append(dialog);dialog.showModal();
}
