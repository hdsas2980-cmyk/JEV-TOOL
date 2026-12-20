import {helpTip,installHelpTips} from './help-tip.js';
installHelpTips(document);
import {DEFAULT_PASSWORD,deploymentHost,deploymentView,storageFieldVisible,migrationConfirmation,backupConfirmation,rollbackConfirmation} from './settings-ui.js';
import {saveHostSettings,displayError,reviewSettings} from './settings-save.js';
const api=window.jevDesktop;
const content=document.querySelector('#content'),names={status:'服务状态',settings:'系统设置',runtime:'运行参数',data:'数据管理'};
const state={page:'status',epoch:0,snapshots:{},dirty:false,busy:false,queued:null,secretTimers:[],importPreview:null,legacyPreview:null,legacyRestore:null,legacyAlignment:null};
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const eye='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg>';
const button=(text,action,style='secondary',extra='')=>`<button class="button ${style}" data-action="${action}" ${extra}>${text}</button>`;
const card=(title,body,extra='')=>`<article class="card"><div class="card-heading"><h2>${title}</h2>${extra}</div>${body}</article>`;
let toastTimer;
function toast(message,error=false){const box=document.querySelector('#toast');box.textContent=message;box.dataset.error=String(error);box.hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>box.hidden=true,error?7000:3500);}
function ask(title,text,label='确认'){
 const dialog=document.querySelector('#confirm-dialog');if(dialog.open||dialog.dataset.pending)return Promise.resolve(false);
 dialog.dataset.pending='true';dialog.querySelector('h2').textContent=title;dialog.querySelector('p').textContent=text;dialog.querySelector('[data-dialog=accept]').textContent=label;
 return new Promise(resolve=>{let accepted=false;dialog.onclick=event=>{const action=event.target.closest('[data-dialog]')?.dataset.dialog;if(action){accepted=action==='accept';dialog.close();}};dialog.onclose=()=>{dialog.onclick=null;dialog.onclose=null;delete dialog.dataset.pending;resolve(accepted);};dialog.showModal();});
}
function hideSecrets(){for(const input of content.querySelectorAll('input[data-secret]'))input.type='password';for(const timer of state.secretTimers)clearTimeout(timer);state.secretTimers=[];}
window.addEventListener('blur',hideSecrets);
function read(page){if(page==='runtime')return api.moduleSettings().then(settings=>({settings}));if(page==='status')return Promise.all([api.status(),api.hostInfo()]).then(([service,host])=>({service,host}));if(page==='settings')return api.settings().then(settings=>({settings}));return Promise.all([api.settings(),api.dataStatus()]).then(([settings,data])=>({settings,data}));}
async function navigate(page,{refresh=false}={}){
 if(!Object.hasOwn(names,page))return;
 if(state.busy){state.queued=page;return;}
 if(state.dirty&&!await ask('放弃未保存的修改？','已保存的配置不变；当前输入尚未写入。','放弃修改'))return;
 hideSecrets();state.dirty=false;state.page=page;const epoch=++state.epoch;
 document.querySelector('#page-title').textContent=names[page];for(const tab of document.querySelectorAll('[data-page]'))tab.classList.toggle('active',tab.dataset.page===page);
 if(page==='status')delete state.snapshots.status;
 if(state.snapshots[page]&&!refresh)render(state.snapshots[page]);else content.innerHTML='<div class="skeleton" aria-label="读取中"></div>';
 try{if(refresh)await api.refresh();const data=await read(page);if(epoch!==state.epoch||state.dirty||state.busy)return;state.snapshots[page]=data;render(data);}catch(error){if(epoch===state.epoch&&(state.dirty||state.busy)){toast('后台读取失败；当前输入已保留，请保存或放弃后再刷新。',true);}else if(epoch===state.epoch){content.innerHTML=`<div class="inline-error">${esc(error.message)}</div>${button('重试','reload')}`;}}
}
const fieldHelp={"JEV_STORAGE_MSSQL_PROFILE":"默认强制加密。仅旧版同机 SQL Server 可选本机兼容：主机必须填 127.0.0.1，使用 TDS 7.0，连接可能不加密。不自动降级。","JEV_COOKIE_SECURE":"局域网HTTP直连时关闭；HTTPS部署可开启。修改后重启生效。","JEV_UI_NOTIFICATION_POSITION":"选择工作台操作结果与错误通知的位置。保存并重启服务后生效。","JEV_HOST": "本机访问使用127.0.0.1；0.0.0.0监听全部网卡，局域网设备使用本机IP访问。可填写指定网卡地址。", "JEV_PORT": "工作台和接口共用此端口。修改后需重启；请确认端口未被占用，局域网访问还需放行防火墙。", "JEV_JWT_TTL_SECONDS": "接口登录后令牌的有效秒数。到期需重新登录；重置密码会使旧令牌失效。", "JEV_STORAGE_TARGET": "保存连接不切换运行库。迁移前先停止服务、检查目标库与备份，再执行迁移。", "JEV_STORAGE_HOST": "填写数据库所在主机名或IP，不要填写网页地址。SQLite无需连接主机。", "JEV_STORAGE_PORT": "0表示使用所选驱动的默认端口。非默认安装请填写实际数据库端口。", "JEV_STORAGE_DATABASE": "填写JEV专用核心数据库名称；采集来源和目标库在工作台单独配置。", "JEV_STORAGE_USERNAME": "数据库登录账号，需具备连接、读写以及初始化JEV表结构所需权限。", "JEV_STORAGE_PASSWORD": "留空保持已保存的密码；切换主机或账号时请核对凭据。", "JEV_STORAGE_TLS_CA": "MySQL服务器证书的CA文件路径，用于校验加密连接；请使用当前主机可访问的文件。", "JEV_STORAGE_BACKUP_TOOL": "本机mysqldump.exe路径，用于MySQL备份，不适用于SQLite或SQL Server。", "JEV_BACKUP_ENABLED": "服务运行时按备份策略执行；关闭JEV后不会自动备份。", "JEV_BACKUP_INTERVAL_HOURS": "自动备份的间隔小时数；需要启用自动备份并保持服务运行。", "JEV_BACKUP_INCLUDE_CACHE": "勾选后备份包含可重建的缓存；核心配置始终保留。", "JEV_OCR_WARMUP": "启动时预先加载识别模型，减少首次识别等待，但会增加启动耗时。", "JEV_OCR_THREADS": "识别模型使用的线程数；较高值会增加主机资源占用。", "JEV_GATEWAY_ENABLED": "启用网关对外调用能力。各模块的业务配置仍由相应模块管理。", "JEV_GATEWAY_ALLOW_WRITES": "允许已配置的受控写接口执行；关闭后只允许读取，不替代接口自身的权限检查。"};
function settingField(item){
 const value=item.secret?'':item.value??'',id='field-'+item.key,help=item.help||fieldHelp[item.key]||'';
 if(item.kind==='boolean')return `<div class="check-row"><input id="${id}" type="checkbox" data-key="${item.key}" ${value==='true'?'checked':''}><label for="${id}">${esc(item.label)}</label>${helpTip(item.label,help)}</div>`;
 let input;
 if(item.kind==='choice')input=`<select id="${id}" data-key="${item.key}">${Object.entries(item.options).map(([key,title])=>`<option value="${esc(key)}" ${key===value?'selected':''}>${esc(title)}</option>`).join('')}</select>`;
 else input=`<input id="${id}" data-key="${item.key}" type="${item.secret?'password':item.kind==='integer'?'number':'text'}" value="${esc(value)}" ${item.secret?'data-secret autocomplete="new-password"':''} ${item.minimum!==undefined?`min="${item.minimum}" max="${item.maximum}"`:''} placeholder="${item.key==='JEV_STORAGE_PASSWORD'?(item.configured?'已配置，留空保留，输入新密码覆盖':'输入数据库密码'):item.secret&&item.configured?'已配置；留空保持不变':''}">`;
 if(item.secret&&item.key!=='JEV_STORAGE_PASSWORD')input=`<div class="secret-wrap">${input}<button type="button" class="eye" data-action="eye" data-input="${id}" aria-label="显示或隐藏${esc(item.label)}">${eye}</button></div>`;
 return `<div class="field"><label for="${id}">${esc(item.label)}${helpTip(item.label,help)}</label>${input}</div>`;
}
function resetField(id,label,type='password',value=''){return `<div class="field"><label for="${id}">${label}${helpTip(label,id==='account-name'?'工作台登录用户名；本机密码重置不依赖服务是否启动。':'至少8位，包含大写、小写、数字和符号。重置后旧登录令牌失效。')}</label><div class="secret-wrap"><input id="${id}" type="${type}" value="${esc(value)}" ${type==='password'?'data-secret autocomplete="new-password"':''}>${type==='password'?`<button type="button" class="eye" data-action="eye" data-input="${id}" aria-label="显示或隐藏${label}">${eye}</button>`:''}</div></div>`;}
let lastStatusMarkup='';
function render({service,host,settings,data}){
 // A polling tick must not replace unchanged buttons/focus/accessibility nodes.
 if(state.page==='status'){const signature=JSON.stringify({service,host});if(signature===lastStatusMarkup&&content.querySelector('[data-action="start"]'))return;lastStatusMarkup=signature;}else lastStatusMarkup='';
 state.importPreview=null;state.legacyPreview=null;state.legacyRestore=null;
 if(state.page==='status'){
  const mode=deploymentView(service);
  const cachedMode=state.snapshots.settings?.settings.items.find(item=>item.key==='JEV_DEPLOYMENT_PROFILE')?.value;
  if(cachedMode&&service.profile?.saved_deployment_profile&&cachedMode!==service.profile.saved_deployment_profile)delete state.snapshots.settings;
  const labels={stopped:'服务已停止',running:'服务运行中',starting:'服务正在启动',stopping:'服务正在停止',unmanaged:'服务状态待核对',drifted:'配置待核对',unbound:'服务需要重新启动'};
  document.querySelector('#rail-status').textContent=labels[service.status]||'状态待核对';document.querySelector('#rail-dot').classList.toggle('running',service.status==='running');
  content.innerHTML=`<article class="card hero"><div class="service-summary"><div class="service-symbol">◉</div><div><h2>${labels[service.status]||'状态待核对'}</h2><p>${esc(service.message||'')}</p></div></div><div class="actions">${button('启动服务','start','primary',service.status!=='stopped'?'disabled':'')}${button('停止服务','stop','secondary',!service.pid?'disabled':'')}${button('重启','restart','secondary',!service.pid?'disabled':'')}</div></article>`+
  (service.can_accept_configuration?card('沿用原安装配置',`${button('核对当前配置','accept-config','primary',!service.stopped_confirmed?'disabled':'')}`):'')+
  `<div class="tiles"><div class="tile"><small>访问地址</small><strong>${esc(service.url||'—')}</strong></div><div class="tile"><small>进程 PID</small><strong>${esc(service.pid||'—')}</strong></div><div class="tile"><small>部署模式</small><strong data-deployment-mode>${mode.label}</strong>${mode.note?`<small>${mode.note}</small>`:''}</div></div>`+
  card('本机安装',`<dl class="detail-grid"><dt>版本</dt><dd>${esc(service.profile?.release_id||'本机安装')}</dd><dt>数据目录</dt><dd>${esc(host.root)}</dd></dl><div class="actions">${button('打开工作台','open-workspace','primary',service.status!=='running'?'disabled':'')}${button('查看日志目录','open-logs')}</div>`)+
  card('启动与退出'+helpTip('启动与退出','关闭窗口收起到托盘；选择“退出 JEV”会先停止服务。'),`<div class="check-row"><input id="startup" type="checkbox" ${host.startupEnabled?'checked':''} ${!host.startupAllowed?'disabled':''}><label for="startup">登录 Windows 后自动启动 JEV 和服务</label>${helpTip('开机启动','仅当前Windows用户登录后启动主程序和服务；不是未登录时运行的系统服务。')}</div>`);
 }else if(state.page==='runtime'){
  content.innerHTML=settings.groups.map(group=>{const items=settings.items.filter(item=>item.group===group.key);return items.length?card(esc(group.label),`<div class="form-grid">${items.map(settingField).join('')}</div>`):'';}).join('')+`<div class="form-footer"><span class="caption" data-dirty>保存后重启服务生效</span>${button('保存运行参数','save-module-settings','primary')}</div>`;
 }else if(state.page==='settings'){
  const items=settings.items.filter(item=>item.group!=='data');
  content.innerHTML=card('服务与部署',`<div class="form-grid">${items.map(settingField).join('')}</div><div class="form-footer"><span class="caption" data-dirty>修改后请保存设置</span>${button('保存设置','save-settings','primary')}</div>`)+
  card('账户与密码重置',`${settings.account?.recovery_required?'<div class="notice">当前 Windows 账户无法解开原密钥。请切回原账户，或在下方重置密码后再启动服务。旧令牌将失效，不修改业务库。</div>':settings.account?.configured===false?'<div class="notice">首次使用，请在本机设置登录密码，再打开工作台。</div>':''}<div class="form-grid">${resetField('account-name','登录用户名','text',settings.account?.username||'admin')}${resetField('account-password','新密码')}${resetField('account-confirm','确认新密码')}</div><div class="form-footer"><span class="caption">重置后需重新登录</span><div class="actions">${button('恢复默认','restore-password')}${button('重置密码','reset-password','secondary')}</div></div>`);
 }else{
  const items=settings.items.filter(item=>item.group==='data'),backup=items.filter(item=>item.key.startsWith('JEV_BACKUP_')),connection=items.filter(item=>!item.key.startsWith('JEV_BACKUP_'));
  const local=data.engine==='sqlite';
  const issue=[data.backup_status?.status==='failed'?data.backup_status.message:'',data.backup_issue].filter(Boolean).join(' ');
  const backupIssue=issue?`<button type="button" class="jev-help-trigger" aria-label="备份异常" aria-expanded="false" data-issue-tip="${esc(issue)}">[!]</button>`:'';
  const maintenance=local
   ? button('迁移前检查','preflight')+button('整理旧存储','migrate-local','secondary',!['legacy','uninitialized'].includes(data.layout)?'disabled':'')+button('迁移或接入目标库','migrate-storage','secondary',!data.external_switch_available?'disabled':'')
   : button('回退到 SQLite','rollback-storage','secondary',!data.external_rollback_available?'disabled':'')+(data.rollback_issue?helpTip('回退不可用',data.rollback_issue):'');
  content.innerHTML=card('核心数据库'+helpTip('核心数据库',local?'测试、保存和预检不建库。迁移前请停服并确认备份。':'已使用外部核心库，无需重复迁移。测试连接会核对当前库结构与身份。')+`<span class="engine-status">当前库：${esc(({sqlite:'SQLite',mssql:'SQL Server',mysql:'MySQL'})[data.engine]||data.engine)}</span><span data-mssql-hint hidden>${helpTip('SQL Server 建库','确认迁移时自动创建 JEV 开头的专用库，需建库权限。已有专用空库需 dbo 或 db_owner，默认架构为 dbo。')}</span>`, `<div class="form-grid">${connection.map(item=>!local&&item.key==='JEV_STORAGE_TARGET'?settingField({...item,label:'运行数据库',help:'已使用外部数据库。切换类型请先停服并回退到 SQLite。'}):settingField(item)).join('')}</div><div class="form-footer"><span class="caption" data-dirty></span><div class="actions connection-actions">${local?'':maintenance}${button('测试连接','test-database')}${button('保存连接','save-settings','primary')}</div></div>${local?`<div class="actions maintenance">${maintenance}</div>`:''}`)+
  card('备份'+helpTip('备份',data.backup_consistency)+backupIssue,`<div class="form-grid">${backup.map(settingField).join('')}</div><div class="form-footer"><span class="caption file-path">${esc(data.backup_directory||'')}</span><div class="actions">${button('保存备份策略','save-settings')}${button('立即备份','backup','primary')}</div></div>`)+
  card('备份记录',`<div class="table-wrap"><table><thead><tr><th>备份</th><th>数据库</th><th>时间</th><th>操作</th></tr></thead><tbody>${(data.backups||[]).map(item=>`<tr><td>${esc(item.id)}</td><td>${esc(({sqlite:'SQLite',mssql:'SQL Server',mysql:'MySQL'})[item.engine]||'清单不可读')}${item.collection?' · 采集':''}</td><td>${esc(item.created_at||item.time||'—')}</td><td><button class="text-button" data-action="verify-backup" data-id="${esc(item.id)}">校验</button></td></tr>`).join('')||'<tr><td colspan="4" class="empty">尚无备份记录</td></tr>'}</tbody></table></div>`)+
  (local?card('导入核心数据库'+helpTip('导入核心数据库','选择其他安装或备份中的sqlite.db，先预览差异再确认。需要停服；导入前自动备份当前库，不覆盖缓存。'),`<span class="caption">需停服，导入前自动备份</span><div class="actions">${button('选择并预览','choose-import','secondary',!data.core_import_available?'disabled':'')}</div><div id="import-preview"></div>`):'')+
  card('旧考勤存储维护'+helpTip('旧考勤存储维护','停服后核对旧表。清理前自动归档；恢复仅针对旧表，不覆盖后续业务数据或启用旧考勤功能。JEV_SC及采集目标不在维护范围。'),`<span class="caption">需停服，清理前自动归档</span><div class="actions">${button('核对旧表与恢复记录','legacy-preview')}</div><div id="legacy-storage-preview"></div>`)+
  card(local?'存储文件':'本地副本（非运行库）',`<div class="table-wrap"><table><thead><tr><th>用途</th><th>文件</th><th>大小</th></tr></thead><tbody>${(data.files||[]).map(file=>`<tr><td>${esc(file.role)}</td><td class="file-path">${esc(file.path)}</td><td>${Math.round(file.bytes/1024)} KB</td></tr>`).join('')}</tbody></table></div>`);
 }
 if(state.page==='data')updateStorageFields();
}
function updateStorageFields(){
 const engine=content.querySelector('[data-key=JEV_STORAGE_TARGET]')?.value;
 const data=state.snapshots.data.data;
 const preparing=engine==='mssql'&&data.engine==='sqlite';
 const target=content.querySelector('[data-key=JEV_STORAGE_TARGET]');
 target.disabled=data.engine!=='sqlite'&&engine===data.engine;
 const preflight=content.querySelector('[data-action=preflight]');
 if(preflight)preflight.disabled=!['mssql','mysql'].includes(engine);
 const cache=content.querySelector('[data-key=JEV_BACKUP_INCLUDE_CACHE]');
 if(cache)cache.closest('.check-row').hidden=data.engine!=='sqlite';
 content.querySelector('[data-mssql-hint]').hidden=!preparing;
 const database=content.querySelector('[data-key=JEV_STORAGE_DATABASE]');
 if(preparing&&database&&!database.value)database.value='JEV';
 for(const input of content.querySelectorAll('[data-key]')){const field=input.closest('.field');if(field)field.hidden=!storageFieldVisible(input.dataset.key,engine);}
}
function legacyTables(files){const rows=Object.entries(files||{}).flatMap(([file,item])=>Object.entries(item.tables||{}).map(([table,record])=>`<tr><td>${esc(file)}</td><td>${esc(table)}</td><td>${esc(record.rows)}</td></tr>`));return `<div class="table-wrap"><table><thead><tr><th>数据库 / 文件</th><th>旧表</th><th>记录数</th></tr></thead><tbody>${rows.join('')||'<tr><td colspan="3" class="empty">没有待清理的旧表</td></tr>'}</tbody></table></div>`;}
function showLegacyPreview(preview){
 state.legacyPreview=preview;state.legacyRestore=null;state.legacyAlignment=null;const panel=content.querySelector('#legacy-storage-preview');if(!panel)return;
 const labels={retiring:'清理待完成',retired:'已清理',restoring:'恢复待完成',restored:'已恢复'},alignmentLabels={aligning:'副本对齐待完成',aligned:'本机副本已对齐',unaligning:'撤销对齐待完成',undone:'本机副本已还原'};
 const history=(preview.history||[]).map(item=>{const pending=preview.pending?.id===item.id,extra=`data-id="${esc(item.id)}"`,alignmentPending=['aligning','unaligning'].includes(item.alignment),controls=[];
  if(pending)controls.push(button('继续完成','legacy-resume','secondary',extra));
  if(!alignmentPending&&(!item.alignment||item.alignment==='undone')&&['retiring','retired','restoring'].includes(item.status))controls.push(button('预览恢复旧表','legacy-restore-preview','secondary',extra));
  if(!preview.pending&&preview.engine!=='sqlite'&&item.status==='retired'&&!item.alignment)controls.push(button('预览对齐副本','legacy-align-preview','secondary',extra));
  if(!preview.pending&&item.alignment==='aligned')controls.push(button('预览撤销对齐','legacy-unalign-preview','secondary',extra));
  return `<tr><td>${esc(item.id)}</td><td>${esc(item.created_at)}</td><td>${esc(labels[item.status]||'需核对')}${item.alignment?`<br>${esc(alignmentLabels[item.alignment]||'副本状态需核对')}`:''}</td><td><div class="actions">${controls.join('')||'—'}</div></td></tr>`;}).join('');
 panel.innerHTML=(preview.pending?`<div class="notice">上次维护尚未完成，服务启动已阻断。请核对记录并继续完成。</div>`:'')+(preview.pending?'':legacyTables(preview.files))+(preview.has_legacy_tables&&!preview.pending?button('归档并清理预览旧表','legacy-retire','danger'):'')+`<h3>恢复记录</h3><div class="table-wrap"><table><thead><tr><th>归档编号</th><th>时间</th><th>状态</th><th>操作</th></tr></thead><tbody>${history||'<tr><td colspan="4" class="empty">没有旧表维护记录</td></tr>'}</tbody></table></div><div id="legacy-restore-preview"></div>`;
}
function configurationInput(input){return input.matches('[data-key],#account-name,#account-password,#account-confirm');}
function accountDirty(){return state.page==='settings'&&(document.querySelector('#account-password')?.value||document.querySelector('#account-confirm')?.value||document.querySelector('#account-name')?.value!==(state.snapshots.settings?.settings.account?.username||'admin'));}
function values(){const result={};for(const input of content.querySelectorAll('[data-key]')){const item=state.snapshots[state.page].settings.items.find(item=>item.key===input.dataset.key);if(state.page==='data'&&!storageFieldVisible(item.key,content.querySelector('[data-key=JEV_STORAGE_TARGET]').value))continue;const value=input.type==='checkbox'?String(input.checked):input.value;if(item.secret){if(input.dataset.edited==='true'&&value)result[item.key]=value;}else if(String(item.value??'')!==value)result[item.key]=value;}return {expected_revision:state.snapshots[state.page].settings.revision,values:result};}
async function operation(work,success='操作完成',refresh=true){if(state.busy)return;state.busy=true;++state.epoch;const controls=[...content.querySelectorAll('button,input,select')].map(element=>[element,element.disabled]);for(const [element] of controls)element.disabled=true;
 try{const result=await work();if(result?.blocked===true)throw Error(result.message||'维护条件未满足');if(result?.preparation?.usable===false||result?.connected===false||result?.verified===false||result?.contract_ok===false||result?.ready_for_external_migration===false)throw Error([...new Set([result.message,...(result.blockers||[]).map(item=>item.message)].filter(Boolean))].join(' ')||'未通过核验');toast(result?.message||success);if(refresh){state.dirty=false;state.snapshots={};}}catch(error){toast(displayError(error),true);return false;}finally{state.busy=false;for(const [element,disabled] of controls)if(element.isConnected)element.disabled=disabled;const page=state.queued;state.queued=null;if(page)await navigate(page);}
 if(refresh)await navigate(state.page,{refresh:true});return true;
}
content.addEventListener('input',event=>{if(state.page!=='status'&&configurationInput(event.target)){state.dirty=true;if(event.target.dataset.secret!==undefined)event.target.dataset.edited='true';const label=content.querySelector('[data-dirty]');if(label)label.textContent='有未保存的修改';}});
content.addEventListener('change',async event=>{if(state.page!=='status'&&configurationInput(event.target)){state.dirty=true;const label=content.querySelector('[data-dirty]');if(label)label.textContent='有未保存的修改';}if(event.target.dataset.key==='JEV_DEPLOYMENT_PROFILE'){content.querySelector('[data-key=JEV_HOST]').value=deploymentHost(event.target.value);}if(event.target.dataset.key==='JEV_STORAGE_TARGET')updateStorageFields();if(event.target.id==='startup'){const checked=event.target.checked;if(!await ask(checked?'启用开机启动？':'关闭开机启动？',checked?'当前用户登录 Windows 后将启动 JEV，并启动当前安装的服务。':'不影响当前正在运行的服务。')){event.target.checked=!checked;return;}const saved=await operation(()=>api.setStartup(checked),'开机启动设置已更新');if(!saved&&event.target.isConnected)event.target.checked=!checked;}});
content.addEventListener('click',async event=>{
 const element=event.target.closest('[data-action]');if(!element||element.disabled)return;const action=element.dataset.action;
 if(action==='reload')return navigate(state.page,{refresh:true});
 if(action==='eye'){const input=document.getElementById(element.dataset.input);if(!input||input.dataset.key==='JEV_STORAGE_PASSWORD')return;if(input.type==='text'){input.type='password';return;}input.type='text';state.secretTimers.push(setTimeout(()=>input.type='password',30000));return;}
 if(action==='open-workspace'||action==='open-logs')return operation(()=>action==='open-workspace'?api.openWorkspace():api.openLogs(),'已打开',false);
 if(action==='save-module-settings')return operation(()=>api.saveModuleSettings(values()),'运行参数已保存，重启服务后生效');
 if(action==='save-settings'){if(accountDirty()){toast('账户信息尚未提交，请先完成密码重置或清除该区修改；服务参数未保存。',true);return;}let outcome;const payload=values();
  let pending={};
  if(state.page==='data'){
   const backup=!!element.closest('.card').querySelector('[data-key=JEV_BACKUP_ENABLED]');
   for(const [key,value] of Object.entries(payload.values)){
    if(key.startsWith('JEV_BACKUP_')!==backup){pending[key]=value;delete payload.values[key];}
   }
   if(!Object.keys(payload.values).length&&Object.keys(pending).length){toast(backup?'备份策略未改变，请点击保存连接。':'连接未改变，请点击保存备份策略。');return;}
  }
  const done=await operation(async()=>{outcome=await saveHostSettings({api,payload,settings:state.snapshots[state.page].settings,confirm:ask,onSaved:saved=>{delete state.snapshots.status;state.snapshots[state.page].settings=saved;state.dirty=false;const label=content.querySelector('[data-dirty]');if(label)label.textContent='已保存';}});return outcome.cancelled?{message:'已取消，修改尚未保存。'}:outcome;},'设置已保存',false);
  if(done&&outcome?.saved){
   if(Object.keys(pending).length){
    // Keep unrelated edits on screen; never submit a password with a backup policy.
    const password=content.querySelector('[data-key=JEV_STORAGE_PASSWORD]');
    if(password&&payload.values.JEV_STORAGE_PASSWORD){password.value='';delete password.dataset.edited;}
    state.dirty=true;
    content.querySelector('[data-dirty]').textContent='另一组修改尚未保存';
    toast('已保存当前设置，另一组修改尚未保存。');
   }else await navigate(state.page,{refresh:true});
  }return;}
 if(action==='test-database')return operation(()=>{
  const payload=values();
  payload.values=Object.fromEntries(Object.entries(payload.values).filter(([key])=>key.startsWith('JEV_STORAGE_')));
  return api.testDatabase(payload);
 },'连接测试通过',false);
 if(action==='reset-password'||action==='restore-password'){
  const restore=action==='restore-password';
  if(Object.keys(values().values).length){toast('请先保存服务与部署参数，再重置密码。',true);return;}
  const payload={username:document.querySelector('#account-name').value,password:restore?DEFAULT_PASSWORD:document.querySelector('#account-password').value,confirmation:restore?DEFAULT_PASSWORD:document.querySelector('#account-confirm').value,revision:state.snapshots.settings.settings.account.revision};
  if(payload.password!==payload.confirmation||payload.password.length<8||!/[A-Z]/.test(payload.password)||!/[a-z]/.test(payload.password)||!/[0-9]/.test(payload.password)||!/[\W_]/.test(payload.password)){toast('两次密码须一致，至少8位且包含大小写、数字和符号。',true);return;}
  if(await ask(restore?'恢复默认密码？':'重置登录密码？',restore?`将当前账户密码恢复为 ${DEFAULT_PASSWORD}。旧登录令牌将失效，建议登录后设置专用密码。`:'旧登录令牌将失效，需要重新登录。',restore?'恢复默认':'重置密码'))return operation(()=>api.resetPassword(payload),'密码已重置');return;
 }
 if(!['verify-backup'].includes(action)&&state.dirty){toast('请先保存或放弃当前修改，再执行维护操作。',true);return;}
 if(action==='accept-config')return operation(async()=>{
  await api.refresh();const settings=await api.settings();
  if(!await ask('沿用当前配置？',reviewSettings(settings),'校验并沿用'))return {message:'已取消，原配置未变。'};
  return api.acceptSettings({expected_revision:settings.revision});
 },'已沿用当前配置，可启动服务。');
 if(action==='legacy-preview'){await operation(async()=>{const preview=await api.previewLegacyStorage();if(preview.blocked)return preview;showLegacyPreview(preview);return {message:preview.pending?'已读取待完成维护记录；请核对后继续或恢复':preview.has_legacy_tables?'已核对旧表，尚未清理':'已核对恢复记录'};},'已核对',false);return;}
 if(action==='legacy-align-preview'||action==='legacy-unalign-preview'){const undo=action==='legacy-unalign-preview';await operation(async()=>{const preview=await (undo?api.previewLegacyUnalignment:api.previewLegacyAlignment)({id:element.dataset.id});if(preview.blocked)return preview;state.legacyRestore=null;state.legacyAlignment={...preview,undo};const panel=content.querySelector('#legacy-restore-preview');if(panel)panel.innerHTML=`<h3>${undo?'撤销本机副本对齐':'对齐本机迁移副本'}</h3><p class="caption">${esc(preview.message)}</p><p>本机迁移表范围：${esc(preview.before_tables)} → ${esc(preview.after_tables)}。活动外库业务不变。</p>${legacyTables(preview.files)}<div class="actions">${button('取消','legacy-align-cancel')}${button(undo?'确认撤销对齐':'备份并对齐','legacy-align-confirm','danger')}</div>`;return {message:'已核对本机文件与迁移清单，尚未修改'};},'已预览',false);return;}
 if(action==='legacy-align-cancel'){state.legacyAlignment=null;content.querySelector('#legacy-restore-preview').innerHTML='';return;}
 if(action==='legacy-align-confirm'){const preview=state.legacyAlignment;if(!preview)return;const undo=preview.undo;if(await ask(undo?'撤销本机副本对齐？':'备份并对齐本机副本？',undo?'只恢复本机旧表与原迁移清单。活动外库不变；若需旧合同回退，请随后独立恢复外部旧表。':'先备份本机文件，再清理绑定副本的旧表并更新迁移清单。不覆盖活动外库业务；中断后须继续完成。',undo?'撤销对齐':'备份并对齐'))await operation(()=>undo?api.unalignLegacyStorage({id:preview.id,confirm:true}):api.alignLegacyStorage({id:preview.id,fingerprint:preview.fingerprint,confirm:true}),'本机副本维护完成；请重新核对记录');return;}
 if(action==='legacy-resume'){if(await ask('继续完成上次维护？','重新核对数据库身份、归档及剩余对象，只完成这条维护记录。发生漂移会拒绝，不重新备份或盲目重复操作。','核对并继续'))await operation(()=>api.resumeLegacyStorage({id:element.dataset.id,confirm:true}),'上次维护已完成；请重新核对记录');return;}
 if(action==='legacy-retire'){const preview=state.legacyPreview;if(!preview?.has_legacy_tables)return;if(await ask('归档并清理这些旧表？','仅处理表格中列出的旧考勤记录。将核对迁入状态、停止状态与内容指纹，验证归档后清理。JEV_SC与其他业务不变。','归档并清理'))await operation(()=>api.retireLegacyStorage({fingerprint:preview.fingerprint,confirm:true}),'旧表已归档清理；可重新核对恢复记录');return;}
 if(action==='legacy-restore-preview'){await operation(async()=>{const preview=await api.previewLegacyRestore({id:element.dataset.id});if(preview.blocked)return preview;state.legacyAlignment=null;state.legacyRestore=preview;const panel=content.querySelector('#legacy-restore-preview');if(panel)panel.innerHTML=`<h3>待恢复的旧表</h3><p class="caption">当前业务配置与记录保留；不启用旧考勤功能。</p>${legacyTables(preview.files)}<div class="actions">${button('取消恢复','legacy-restore-cancel')}${button('确认恢复旧表','legacy-restore','danger')}</div>`;return {message:'归档核验通过，尚未恢复'};},'已预览',false);return;}
 if(action==='legacy-restore-cancel'){state.legacyRestore=null;content.querySelector('#legacy-restore-preview').innerHTML='';return;}
 if(action==='legacy-restore'){const preview=state.legacyRestore;if(!preview)return;if(await ask('仅恢复归档旧表？','原文件身份和归档须一致，目标旧表须不存在。不覆盖清理后的业务数据，不启用旧考勤执行器。','恢复旧表'))await operation(()=>api.restoreLegacyStorage({id:preview.id,confirm:true}),'旧表已恢复；其他业务数据保留');return;}
 if(action==='choose-import'){
  await operation(async()=>{const selected=await api.selectImportSource();if(!selected.path)return {};const preview=await api.previewImport({path:selected.path});state.importPreview=preview;const counts=value=>value?.available===false?'无法读取':`来源 ${value?.sources??0} / 目标 ${value?.targets??0} / 任务 ${value?.tasks??0}`;document.querySelector('#import-preview').innerHTML=`<dl class="detail-grid"><dt>来源文件</dt><dd>${esc(preview.path)}</dd><dt>待导入配置</dt><dd>${esc(counts(preview.incoming))}</dd><dt>当前配置</dt><dd>${esc(counts(preview.current))}</dd></dl>${button('确认导入','confirm-import','danger')}`;return {message:'已完成只读预览，尚未导入'};},'已预览',false);return;
 }
 if(action==='confirm-import'){const preview=state.importPreview;if(!preview)return;if(await ask('用预览的核心库替换当前库？','请确认来源与任务数量。当前服务必须已停止；保存备份后才替换，来源文件与缓存保持不变。','备份并导入'))await operation(()=>api.importDatabase(preview),'核心数据库已导入');return;}
 if(['migrate-storage','preflight','rollback-storage','migrate-local','backup'].includes(action)&&Object.keys(values().values).length){
  toast('请先保存修改或刷新放弃修改，再执行此操作。',true);return;
 }
 if(action==='migrate-storage'){
  let inspection;
  if(!await operation(async()=>{inspection=await api.storagePreflight();if(typeof inspection?.ready_for_external_migration!=='boolean')throw Error('预检结果不完整，请刷新后重试。');return inspection;},'目标预检通过',false))return;
  if(state.page!=='data'||!element.isConnected||inspection?.ready_for_external_migration!==true)return;
  const request=migrationConfirmation(state.snapshots.data.settings,inspection);
  if(await ask(request.title||'迁移并切换核心库？',request.text,request.confirmLabel||'确认迁移并切换'))await operation(()=>api.migrateStorage(request.payload));
  return;
 }
 const engine=state.snapshots.data?.data?.engine;
 const includeCache=String(state.snapshots.data?.settings?.items.find(i=>i.key==='JEV_BACKUP_INCLUDE_CACHE')?.value)!=='false';
 const operations={start:[api.start,'启动服务？','启动后即可打开工作台，使用采集、识别、集成与接口服务。'],stop:[api.stop,'停止服务？','停止后工作台和接口将暂时无法访问；等待正在执行的任务正常结束。'],restart:[api.restart,'重启服务？','重启会短暂中断访问，完成后使用已保存的设置。'],backup:[api.backup,'立即备份？',backupConfirmation(engine,includeCache)],preflight:[api.storagePreflight,'检查迁移条件？','只核对存储状态，不切换数据库。'],'migrate-local':[api.migrateLocal,'整理旧存储？','请先停止服务。将先备份并校验旧存储后执行迁移。'],'rollback-storage':[api.rollbackStorage,'回退到 SQLite？',rollbackConfirmation(engine)]};
 if(action==='verify-backup')return operation(()=>api.verifyBackup({id:element.dataset.id}),'备份文件校验通过，未与当前库比对或执行还原。',false);
 const entry=operations[action];if(entry&&await ask(entry[1],entry[2]))await operation(()=>entry[0]());
});
document.querySelectorAll('[data-page]').forEach(button=>button.onclick=()=>navigate(button.dataset.page));
document.querySelector('#refresh').onclick=()=>navigate(state.page,{refresh:true});
async function exit(){if(state.dirty&&!await ask('放弃未保存的修改并退出？','服务将由主程序确认停止后退出。','继续退出'))return;await operation(()=>api.requestExit(),'退出处理中',false);}
document.querySelector('#exit').onclick=exit;
api.onHostEvent(event=>{if(event==='exitRequested')exit();else if(event==='refresh')navigate(state.page,{refresh:true});else toast(event==='startupFailed'?'服务未能启动，请检查服务状态。':'主机控制连接中断，请核对服务状态。',true);});
// Poll without navigating: preserve focus, buttons and the last valid snapshot.
let polling=false;
setInterval(async()=>{
 const epoch=state.epoch;
 const current=()=>epoch===state.epoch&&state.page==='status'&&!state.dirty&&!state.busy;
 if(polling||!current())return;
 polling=true;
 try{
  const data=await read('status');
  if(current()&&JSON.stringify(data)!==JSON.stringify(state.snapshots.status)){
   state.snapshots.status=data;render(data);
  }
 }catch(error){if(current())toast(error.message,true);}
 finally{polling=false;}
},5000);
navigate('status');
