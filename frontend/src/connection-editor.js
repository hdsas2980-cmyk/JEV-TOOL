import {helpTip} from './shared/help-tips.js';
import {createUuid} from './identifiers.js';
import {connectionIdentityChanged, connectionUsageText} from './connection-model.js';
import { api } from './api.js';
import { notifyFeedback, confirmAction } from './component-library.js';
import { esc } from './editor-model.js';
import { icon, makeDialogWindow, openPicker, toggleDialogMaximized } from './ui.js';

let bindingUsage=null, syncMode=false;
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
    if(viewOnly||event.target.dataset.destination!==undefined)return;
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
    if(action==='close'||action==='collapse')closeEditor();if(action==='maximize')toggleDialogMaximized(dialog);if(action==='save')save();if(action==='sync')save(true);if(action==='resume')resumeBindings();if(action==='test')test();if(action==='discover')discover();if(action==='nx-refresh')refreshNxToken();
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
  if(node){node.textContent=text;node.classList.toggle('error-text',error);node.classList.toggle('success-text',!error&&/已保存|完成|已返回/.test(text));}
  if(!silent&&!dialog?.open)notifyFeedback(text,error);
}
function clearFieldError(key){
  if(!key)return;
  const input=$(`[data-connection-field="${CSS.escape(key)}"]`),message=$(`#connection-error-${CSS.escape(key)}`);
  if(!message||!input)return;
  message.remove();input.removeAttribute('aria-invalid');
  const descriptions=(input.getAttribute('aria-describedby')||'').split(' ').filter(id=>id&&id!==message.id);
  if(descriptions.length)input.setAttribute('aria-describedby',descriptions.join(' '));else input.removeAttribute('aria-describedby');
}
function showFieldError(key,text){
  clearFieldError(key);
  const input=$(`[data-connection-field="${CSS.escape(key)}"]`),host=input?.closest('.editor-field');
  if(!host)return false;
  const message=document.createElement('small');message.id=`connection-error-${key}`;message.className='connection-field-error';message.setAttribute('role','alert');message.textContent=text;host.append(message);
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
  const next={...draft};dialog.querySelectorAll('[data-connection-field]').forEach(node=>{const value=node.value.trim();next[node.dataset.connectionField]=node.type==='number'&&value!==''?Number(value):value;});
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
    <header class="editor-head connection-editor-heading"><h2 id="connection-editor-title">${viewOnly?'查看':hasSavedConfig?'修改':'新增'}${isSource?'来源连接':'目标连接'}</h2><div class="editor-window-actions"><span class="tag ${saved?'tag-success':'tag-muted'}">${saved?'密码已保存':'需要凭据'}</span><button type="button" class="icon-close" data-connection-action="maximize" hidden aria-hidden="true" tabindex="-1">${icon('expand')}</button><button type="button" class="icon-close" data-connection-action="close" aria-label="关闭" title="关闭">${icon('close')}</button></div></header>
    <section class="connection-editor-body">${viewOnly?'<p class="notice">只读查看；点击“修改连接”进行编辑。</p>':''}
      <div class="connection-layout"><section class="editor-section"><div class="editor-section-head"><h3>连接基本信息</h3><span class="tag tag-muted">${hasSavedConfig?'已配置连接':'新连接'}</span></div>
        <div class="editor-grid two">
          ${field('连接名称','name',draft.name||'','required placeholder="用于页面识别"')}
          ${isSource?field('服务器','server',draft.server,`required placeholder="主机名或 IP" ${bindingLocked?'readonly':''}`):`<div class="connection-full-row">${field('目标系统根地址','base_url',draft.base_url,`type="url" required placeholder="http://host/K3Cloud" ${bindingLocked?'readonly':''}`)}</div>`}
          ${isSource?field('端口','port',draft.port??1433,`type="number" min="1" max="65535" ${bindingLocked?'readonly':''}`)+field('数据库','database',draft.database,`required ${bindingLocked?'readonly':''}`):''}
          ${field('用户名','username',draft.username,'required')}
        </div>
        <div class="editor-field connection-password"><label for="connection-field-password">${saved?'新密码':'密码'}${helpTip('密码',saved?'留空保留已保存密码；服务端不回显密码。':isSource?'发现数据库、测试和首次保存需要凭据。':'首次测试或保存需要凭据；发现账套不需要。')}</label><div class="connection-password-control"><input id="connection-field-password" data-connection-field="password" type="password" autocomplete="new-password" ${saved?'':'required'} placeholder="${saved?'留空保留已保存密码':'首次保存必须填写'}"><button type="button" class="button secondary" data-connection-action="toggle-password" aria-controls="connection-field-password" aria-pressed="false" ${viewOnly?'hidden':''}>显示</button></div>${!saved?'<small class="connection-credential-note">未配置密码。'+(isSource?'发现数据库、测试和保存需要凭据。':'测试和保存需要凭据。')+'</small>':''}</div>
        <details class="connection-technical"><summary>连接详情${saved?helpTip('环境变更','修改连接定位须停用引用任务、重新输入凭据并确认；不会自动启用任务。'):''}</summary><div class="editor-grid two">${field('连接 ID','id',draft.id,'readonly')}${isSource?field('TDS 版本','tds_version',draft.tds_version||'7.0','placeholder="7.0"'):field('系统适配器','system',draft.system||'kingdee','readonly')}</div></details>
      </section>
      <section class="editor-section connection-result-panel"><div class="editor-section-head"><div><h3>${isSource?'数据库发现':'账套绑定'}${helpTip('发现与绑定',isSource?'选择发现结果即可带入数据库。':'仅需服务地址即可发现账套，点击条目自动绑定 ID。')}</h3></div></div>
        <div id="connection-result" class="connection-result">${isSource?'填写服务器与凭据，点击“发现数据库”。':'点击“发现账套”读取目录，无需预先填写账套 ID。'}</div>
        ${isSource?`<details class="nx-token-sync connection-technical" aria-labelledby="nx-token-sync-title" ${draft.nx_token_sync?.enabled?'open':''}><summary id="nx-token-sync-title">NX 令牌同步</summary><div class="nx-token-sync-head"><span>由 JEV 定时更新 JU_VER，NX 模板直接读取。</span><label class="nx-token-toggle"><input type="checkbox" data-nx-enabled ${draft.nx_token_sync?.enabled?'checked':''} ${viewOnly?'disabled':''}><span>启用</span></label></div><div class="nx-token-sync-grid"><label class="editor-field"><span>表架构</span><input data-nx-schema value="${esc(draft.nx_token_sync?.schema||'dbo')}" ${viewOnly?'readonly':''}></label><label class="editor-field"><span>表名</span><input data-nx-table value="${esc(draft.nx_token_sync?.table||'JU_VER')}" ${viewOnly?'readonly':''}></label><label class="editor-field"><span>令牌字段</span><input data-nx-token-field value="${esc(draft.nx_token_sync?.token_field||'access_token')}" ${viewOnly?'readonly':''}></label><label class="editor-field"><span>到期时间字段</span><input data-nx-expires-field value="${esc(draft.nx_token_sync?.expires_field||'expires_in')}" ${viewOnly?'readonly':''}></label><label class="editor-field"><span>唯一定位字段</span><input data-nx-key-field value="${esc(draft.nx_token_sync?.key_field||'')}" placeholder="例如：FId" ${viewOnly?'readonly':''}></label><label class="editor-field"><span>定位值</span><input data-nx-key-value value="${esc(draft.nx_token_sync?.key_value||'')}" placeholder="仅更新匹配的一行" ${viewOnly?'readonly':''}></label><label class="editor-field"><span>刷新周期</span><select data-nx-interval ${viewOnly?'disabled':''}><option value="1" ${Number(draft.nx_token_sync?.refresh_interval_hours||12)===1?'selected':''}>每 1 小时</option><option value="6" ${Number(draft.nx_token_sync?.refresh_interval_hours||12)===6?'selected':''}>每 6 小时</option><option value="12" ${Number(draft.nx_token_sync?.refresh_interval_hours||12)===12?'selected':''}>每 12 小时</option></select></label></div><p class="nx-token-sync-note">令牌有效 24 小时；刷新会保留旧令牌至其到期，避免正在执行的 NX 请求因换令牌中断。建议 expires_in 使用 DATETIME2，来源账号需有该行令牌与到期时间字段的更新权限。</p><div class="nx-token-sync-status" data-nx-status>${esc(nxStatusText(nxSyncStatus))}</div><div class="nx-token-sync-actions"><button type="button" class="button secondary" data-connection-action="nx-refresh" ${!original?.password_saved||viewOnly?'disabled':''}>立即刷新</button></div></details>`:''}
        ${isSource?'':`<section class="connection-account-binding" aria-label="账套绑定"><div class="connection-account-heading"><strong id="connection-account-label">尚未选择账套</strong><span id="connection-account-status" class="tag tag-muted">待选择</span></div>${field('账套 ID','account_id',draft.account_id,'readonly placeholder="选择上方账套后自动填入" aria-describedby="connection-account-help"')}<small id="connection-account-help">${saved?'切换账套需确认引用影响并重新输入密码。':'选择只更新当前表单，点击“保存连接”后生效。'}</small></section>`}
      </section></div>
      ${hasSavedConfig?'<section class="editor-section binding-panel" aria-label="引用任务" data-binding-usage></section>':''}
    </section>
    <footer class="editor-foot"><span class="editor-feedback" id="connection-foot-feedback" role="status">${saved?'密码已保存；可直接测试连接。':'未保存'}</span><div class="editor-actions"><button type="button" class="button secondary" data-connection-action="discover">${isSource?'发现数据库':'发现账套'}</button><button type="button" class="button secondary" data-connection-action="test">测试连接</button><button type="button" class="button secondary" data-connection-action="close">取消</button><button type="button" class="button primary" data-connection-action="save">保存连接</button></div></footer>
  </div>`;
  syncAccountBinding();
  bindingUsage=null;
  if(syncMode){
    $('#connection-editor-title').textContent='同步引用 · '+original.name;
    $('.connection-layout').hidden=true;
    $('.editor-actions').innerHTML='<button type="button" class="button secondary" data-connection-action="close">关闭</button>';
    setFeedback('选择要切换到的连接，确认后才会同步。',false,true);
  }
  if(hasSavedConfig)loadBindings();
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
  epoch++;setBusy(false);dialog.close();dialog.dataset.dirty='false';dirty=false;
}
async function run(mode,work){
  if(busy)return;
  let config;try{if(syncMode)config={...original};else config=read(mode);}catch(error){if(error.field&&showFieldError(error.field,error.detail))setFeedback('');else setFeedback(error.message,true);return;}
  const token=++epoch;setBusy(true,mode);
  try{await work(config,()=>token===epoch&&dialog.open);}catch(error){if(token===epoch&&dialog.open){setFeedback(error.message,true);}}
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
const resumable=row=>row.paused&&row.published&&!row.enabled;
async function loadBindings(errors=new Map()){
  const panel=$('[data-binding-usage]');
  try{
    const usage=await api.integration.connectionUsage(kind,original.id);
    if(!panel?.isConnected)return;
    if(!Array.isArray(usage?.references)||!Array.isArray(usage.destinations))throw new Error('引用信息不完整，请刷新连接列表。');
    if(usage.connection_revision!==original.connection_revision)throw new Error('连接已更新，请重新打开。');
    bindingUsage=usage;
    const rows=usage.references;
    const actions=viewOnly||!rows.length?'':`<div class="binding-controls">
      <select data-destination aria-label="同步到连接"><option value="">当前连接</option>${usage.destinations.map(x=>`<option value="${esc(x.id)}">切换到 ${esc(x.name)} · ${esc(x.scope)} · ${esc(x.address)}</option>`).join('')}</select>
      <button type="button" class="button secondary" data-connection-action="sync">一键同步引用任务</button>
      ${rows.some(resumable)?'<button type="button" class="button primary" data-connection-action="resume">批量校验并恢复</button>':''}</div>`;
    panel.innerHTML=`<div class="editor-section-head"><h3>引用任务 · ${rows.length}${helpTip('引用任务','仅修改密码时，保存连接即可。更换数据库或账套时同步引用，再校验恢复原启用任务。')}</h3>${actions}</div>
      <ul>${rows.map(row=>`<li><span>${esc(row.name||row.id)}</span><span>${row.kind!=='task'?'旧映射':row.published?'v'+esc(row.version)+(row.draft?' · 含草稿':''):'草稿'}</span><span>${row.outdated?'待同步':row.enabled?'启用':row.paused?'待恢复':row.published?'停用':'未发布'}</span>${errors.has(row.id)?`<small class="error-text">${esc(errors.get(row.id))}</small>`:''}</li>`).join('')}</ul>`;
    if(syncMode&&!rows.length)setFeedback('当前连接暂无引用任务。');
    if(busy)setBusy(true,operation);
  }catch(error){if(panel?.isConnected)panel.textContent='引用任务读取失败：'+error.message;}
}
async function resumeBindings(){
  if(viewOnly||!bindingUsage)return;
  if(dirty)return setFeedback('请先保存连接修改，再恢复任务。',true);
  const rows=bindingUsage.references.filter(resumable);
  return run('save',async(_,active)=>{
    if(!rows.length||!await confirmAction({title:'校验并恢复任务',message:`按当前连接校验并启用 ${rows.length} 项原启用任务。校验失败的保持停用，不发布草稿。`,confirmText:'校验并恢复'})||!active())return;
    const errors=new Map();
    for(const row of rows){
      try{await api.integration.setStatus(row.id,'enabled',row.version,row.revision);}
      catch(error){errors.set(row.id,error.message);}
    }
    if(!active())return;
    await loadBindings(errors);onSaved(original);
    setFeedback(`已恢复 ${rows.length-errors.size} 项`+(errors.size?`，${errors.size} 项未恢复，见引用列表。`:'。'),!!errors.size);
  });
}
async function save(sync=false){
  if(viewOnly)return;
  return run('save',async(config,active)=>{
    const rebind=connectionIdentityChanged(kind,original,config);
    const destination=$('[data-destination]')?.value;
    const dest=bindingUsage?.destinations.find(item=>item.id===destination);
    if(destination&&(!sync||dirty||!dest))throw new Error('切换连接请勿同时修改原连接，请使用“一键同步引用任务”。');
    const options={expected_revision:original.connection_revision||null,confirm_rebind:rebind};
    if(sync){
      if(!bindingUsage)throw new Error('请重新打开连接并核对引用任务。');
      if(syncMode&&!dest&&!bindingUsage.references.some(x=>x.outdated))throw new Error('当前引用已同步。如需切换，请先选择另一条连接。');
      const scope=value=>kind==='source'?`${value.server}:${value.port} / ${value.database}`:`${value.base_url} / ${value.account_id}`;
      const next=dest?`${dest.name} · ${dest.address} / ${dest.scope}`:scope(config);
      const notice=rebind||dest||bindingUsage.references.some(x=>x.outdated)?'原启用任务将暂停，校验后可批量恢复。不会发布草稿，映射、常量和审核选项保留。'+(kind==='target'?'不同账套或地址的旧核对结果作废，请重新核对目标参数。':''):'仅更新共享配置，不会发布草稿。';
      if(!await confirmAction({title:`同步 ${bindingUsage.references.length} 项引用`,message:`${scope(original)} → ${next}。${notice}`,confirmText:'确认同步',tone:'warning'})||!active())return;
      Object.assign(options,{confirm_rebind:true,sync_revision:bindingUsage.sync_revision,destination_id:dest?.id,destination_revision:dest?.revision});
    }else if(rebind){
      const usage=await api.integration.connectionUsage(kind,original.id);
      if(!active())return;
      if(usage.connection_revision!==original.connection_revision)throw new Error('连接已变化，请关闭并重新打开。');
      if(usage.references.length)throw new Error('请使用下方“一键同步引用任务”同步修改；旧映射需先解除引用。');
      if(!config.password)throw new Error('更换连接定位时必须重新输入密码。');
      if(!await confirmAction({title:'确认修改连接定位',message:connectionUsageText(usage)+'\n旧预览会失效；历史命令不会改查新账套。请重新检查任务来源、账套和字段映射，再发布/启用。',confirmText:'确认修改连接',tone:'warning'}))return;
      if(!active())return;
    }
    setFeedback('正在保存连接…');
    const password=config.password||'';delete config.password;
    const saved=kind==='source'?await api.integration.saveSource(original.id,config,password,options):await api.integration.saveTarget(original.id,config,password,options);
    if(!active())return;
    const summary=saved.sync_result;delete saved.sync_result;
    if(dest){selectedAccount=null;nxSyncStatus=null;}
    original=saved;draft={...saved,password:''};dirty=false;dialog.dataset.dirty='false';render();
    setFeedback(summary?`已同步 ${summary.references} 项引用，${summary.paused} 项待校验恢复。`:'已保存；密码不会在页面回显。');onSaved(saved);
    if(!sync&&kind==='source'&&saved.nx_token_sync?.enabled){
      setFeedback('连接已保存，正在同步首个NX令牌…');
      try{nxSyncStatus=await api.integration.refreshNxToken(saved.id);}
      catch(error){nxSyncStatus=await api.integration.nxTokenSyncStatus(saved.id).catch(()=>({status:'error',last_error:error.message}));}
      if(!active())return;
      const statusNode=$('[data-nx-status]');if(statusNode)statusNode.textContent=nxStatusText(nxSyncStatus);
      setFeedback(nxSyncStatus.status==='ready'?'NX令牌已同步。':'配置已保存；令牌同步失败，请查看状态。',nxSyncStatus.status!=='ready');
    }
  });
}
export function openConnectionEditor(connectionKind,value,callback,options={}){
  ensure();if(dialog.open){dialog.focus();return;}
  epoch++;setBusy(false);dirty=false;nxSyncStatus=null;dialog.dataset.dirty='false';kind=connectionKind;viewOnly=Boolean(options.readOnly);syncMode=Boolean(options.sync);selectedAccount=null;original={...(value||emptyConnection(connectionKind))};draft={...original,password:''};onSaved=callback||(()=>{});render();dialog.showModal();
  if(connectionKind==='source'&&original.id&&original.password_saved){const token=epoch;api.integration.nxTokenSyncStatus(original.id).then(status=>{if(token===epoch&&dialog.open){nxSyncStatus=status;const node=$('[data-nx-status]');if(node)node.textContent=nxStatusText(status);}}).catch(()=>{});}
}
