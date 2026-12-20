import {installHelpTips} from '../shared/help-tips.js';
import helpStyles from '../../../launcher/Jev.Desktop/ui/help-tip.css?inline';
import {moduleActionsPanel,moduleConflictNotice,moduleActionDocs,moduleActionReference} from './module-actions.js';
import {makeDialogWindow, searchField, icon as sharedIcon} from '../ui.js';
import {confirmAction,notifyFeedback} from '../component-library.js';
import dialogStyles from '../shared/dialog-system.css?inline';
import formStyles from '../shared/form-controls.css?inline';
import {arrayTypes, isArrayType, arrayHint, arrayExample, arrayContract} from './arrays.js';
import {queryResultHtml, responseContract, resultSelection} from './g6.js';
import {httpRequest, requestEncoding, rankingTables} from './g5.js';
import {mappingReferences, gatewayDocs, logSearchParams, logTrend} from './g3.js';
import styles from './styles.css?inline';
import {createMetadataCache} from './metadata-cache.js';
import {escapeHtml as e, filterEndpoints, parameterSchema, endpointPayload, sampleValues, callExample, editorProblem, pageItems, selectExport} from './model.js';

const iconAliases={plus:'add',db:'database',arrow:'back',lock:'lock'};
const icon = name => sharedIcon(iconAliases[name] || name,16).replace('class="ui-icon"','class="ui-icon icon"');
const btn = (label, action, cls='', extra='') => `<button type="button" class="btn ${cls}" data-act="${action}" ${extra}>${label}</button>`;
const navLink = (label, context) => `<a class="btn" href="#gateway/${context}" data-gateway-nav="${context}">${label}</a>`;
const field = (name,label,value='',extra='') => `<div class="field"><label for="${name}">${label}</label><input id="${name}" name="${name}" value="${e(value)}" ${extra}></div>`;
const badge = (text,tone='') => `<span class="badge ${tone}"><i class="dot"></i>${text}</span>`;

