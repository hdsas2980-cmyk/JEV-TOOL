import { api } from './api.js';
import { notifyFeedback, confirmAction } from './component-library.js';
import { esc } from './editor-model.js';
import { icon, makeDialogWindow, openPicker, toggleDialogMaximized } from './ui.js';

let dialog,kind,original,draft,onSaved=()=>{},busy=false,operation='',epoch=0,dirty=false;
const $=selector=>dialog?.querySelector(selector);
const field=(label,key,value,extra='')=>`<label class="editor-field"><span>${esc(label)}</span><input data-connection-field="${esc(key)}" value="${esc(value??'')}" ${extra}></label>`;
const generatedId=connectionKind=>`${connectionKind==='source'?'source':'target'}-${crypto.randomUUID().replaceAll('-','').slice(0,12)}`;
const emptyConnection=connectionKind=>connectionKind==='source'
  ?{id:generatedId(connectionKind),name:'',server:'',port:1433,database:'',username:'',tds_version:'7.0'}
  :{id:generatedId(connectionKind),name:'',base_url:'',account_id:'',username:'',system:'kingdee'};
function ensure(){
  if(dialog)return;
  dialog=document.createElement('dialog');dialog.className='connection-editor-dialog';makeDialogWindow(dialog);dialog.setAttribute('aria-labelledby','connection-editor-title');document.body.append(dialog);
  dialog.addEventListener('cancel',e=>{e.preventDefault();closeEditor();});
  const changed=()=>{dirty=true;dialog.dataset.dirty='true';setFeedback('有未保存修改',false,true);};
  dialog.addEventListener('input',changed);dialog.addEventListener('change',changed);
  dialog.addEventListener('click',event=>{
    const action=event.target.closest('[data-connection-action]')?.dataset.connectionAction;
    if(action==='close'||action==='collapse')closeEditor();if(action==='maximize')toggleDialogMaximized(dialog);if(action==='save')save();if(action==='test')test();if(action==='discover')discover();
    const account=event.target.closest('[data-discover-value]');if(account){const value=account.dataset.discoverValue;const key=kind==='target'?'account_id':'database';if(original?.password_saved&&String(value)!==String(draft[key]||'')){setFeedback('连接 ID 已绑定原服务/账套；如需切换，请新建连接 ID。',true);return;}setField(key,value);const label=account.dataset.discoverName||value;const number=account.dataset.discoverNumber;setFeedback(kind==='target'?`已选择账套：${label} · ID：${value}${number?` · 编号：${number}`:''}；保存后写入连接配置。`:`已选择 ${value}，保存后写入连接配置。`);}
  });
}
function setFeedback(text,error=false,silent=false){for(const node of [$('#connection-feedback'),$('#connection-foot-feedback')])if(node){node.textContent=text;node.classList.toggle('error-text',error);node.classList.toggle('success-text',!error&&/已保存|完成|已返回/.test(text));}if(!silent)notifyFeedback(text,error);}
function setField(key,value){const input=$(`[data-connection-field="${key}"]`);if(input)input.value=value;draft[key]=value;dirty=true;dialog.dataset.dirty='true';}
function read(){
  for(const node of dialog.querySelectorAll('[data-connection-field]')){
    if(node.validity.valid && (!node.required || node.value.trim()))continue;
    node.focus();
    throw new Error((node.labels?.[0]?.textContent?.trim()||'当前字段')+'：'+(node.validationMessage||'请填写必填内容。'));
  }
  const next={...draft};dialog.querySelectorAll('[data-connection-field]').forEach(node=>{const value=node.value.trim();next[node.dataset.connectionField]=node.type==='number'&&value!==''?Number(value):value;});return next;
}
function result(value,error=false){
  const node=$('#connection-result');node.className=`connection-result ${error?'connection-error':''}`;
  if(Array.isArray(value?.items)){
    const items=value.items;
    node.innerHTML=`<div class="connection-result-head"><strong>${kind==='target'?'发现账套目录':'发现数据库目录'}</strong><span>${items.length} 项</span></div><div class="discovery-list">${items.map(item=>{
      if(typeof item==='string'){const val=item;return `<button type="button" class="discovery-item" data-discover-value="${esc(val)}"><span><strong>${esc(val)}</strong></span>${icon('arrow',14)}</button>`;}
      const val=kind==='target'?(item.account_id||item.id||''):(item.database||item.id||item.name||'');
      const name=kind==='target'?(item.name||'未命名账套'):(item.name||item.database||val);
      const number=kind==='target'?(item.number||''):'';
      const detail=kind==='target'?`ID：${val}${number?` · 编号：${number}`:''}`:(item.server?`${item.server} · ${val}`:item.schema?`${item.schema} · ${val}`:val);
      return `<button type="button" class="discovery-item discovery-account" data-discover-value="${esc(val)}" data-discover-name="${esc(name)}" data-discover-number="${esc(number)}"><span><strong>${esc(name)}</strong><small>${esc(detail)}</small></span>${icon('arrow',14)}</button>`;
    }).join('')}</div>`;
  }else node.textContent=typeof value==='string'?value:JSON.stringify(value,null,2);
}
function render(){
  const isSource=kind==='source';const saved=Boolean(original?.password_saved);const bindingLocked=saved;const hasSavedConfig=Boolean(isSource?original?.server:original?.base_url);
  dialog.innerHTML=`<div class="connection-editor-shell"><header class="editor-head connection-editor-heading"><h2 id="connection-editor-title">${hasSavedConfig?'编辑':'新增'}${isSource?'来源连接':'目标连接'}</h2><div class="editor-window-actions"><span class="tag ${saved?'tag-success':'tag-muted'}">${saved?'密码已保存':'需要凭据'}</span><button type="button" class="icon-close" data-connection-action="collapse" aria-label="收起弹窗" title="收起">${icon('minimize')}</button><button type="button" class="icon-close" data-connection-action="maximize" aria-label="最大化或还原" title="最大化 / 还原">${icon('expand')}</button><button type="button" class="icon-close" data-connection-action="close" aria-label="关闭" title="关闭">${icon('close')}</button></div></header><section class="connection-editor-body"><p class="notice">${isSource?'只读 SQL Server 目录；密码只写入本机安全存储。':'目标系统地址、账套和用户名来自实际连接；测试不会写入单据。'}</p><div class="connection-layout"><section class="editor-section"><div class="editor-section-head"><div><h3>连接基本信息</h3><p>必填项集中在这里，其他字段不要求手写 JSON。</p></div><span class="tag tag-muted">${hasSavedConfig?'已配置连接':'新连接'}</span></div><div class="editor-grid two">${field('连接 ID','id',draft.id,'readonly')}${field('连接名称','name',draft.name||'','required placeholder="用于页面识别"')}${isSource?field('服务器','server',draft.server,`required placeholder="主机名或 IP" ${bindingLocked?'readonly':''}`):field('目标系统根地址','base_url',draft.base_url,`required placeholder="http://host/K3Cloud" ${bindingLocked?'readonly':''}`)}${isSource?field('端口','port',draft.port??1433,`type="number" min="1" max="65535" ${bindingLocked?'readonly':''}`):''}${field(isSource?'数据库':'账套 ID',isSource?'database':'account_id',isSource?draft.database:draft.account_id,`required ${bindingLocked?'readonly':''}`)}${field('用户名','username',draft.username,'required')}${isSource?field('TDS 版本','tds_version',draft.tds_version||'7.0','placeholder="7.0"'):field('系统适配器','system',draft.system||'kingdee','readonly')}</div>${saved?`<div class="connection-binding-note"><strong>连接绑定已锁定</strong><span>${isSource?'原连接 ID 绑定的服务器、端口和数据库不可改指其他来源。':'原连接 ID 绑定的服务地址和账套不可改指其他目标。'}如需切换，请创建新的连接 ID；连接名称仍可单独修改。</span></div>`:''}<label class="editor-field connection-password"><span>新密码</span><input data-connection-field="password" type="password" autocomplete="new-password" ${saved?'':'required'} placeholder="${saved?'留空保留已保存密码':'首次保存必须填写'}"></label><div class="connection-security-note"><strong>密码边界</strong><span>${saved?'服务端仅返回 password_saved，不回显密码；留空保存会保留原凭据。':'首次保存必须输入密码；不会创建 TXT 文件。'}</span></div></section><section class="editor-section connection-result-panel"><div class="editor-section-head"><div><h3>测试与发现</h3><p>结果只展示服务真实响应，不自动修改连接或业务单据。</p></div><span id="connection-feedback" class="muted">未执行</span></div><div id="connection-result" class="connection-result">选择“发现目录”读取真实账套/数据库枚举。</div></section></div></section><footer class="editor-foot"><span class="editor-feedback" id="connection-foot-feedback">${saved?'密码已保存；可直接测试连接。':'未保存'}</span><div class="editor-actions"><button type="button" class="button secondary" data-connection-action="discover">${isSource?'发现数据库':'发现账套'}</button><button type="button" class="button secondary" data-connection-action="test">测试连接</button><button type="button" class="button secondary" data-connection-action="close">取消</button><button type="button" class="button primary" data-connection-action="save">保存连接</button></div></footer></div>`;
}
function setBusy(value,mode='') {
  busy=value;operation=mode;dialog.setAttribute('aria-busy',String(value&&mode==='save'));
  dialog.querySelectorAll('button,input,select,textarea').forEach(node=>{
    if(value&&!node.disabled&&!(node.dataset.connectionAction==='close'&&mode!=='save')){node.dataset.operationOwned='true';node.disabled=true;}
    if(!value&&node.dataset.operationOwned){node.disabled=false;delete node.dataset.operationOwned;}
  });
}
async function closeEditor(){
  if(busy&&operation==='save'){setFeedback('正在保存连接，请等待结果后再关闭。',true);return;}
  const token=epoch;
  if(dirty&&!await confirmAction({title:'放弃连接修改',message:'关闭将丢弃未保存的连接配置。',confirmText:'放弃修改',cancelText:'继续编辑'}))return;
  if(token!==epoch)return;
  epoch++;setBusy(false);dialog.close();dialog.dataset.dirty='false';dirty=false;
}
async function run(mode,work){
  if(busy)return;
  let config;try{config=read();}catch(error){setFeedback(error.message,true);return;}
  const token=++epoch;setBusy(true,mode);
  try{await work(config,()=>token===epoch&&dialog.open);}catch(error){if(token===epoch&&dialog.open){result(error.message,true);setFeedback(error.message,true);}}
  finally{if(token===epoch)setBusy(false);}
}
async function test(){
  return run('test',async(config,active)=>{setFeedback('正在测试真实连接…');const password=config.password||'';delete config.password;const value=kind==='source'?await api.integration.discoverDatabases(config,password):await api.integration.testTarget(config,password);if(!active())return;const failed=value?.ok===false||value?.success===false;result(value,failed);setFeedback(failed?(value.message||'连接测试未通过'):'连接测试完成 · 非业务写入验收',failed);});
}
async function discover(){
  return run('discover',async(config,active)=>{setFeedback('正在读取真实目录…');const password=config.password||'';delete config.password;const value=kind==='source'?await api.integration.discoverDatabases(config,password):await api.integration.discoverAccounts(config.base_url,config.system||'kingdee');if(!active())return;result({items:value.items||value});setFeedback('目录已返回；点击条目回填后保存。');});
}
async function save(){
  return run('save',async(config,active)=>{setFeedback('正在保存真实连接…');const password=config.password||'';delete config.password;const saved=kind==='source'?await api.integration.saveSource(original.id,config,password):await api.integration.saveTarget(original.id,config,password);if(!active())return;original=saved;draft={...config,password:''};dirty=false;dialog.dataset.dirty='false';render();setFeedback('已保存；密码不会在页面回显。');onSaved(saved);});
}
export function openConnectionEditor(connectionKind,value,callback){
  ensure();if(dialog.open){dialog.focus();return;}
  epoch++;setBusy(false);dirty=false;dialog.dataset.dirty='false';kind=connectionKind;original={...(value||emptyConnection(connectionKind))};draft={...original,password:''};onSaved=callback||(()=>{});render();dialog.showModal();
}
