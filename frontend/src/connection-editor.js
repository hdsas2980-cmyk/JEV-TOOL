import {issueButton,mountIssue} from './shared/field-issue.js';
import {helpTip} from './shared/help-tips.js';
import {createUuid} from './identifiers.js';
import {connectionIdentityChanged} from './connection-model.js';
import { api } from './api.js';
import { notifyFeedback, confirmAction } from './component-library.js';
import { esc } from './editor-model.js';
import { icon, makeDialogWindow } from './ui.js';

import {directoryPanel, mountLicenses} from './target-licenses.js';
let orgCatalog=null,selectedOrgs=[];
let dialog,kind,original,draft,onSaved=()=>{},busy=false,operation='',epoch=0,dirty=false,selectedAccount=null,viewOnly=false,nxSyncStatus=null;
const $=selector=>dialog?.querySelector(selector);
const fieldHints={id:'连接的固定标识，任务通过此标识引用连接。',server:'填写数据库主机名或IP，不要填写网页地址。',base_url:'填写金蝶服务根地址，例如http://host/K3Cloud，再点击发现账套。',port:'SQL Server默认1433；使用自定义端口时填写实际值。',database:'先发现数据库，再选择本连接使用的数据库。',account_id:'从发现账套结果中选择后自动填入，无需手写ID。',tds_version:'SQL Server连接协议版本；无特殊要求保持默认。'};
const field=(label,key,value,extra='')=>`<label class="editor-field" for="connection-field-${esc(key)}"><span>${esc(label)}${helpTip(label,fieldHints[key])}</span><input id="connection-field-${esc(key)}" data-connection-field="${esc(key)}" value="${esc(value??'')}" ${extra}></label>`;
const generatedId=connectionKind=>`${connectionKind==='source'?'source':'target'}-${createUuid().replaceAll('-','').slice(0,12)}`;
const emptyConnection=connectionKind=>connectionKind==='source'
  ?{id:generatedId(connectionKind),name:'',server:'',port:1433,database:'',username:'',tds_version:'7.0'}
  :{id:generatedId(connectionKind),name:'',base_url:'',account_id:'',username:'',system:'kingdee'};
