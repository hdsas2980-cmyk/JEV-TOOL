import {showFormFields} from './form-inspection.js';
import {searchField} from './ui.js';
import {api} from './api.js';
import {esc} from './editor-model.js';
import {confirmAction} from './component-library.js';

export function directoryPanel(saved) {
  return `<section class="editor-section license-panel"><h3>许可明细</h3>
    <div data-license-panel>${saved?'':'保存目标连接后可用。'}</div></section>`;
}

export async function mountLicenses(panel, profile, isCurrent, businessDirty) {
  const binding={profile_id:profile.id,expected_revision:profile.connection_revision};
  const params={profile_id:profile.id,account_id:profile.account_id,purpose:'inspect',expected_revision:profile.connection_revision};
  const current=()=>panel.isConnected&&isCurrent();
  const $=selector=>panel.querySelector(selector);
  let working=false;
  panel.innerHTML=`<div class="directory-buttons"><button type="button" class="button secondary" data-license="licenses">读取金蝶许可</button><button type="button" class="button secondary" data-license="download" disabled>下载许可清单</button><button type="button" class="button secondary" data-license="choose">导入许可清单</button><input type="file" hidden accept=".json" data-license-file><small>连接账号：${esc(profile.username)}</small></div>
      <small role="status"></small><div data-license-list></div>
      <div class="license-inspect">${searchField({label:'搜索核对对象',placeholder:'按对象名称、模块或 FormId 筛选',data:'form-search'})}
      <div class="directory-buttons"><select aria-label="核对业务对象" data-license-form></select><button type="button" class="button secondary" data-license="inspect">只读核对</button></div></div>
      `;
  const message=(text,error=false)=>{const node=$('[role=status]');node.textContent=text;node.classList.toggle('error-text',error);};
  let catalog, readId=0;
  function filterForms(){
    const q=$('[data-form-search]').value.trim().toLowerCase(),select=$('[data-license-form]'),old=select.value;
    const forms=(catalog?.items||[]).filter(x=>x.operation==='Save'&&[x.form_id,x.module,x.label].join(' ').toLowerCase().includes(q));
    select.innerHTML=Object.keys(catalog?.modules||{}).map(name=>{
      const group=forms.filter(x=>x.module===name);
      return group.length?`<optgroup label="${esc(name)} · ${group.length}">${group.map(x=>`<option value="${esc(x.form_id)}">${esc(x.label)} · ${esc(x.form_id)}${x.code?'':' · 仅核对'}</option>`).join('')}</optgroup>`:'';
    }).join('')||'<option value="">没有匹配对象</option>';
    if(forms.some(x=>x.form_id===old))select.value=old;
    $('[data-license=inspect]').disabled=working||!forms.length;
  }
  panel.addEventListener('input',e=>{if(e.target.matches('[data-form-search]'))filterForms();});
  async function refresh(){
    const id=++readId;
    const next=await api.integration.targetDirectory(params);
    if(!current()||id!==readId)return;
    catalog=next;
    filterForms();
    const rows=catalog.licenses||[];
    $('[data-license=download]').disabled=!rows.length;
    const date=new Date(catalog.license_checked_at).toLocaleString();
    $('[data-license-list]').innerHTML=licenseTable(rows);
    message(catalog.warning||(rows.length?`金蝶许可清单 · ${date}（24 小时内有效）`:'可直接读取当前账套的许可清单。'),!!catalog.warning);
  }
  function download(data,name){
    const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  }
  async function act(action,file){
    if(working||!current())return;
    if(businessDirty())return message('请先保存目标连接，再读取许可或核对对象。',true);
    if(action==='inspect'&&!$('[data-license-form]').value)return message('请先选择核对对象。',true);
    if(action==='choose')return $('[data-license-file]').click();
    working=true;
    const owned=[...panel.querySelectorAll('button:not(:disabled),input:not(:disabled),select:not(:disabled)')];owned.forEach(node=>node.disabled=true);
    try {
      if(!catalog&&['inspect','download'].includes(action))await refresh();
      if(!current())return;
      if(action==='download'){
        if(!catalog.licenses.length)return message('请先读取许可清单。',true);
        return download({schema:1,source:'kingdee.license-items',scope:catalog.scope,checked_at:catalog.license_checked_at,items:catalog.licenses},'kingdee-licenses.json');
      }
      const body={...binding,action};
      if(action==='import'){
        if(!file||file.size>4194304)throw new Error('请选择 4 MiB 以内的 JSON 清单。');
        try{body.report=JSON.parse(await file.text());}catch{throw new Error('清单不是有效的 JSON 文件。');}
        if(body.report?.source!=='kingdee.license-items')throw new Error('请选择当前连接下载的金蝶许可清单。');
        if(!current()||!await confirmAction({title:'导入当前连接的许可清单？',message:'保留原读取时间，不改变投递权限和任务。',confirmText:'确认导入'}))return;
      }
      if(!current()||businessDirty())return;
      const result=action==='inspect'?await api.integration.targetDirectory({...params,form_id:$('[data-license-form]').value,scope:catalog.scope}):await api.integration.targetLicenses(body);
      if(!current())return;
      if(action==='inspect'){
        const item=catalog.items.find(x=>x.form_id===result.form_id&&x.operation==='Save');
        if(!item||businessDirty()||result.form_id!==$('[data-license-form]').value)return;
        message(`${item.label} · ${result.raw_fields} 个原始字段${item.code?'':' · 仅核对，未开放投递'}`);
        showFormFields(panel.closest('dialog'),item,result);
      }
      else if(action==='licenses'){await refresh();}
      else if(action==='import'){await refresh();if(current())message(`已导入 ${result.count} 条许可明细。`);}
    }catch(error){if(current())message(error.message,true);}
    finally{working=false;owned.forEach(node=>node.disabled=false);if(current()){$('[data-license=download]').disabled=!catalog?.licenses?.length;$('[data-license=inspect]').disabled=!$('[data-license-form]').value;}}
  }
  panel.addEventListener('click',e=>{const b=e.target.closest('[data-license]');if(b)act(b.dataset.license);});
  panel.addEventListener('change',e=>{if(e.target.matches('[data-license-file]')){const file=e.target.files[0];e.target.value='';if(file)act('import',file);}});
  $('[data-license=inspect]').disabled=true;
  try{await refresh();}catch(error){if(current())message(error.message,true);}
}

export function licenseTable(rows) {
  if(!rows.length)return '<p class="license-empty">暂无许可记录</p>';
  const types=new Map([['SubSystem','子系统'],['Feature','功能'],['Group','分组']]);
  const summary=[...types].map(([key,label])=>{
    const group=rows.filter(item=>item.Type===key);
    return `${label} ${group.filter(item=>item.Isbought).length}/${group.length}`;
  }).join(' · ');
  return `<div class="license-summary"><strong>共 ${rows.length} 条</strong><small>已购 / 总数　${summary}</small></div>
    <div class="license-rows" tabindex="0" role="region" aria-label="许可明细"><table class="data-table" aria-label="许可明细">
      <thead><tr><th scope="col">许可名称</th><th scope="col">类别</th><th scope="col">许可状态</th><th scope="col">数量</th></tr></thead>
      <tbody>${rows.map(i=>`<tr><td>${esc(i.Name)}</td><td>${esc(types.get(i.Type)||i.Type)}</td><td>${i.Isbought?'已购':'未购'}</td><td>${i.Isbought?esc(i.Quantity??'—'):'—'}</td></tr>`).join('')}</tbody>
    </table></div>`;
}