export function mountGateway(container, {request, context='apis', view={}, editor='', onOpenEditor=null, onBack=null, onNavigate=null}) {
  const host = document.createElement('div');
  container.replaceChildren(host);
  container.scrollTop=0;
  const root = host.attachShadow({mode:'open'});
  installHelpTips(root);
  root.innerHTML = `<style>${styles}\n${dialogStyles}\n${formStyles}\n${helpStyles}</style><main class="workspace jev-controls"><div class="loading"><span class="spinner"></span><p>正在加载网关工作区…</p></div></main>`;
  const main = root.querySelector('main');
  const abort = new AbortController();
  const state = {context, data:null, search:'', group:'', status:'', page:1, selected:new Set(), logFilters:{scope:"http"}, logPage:1, draft:null, dirty:false, busy:false, expanded:false, result:null, resultSet:0, resultView:'table', tables:[], columns:Object.create(null), disposed:false, logs:[]};
  Object.assign(state, {moduleFilter:view?.moduleFilter||'',moduleSearch:view?.moduleSearch||'',search:view?.search||'',group:view?.group||'',status:view?.status||'',page:view?.page||1,logFilters:view?.logFilters||{scope:'http'},logPage:view?.logPage||1,selected:new Set(view?.selected||[])});
  const $ = selector => root.querySelector(selector);
  const call = (path,options={}) => request(`/v1/gateway${path}`, {...options, signal:abort.signal});
  const post = (path,body={}) => call(path,{method:'POST',body:JSON.stringify(body)});
  const options = (items, selected, placeholder='请选择') => `<option value="">${placeholder}</option>` + items.map(x=>`<option value="${e(x.id)}" ${x.id===selected?'selected':''}>${e(x.name)}</option>`).join('');
  const nameOf = (kind,id) => state.data[kind].find(x=>x.id===id)?.name || '未绑定';
  let sqlEditor=null, editorSnapshot=null, editorGeneration=0, editorModule=null, metadata=null, catalogGeneration=0, metadataTimer, catalogSearchTimer, searchRequest=0, columnRequest=0, discovery=null;
  state.catalogSearch='';state.catalogTables=[];state.catalogTruncated=false;state.expandedTables=new Set();
  const driver=()=>state.data?.sources.find(x=>x.id===state.draft?.source_id)?.driver || 'sqlserver';
  function markDirty(){state.dirty=true;if($('#dirty-marker'))$('#dirty-marker').textContent='有未保存的修改';}
  function destroyEditor(preserve=false){
    editorGeneration++;clearTimeout(metadataTimer);
    editorSnapshot=preserve&&sqlEditor?sqlEditor.snapshot():null;
    sqlEditor?.destroy();sqlEditor=null;
  }
  function resetCatalog(){
    catalogGeneration++;searchRequest++;columnRequest++;metadata?.dispose();discovery?.dispose();metadata=null;discovery=null;clearTimeout(metadataTimer);clearTimeout(catalogSearchTimer);
    state.tables=[];state.catalogTables=[];state.columns=Object.create(null);state.expandedTables=new Set();state.catalogError='';state.catalogLoading=false;state.catalogSearch='';state.metadataWarning='';
  }
  function updateEditorMetadata(){
    sqlEditor?.update({driver:driver(),tables:state.tables,columns:state.columns,parameters:state.draft?.parameters||[]});
  }
  async function loadColumns(key,generation=catalogGeneration){
    if(!metadata)return [];
    const items=await metadata.get(key);
    if(state.disposed||generation!==catalogGeneration||!state.draft)return [];
    state.columns[key]=items;updateEditorMetadata();return items;
  }
  function mergeTables(items){
    const key=t=>`${t.schema}.${t.name}`;
    const merged=new Map(state.tables.map(t=>[key(t),t]));for(const t of items)merged.set(key(t),t);
    state.tables=[...merged.values()].slice(-1200);
  }
  function scheduleColumns(){
    clearTimeout(metadataTimer);
    const generation=catalogGeneration,request=++columnRequest;
    metadataTimer=setTimeout(async()=>{
      if(!editorModule||!state.draft||state.disposed||!discovery)return;
      const text=sqlEditor?.activeStatement()||state.draft.sql;
      const paths=editorModule.referencePaths(text,driver());
      const results=await Promise.allSettled(paths.map(async path=>{
        if(!editorModule.referencedTables(path.length?`SELECT * FROM ${path.map(x=>editorModule.quoteIdentifier(x,driver())).join('.')}`:'',state.tables,driver()).length){
          const items=await discovery.get(path.at(-1));
          if(generation!==catalogGeneration||request!==columnRequest||state.disposed)return;
          mergeTables(items);
        }
      }));
      if(generation!==catalogGeneration||request!==columnRequest||state.disposed||!state.draft)return;
      const keys=editorModule.referencedTables(text,state.tables,driver());
      results.push(...await Promise.allSettled(keys.map(key=>loadColumns(key,generation))));
      if(generation!==catalogGeneration||request!==columnRequest||state.disposed||!state.draft)return;
      updateEditorMetadata();
      state.metadataWarning=results.some(r=>r.status==='rejected')?'字段提示读取失败，可刷新目录重试；SQL文本仍保留。':'';
      if($('#table-catalog'))$('#table-catalog').innerHTML=catalogHtml();
    },250);
  }
  async function searchCatalog(){
    const id=state.draft?.source_id,generation=catalogGeneration,request=++searchRequest,term=state.catalogSearch;
    if(!id)return;
    state.catalogLoading=true;state.catalogError='';$('#table-catalog').innerHTML=catalogHtml();
    try{
      const data=await call(`/sources/${encodeURIComponent(id)}/catalog?q=${encodeURIComponent(term.trim())}`);
      if(generation!==catalogGeneration||request!==searchRequest||state.disposed||!state.draft)return;
      state.catalogTables=data.items;state.catalogTruncated=data.truncated;mergeTables(data.items);updateEditorMetadata();
    }catch(error){if(generation===catalogGeneration&&request===searchRequest)state.catalogError=error.message;}
    finally{if(generation===catalogGeneration&&request===searchRequest&&!state.disposed&&state.draft){state.catalogLoading=false;$('#table-catalog').innerHTML=catalogHtml();}}
  }
  async function mountSqlEditor(){
    const generation=editorGeneration, target=$('#sql-code');
    try{
      editorModule=await import('./sql-editor.js');
      if(state.disposed||generation!==editorGeneration||!target?.isConnected)return;
      sqlEditor=editorModule.createSqlEditor({parent:target,root,value:$('#ep-sql').value,saved:editorSnapshot,driver:driver(),tables:state.tables,columns:state.columns,parameters:state.draft.parameters,
        onChange:value=>{if(state.disposed||generation!==editorGeneration)return;$('#ep-sql').value=value;state.draft.sql=value;$('#ep-sql').removeAttribute('aria-invalid');$('#sql-code').querySelector('.cm-content')?.removeAttribute('aria-invalid');$('.editor-pane .field-error')?.remove();markDirty();scheduleColumns();},
        onCursor:scheduleColumns,onExecute:()=>action('execute').catch(error=>notify(error.message,true))});
      target.hidden=false;$('#sql-fallback').hidden=true;$('#editor-capabilities').textContent='高亮 · Ctrl+Space 补全 · Ctrl / ⌘ + F 查找';
      $('[data-act="format-sql"]').disabled=false;scheduleColumns();
    }catch{
      if(state.disposed||generation!==editorGeneration)return;
      sqlEditor?.destroy();sqlEditor=null;target.replaceChildren();target.hidden=true;$('#sql-fallback').hidden=false;
      $('#editor-capabilities').textContent='增强编辑器加载失败，已保留普通编辑；可继续输入/运行/保存。';
    }
  }
  function notify(message,error=false) {
    if(!state.disposed)notifyFeedback(message,error);
  }
  function failure(error) {
    if(state.disposed)return;
    main.innerHTML=`<section class="failure">${badge('模块隔离保护','amber')}<h2>网关暂不可用，其他工具不受影响</h2><p>${e(error.message || '请检查网关服务状态。')}</p><p>请在桌面主程序的“运行参数”中检查网关开关。Web 管理及其他模块的内部任务不依赖此入口。</p>${btn(icon('refresh')+'重新加载','reload','primary')}</section>`;
  }
  async function refresh() {
    state.data=await call('/workspace');
    state.selected=new Set([...state.selected].filter(id=>state.data.endpoints.some(x=>x.id===id)));
    if(state.context==='logs')await loadLogs();
    if(!state.disposed)render();
  }
  let logRequest=0;
  async function loadLogs() {
    const version=++logRequest;
    const data=await call('/logs?'+logSearchParams(state.logFilters,state.logPage));
    if(version!==logRequest||state.disposed)return;
    state.logData=data;state.logs=data.items;state.logPage=data.page;
  }
  function header(title,subtitle,actions='') {
    return `<header class="page-head"><div><h1>${title}</h1><p data-help-description="页面" class="subtitle">${subtitle}</p></div><div class="head-actions">${actions}</div></header>`;
  }
  function empty(title,subtitle,action='',type='api') {
    return `<div class="empty"><div class="empty-symbol">${icon(type)}</div><h2>${title}</h2><p data-help-description="配置">${subtitle}</p>${action}</div>`;
  }
  function render() {
    if(state.disposed)return;
    if(state.draft){renderEditor();return;}
    destroyEditor();resetCatalog();
    if(state.context==='sources')renderSources();
    else if(state.context==='modules')renderModuleActions();
    else if(state.context==='apps')renderApps();
    else if(state.context==='settings')renderAccessPolicy();
    else if(state.context==='logs')renderLogs();
    else renderList();
  }
  function renderSelection(selector){const scroll=host.scrollTop;render();$(selector)?.focus({preventScroll:true});host.scrollTop=scroll;}
  function renderModuleActions() {
    main.innerHTML=header('接口总览','查看 OCR、数据同步、钉钉和集成的调用方式；任务和业务配置仍在各自模块管理。')+moduleActionsPanel(state.data.module_actions,state.data.module_action_conflicts,{module:state.moduleFilter,search:state.moduleSearch});
  }
  function showModuleDocument(id) {
    const action=(state.data.module_actions||[]).find(item=>item.id===id);if(!action)return;
    const text=moduleActionDocs(action,location.origin);
    modal(action.title+' · 调用说明',moduleActionReference(action,location.origin),{wide:true,saveLabel:'下载文档',onSave:async(d,close)=>{download('jev-'+action.id.replaceAll('.','-')+'.md',text,'text/markdown');close();}});
  }
  function renderList() {
    host.scrollTop=0;
    const all=state.data.endpoints,filtered=filterEndpoints(all,state.search,state.group).filter(x=>!state.status||(state.status==='online'?x.enabled:!x.enabled));
    const pagination=pageItems(filtered,state.page);state.page=pagination.page;const items=pagination.items;
    main.innerHTML=header('接口管理','将 SQL 查询或命令发布为 HTTP 接口。',navLink(icon('db')+'数据源','sources')+btn(icon('plus')+'创建接口','new-api','primary'))+moduleConflictNotice(state.data.module_action_conflicts)+
      `<section class="panel"><div class="toolbar"><div class="toolbar-start"><select aria-label="接口分组" id="group-filter">${options(state.data.groups,state.group,'全部分组')}</select>${searchField({id:'search-api',label:'搜索接口',placeholder:'搜索名称、路径或说明',value:state.search,className:'gateway-search'})}<select id="status-filter" aria-label="接口状态"><option value="">全部状态</option><option value="online" ${state.status==='online'?'selected':''}>已上线</option><option value="offline" ${state.status==='offline'?'selected':''}>未上线</option></select>${btn('搜索','search','small')}</div><div class="actions">${btn(icon('folder')+'分组','groups','small')}${btn(icon('upload')+'导入','import','small')}${btn(icon('download')+(state.selected.size?'导出所选 ('+state.selected.size+')':'导出全部'),'export','small')}${state.selected.size?btn('接口文档 ('+state.selected.size+')','docs','small'):''}${state.selected.size?btn('清除选择','clear-selection','quiet small'):''}</div></div>
      ${!all.length?empty('尚无SQL接口','先配置数据源，再创建接口；保存后默认未上线。',btn(icon('plus')+'创建接口','new-api','primary')):!items.length?empty('没有匹配的接口','试试其他关键字，或切换到全部分组。',btn('清除筛选','clear-filter')):`<div class="table-scroll api-list-table"><table><thead><tr><th class="selection-cell"><label><input type="checkbox" id="select-page" aria-label="选择本页接口" ${items.length&&items.every(x=>state.selected.has(x.id))?'checked':''}><span class="api-select-page-label">选择本页</span></label></th><th>接口名称</th><th>访问路径</th><th>数据源 / 分组</th><th>状态</th><th>权限</th><th style="width:225px">操作</th></tr></thead><tbody>${items.map(x=>`<tr><td class="selection-cell" data-label="选择"><input type="checkbox" data-select-api="${x.id}" aria-label="选择接口 ${e(x.name)}" ${state.selected.has(x.id)?'checked':''}></td><td data-label="接口名称"><div class="name-cell"><span class="tile-icon">${icon('api')}</span><div><div class="cell-title">${e(x.name)}</div><div class="cell-sub">${e(x.description||'暂无描述')}</div></div></div></td><td data-label="访问路径"><div class="api-path-value"><span class="method ${x.method==='POST'?'post':''}">${x.method}</span><span class="path">/g/${e(x.path)}</span></div></td><td data-label="数据源 / 分组"><div>${e(nameOf('sources',x.source_id))}<div class="cell-sub">${e(nameOf('groups',x.group_id))}</div></div></td><td data-label="状态">${x.enabled?badge('已上线','green'):badge('未上线')}</td><td data-label="权限">${x.private?'<span class="hint">'+icon('lock')+' 私有</span>':'<span class="hint">开放</span>'}</td><td class="api-row-actions" data-label="操作"><div class="row-buttons">${btn('编辑','edit-api','quiet small',`data-id="${x.id}"`)}${btn(x.enabled?'下线':'上线','toggle-api',`quiet small ${x.enabled?'':'primary'}`,`data-id="${x.id}"`)}${btn('访问','test-api','quiet small',`data-id="${x.id}" ${!x.enabled?'disabled title="上线后才可访问测试"':''}`)}${btn('详情','detail-api','quiet small',`data-id="${x.id}"`)}</div></td></tr>`).join('')}</tbody></table></div>`}
      <footer class="table-footer"><span>SQL接口共 ${all.length} 个 · 匹配 ${filtered.length} 个 · 已选 ${state.selected.size} 个（跨页保留）</span>${pager(pagination,'api')}</footer></section><input type="file" id="import-file" accept="application/json,.json" hidden>`;
    const pageCheckbox=$('#select-page');if(pageCheckbox)pageCheckbox.indeterminate=items.some(x=>state.selected.has(x.id))&&!items.every(x=>state.selected.has(x.id));
  }
  function renderSources() {
    const items=state.data.sources;
    main.innerHTML=header('数据源','网关独立维护连接，不改变集成服务的来源配置。',navLink(icon('arrow')+'返回接口管理','apis')+btn(icon('plus')+'创建数据源','new-source','primary'))+
      `<section class="panel">${items.length?`<div class="table-scroll"><table><thead><tr><th>连接名称</th><th>类型</th><th>数据库 / 主机</th><th>写入权限</th><th>关联接口</th><th>操作</th></tr></thead><tbody>${items.map(x=>`<tr><td><div class="name-cell"><span class="tile-icon">${icon('db')}</span><div><div class="cell-title">${e(x.name)}</div><div class="cell-sub">${e(x.description||'网关专用连接')}</div></div></div></td><td><span class="badge">${x.driver==='sqlserver'?'SQL Server':x.driver==='mysql'?'MySQL':'SQLite · 验证'}</span></td><td>${e(x.database)}<div class="cell-sub">${e(x.host||'隔离开发目录')}${x.host?':'+x.port:''}</div></td><td>${x.allow_writes?badge('允许受控写入','amber'):badge('只读','green')}</td><td>${state.data.endpoints.filter(v=>v.source_id===x.id).length}</td><td><div class="row-buttons">${btn('连接测试','test-source','quiet small',`data-id="${x.id}"`)}${btn('编辑','edit-source','quiet small',`data-id="${x.id}"`)}${btn('删除','delete-source','quiet small danger',`data-id="${x.id}"`)}</div></td></tr>`).join('')}</tbody></table></div>`:empty('添加网关的数据连接','使用最小权限的数据库账户。连接密码加密保存，不会出现在接口文档或配置导出中。',btn(icon('plus')+'创建数据源','new-source','primary'),'db')}<footer class="table-footer"><span>共 ${items.length} 个数据源</span><span>密码加密保存 · SQL Server / MySQL生产只读 · SQLite隔离验证</span></footer></section>`;
  }
  function renderApps() {
    const items=state.data.apps;
    main.innerHTML=header('应用授权','为调用方设置登录密码，按接口分组授权。',btn(icon('plus')+'创建应用','new-app','primary'))+
      `<div class="notice">${icon('lock')}<p data-help-description="应用登录与限流">应用使用用户名和密码换取JWT。限流按当前服务实例统计，重启后重新计数。</p></div><section class="panel">${items.length?`<div class="table-scroll"><table><thead><tr><th>应用名称</th><th>登录用户名</th><th>授权分组</th><th>调用频率</th><th>状态</th><th>操作</th></tr></thead><tbody>${items.map(x=>`<tr><td><div class="cell-title">${e(x.name)}</div><div class="cell-sub">${e(x.description||'接口调用方')}</div></td><td><span class="path">${e("gateway:"+x.id)}</span></td><td>${x.groups.map(g=>`<span class="badge">${e(nameOf('groups',g))}</span>`).join(' ')||'<span class="hint">未授权分组</span>'}</td><td>${x.rate_limit_per_minute?`${e(x.rate_limit_per_minute)} 次/分钟<div class="cell-sub">突发 ${e(x.rate_limit_burst)} 次</div>`:'<span class="hint">不限流</span>'}</td><td>${x.enabled?badge('启用','green'):badge('停用')}</td><td><div class="row-buttons">${btn('授权 / 编辑','edit-app','quiet small',`data-id="${x.id}"`)}${btn('重置密码','rotate-app','quiet small',`data-id="${x.id}"`)}${btn('删除','delete-app','quiet small danger',`data-id="${x.id}"`)}</div></td></tr>`).join('')}</tbody></table></div>`:empty('创建调用账户','创建应用并勾选允许访问的分组。未授权的接口默认拒绝访问。',btn(icon('plus')+'创建应用','new-app','primary'),'lock')}<footer class="table-footer"><span>共 ${items.length} 个应用</span><span>重置密码即撤销旧令牌 · 密码不可回读</span></footer></section>`;
  }
  function renderAccessPolicy() {
    const policy=state.data.access_policy||{enabled:false,allow_cidrs:[],deny_cidrs:[],version:0};
    main.innerHTML=header('访问策略','只保护 /g/ 公共调用入口，不影响管理员登录和其他JEV工具。',btn(icon('check')+'保存策略','save-policy','primary'))+
      `<div class="notice amber">${icon('alert')}<p data-help-description="IP访问规则">只使用TCP直连对端，不信任 Forwarded 或 X-Forwarded-For。拒绝列表优先于允许列表；启用规则后无法识别IP的请求会被拒绝。</p></div>
      <section class="panel policy-panel"><div class="row between policy-switch"><div><h3>直连IP策略</h3><p class="hint">默认关闭。启用时至少填写一个允许或拒绝网段，支持IPv4、IPv6和CIDR。</p></div><label class="row"><input type="checkbox" id="policy-enabled" ${policy.enabled?'checked':''}>启用访问策略</label></div>
      <div class="policy-grid"><div class="field"><label for="policy-allow">允许IP / CIDR</label><textarea id="policy-allow" class="cidr-textarea" rows="10" placeholder="192.0.2.0/24&#10;2001:db8::/64">${e((policy.allow_cidrs||[]).join('\n'))}</textarea><small>非空时，仅允许命中这些范围的直连客户端；拒绝列表仍优先。</small></div><div class="field"><label for="policy-deny">拒绝IP / CIDR</label><textarea id="policy-deny" class="cidr-textarea" rows="10" placeholder="192.0.2.9&#10;2001:db8::10/128">${e((policy.deny_cidrs||[]).join('\n'))}</textarea><small>命中后立即拒绝，并在HTTP审计中记录 ip_denied，不记录请求参数或凭证。</small></div></div>
      <footer class="table-footer"><span>配置版本 ${e(policy.version||0)}</span><span>应用限流在“应用授权”中逐个配置 · 单实例原子计数 · 重启重置</span></footer></section>`;
  }
  function pager(p,kind){return `<div class="row pagination">${btn('上一页',kind+'-prev','small quiet',p.page===1?'disabled':'')}<span>第 ${p.page} / ${p.pages} 页 · 每页20条</span>${btn('下一页',kind+'-next','small quiet',p.page===p.pages?'disabled':'')}</div>`;}
  function renderLogs() {
    const f=state.logFilters,p=state.logData||{items:[],page:1,pages:1,total:0,summary:{total:0},buckets:[],retention:{count:0}};state.logPage=p.page;
    const callers=p.callers||[];
    const alerts=(state.data.alerts||[]).filter(x=>!x.acknowledged);
    const alertHtml=alerts.length?`<section class="panel alert-panel"><div class="section-title"><h3>失败告警 · ${alerts.length}</h3><span class="hint">连续失败达到接口阈值时生成；最多保留100条，不执行外部插件。</span></div>${alerts.map(x=>`<div class="row between alert-row"><div><strong>/g/${e(x.endpoint)}</strong><div class="cell-sub">${e(x.code)} · HTTP ${e(x.status)} · 连续 ${e(x.consecutive_failures)} 次 · ${e(new Date(x.created_at).toLocaleString('zh-CN',{hour12:false}))}</div></div>${btn('确认','ack-alert','small',`data-id="${e(x.id)}" data-version="${e(x.version)}"`)}</div>`).join('')}</section>`:'';
    const callerName=x=>x==='admin-preview'?'管理员 SQL 调试':x==='anonymous'?'匿名访问':x==='unverified'?'未通过认证':state.data.apps.find(a=>a.id===x)?.name||x;
    main.innerHTML=header('调用日志','服务端查询保留的最近2000条记录；时间输入/列表为本地时区，趋势按UTC小时聚合。',btn(icon('refresh')+'刷新','reload'))+alertHtml+
      `<section class="panel"><div class="toolbar log-filters">${searchField({id:'log-query',label:'搜索网关日志',placeholder:'路径 / 追踪标识 / 错误码',value:f.query||'',className:'gateway-log-search'})}<select id="log-status" aria-label="日志结果"><option value="">全部结果</option>${[['success','成功 2xx'],['client','请求问题 4xx'],['server','服务异常 5xx']].map(([v,n])=>`<option value="${v}" ${f.status===v?'selected':''}>${n}</option>`).join('')}</select><select id="log-caller" aria-label="日志调用方"><option value="">全部调用方</option>${callers.map(x=>`<option value="${e(x)}" ${f.caller===x?'selected':''}>${e(callerName(x))}</option>`).join('')}</select><select id="log-scope" aria-label="日志来源">${[["http","HTTP调用"],["preview","SQL调试"],["legacy","历史记录"],["","全部来源"]].map(([v,n])=>`<option value="${v}" ${f.scope===v?"selected":""}>${n}</option>`).join("")}</select><input id="log-client_ip" aria-label="直连客户端IP" placeholder="直连客户端 IP（精确匹配）" value="${e(f.client_ip||'')}"><label>开始 <input type="datetime-local" id="log-from" aria-label="日志开始时间" value="${e(f.from||'')}"></label><label>结束 <input type="datetime-local" id="log-to" aria-label="日志结束时间" value="${e(f.to||'')}"></label><div class="actions">${btn('筛选','filter-logs','small')}${btn('清除','clear-logs','small quiet')}</div></div><div class="log-summary"><span>匹配 <strong>${p.total}</strong> 次</span><span>成功 ${p.summary.success||0}</span><span>请求问题 ${p.summary.client||0}</span><span>服务异常 ${p.summary.server||0}</span><span>平均耗时 ${p.summary.avg_duration_ms??'—'} ms</span></div><p class="hint audit-status">HTTP审计：等待 ${p.audit?.pending||0} · 延迟 ${p.audit?.delayed||0} · 失败 ${p.audit?.failed||0} · 丢弃 ${p.audit?.dropped||0}（当前进程累计）。${(p.audit?.failed||p.audit?.dropped)?'<strong>存在未入库请求，排行不代表完整流量。</strong>':'限本模块已路由请求；网络层、模块关闭及审计故障不保证留痕。'} IP取直连对端，不信任转发头；本次匹配有 ${p.unknown_ip_records||0} 条未记录IP。</p><details class="log-trend-box"><summary>查看调用趋势 · UTC小时</summary>${logTrend(p.buckets)}</details><details class="log-trend-box"><summary>查看调用排行 · 与当前筛选一致</summary>${rankingTables(p.rankings,callerName)}</details>${p.items.length?`<div class="table-scroll"><table><thead><tr><th>调用时间</th><th>接口</th><th>调用方 / 来源</th><th>结果</th><th>耗时 / 行数</th><th>追踪标识</th></tr></thead><tbody>${p.items.map(x=>`<tr><td><span class="hint">${e(new Date(x.created_at).toLocaleString('zh-CN',{hour12:false}))}</span></td><td><span class="path">/g/${e(x.endpoint)}</span></td><td><span class="hint" title="${e(x.caller)}">${e(callerName(x.caller))}</span><div class="cell-sub">${e(x.method||x.scope||'历史')} · ${e(x.client_ip||'IP未记录')}</div></td><td>${badge(String(x.status),x.status<300?'green':x.status<500?'amber':'red')}<div class="cell-sub">${e(x.code)}</div>${x.execution_status!=null&&x.execution_status!==x.status?`<div class="cell-sub">SQL最终状态 ${e(x.execution_status)} · 不改写HTTP结果</div>`:''}</td><td><span class="duration">${x.duration_ms} ms</span><div class="cell-sub">${x.row_count} 行</div></td><td><span class="log-code" title="${e(x.trace_id)}">${e(x.trace_id.slice(0,12))}…</span></td></tr>`).join('')}</tbody></table></div>`:empty(p.retention.count?'没有匹配的调用记录':'还没有调用记录',p.retention.count?'调整筛选条件或清除筛选；超过保留上限的历史已经清理。':'调用已上线接口后显示HTTP记录；SQL测试请切换到“SQL调试”来源。','','clock')}<footer class="table-footer"><span>服务器保留 ${p.retention.count} / 2000 条 · 匹配 ${p.total} 条 · 本页 ${p.items.length} 条 · 不含SQL/参数值/凭证</span>${pager(p,'log')}</footer></section>`;
  }
  function renderEditor() {
    const d=state.draft;
    destroyEditor(true);
    main.classList.toggle('screen-expanded',state.expanded);
    main.innerHTML=header(d.id?'编辑 API':'创建 API','直接编写 SQL，检查结果，再决定是否上线。',btn(icon('arrow')+'返回列表','back')+btn(icon('check')+'保存 API','save-api','primary'))+
      (d.wasOnline?`<div class="notice amber">${icon('alert')}<p>此接口目前已上线。保存修改后将下线，需要重新上线；SQL 调试不会改变上线状态。</p></div>`:'')+
      `<section class="panel"><div class="tabs">${btn('基础配置','editor-basic',`tab ${d.tab!=='advanced'?'active':''}`)}${btn('高级配置','editor-advanced',`tab ${d.tab==='advanced'?'active':''}`)}</div>
      <div ${d.tab==='advanced'?'hidden':''}><section class="form-section"><div class="form-grid four">${field('ep-name','接口名称 <span class="required">*</span>',d.name,'maxlength="80" placeholder="例如：仓库查询"')}
      <div class="field"><label for="ep-path">访问路径 <span class="required">*</span></label><div class="row" style="gap:6px"><select id="ep-method" aria-label="HTTP方法" style="width:83px;min-width:83px"><option ${d.method==='GET'?'selected':''}>GET</option><option ${d.method==='POST'?'selected':''}>POST</option></select><input id="ep-path" value="${e(d.path)}" placeholder="nx/warehouses" maxlength="150"></div></div>
      <div class="field"><label for="ep-group">接口分组</label><div class="row group-control"><select id="ep-group">${options(state.data.groups,d.group_id)}</select>${btn('管理','groups','small','aria-label="管理接口分组"')}</div></div>${field('ep-desc','描述',d.description,'maxlength="1000" placeholder="说明接口用途"')}
      </div><div class="config-bottom-row"><div class="request-format-row"><label for="ep-request-format">POST 请求格式</label><select id="ep-request-format" ${d.method==='GET'?'disabled':''}><option value="json" ${d.request_format!=='form'?'selected':''}>JSON</option><option value="form" ${d.request_format==='form'?'selected':''}>URL编码表单</option></select><span class="hint" id="request-format-hint">${d.method==='GET'?'GET通过Query传参，不使用请求体。':'HTTP调用按此格式发送；SQL调试参数仍用JSON。'}</span></div><section class="form-section permission-section"><div class="section-title"><h3>访问权限</h3></div><div class="permission"><label><input type="radio" name="ep-private" value="private" ${d.private?'checked':''}>JWT认证 · 分组授权</label><label><input type="radio" name="ep-private" value="public" ${!d.private?'checked':''}>JWT认证 · 不限分组</label><span class="hint">JWT认证 · 分组授权需应用凭证，并获得所在分组授权。</span></div></section></div></section>
      <div class="workbench"><aside class="catalog"><div class="catalog-title">DATABASE EXPLORER</div><select id="ep-source" aria-label="SQL数据源">${options(state.data.sources,d.source_id,'选择数据源')}</select>${searchField({id:'catalog-search',label:'搜索表或视图',placeholder:'搜索表 / 视图',value:state.catalogSearch,className:'catalog-search'})}<div id="table-catalog">${catalogHtml()}</div></aside>
      <div class="editor-pane"><div class="editor-bar"><div class="editor-title"><span class="sql-pill">SQL</span><span>${d.mode==='command'?'同源事务 · 受控写入':d.multiple_queries?'同源多查询 · 1～8条':'参数化查询'}</span></div><div class="actions">${btn('格式化 SQL','format-sql','small quiet','disabled title="格式化可撤销，不执行SQL"')}${btn('解析参数','parse','small quiet')}${btn(icon('play')+'运行 SQL','execute','small primary')}${btn(icon('expand'),'expand','small quiet','aria-label="展开 SQL 工作区" title="展开 SQL 工作区"')}</div></div>
      <div id="sql-code" class="sql-code" hidden></div><div class="code-area" id="sql-fallback"><div class="gutter" id="line-numbers" aria-hidden="true">${lineNumbers(d.sql)}</div><textarea id="ep-sql" class="sql-editor" spellcheck="false" aria-label="SQL编辑器" placeholder="SELECT code, name\nFROM dbo.Warehouse\nWHERE active = :active">${e(d.sql)}</textarea></div>
      <div class="editor-status"><span id="editor-capabilities">正在加载增强编辑器…</span><span>:name 参数 · Ctrl / ⌘ + Enter 运行 · ${d.multiple_queries?'所有结果合计':'最多'} ${d.max_rows} 行</span></div></div></div>
      <div class="params-result"><section class="params-box"><div class="pane-title"><span>测试参数 · JSON</span>${btn('格式化','format-params','quiet small')}</div><textarea id="ep-values" class="params-json" spellcheck="false" aria-label="SQL测试参数">${e(d.values)}</textarea><p data-help-description="调试参数">调试值不作为接口默认值；默认值在请求参数中配置。</p></section><section class="results-box"><div class="pane-title"><span id="result-caption">执行结果</span><span>${btn('表格','result-table',`quiet small ${state.resultView==='table'?'primary':''}`)}${btn('JSON','result-json',`quiet small ${state.resultView==='json'?'primary':''}`)}</span></div><div id="sql-result">${resultHtml()}</div></section></div>
      <section class="form-section"><div class="section-title"><h3>请求参数</h3><span>与 SQL 中的 :参数 对应，不允许传入 SQL 片段</span></div><div id="parameter-fields">${parametersHtml()}</div></section>
</div>
      <div ${d.tab!=='advanced'?'hidden':''}><section class="form-section"><div class="notice">${icon('lock')}<p data-help-description="高级配置">通过字段与参数配置查询，不接受XML模板、任意SQL片段、Python/JavaScript脚本或插件代码。</p></div><div class="form-grid"><div class="field"><label for="ep-mode">执行类型</label><select id="ep-mode"><option value="query" ${d.mode==='query'?'selected':''}>只读查询</option><option value="command" ${d.mode==='command'?'selected':''} ${!state.data.capabilities.writes?'disabled':''}>受控写入 · 同源事务</option></select><span class="hint">写入仅支持 INSERT / UPDATE / DELETE，必须使用 POST。</span></div><div class="field"><label class="multi-query-option"><input type="checkbox" id="ep-multiple" ${d.multiple_queries?'checked':''} ${d.mode==='command'?'disabled':''}>同源多查询</label><span class="hint">启用后用分号分隔1～8条只读查询；结构化结果映射不可与多查询混用。</span></div>${field('ep-limit','总返回 / 写入影响行数上限',d.max_rows,'type="number" min="1" max="1000"')}${field('ep-cache-ttl','HTTP响应缓存（秒）',d.cache_ttl_seconds??0,'type="number" min="0" max="300"')}${field('ep-alert-threshold','连续失败告警阈值',d.failure_alert_threshold??0,'type="number" min="0" max="20"')}<div class="span-all hint">缓存仅用于已上线只读HTTP调用，单进程最多256项/16MB、最长300秒，重启清空；填0关闭。告警阈值填0关闭，记录最多100条，不向外部发送。</div></div></section>
      <section class="form-section"><div class="section-title"><h3>安全动态条件</h3>${btn('新增条件','add-condition','small')}</div><p data-help-description="动态条件">可选参数为null或未传时不生成对应条件；数组用于IN/NOT IN。字段和操作符须在允许范围内。</p><div id="condition-fields">${conditionsHtml()}</div></section>
      <section class="form-section"><div class="section-title"><h3>结构化结果字段</h3>${btn('新增映射','add-result-field','small')}</div><p data-help-description="结果字段">选择或重命名查询结果字段。请先运行SQL确认列名；这里不执行表达式。</p><div id="result-field-mappings">${resultFieldsHtml()}</div></section></div>
      <footer class="editor-footer"><span id="dirty-marker" class="dirty-mark">${state.dirty?'有未保存的修改':'保存后为未上线状态'}</span><div class="actions">${btn('取消','back')}${btn('保存 API','save-api','primary')}</div></footer></section>`;
    mountSqlEditor();
  }
  function lineNumbers(sql) {return Array.from({length:Math.max(10,(sql||'').split('\n').length)},(_,i)=>i+1).join('\n');}
  function catalogHtml() {
    if(!state.draft.source_id)return '<p class="hint" style="padding:8px">选择数据源后查看表和字段。</p>';
    if(state.catalogError)return `<p class="inline-error">${e(state.catalogError)}</p>${btn('重试','catalog-reload','small')}`;
    if(state.catalogLoading)return '<p class="hint" style="padding:8px">正在读取表目录…</p>';
    const term=state.catalogSearch.trim().toLowerCase();
    const tables=state.catalogTables.filter(t=>`${t.schema}.${t.name}`.toLowerCase().includes(term));
    return `${state.metadataWarning?`<p class="inline-error">${e(state.metadataWarning)}</p>`:''}<div class="catalog-summary"><span>${tables.length} 张表 / 视图${state.catalogTruncated?'（前300项，请搜索）':''}</span>${btn('刷新','catalog-reload','quiet small')}</div>`+(tables.length?tables.map(t=>{const key=t.schema==='main'?t.name:`${t.schema}.${t.name}`;return `<div class="catalog-row"><button type="button" class="catalog-item" data-act="table" data-table="${e(key)}" aria-expanded="${state.expandedTables.has(key)}" title="${e(key)}">${icon('db')}<span>${e(key)}</span></button>${btn('+','insert-table','quiet small',`data-table="${e(key)}" aria-label="插入表 ${e(key)}" title="插入表名到SQL光标位置"`)}</div>${state.expandedTables.has(key)?`<div class="columns">${(state.columns[key]||[]).map(c=>`<button type="button" class="column column-insert" data-act="insert-column" data-column="${e(c.name)}" aria-label="插入字段 ${e(c.name)}" title="插入字段到SQL光标位置"><span>${e(c.name)}</span><span>${e(c.type)}</span></button>`).join('')}</div>`:''}`;}).join(''):`<p class="hint" style="padding:8px">${term?'没有匹配的表或视图。':'未找到可访问的表或视图。'}</p>`);
  }
  function parametersHtml() {
    const ps=state.draft.parameters;
    if(!ps.length)return '<p class="hint">无请求参数。SQL 中使用 :名称 后，点击“解析参数”。</p>';
    return `<div class="table-scroll"><table class="parameter-table"><thead><tr><th>参数名</th><th>类型</th><th>必填</th><th>运行默认值</th><th>说明</th></tr></thead><tbody>${ps.map((p,i)=>`<tr data-param="${i}"><td><span class="path">${e(p.name)}</span></td><td><select data-param-type aria-label="${e(p.name)} 类型">${[['string','文本'],['integer','整数'],['number','小数'],['boolean','布尔'],['date','日期 YYYY-MM-DD'],...arrayTypes].map(([v,l])=>`<option value="${v}" ${p.type===v?'selected':''}>${l}</option>`).join('')}</select></td><td><input type="checkbox" data-param-required aria-label="${e(p.name)} 必填" ${p.required?'checked':''}></td><td><label class="row"><input type="checkbox" data-param-default-enabled aria-label="${e(p.name)} 启用默认值" ${(p._defaultEnabled??(p.default!=null))?'checked':''}>启用</label><input id="param-default-${i}" data-param-default type="${p.type==='date'?'date':'text'}" aria-label="${e(p.name)} 默认值" value="${e(p._defaultText??(p.default==null?'':isArrayType(p.type)?JSON.stringify(p.default):String(p.default)))}" ${(p._defaultEnabled??(p.default!=null))?'':'disabled'} placeholder="${isArrayType(p.type)?e(JSON.stringify(arrayExample(p.type))):p.type==='date'?'YYYY-MM-DD':p.type==='boolean'?'true / false':p.type==='string'?'允许空字符串':'数字，允许0'}"><small class="hint array-hint" data-array-hint aria-live="polite">${e(arrayHint(p))}</small></td><td><input data-param-description aria-label="${e(p.name)} 说明" value="${e(p.description||'')}" placeholder="参数的业务含义"></td></tr>`).join('')}</tbody></table>${ps.some(p=>isArrayType(p.type))?`<p class="hint array-contract">${e(arrayContract)}</p>`:''}</div>`;
  }
  function conditionsHtml(){
    const rows=state.draft.conditions||[],operators=['=','<>','>','>=','<','<=','LIKE','IN','NOT IN'];
    if(!rows.length)return `<p class="hint">未配置。添加后在SQL中放置唯一标记 <code>/*JEV_WHERE*/</code> 或 <code>/*JEV_AND*/</code>；仅生成白名单字段、操作符和绑定参数。</p>`;
    return `<div class="table-scroll"><table class="parameter-table"><thead><tr><th>参数名</th><th>字段 / 别名.字段</th><th>操作符</th><th></th></tr></thead><tbody>${rows.map((x,i)=>`<tr data-condition="${i}"><td><input data-condition-parameter value="${e(x.parameter||'')}" placeholder="status"></td><td><input data-condition-field value="${e(x.field||'')}" placeholder="w.status"></td><td><select data-condition-operator>${operators.map(op=>`<option ${x.operator===op?'selected':''}>${op}</option>`).join('')}</select></td><td>${btn('删除','remove-condition','quiet small danger',`data-index="${i}"`)}</td></tr>`).join('')}</tbody></table></div>`;
  }
  function resultFieldsHtml(){
    const rows=state.draft.result_fields||[];
    if(!rows.length)return '<p class="hint">未配置时原样返回查询列。配置后仅返回所列字段并按响应字段名重命名；不执行脚本。</p>';
    return `<div class="table-scroll"><table class="parameter-table"><thead><tr><th>查询列名</th><th>响应字段名</th><th></th></tr></thead><tbody>${rows.map((x,i)=>`<tr data-result-field="${i}"><td><input data-result-source value="${e(x.source||'')}" placeholder="FNUMBER"></td><td><input data-result-target value="${e(x.target||'')}" placeholder="number"></td><td>${btn('删除','remove-result-field','quiet small danger',`data-index="${i}"`)}</td></tr>`).join('')}</tbody></table></div>`;
  }
  function resultHtml() {return queryResultHtml(state.result,state.resultView,state.resultSet);}
  function syncDraft() {
    const d=state.draft;if(!d)return;
    for(const [key,id] of [['name','ep-name'],['path','ep-path'],['method','ep-method'],['request_format','ep-request-format'],['group_id','ep-group'],['description','ep-desc'],['source_id','ep-source'],['sql','ep-sql'],['values','ep-values'],['mode','ep-mode']])if($('#'+id))d[key]=$('#'+id).value;
    d.multiple_queries=d.mode==='query'&&Boolean($('#ep-multiple')?.checked);
    d.max_rows=Number($('#ep-limit')?.value||d.max_rows);
    d.private=$('input[name="ep-private"]:checked')?.value!=='public';
    root.querySelectorAll('[data-param]').forEach(row=>{const p=d.parameters[Number(row.dataset.param)];if(p){p.type=row.querySelector('[data-param-type]').value;p.required=row.querySelector('[data-param-required]').checked;p.description=row.querySelector('[data-param-description]').value;p._defaultEnabled=row.querySelector('[data-param-default-enabled]').checked;p._defaultText=row.querySelector('[data-param-default]').value;}});
    d.conditions=[...root.querySelectorAll('[data-condition]')].map(row=>({parameter:row.querySelector('[data-condition-parameter]').value.trim(),field:row.querySelector('[data-condition-field]').value.trim(),operator:row.querySelector('[data-condition-operator]').value}));
    d.result_fields=[...root.querySelectorAll('[data-result-field]')].map(row=>({source:row.querySelector('[data-result-source]').value.trim(),target:row.querySelector('[data-result-target]').value.trim()}));
    d.cache_ttl_seconds=Number($('#ep-cache-ttl')?.value??d.cache_ttl_seconds??0);
    d.failure_alert_threshold=Number($('#ep-alert-threshold')?.value??d.failure_alert_threshold??0);
  }
  function valuesJson(text) {const v=JSON.parse(text||'{}');if(!v||Array.isArray(v)||typeof v!=='object')throw new Error('测试参数必须是 JSON 对象。');return v;}
  function showEditorError(problem) {
    const advanced=['ep-limit','ep-cache-ttl','ep-alert-threshold'].includes(problem.id);
    if ((state.draft.tab==='advanced')!==advanced) {state.draft.tab=advanced?'advanced':'basic';renderEditor();}
    const field=problem.id==='ep-sql'&&sqlEditor?$('#sql-code .cm-content'):$('#'+problem.id);field.setAttribute('aria-invalid','true');field.focus();
    const message=document.createElement('p');message.className='field-error';message.setAttribute('role','alert');message.textContent=problem.message;
    field.closest('.field, .params-box, .editor-pane, .catalog, td')?.append(message);
    notify(problem.message,true);
  }
  async function parseDraft(fillExamples=false) {
    syncDraft();let values;
    try{values=valuesJson(state.draft.values);}catch{showEditorError({id:'ep-values',message:'测试参数必须是有效 JSON 对象，例如 {"active":1}。'});throw new Error('请修正测试参数 JSON。');}
    const result=await post('/sql/parse',{sql:state.draft.sql,mode:state.draft.mode,multiple_queries:state.draft.multiple_queries,conditions:state.draft.conditions||[]});
    state.draft.parameters=parameterSchema(result.names,state.draft.parameters,values);
    // Only the explicit parse action generates examples. Execute/save preserve omissions,
    // explicit null and undeclared values so backend validation matches the HTTP API.
    if(fillExamples){
      const names=new Set(result.names);for(const key of Object.keys(values))if(!names.has(key))delete values[key];
      for(const p of state.draft.parameters)if(!(p.name in values))values[p.name]=sampleValues([p])[p.name];
    }
    state.draft.values=JSON.stringify(values,null,2);
    if(!state.disposed){$('#ep-values').value=state.draft.values;$('#parameter-fields').innerHTML=parametersHtml();}
    updateEditorMetadata();
    return result;
  }
  async function loadCatalog() {
    resetCatalog();updateEditorMetadata();
    if($('#catalog-search'))$('#catalog-search').value='';
    const id=state.draft?.source_id,generation=catalogGeneration;
    if(!id){if($('#table-catalog'))$('#table-catalog').innerHTML=catalogHtml();return;}
    metadata=createMetadataCache(async key=>(await call(`/sources/${encodeURIComponent(id)}/catalog?table=${encodeURIComponent(key)}`)).items);
    discovery=createMetadataCache(async name=>(await call(`/sources/${encodeURIComponent(id)}/catalog?q=${encodeURIComponent(name)}`)).items);
    await searchCatalog();if(generation===catalogGeneration)scheduleColumns();
  }
  function openEditor(item) {
    destroyEditor();resetCatalog();
    state.draft=item?{conditions:[],result_fields:[],cache_ttl_seconds:0,failure_alert_threshold:0,...structuredClone(item),wasOnline:item.enabled,values:JSON.stringify(sampleValues(item.parameters),null,2)}:{name:'',path:'',method:'GET',request_format:'json',group_id:'default',source_id:state.data.sources[0]?.id||'',sql:'',mode:'query',multiple_queries:false,private:true,max_rows:200,parameters:[],conditions:[],result_fields:[],cache_ttl_seconds:0,failure_alert_threshold:0,description:'',values:'{}'};
    state.dirty=false;state.result=null;state.resultSet=0;state.tables=[];state.columns=Object.create(null);state.catalogError='';renderEditor();
    if(state.draft.source_id)loadCatalog();
    host.scrollTop=0;$('#ep-name').focus({preventScroll:true});
  }
  function modal(title,body,{wide=false,saveLabel='保存',onSave=null}={}) {
    const parent=[...root.querySelectorAll('dialog[open]')].at(-1), opener=root.activeElement;
    if(parent)parent.inert=true;
    const dialog=document.createElement('dialog');dialog.className=`dialog ${wide?'wide':''}`;dialog.setAttribute('aria-label',title);makeDialogWindow(dialog,{handle:'.dialog-head',size:wide?'large':'medium'});
    dialog.innerHTML=`<form><header class="dialog-head"><h2>${title}</h2><button type="button" class="btn quiet small" data-close aria-label="关闭">${icon('close')}</button></header><div class="dialog-body">${body}<p class="inline-error" data-modal-error role="alert" style="margin-top:12px"></p></div><footer class="dialog-footer"><button type="button" class="btn" data-close>${onSave?'取消':'关闭'}</button>${onSave?`<button type="submit" class="btn primary">${saveLabel}</button>`:''}</footer></form>`;
    let saving=false,dirty=false;
    const close=()=>{dialog.close();};
    let confirming=false;
    const cancel=async()=>{
      if(confirming)return;
      if(saving){dialog.querySelector('[data-modal-error]').textContent='正在提交，请等待结果后再关闭。';return;}
      if(dirty){confirming=true;try{if(!await confirmAction({title:'放弃未保存修改',message:'当前编辑内容尚未保存。关闭后将丢弃这些修改。',confirmText:'放弃修改',cancelText:'继续编辑'}))return;}finally{confirming=false;}}
      close();
    };
    dialog.addEventListener('close',()=>{dialog.remove();if(parent?.isConnected)parent.inert=false;if(opener?.isConnected)opener.focus({preventScroll:true});},{once:true});
    dialog.querySelectorAll('[data-close]').forEach(b=>b.addEventListener('click',cancel));
    dialog.addEventListener('cancel',event=>{event.preventDefault();cancel();});
    const changed=()=>{if(onSave){dirty=true;dialog.dataset.dirty='true';}};
    dialog.addEventListener('input',changed);dialog.addEventListener('change',changed);
    dialog.querySelector('form').addEventListener('submit',async event=>{
      event.preventDefault();if(!onSave||saving)return;
      saving=true;dialog.setAttribute('aria-busy','true');
      const controls=[...dialog.querySelectorAll('button,input,select,textarea')].filter(x=>!x.disabled);controls.forEach(x=>x.disabled=true);
      dialog.querySelector('[data-modal-error]').textContent='';
      try{await onSave(dialog,close);}catch(error){if(dialog.isConnected)dialog.querySelector('[data-modal-error]').textContent=error.message;}
      finally{saving=false;dialog.setAttribute('aria-busy','false');controls.forEach(x=>x.disabled=false);}
    });
    root.append(dialog);dialog.showModal();return dialog;
  }
  function confirmDialog(title,message) {
    return new Promise(resolve=>{const d=modal(title,`<div class="notice amber">${icon('alert')}<p>${e(message)}</p></div>`,{saveLabel:'确认继续',onSave:async(_,close)=>{resolve(true);close();}});d.addEventListener('close',()=>resolve(false),{once:true});});
  }
  function showSource(item=null) {
    const sourcePayload=dialog=>{
      const val=id=>dialog.querySelector('#'+id).value;
      return {name:val('s-name'),driver:val('s-driver'),host:val('s-host'),port:Number(val('s-port')),database:val('s-database'),username:val('s-user'),password:val('s-password'),tls_ca:val('s-tls-ca'),description:val('s-desc'),allow_writes:dialog.querySelector('#s-write').checked,...(item?{version:item.version}:{})};
    };

    const x=item||{name:'',driver:'sqlserver',host:'',port:1433,database:'',username:'',tls_ca:'',allow_writes:false,description:''};
    const d=modal(item?'编辑数据源':'创建数据源',`<div class="form-grid">${field('s-name','连接名称 *',x.name,'required maxlength="80"')}<div class="field"><label for="s-driver">数据库类型</label><select id="s-driver"><option value="sqlserver" ${x.driver==='sqlserver'?'selected':''}>SQL Server</option><option value="mysql" ${x.driver==='mysql'?'selected':''}>MySQL</option>${state.data.capabilities.sqlite?`<option value="sqlite" ${x.driver==='sqlite'?'selected':''}>SQLite · 隔离验证</option>`:''}</select></div>${field('s-host','主机',x.host,'placeholder="服务器地址或实例名"')}${field('s-port','端口',x.port,'type="number" min="1" max="65535"')}${field('s-database','数据库名称 *',x.database,'required placeholder="数据库名 / 验证文件名"')}${field('s-user','用户名',x.username)}${field('s-password','密码', '',`type="password" autocomplete="new-password" placeholder="${item?'留空保留原密码':'首次配置需要密码'}"`)}${field('s-tls-ca','MySQL TLS CA 路径',x.tls_ca||'','placeholder="D:\\mysql\\tls\\ca.pem" maxlength="500"')}${field('s-desc','描述',x.description)}<label class="row span-all"><input type="checkbox" id="s-write" ${x.allow_writes?'checked':''} ${!state.data.capabilities.writes?'disabled':''}>允许受控写入<span class="hint">另需启用网关写入总开关</span></label><div class="span-all notice"><p>SQL Server和MySQL用于生产只读连接；MySQL强制校验TLS CA。SQLite仅用于隔离开发验收。修改连接后，原接口需重新保存、上线。</p></div></div>`,{onSave:async(dialog,close)=>{
      const payload=sourcePayload(dialog);
      await call('/config/sources'+(item?'/'+item.id:''),{method:item?'PUT':'POST',body:JSON.stringify(payload)});close();await refresh();notify('数据源已保存。');
    }});
    const test=document.createElement('button');test.type='button';test.className='btn';test.textContent='连接测试';
    d.querySelector('.dialog-footer').prepend(test);
    const status=document.createElement('p');status.className='hint';status.setAttribute('role','status');d.querySelector('.dialog-body').append(status);
    let revision=0;d.addEventListener('input',()=>{revision++;status.textContent='配置已修改，请重新测试连接。';});
    d.addEventListener('change',()=>{revision++;status.textContent='配置已修改，请重新测试连接。';});
    test.addEventListener('click',async()=>{
      if(!d.querySelector('form').reportValidity())return;
      const version=revision;test.disabled=true;d.querySelector('[type="submit"]').disabled=true;status.textContent='正在测试当前配置（不保存）…';
      try{await post('/sources/test-draft'+(item?'?source_id='+encodeURIComponent(item.id):''),sourcePayload(d));status.textContent=version===revision?'连接成功（尚未保存）。':'配置已修改，测试结果已失效，请重新测试。';}
      catch(error){status.textContent=version===revision?error.message:'配置已修改，请重新测试。';}
      finally{test.disabled=false;d.querySelector('[type="submit"]').disabled=false;}
    });
    const toggle=()=>{const selected=d.querySelector('#s-driver').value,sqlite=selected==='sqlite',mysql=selected==='mysql';for(const id of ['s-host','s-port','s-user','s-password'])d.querySelector('#'+id).closest('.field').hidden=sqlite;d.querySelector('#s-tls-ca').closest('.field').hidden=!mysql;if(!item)d.querySelector('#s-port').value=sqlite?1433:mysql?3306:1433;};d.querySelector('#s-driver').addEventListener('change',toggle);toggle();
  }
  function showApp(item=null) {
    const x=item||{name:'',description:'',groups:[],enabled:true,rate_limit_per_minute:0,rate_limit_burst:10};
    const dialog=modal(item?'应用授权':'创建应用',`<div class="form-grid">${field('a-name','应用名称 *',x.name,'required maxlength="80"')}${field('a-desc','说明',x.description)}${field('a-password',item?'新密码（留空不修改）':'登录密码（8位起，含大小写、数字、符号）*','','type="password" autocomplete="new-password" minlength="8" maxlength="256" '+(item?'':'required'))}${field('a-rate','每分钟调用上限',x.rate_limit_per_minute??0,'type="number" min="0" max="6000" required')}${field('a-burst','允许突发次数',x.rate_limit_burst??10,'type="number" min="1" max="1000" required')}<fieldset class="grant-fieldset span-all"><legend>允许访问的接口分组</legend><div class="grant-summary"><span>可多选；未选择的分组不可访问。</span><span data-grant-count role="status"></span></div><div class="grant-list">${state.data.groups.map(g=>`<label class="grant-option"><input type="checkbox" name="grant" value="${e(g.id)}" ${x.groups.includes(g.id)?'checked':''}><span class="grant-name">${e(g.name)}</span></label>`).join('') || '<p class="hint">暂无可授权分组，请先在接口管理中创建分组。</p>'}</div></fieldset><div class="field span-all"><small>每分钟上限填0表示关闭限流；有效凭证通过授权后即计数，包含参数错误等失败请求。计数仅属于当前受管单实例，重启后重置。</small></div><label class="row span-all"><input type="checkbox" id="a-enabled" ${x.enabled?'checked':''}>启用应用</label></div>`,{onSave:async(d,close)=>{
      const payload={password:d.querySelector('#a-password').value,name:d.querySelector('#a-name').value,description:d.querySelector('#a-desc').value,enabled:d.querySelector('#a-enabled').checked,rate_limit_per_minute:Number(d.querySelector('#a-rate').value),rate_limit_burst:Number(d.querySelector('#a-burst').value),groups:[...d.querySelectorAll('[name="grant"]:checked')].map(x=>x.value),...(item?{version:item.version}:{})};
      const saved=await call('/config/apps'+(item?'/'+item.id:''),{method:item?'PUT':'POST',body:JSON.stringify(payload)});close();await refresh();notify('已保存，登录用户名：'+saved.username);
    }});
    const updateGrants=()=>{dialog.querySelector('[data-grant-count]').textContent=`已选 ${dialog.querySelectorAll('[name="grant"]:checked').length} / ${state.data.groups.length} 个分组`;};
    dialog.addEventListener('change',event=>{if(event.target.name==='grant')updateGrants();});updateGrants();
  }
  function showGroups() {
    const dialog=modal('接口分组',`<div class="hint" style="margin-bottom:14px">分组用于列表筛选和应用授权。已被接口或应用引用的分组不能删除。</div><div>${state.data.groups.map(x=>`<div class="row between" style="padding:10px 0;border-bottom:1px solid #edf0ee"><span>${icon('folder')} ${e(x.name)}</span>${btn('改名','unused','quiet small',`data-rename-group="${x.id}"`)}${x.id==='default'?'<span class="badge">默认</span>':`<button type="button" class="btn quiet small danger" data-delete-group="${x.id}">删除</button>`}</div>`).join('')}</div><div class="field" style="margin-top:20px"><label for="g-name">新分组名称</label><input id="g-name" required maxlength="60" placeholder="例如：基础资料、业务查询"></div>`,{saveLabel:'创建分组',onSave:async(d,close)=>{const group=await post('/config/groups',{name:d.querySelector('#g-name').value});if(state.draft){state.draft.group_id=group.id;markDirty();}close();await refresh();notify('分组已创建。');}});
    dialog.querySelectorAll('[data-rename-group]').forEach(button=>button.addEventListener('click',()=>{
      const group=state.data.groups.find(x=>x.id===button.dataset.renameGroup);
      modal('修改分组名称',field('group-rename','分组名称',group.name,'required maxlength="60"'),{onSave:async(d,close)=>{
        await call('/config/groups/'+group.id,{method:'PUT',body:JSON.stringify({name:d.querySelector('#group-rename').value,version:group.version})});close();await refresh();showGroups();
      }});
    }));
    dialog.querySelectorAll('[data-delete-group]').forEach(button=>button.addEventListener('click',async()=>{const x=state.data.groups.find(x=>x.id===button.dataset.deleteGroup);try{await call(`/config/groups/${x.id}?version=${x.version}`,{method:'DELETE'});if(state.draft?.group_id===x.id){state.draft.group_id='default';markDirty();}dialog.close();dialog.remove();await refresh();showGroups();}catch(error){dialog.querySelector('[data-modal-error]').textContent=error.message;}}));
  }
  function download(name,text,type='application/json') {
    const url=URL.createObjectURL(new Blob([text],{type:type+';charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  function showDocuments() {
    const items=structuredClone(state.data.endpoints.filter(x=>state.selected.has(x.id)));
    if(!items.length)throw new Error('请先勾选接口。');
    modal('导出接口文档',`<p>已选择 ${items.length} 个接口。不会执行SQL，也不会改变上线状态。</p><ul>${items.map(x=>`<li>${e(x.name)} · /g/${e(x.path)}</li>`).join('')}</ul><div class="field"><label for="docs-format">文档格式</label><select id="docs-format"><option value="markdown">Markdown · 方便维护</option><option value="html">HTML · 浏览器阅读</option></select></div><p class="hint">包含参数、默认值、权限、返回约定和Python/cURL示例。凭证只使用环境变量占位。</p>`,{saveLabel:'导出文档',onSave:async(d,close)=>{
      const format=d.querySelector('#docs-format').value;download('jev-gateway-api-docs.'+(format==='html'?'html':'md'),gatewayDocs(items,location.origin,format),format==='html'?'text/html':'text/markdown');close();notify(`已导出 ${items.length} 个接口文档。`);
    }});
  }
  function showImport(payload) {
    const refs=mappingReferences(payload);let preview=null;
    const mapHtml=(kind,ids,local)=>ids.map((id,i)=>`<div class="field"><label for="map-${kind}-${i}">${kind==='sources'?'文件数据源':'文件分组'} · ${e(id)}</label><select id="map-${kind}-${i}" data-map-kind="${kind}" data-map-index="${i}" required>${options(local,'','请选择当前环境映射')}</select></div>`).join('');
    const d=modal('导入预检与映射',`<div class="notice"><p>${payload.endpoints.length} 个接口。先指定当前环境的数据源和分组，再预检路径与SQL。不会导入连接密码、应用凭证或自动连接外部数据库；确认后全部未上线。</p></div><div class="form-grid">${mapHtml('sources',refs.sources,state.data.sources)}${mapHtml('groups',refs.groups,state.data.groups)}</div><div id="import-preview" aria-live="polite"><p class="hint">映射后点击“预检”，预检不会写入。</p></div>`,{wide:true,saveLabel:'预检',onSave:async(dialog,close)=>{
      const collect=(kind,ids)=>Object.fromEntries(ids.map((id,i)=>[id,dialog.querySelector(`#map-${kind}-${i}`).value]));
      const body={payload,source_map:collect('sources',refs.sources),group_map:collect('groups',refs.groups)};
      if(preview?.valid){
        const result=await post('/import/commit',{...body,preview_token:preview.preview_token});close();await refresh();notify(`已导入 ${result.imported} 个接口，均为未上线。`);return;
      }
      preview=await post('/import/preview',body);
      dialog.querySelector('#import-preview').innerHTML=`<h3>${preview.valid?'预检通过 · 尚未导入':'预检未通过 · 未写入任何接口'}</h3><div class="table-scroll"><table><thead><tr><th>接口</th><th>路径</th><th>检查结果</th></tr></thead><tbody>${preview.items.map(x=>`<tr><td>${e(x.name)}</td><td>/g/${e(x.path)}</td><td>${x.errors.length?`<span class="inline-error">${x.errors.map(e).join('<br>')}</span>`:badge('可导入','green')}</td></tr>`).join('')}</tbody></table></div>`;
      dialog.querySelector('[type="submit"]').textContent=preview.valid?'确认导入（全部未上线）':'重新预检';
    }});
    d.addEventListener('change',()=>{preview=null;d.querySelector('[type="submit"]').textContent='预检';d.querySelector('#import-preview').innerHTML='<p class="hint">映射已变更，请重新预检。</p>';});
  }
  function showDetail(item) {
    const example=callExample(item,location.origin);
    const dialog=modal('API 详情与调用文档',`<div class="row between" style="margin-bottom:18px"><h3>${e(item.name)}</h3>${item.enabled?badge('已上线','green'):badge('未上线')}</div><p class="hint">${e(item.description||'暂无描述')}</p><pre>${e(item.method+' '+location.origin+'/g/'+item.path)}</pre><div class="row" style="margin-bottom:16px"><span class="badge">${e(nameOf('groups',item.group_id))}</span><span class="badge">${item.private?'JWT认证 · 分组授权':'JWT认证 · 不限分组'}</span><span class="badge">${e(nameOf('sources',item.source_id))}</span></div><h3>调用示例</h3><pre>${e(example)}</pre><h3>请求参数</h3><pre>${e(JSON.stringify(item.parameters,null,2))}</pre><p class="hint">${e(responseContract(item))}</p><div class="row" style="margin-top:20px"><button type="button" class="btn" id="download-doc">导出接口文档</button><button type="button" class="btn danger" id="delete-endpoint">删除接口</button></div>`,{wide:true});
    dialog.querySelector('#download-doc').addEventListener('click',()=>download(`${item.path.replaceAll('/','-')}-api.md`,gatewayDocs([item],location.origin),'text/markdown'));
    dialog.querySelector('#delete-endpoint').addEventListener('click',async()=>{if(await confirmDialog('删除接口',`确认删除“${item.name}”？删除后此访问路径不再可用。`)){try{await call(`/config/endpoints/${item.id}?version=${item.version}`,{method:'DELETE'});dialog.close();await refresh();notify('接口已删除。');}catch(error){notify(error.message,true);}}});
  }
  function showHttpTest(item) {
    const url=`${location.origin}/g/${item.path}`;
    modal('HTTP 访问测试',`<div class="notice">${icon('api')}<p>使用真实调用入口验证上线状态、应用授权和响应；不会使用管理员身份绕过授权。</p></div><div class="form-grid"><div class="field span-all"><label>请求地址</label><input value="${e(item.method+' '+url)}" readonly></div>${item.private?`<div class="field span-all"><label for="http-token">网关账户JWT</label><input id="http-token" type="password" autocomplete="off" placeholder="粘贴登录返回的 access_token，不含 Bearer 前缀"></div>`:''}<div class="field span-all"><label for="http-values">参数编辑 · JSON（发送为 ${e(requestEncoding(item))}）</label><textarea id="http-values" rows="5" class="params-json">${e(JSON.stringify(sampleValues(item.parameters),null,2))}</textarea></div></div>${item.mode==='command'?'<div class="notice amber">此接口会真实写入数据库，每次发送都可能产生变更。</div>':''}<h3 style="margin:20px 0 8px">响应</h3><pre id="http-response">等待发送请求</pre>`,{wide:true,saveLabel:'发送请求',onSave:async(d)=>{
      const values=valuesJson(d.querySelector('#http-values').value);const headers={};if(item.private)headers.Authorization='Bearer '+d.querySelector('#http-token').value.trim();
      try{const encoded=httpRequest(item,values,headers);const response=await request(encoded.path,{...encoded.options,signal:abort.signal});d.querySelector('#http-response').textContent=JSON.stringify(response,null,2);notify('接口调用成功。');}
      catch(error){d.querySelector('#http-response').textContent=JSON.stringify({status:error.status,message:error.message},null,2);throw error;}
    }});
  }
  async function action(name,button) {
    if(state.busy&&!['result-table','result-json'].includes(name))return;
    const id=button?.dataset.id;
    if(name==='reload'){try{await refresh();}catch(error){failure(error);}return;}
    if(name==='api-prev'||name==='api-next'){state.page+=name==='api-next'?1:-1;render();return;}
    if(name==='log-prev'||name==='log-next'){state.logPage+=name==='log-next'?1:-1;await loadLogs();render();return;}
    if(name==='clear-selection'){state.selected.clear();render();return;}
    if(name==='filter-logs'){
      const filters=Object.fromEntries(['query','status','caller','scope','client_ip','from','to'].map(key=>[key,$('#log-'+key).value]));
      if(filters.from&&filters.to&&new Date(filters.from)>new Date(filters.to)){notify('开始时间不能晚于结束时间。',true);$('#log-from').focus();return;}
      state.logFilters=filters;state.logPage=1;await loadLogs();render();return;
    }
    if(name==='clear-logs'){state.logFilters={scope:'http'};state.logPage=1;await loadLogs();render();return;}
    if(name==='ack-alert'){await post(`/alerts/${encodeURIComponent(id)}/acknowledge`,{version:Number(button.dataset.version)});await refresh();notify('告警已确认。');return;}
    if(name==='save-policy'){
      const policy=state.data.access_policy||{version:0};
      const lines=id=>$(id).value.split(/[\r\n,]+/).map(x=>x.trim()).filter(Boolean);
      const payload={enabled:$('#policy-enabled').checked,allow_cidrs:lines('#policy-allow'),deny_cidrs:lines('#policy-deny'),version:policy.version||0};
      if(payload.enabled&&!await confirmDialog('启用网关访问策略','保存后将立即影响 /g/ 公共调用；拒绝列表优先，无法识别直连IP时会拒绝。确认继续？'))return;
      await call('/access-policy',{method:'PUT',body:JSON.stringify(payload)});state.dirty=false;await refresh();notify('访问策略已保存。');return;
    }
    if(name==='new-api'){if(!state.data.sources.length){notify('请先创建数据源。');showSource();return;}if(onOpenEditor)onOpenEditor('new');else openEditor();return;}
    if(name==='edit-api'){if(onOpenEditor)onOpenEditor(id);else openEditor(state.data.endpoints.find(x=>x.id===id));return;}
    if(name==='back'){if(onBack){onBack();return;}if(state.dirty&&!await confirmDialog('放弃未保存修改','返回列表将丢弃本次未保存的配置。'))return;state.draft=null;state.dirty=false;main.classList.remove('screen-expanded');render();return;}
    if(name==='search'){state.search=$('#search-api').value;state.group=$('#group-filter').value;state.status=$('#status-filter').value;state.page=1;render();return;}
    if(name==='clear-filter'){state.search='';state.group='';state.status='';state.page=1;render();return;}
    if(name==='groups'){if(state.draft)syncDraft();showGroups();return;}
    if(name==='new-source'||name==='edit-source'){showSource(state.data.sources.find(x=>x.id===id));return;}
    if(name==='new-app'||name==='edit-app'){showApp(state.data.apps.find(x=>x.id===id));return;}
    if(name==='detail-api'){showDetail(state.data.endpoints.find(x=>x.id===id));return;}
    if(name==='test-api'){showHttpTest(state.data.endpoints.find(x=>x.id===id));return;}
    if(name==='export'){const selected=new Set(state.selected),endpoints=state.data.endpoints;const value=selectExport(await call('/export'),selected,endpoints);download(selected.size?'jev-gateway-selected.json':'jev-gateway-apis.json',JSON.stringify(value,null,2));notify(`已导出 ${value.endpoints.length} 个接口配置，不包含连接密码或应用凭证。`);return;}
    if(name==='filter-modules'){state.moduleSearch=$('#search-module').value;state.moduleFilter=$('#module-filter').value;renderSelection('#search-module');return;}
    if(name==='clear-module-filter'){state.moduleSearch='';state.moduleFilter='';renderSelection('#search-module');return;}
    if(name==='module-doc'){showModuleDocument(id);return;}
    if(name==='docs'){showDocuments();return;}
    if(name==='import'){$('#import-file').value='';$('#import-file').click();return;}
    if(name==='toggle-api'){const item=state.data.endpoints.find(x=>x.id===id);if(item.enabled&&!await confirmDialog('下线接口',`下线“${item.name}”后，调用方将无法访问。`))return;await post(`/endpoints/${id}/state`,{enabled:!item.enabled,version:item.version});await refresh();notify(item.enabled?'接口已下线。':'接口已上线，可进行访问测试。');return;}
    if(name==='test-source'){button.disabled=true;try{await post(`/sources/${id}/test`);notify('连接成功。');}finally{button.disabled=false;}return;}
    if(name==='delete-source'||name==='delete-app'){const kind=name==='delete-source'?'sources':'apps';const item=state.data[kind].find(x=>x.id===id);if(!await confirmDialog('删除配置',`确认删除“${item.name}”？此操作不能撤销。`))return;await call(`/config/${kind}/${id}?version=${item.version}`,{method:'DELETE'});await refresh();notify('配置已删除。');return;}
    if(name==='rotate-app'){showApp(state.data.apps.find(x=>x.id===id));return;}
    if(name==='editor-basic'||name==='editor-advanced'){syncDraft();state.draft.tab=name==='editor-advanced'?'advanced':'basic';renderEditor();return;}
    if(name==='add-condition'){syncDraft();state.draft.conditions.push({parameter:`condition_${state.draft.conditions.length+1}`,field:'',operator:'='});markDirty();renderEditor();return;}
    if(name==='remove-condition'){syncDraft();state.draft.conditions.splice(Number(button.dataset.index),1);markDirty();renderEditor();return;}
    if(name==='add-result-field'){syncDraft();state.draft.result_fields.push({source:'',target:''});markDirty();renderEditor();return;}
    if(name==='remove-result-field'){syncDraft();state.draft.result_fields.splice(Number(button.dataset.index),1);markDirty();renderEditor();return;}
    if(name==='expand'){syncDraft();state.expanded=!state.expanded;renderEditor();return;}
    if(name==='format-sql'){if(!sqlEditor)return;button.disabled=true;try{if(await sqlEditor.format()){syncDraft();notify('SQL 已格式化，可用 Ctrl / ⌘ + Z 撤销。');}}catch{notify('格式化失败，原 SQL 已保留。请检查语句与当前数据源方言。',true);}finally{button.disabled=false;}return;}
    if(name==='format-params'){$('#ep-values').value=JSON.stringify(valuesJson($('#ep-values').value),null,2);syncDraft();return;}
    if(name==='result-set'){state.resultSet=resultSelection(state.result,Number(button.dataset.index)).index;$('#sql-result').innerHTML=resultHtml();$(`#result-tab-${state.resultSet}`)?.focus({preventScroll:true});return;}
    if(name==='result-table'||name==='result-json'){state.resultView=name==='result-json'?'json':'table';root.querySelectorAll('[data-act="result-table"], [data-act="result-json"]').forEach(x=>{const active=x.dataset.act===name;x.classList.toggle('primary',active);x.setAttribute('aria-pressed',String(active));});$('#sql-result').innerHTML=resultHtml();return;}
    if(name==='catalog-reload'){await loadCatalog();return;}
    if(name==='table'){
      const table=button.dataset.table,generation=catalogGeneration;
      if(state.expandedTables.has(table)){state.expandedTables.delete(table);$('#table-catalog').innerHTML=catalogHtml();return;}
      button.disabled=true;try{await loadColumns(table,generation);if(!state.disposed&&generation===catalogGeneration){state.expandedTables.add(table);$('#table-catalog').innerHTML=catalogHtml();}}finally{button.disabled=false;}return;
    }
    if(name==='insert-table'||name==='insert-column'){
      if(!editorModule){notify('增强编辑器尚未就绪，请直接输入名称。');return;}
      const table=state.tables.find(t=>(t.schema==='main'?t.name:`${t.schema}.${t.name}`)===button.dataset.table);
      const text=name==='insert-table'?editorModule.quoteTable(table,driver()):editorModule.quoteIdentifier(button.dataset.column,driver());
      if(sqlEditor)sqlEditor.insert(text);else{const input=$('#ep-sql');input.setRangeText(text,input.selectionStart,input.selectionEnd,'end');input.dispatchEvent(new Event('input',{bubbles:true}));input.focus();}return;
    }
    if(['parse','execute','save-api'].includes(name)){
      if(name==='execute'){state.result=null;state.resultSet=0;$('#sql-result').innerHTML=resultHtml();}
      syncDraft();root.querySelectorAll('.field-error').forEach(x=>x.remove());
      const problem=editorProblem(state.draft,name);if(problem){showEditorError(problem);return;}
      if(name==='save-api'&&state.draft.wasOnline&&!await confirmDialog('保存将下线接口','保存修改后，接口立即下线；确认配置无误后需要重新上线。'))return;
      if(name==='execute'&&state.draft.mode==='command'&&!await confirmDialog('真实执行写入','这不是只读预览。执行成功后会提交数据库变更，确认继续？'))return;
      state.busy=true;const disabled=[...root.querySelectorAll('main button')].map(x=>[x,x.disabled]);disabled.forEach(([x])=>x.disabled=true);
      try{
        await parseDraft(name==='parse');
        if(name==='parse'){notify('SQL 已解析，未访问业务数据库。');return;}
        if(name==='execute'){
          $('#sql-result').innerHTML='<div class="result-placeholder"><span class="spinner"></span>正在执行，请勿重复提交…</div>';
          try{state.result=await post('/sql/execute',{endpoint:endpointPayload(state.draft),values:valuesJson(state.draft.values),confirm_write:state.draft.mode==='command'});}catch(error){state.result={error:error.message};throw error;}finally{if(!state.disposed)$('#sql-result').innerHTML=resultHtml();}
        }else{
          const d=state.draft;await call('/config/endpoints'+(d.id?'/'+d.id:''),{method:d.id?'PUT':'POST',body:JSON.stringify(endpointPayload(d))});state.draft=null;state.dirty=false;main.classList.remove('screen-expanded');state.busy=false;if(onBack)onBack();else await refresh();notify('API 已保存，当前为未上线状态。');
        }
      }catch(error){if(name==='execute'&&!state.disposed){state.result={error:error.message};$('#sql-result').innerHTML=resultHtml();}throw error;}finally{state.busy=false;disabled.forEach(([x,was])=>x.disabled=was);}
    }
  }
  root.addEventListener('click',event=>{
    const link=event.target.closest('[data-gateway-nav]');
    if(link&&onNavigate&&event.button===0&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey&&!event.altKey){event.preventDefault();onNavigate(link.dataset.gatewayNav);return;}
    const button=event.target.closest('[data-act]');if(button)action(button.dataset.act,button).catch(error=>notify(error.message||'操作失败。',true));
  });
  root.addEventListener('input',event=>{
    if(event.target.id?.startsWith('policy-'))state.dirty=true;
    if(event.target.id==='catalog-search'){state.catalogSearch=event.target.value;searchRequest++;clearTimeout(catalogSearchTimer);catalogSearchTimer=setTimeout(searchCatalog,220);return;}
    if(!state.draft||event.target.closest('dialog')||event.target.closest('#sql-code'))return;
    event.target.removeAttribute('aria-invalid');event.target.closest('.field, .params-box, .editor-pane, .catalog, td')?.querySelector('.field-error')?.remove();
    state.dirty=true;if($('#dirty-marker'))$('#dirty-marker').textContent='有未保存的修改';
    if(event.target.id==='ep-sql')$('#line-numbers').textContent=lineNumbers(event.target.value);
    if(event.target.matches('[data-param-default]')){syncDraft();const row=event.target.closest('[data-param]');const hint=row.querySelector('[data-array-hint]');if(hint)hint.textContent=arrayHint(state.draft.parameters[Number(row.dataset.param)]);}
  });
  root.addEventListener('submit',event=>{if(event.target.id==='module-filter-form'){event.preventDefault();action('filter-modules');}});
  root.addEventListener('change',event=>{
    if(event.target.id?.startsWith('policy-'))state.dirty=true;
    const id=event.target.id;
    if(id==='module-filter'){state.moduleFilter=event.target.value;state.moduleSearch=$('#search-module').value;renderSelection('#module-filter');}
    if(id==='group-filter'||id==='status-filter'){state.group=$('#group-filter').value;state.status=$('#status-filter').value;state.search=$('#search-api').value;state.page=1;render();}
    if(event.target.dataset.selectApi){const id=event.target.dataset.selectApi;event.target.checked?state.selected.add(id):state.selected.delete(id);renderSelection(`[data-select-api="${id}"]`);}
    if(id==='select-page'){root.querySelectorAll('[data-select-api]').forEach(x=>{event.target.checked?state.selected.add(x.dataset.selectApi):state.selected.delete(x.dataset.selectApi);});renderSelection('#select-page');}
    if(event.target.matches('[data-param-default-enabled]')){const row=event.target.closest('[data-param]');row.querySelector('[data-param-default]').disabled=!event.target.checked;syncDraft();const hint=row.querySelector('[data-array-hint]');if(hint)hint.textContent=arrayHint(state.draft.parameters[Number(row.dataset.param)]);}
    if(event.target.matches('[data-param-type]')){syncDraft();$('#parameter-fields').innerHTML=parametersHtml();}
    if(id==='ep-method'){syncDraft();$('#ep-request-format').disabled=state.draft.method==='GET';$('#request-format-hint').textContent=state.draft.method==='GET'?'GET通过Query传参，不使用请求体。':'HTTP调用按此格式发送；SQL调试参数仍用JSON。';}
    if(id==='ep-request-format'){syncDraft();}
    if(id==='ep-source'){syncDraft();loadCatalog();}
    if(id==='ep-mode'||id==='ep-multiple'){syncDraft();if(state.draft.mode==='command'){state.draft.method='POST';state.draft.multiple_queries=false;}state.dirty=true;state.result=null;state.resultSet=0;renderEditor();$('#'+id)?.focus();}
    if(id==='import-file'){
      const file=event.target.files?.[0];if(!file)return;
      if(file.size>512000){notify('配置文件超过 512KB。',true);return;}
      file.text().then(text=>showImport(JSON.parse(text))).catch(error=>notify(error.message,true));
    }
  });
  root.addEventListener('keydown',event=>{
    const resultTab=event.target.closest('[data-act="result-set"]');
    if(resultTab&&['ArrowLeft','ArrowRight','Home','End'].includes(event.key)){event.preventDefault();const n=resultSelection(state.result).sets.length;const i=Number(resultTab.dataset.index);const next=event.key==='Home'?0:event.key==='End'?n-1:(i+(event.key==='ArrowRight'?1:-1)+n)%n;action('result-set',$(`#result-tab-${next}`));return;}

    if(event.target.id==='log-query'&&event.key==='Enter'){event.preventDefault();action('filter-logs');}
    if(event.target.id==='search-module'&&event.key==='Enter'){event.preventDefault();action('filter-modules');}
    if(event.target.id==='search-api'&&event.key==='Enter'){event.preventDefault();action('search');}
    if(event.target.id==='ep-sql'){
      if(event.key==='Tab'){event.preventDefault();const el=event.target;el.setRangeText('  ',el.selectionStart,el.selectionEnd,'end');el.dispatchEvent(new Event('input',{bubbles:true}));}
      if(event.key==='Enter'&&(event.ctrlKey||event.metaKey)){event.preventDefault();action('execute').catch(error=>notify(error.message,true));}
    }
  });
  root.addEventListener('scroll',event=>{if(event.target.id==='ep-sql')$('#line-numbers').scrollTop=event.target.scrollTop;},true);
  const controller={
    snapshot(){return {moduleFilter:state.moduleFilter,moduleSearch:$('#search-module')?.value??state.moduleSearch,search:$('#search-api')?.value??state.search,group:state.group,status:state.status,page:state.page,selected:[...state.selected],logFilters:{...state.logFilters},logPage:state.logPage,scroll:host.scrollTop};},
    closeTopDialog(){const d=[...root.querySelectorAll('dialog[open]')].filter(x=>!x.inert).at(-1);if(!d)return false;if(d.dispatchEvent(new Event('cancel',{cancelable:true})))d.close();return true;},
    canLeave(){if(state.busy||root.querySelector('dialog[aria-busy="true"]')){notify('操作正在执行，请等待结果后再切换。',true);return false;}return !(state.dirty||root.querySelector('dialog[data-dirty="true"]'))||window.confirm('网关有未保存的修改，确定离开并丢弃吗？');},
    needsProtection(){return state.dirty||state.busy||Boolean(root.querySelector('dialog[data-dirty="true"],dialog[aria-busy="true"]'));},
    dispose(){state.disposed=true;destroyEditor();resetCatalog();abort.abort();root.querySelectorAll('dialog').forEach(d=>d.close());host.remove();},
  };
  // Return disposal immediately, even while the initial network request is pending.
  controller.ready=(async()=>{try{const status=await call('/status');if(!status.enabled)throw new Error('网关总开关尚未启用。');await refresh();if(state.disposed)return;if(editor){const item=state.data.endpoints.find(x=>x.id===editor);if(editor!=='new'&&!item)throw new Error('接口不存在或已被删除，可返回接口管理重新选择。');openEditor(item);}else host.scrollTop=view?.scroll||0;}catch(error){if(!state.disposed)failure(error);}})();
  return controller;
}