function ensure(){
  if(dialog)return;
  dialog=document.createElement('dialog');dialog.className='connection-editor-dialog';makeDialogWindow(dialog);dialog.setAttribute('aria-labelledby','connection-editor-title');document.body.append(dialog);
  dialog.addEventListener('cancel',e=>{e.preventDefault();closeEditor();});
  const changed=event=>{
    if(viewOnly||event.target.dataset.destination!==undefined||event.target.closest?.('[data-license-panel]'))return;
    if(event.target.hasAttribute?.('data-connection-org')){
      clearFieldError('organization_ids');
      selectedOrgs=[...dialog.querySelectorAll('[data-connection-org]:checked')].map(el=>el.value);
      if(kind==='target'&&selectedOrgs.length>1){selectedOrgs=[event.target.value];dialog.querySelectorAll('[data-connection-org]').forEach(el=>el.checked=el===event.target);}
    }
    dirty=true;dialog.dataset.dirty='true';
    if(kind==='target'&&event.target.dataset.connectionField==='base_url'){
      const address=event.target.value.trim().replace(/\/+$/,'');
      if(address!==String(draft.base_url||'').trim().replace(/\/+$/,'')){
        draft.base_url=address;setField('account_id','');selectedAccount=null;syncAccountBinding();
        $('#connection-result').textContent='服务地址已更改，请重新发现账套。';
      }
    }
    setFeedback('有未保存修改',false,true);
  };
  dialog.addEventListener('input',changed);dialog.addEventListener('change',changed);
  dialog.addEventListener('input',event=>clearFieldError(event.target.dataset.connectionField));
  dialog.addEventListener('click',event=>{
    const action=event.target.closest('[data-connection-action]')?.dataset.connectionAction;
    if(action==='toggle-password'){const input=$('#connection-field-password'),button=event.target.closest('button');const show=input.type==='password';input.type=show?'text':'password';button.textContent=show?'隐藏':'显示';button.setAttribute('aria-pressed',String(show));return;}
    if(action==='edit'){viewOnly=false;render();return;}
    if(action==='close')closeEditor();if(action==='save')save();if(action==='test')test();if(action==='discover')discover();if(action==='nx-refresh')refreshNxToken();
    const account=event.target.closest('[data-discover-value]');if(account)selectDiscovery(account);
  });
}
function selectDiscovery(account){
  if(viewOnly)return;
  const value=String(account.dataset.discoverValue||'').trim();
  if(!value){setFeedback('目录条目缺少有效 ID，请重新发现。',true);return;}
  const key=kind==='target'?'account_id':'database';
  setField(key,value);
  const name=account.dataset.discoverName||value;const number=account.dataset.discoverNumber||'';
  if(kind==='target'){selectedAccount={id:value,name,number};syncAccountBinding();}
  setFeedback(kind==='target'?`已选择账套：${name}；测试通过后保存连接。`:`已选择 ${value}，保存后写入连接配置。`);
}
function syncAccountBinding(){
  if(kind!=='target')return;
  const id=String(draft.account_id||'');
  const label=$('#connection-account-label');
  if(label)label.textContent=selectedAccount?.id===id?`${selectedAccount.name}${selectedAccount.number?` · 编号 ${selectedAccount.number}`:''}`:id?'已保存账套':'尚未选择账套';
  const status=$('#connection-account-status');
  if(status){status.textContent=id?(original?.password_saved&&!connectionIdentityChanged(kind,original,draft)?'已绑定':'已选择'):'待选择';status.className=`tag ${id?'tag-success':'tag-muted'}`;}
  dialog.querySelectorAll('[data-discover-value]').forEach(node=>{const chosen=Boolean(id)&&node.dataset.discoverValue===id;node.classList.toggle('is-selected',chosen);node.setAttribute('aria-pressed',String(chosen));});
}
function setFeedback(text,error=false,silent=false){
  const node=$('#connection-foot-feedback');
  if(node){if(error&&text)node.replaceChildren(issueButton(text));else node.textContent=text;node.classList.toggle('error-text',error);node.classList.toggle('success-text',!error&&/已保存|完成|已返回/.test(text));}
  if(!silent&&!dialog?.open)notifyFeedback(text,error);
}
function clearFieldError(key){
  if(!key)return;
  const input=key==='organization_ids'?$('.connection-orgs'):$(`[data-connection-field="${CSS.escape(key)}"]`),message=$(`#connection-error-${CSS.escape(key)}`);
  if(!message||!input)return;
  message.remove();input.removeAttribute('aria-invalid');
  const descriptions=(input.getAttribute('aria-describedby')||'').split(' ').filter(id=>id&&id!==message.id);
  if(descriptions.length)input.setAttribute('aria-describedby',descriptions.join(' '));else input.removeAttribute('aria-describedby');
}
function showFieldError(key,text){
  clearFieldError(key);
  const input=key==='organization_ids'?$('.connection-orgs'):$(`[data-connection-field="${CSS.escape(key)}"]`),host=input?.closest('.editor-field');
  if(!host)return false;
  const message=issueButton(text);message.id=`connection-error-${key}`;message.classList.add('connection-field-error');mountIssue(host,message);
  input.setAttribute('aria-invalid','true');input.setAttribute('aria-describedby',[input.getAttribute('aria-describedby'),message.id].filter(Boolean).join(' '));
  const details=input.closest('details');if(details)details.open=true;if(key!=='account_id')input.focus();return true;
}
function setField(key,value){clearFieldError(key);const input=$(`[data-connection-field="${key}"]`);if(input)input.value=value;draft[key]=value;dirty=true;dialog.dataset.dirty='true';}
function read(mode='save'){
  const fields=mode==='discover'
    ?(kind==='target'?['base_url']:['server','port','username','password','tds_version'])
    :mode==='test'?(kind==='target'?['base_url','account_id','username','password']:['server','port','username','password','tds_version']):null;
  for(const node of dialog.querySelectorAll('[data-connection-field]')){
    if(fields&&!fields.includes(node.dataset.connectionField))continue;
    if(node.validity.valid && (!node.required || node.value.trim()))continue;
    node.focus();
    const detail=node.validationMessage||'请填写必填内容。';
    const label=node.labels?.[0]?.querySelector?.('span')?.firstChild?.textContent||node.labels?.[0]?.textContent?.trim()||'当前字段';
    throw Object.assign(new Error(`${label}：${detail}`),{field:node.dataset.connectionField,detail});
  }
  const next={...draft};dialog.querySelectorAll('[data-connection-field]').forEach(node=>{const value=node.dataset.connectionField==='password'?node.value:node.value.trim();next[node.dataset.connectionField]=node.type==='number'&&value!==''?Number(value):value;});
  if(kind==='source'){const nxField=selector=>dialog?.querySelector?.(selector);const nxValue=(selector,fallback)=>String(nxField(selector)?.value||fallback);next.nx_token_sync={enabled:Boolean(nxField('[data-nx-enabled]')?.checked),schema:nxValue('[data-nx-schema]','dbo').trim()||'dbo',table:nxValue('[data-nx-table]','JU_VER').trim()||'JU_VER',token_field:nxValue('[data-nx-token-field]','access_token').trim()||'access_token',expires_field:nxValue('[data-nx-expires-field]','expires_in').trim()||'expires_in',key_field:nxValue('[data-nx-key-field]','').trim(),key_value:nxValue('[data-nx-key-value]','').trim(),refresh_interval_hours:Number(nxValue('[data-nx-interval]','12'))};}
  if(kind==='target'&&mode!=='discover'&&!String(next.account_id||'').trim()){
    $('[data-connection-action="discover"]')?.focus();const detail='请先发现账套并选择一项，再测试或保存连接。';throw Object.assign(new Error(detail),{field:'account_id',detail});
  }
  return next;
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
    syncAccountBinding();
  }else node.textContent=typeof value==='string'?value:JSON.stringify(value,null,2);
}
function render(){
  const isSource=kind==='source';const saved=Boolean(original?.password_saved);const bindingLocked=viewOnly;const hasSavedConfig=Boolean(isSource?original?.server:original?.base_url);
  dialog.innerHTML=`<div class="connection-editor-shell">
    <header class="editor-head connection-editor-heading"><h2 id="connection-editor-title">${viewOnly?'查看':hasSavedConfig?'修改':'新增'}${isSource?'来源连接':'目标连接'}</h2><div class="editor-window-actions"><span class="tag ${saved?'tag-success':'tag-muted'}">${saved?'密码已保存':'需要凭据'}</span><button type="button" class="icon-close" data-connection-action="close" aria-label="关闭" title="关闭">${icon('close')}</button></div></header>
    <section class="connection-editor-body">${viewOnly?'<p class="notice">只读查看；点击“修改连接”进行编辑。</p>':''}
      <div class="connection-layout"><section class="editor-section"><div class="editor-section-head"><h3>连接基本信息</h3><span class="tag tag-muted">${hasSavedConfig?'已配置连接':'新连接'}</span></div>
        <div class="editor-grid two">
          ${orgCatalog?`<div class="editor-field connection-full-row"><span>组织分类</span><div class="connection-orgs" tabindex="0">${orgCatalog.items.map(o=>`<label><input type="checkbox" data-connection-org value="${esc(o.id)}" ${selectedOrgs.includes(o.id)?'checked':''} ${viewOnly?'disabled':''}>${esc(o.name)} · ${esc(o.code)}</label>`).join('')||'请先在组织管理中新增组织'}</div></div>`:''}
          ${field('连接名称','name',draft.name||'','required placeholder="用于页面识别"')}
          ${!isSource?field('用户名','username',draft.username,'required'):''}
          ${isSource?field('服务器','server',draft.server,`required placeholder="主机名或 IP" ${bindingLocked?'readonly':''}`):`<div class="connection-full-row">${field('目标系统根地址','base_url',draft.base_url,`type="url" required placeholder="http://host/K3Cloud" ${bindingLocked?'readonly':''}`)}</div>`}
          ${isSource?field('端口','port',draft.port??1433,`type="number" min="1" max="65535" ${bindingLocked?'readonly':''}`)+field('数据库','database',draft.database,`required ${bindingLocked?'readonly':''}`):''}
          ${isSource?field('用户名','username',draft.username,'required'):''}
        </div>
        <div class="editor-field connection-password"><label for="connection-field-password">${saved?'新密码':'密码'}${helpTip('密码',saved?'留空保留已保存密码；服务端不回显密码。':isSource?'发现数据库、测试和首次保存需要凭据。':'首次测试或保存需要凭据；发现账套不需要。')}</label><div class="connection-password-control"><input id="connection-field-password" data-connection-field="password" type="password" autocomplete="new-password" ${saved?'':'required'} placeholder="${saved?'留空保留已保存密码':'首次保存必须填写'}"><button type="button" class="button secondary" data-connection-action="toggle-password" aria-controls="connection-field-password" aria-pressed="false" ${viewOnly?'hidden':''}>显示</button></div></div>
        <details class="connection-technical"><summary>连接详情${saved?helpTip('环境变更','修改连接定位须停用引用任务、重新输入凭据并确认；不会自动启用任务。'):''}</summary><div class="editor-grid two">${field('连接 ID','id',draft.id,'readonly')}${isSource?field('TDS 版本','tds_version',draft.tds_version||'7.0','placeholder="7.0"'):field('系统适配器','system',draft.system||'kingdee','readonly')}</div></details>
      </section>
      <section class="editor-section connection-result-panel"><div class="editor-section-head"><div><h3>${isSource?'数据库发现':'账套绑定'}${helpTip('发现与绑定',isSource?'选择发现结果即可带入数据库。':'仅需服务地址即可发现账套，点击条目自动绑定 ID。')}</h3></div></div>
        <div id="connection-result" class="connection-result">${isSource?'填写服务器与凭据，点击“发现数据库”。':'点击“发现账套”读取目录，无需预先填写账套 ID。'}</div>
        ${isSource?'':`<section class="connection-account-binding" aria-label="账套绑定"><div class="connection-account-heading"><strong id="connection-account-label">尚未选择账套</strong><span id="connection-account-status" class="tag tag-muted">待选择</span></div>${field('账套 ID','account_id',draft.account_id,'readonly placeholder="选择上方账套后自动填入" aria-describedby="connection-account-help"')}<small id="connection-account-help">${saved?'切换账套需重新输入密码。':'选择只更新当前表单，点击“保存连接”后生效。'}</small></section>`}
      </section></div>
      ${isSource?`<details class="nx-token-sync connection-technical" aria-labelledby="nx-token-sync-title" ${draft.nx_token_sync?.enabled?'open':''}><summary id="nx-token-sync-title">NX 令牌同步 ${helpTip('NX 令牌同步','由 JEV 定时更新 JU_VER，NX 模板直接读取。令牌有效 24 小时。刷新会保留旧令牌至其到期，避免正在执行的 NX 请求因换令牌中断。建议 expires_in 使用 DATETIME2，来源账号需有该行令牌与到期时间字段的更新权限。')}</summary>
        <div class="nx-token-sync-grid">
          <label class="editor-field"><span>表架构</span><input data-nx-schema value="${esc(draft.nx_token_sync?.schema||'dbo')}" ${viewOnly?'readonly':''}></label>
          <label class="editor-field"><span>表名</span><input data-nx-table value="${esc(draft.nx_token_sync?.table||'JU_VER')}" ${viewOnly?'readonly':''}></label>
          <label class="editor-field"><span>令牌字段</span><input data-nx-token-field value="${esc(draft.nx_token_sync?.token_field||'access_token')}" ${viewOnly?'readonly':''}></label>
          <label class="editor-field"><span>到期时间字段</span><input data-nx-expires-field value="${esc(draft.nx_token_sync?.expires_field||'expires_in')}" ${viewOnly?'readonly':''}></label>
          <label class="editor-field"><span>唯一定位字段</span><input data-nx-key-field value="${esc(draft.nx_token_sync?.key_field||'')}" placeholder="例如：FId" ${viewOnly?'readonly':''}></label>
          <label class="editor-field"><span>定位值</span><input data-nx-key-value value="${esc(draft.nx_token_sync?.key_value||'')}" placeholder="仅更新匹配的一行" ${viewOnly?'readonly':''}></label>
          <label class="editor-field"><span>刷新周期</span><select data-nx-interval ${viewOnly?'disabled':''}><option value="1" ${Number(draft.nx_token_sync?.refresh_interval_hours||12)===1?'selected':''}>每 1 小时</option><option value="6" ${Number(draft.nx_token_sync?.refresh_interval_hours||12)===6?'selected':''}>每 6 小时</option><option value="12" ${Number(draft.nx_token_sync?.refresh_interval_hours||12)===12?'selected':''}>每 12 小时</option></select></label>
          <label class="nx-token-toggle"><input type="checkbox" data-nx-enabled ${draft.nx_token_sync?.enabled?'checked':''} ${viewOnly?'disabled':''}><span>启用</span></label></div>
        <div class="nx-token-sync-actions"><div class="nx-token-sync-status" data-nx-status>${esc(nxStatusText(nxSyncStatus))}</div><button type="button" class="button secondary" data-connection-action="nx-refresh" ${!original?.password_saved||viewOnly?'disabled':''}>立即刷新</button></div></details>`:''}
      ${!isSource&&!viewOnly?directoryPanel(saved):''}
    </section>
    <footer class="editor-foot"><span class="editor-feedback" id="connection-foot-feedback" role="status">${saved?'密码已保存；可直接测试连接。':'未保存'}</span><div class="editor-actions"><button type="button" class="button secondary" data-connection-action="discover">${isSource?'发现数据库':'发现账套'}</button><button type="button" class="button secondary" data-connection-action="test">测试连接</button><button type="button" class="button secondary" data-connection-action="close">取消</button><button type="button" class="button primary" data-connection-action="save">保存连接</button></div></footer>
  </div>`;
  syncAccountBinding();
  const panel=$('[data-license-panel]');
  if(panel&&saved)mountLicenses(panel,original,()=>dialog.open&&panel.isConnected,()=>dirty);
  if(viewOnly){
    dialog.querySelectorAll('[data-connection-field]').forEach(node=>{node.readOnly=true;});
    $('.editor-actions').innerHTML='<button type="button" class="button secondary" data-connection-action="close">关闭</button><button type="button" class="button primary" data-connection-action="edit">修改连接</button>';
  }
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
  epoch++;setBusy(false);dialog.close();dialog.replaceChildren();dialog.dataset.dirty='false';dirty=false;
}
async function run(mode,work){
  if(busy)return;
  let config;try{config=read(mode);}catch(error){if(error.field&&showFieldError(error.field,error.detail))setFeedback('');else setFeedback(error.message,true);return;}
  const token=++epoch;setBusy(true,mode);
  try{await work(config,()=>token===epoch&&dialog.open);}catch(error){if(token===epoch&&dialog.open){
    setBusy(false);
    const message=error.message;
    const field=/组织/.test(message)?'organization_ids':/密码|凭据/.test(message)?'password':/端口/.test(message)?'port':/用户名|账号/.test(message)?'username':/名称/.test(message)?'name':/账套/.test(message)?'account_id':/服务器|地址/.test(message)?(kind==='source'?'server':'base_url'):null;
    if(!field||!showFieldError(field,message))setFeedback(message,true);else setFeedback('');
  }}
  finally{if(token===epoch)setBusy(false);}
}
async function test(){
  return run('test',async(config,active)=>{setFeedback('正在测试真实连接…');const password=config.password||'';delete config.password;const value=kind==='source'?await api.integration.discoverDatabases(config,password):await api.integration.testTarget(config,password);if(!active())return;const failed=value?.ok===false||value?.success===false;if(kind==='source'&&!failed)result(value);setFeedback(failed?(value.message||'连接测试未通过'):'连接测试完成 · 非业务写入验收',failed);});
}
async function discover(){
  return run('discover',async(config,active)=>{setFeedback('正在读取真实目录…');const password=config.password||'';delete config.password;const value=kind==='source'?await api.integration.discoverDatabases(config,password):await api.integration.discoverAccounts(config.base_url,config.system||'kingdee');if(!active())return;result({items:value.items||value});setFeedback('目录已返回，请选择一项。');});
}
function nxStatusText(status){if(!status)return '尚未同步';if(status.status==='ready')return '已同步 · 最近更新 '+(status.last_success_at||'')+' · 下次 '+(status.next_refresh_at||'');if(status.status==='error')return '同步失败 · '+(status.last_error||'请检查配置');if(status.status==='pending')return '已启用 · 等待首次同步';return '未启用';}
async function refreshNxToken(){
  if(viewOnly||!original?.id)return;
  return run('nx-refresh',async(_config,active)=>{setFeedback('正在更新 JU_VER 令牌…');const status=await api.integration.refreshNxToken(original.id);if(!active())return;nxSyncStatus=status;const node=$('[data-nx-status]');if(node)node.textContent=nxStatusText(status);setFeedback('NX 令牌已更新。');});
}
async function save(){
  if(viewOnly)return;
  return run('save',async(config,active)=>{
    const rebind=connectionIdentityChanged(kind,original,config);
    const options={expected_revision:original.connection_revision||null,confirm_rebind:rebind,independent:true};
    if(orgCatalog){
      if(!original.connection_revision&&!selectedOrgs.length)throw new Error('创建连接前请选择组织分类。');
      const changed=orgCatalog.items.some(o=>(o[kind+'_id']===original.id)!==selectedOrgs.includes(o.id));
      if(changed||!original.connection_revision){
        if(original.connection_revision&&!await confirmAction({title:'切换组织绑定',message:'不会改写任务。受影响的任务须重新选择组织并发布。',confirmText:'确认切换',tone:'warning'}))return;
        if(!active())return;
        Object.assign(options,{organization_ids:selectedOrgs,organization_revision:orgCatalog.revision});
      }
    }
    if(rebind){
      if(!config.password)throw new Error('更换连接定位时必须重新输入密码。');
      if(!await confirmAction({title:'仅修改连接',message:'不改写任务或草稿。使用原地址的运行任务将暂停，核对后再启用。',confirmText:'保存连接',tone:'warning'})||!active())return;
    }
    setFeedback('正在保存连接…');
    const password=config.password||'';delete config.password;
    const saved=kind==='source'?await api.integration.saveSource(original.id,config,password,options):await api.integration.saveTarget(original.id,config,password,options);
    if(!active())return;
    dirty=false;dialog.dataset.dirty='false';dialog.close();onSaved(saved);
    notifyFeedback(saved.paused_count?`连接已保存，${saved.paused_count} 项运行任务已暂停。`:'连接已保存。');
  });
}
export function openConnectionEditor(connectionKind,value,callback,options={}){
  ensure();if(dialog.open){dialog.restoreWindow();dialog.focus();return;}
  dialog.dataset.windowKey='connection-'+connectionKind;
  epoch++;setBusy(false);dirty=false;nxSyncStatus=null;dialog.dataset.dirty='false';kind=connectionKind;viewOnly=Boolean(options.readOnly);orgCatalog=options.organizations||null;selectedOrgs=(orgCatalog?.items||[]).filter(o=>o[kind+'_id']===value?.id).map(o=>o.id);selectedAccount=null;original={...(value||emptyConnection(connectionKind))};draft={...original,password:''};onSaved=callback||(()=>{});render();dialog.showModal();
  if(connectionKind==='source'&&original.id&&original.password_saved){const token=epoch;api.integration.nxTokenSyncStatus(original.id).then(status=>{if(token===epoch&&dialog.open){nxSyncStatus=status;const node=$('[data-nx-status]');if(node)node.textContent=nxStatusText(status);}}).catch(()=>{});}
}
