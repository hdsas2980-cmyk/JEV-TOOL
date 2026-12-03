import {openCollectionBackupPlan} from './collection/backup-plan-editor.js';
import {openCollectionReceipts} from './collection/receipt-editor.js';
import {openTargetBackup} from './collection/backup-editor.js';
import {openRetiredCollectionCleanup} from './collection/retirement-editor.js';
import {applyActionIcons} from './ui.js';
import {openPrincipalAudit,archivePrincipalAudit} from './collection/principal-audit.js';
import {actionAllowed,allowedModules,allowedRoute,applyCollectionPermissions,editorData} from './collection/permissions.js';
import {openPrincipalEditor,archivePrincipal} from './collection/principal-editor.js';
import {openCredentialManagement,openCredentialAudit} from './collection/credential-editor.js';
import {openDatabaseResource,openDatabaseDraft,openDatabaseProgress} from './collection/database-editor.js';
import {renderCollection} from './collection/model.js';
import {openCollectionArchives, openLegacyCollectionHandover, previewCollectionSchema, openLegacyCollectionImport, openCollectionDraft, archiveCollectionDraft, openCollectionResource, deleteCollectionResource, previewTargetDDL, publishCollectionTask, runCollectionTask, cancelCollectionRun, scheduleCollectionTask} from './collection/editor.js';
import './collection/styles.css';
import {connectionUsageText} from './connection-model.js';
import { modules, createNavigation, parseRoute, routeHash, routeLabel } from './navigation.js';
import { openCommandRecovery } from './command-recovery.js';
import { publicationLabel, publicationPayload } from './task-publication.js';
import {renderDashboard} from './dashboard.js';
import './dashboard.css';
import {apiDocs, apiEntries, apiAudience, authDescription} from './api-docs.js';
import {openApiReference} from './api-reference-dialog.js';
import {showAuthenticationGate} from './auth-dialog.js';
import { api, ApiError, login, logout, request, clearAuthentication } from './api.js';
import { openTaskEditor, openNewTaskEditor, taskEditorNeedsProtection } from './task-editor.js';
import { openConnectionEditor } from './connection-editor.js';
import { icon, makeDialogWindow, toggleDialogMaximized } from './ui.js';
import { confirmAction, notify } from './component-library.js';
import { executionSourceSummary, executionTargetSummary } from './execution-summary.js';



const state = {
  ...parseRoute(location.hash),
  dashboardHours: 24,
  dashboardStale: false,
  session: { authenticated: false },
  service: null,
  loading: false,
  data: null,
  error: null,
  ocrResult: null,
  loadSequence: 0,
  apiExample: null,
  settingsOpenGroup: 'system',
  integrationLogTask: '',
  executionTask: '',
  executionTaskVersion: null,
  executionQuery: null
};

let gatewayView = null;
let gatewayMountSequence = 0;
const $ = (selector, root = document) => root.querySelector(selector);
const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (char) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const showValue = (value, fallback = '未配置') => value === undefined || value === null || value === '' ? fallback : escapeHtml(value);
const statusLabel = (value) => value === true || value === 'enabled' ? '启用' : value === false || value === 'disabled' ? '停用' : showValue(value, '未知');
const integrationTypeLabels = {supplier:'供应商',material_group:'存货组',material:'存货档案',purchase_order:'采购订单',purchase_in_stock:'采购入库',purchase_return:'采购退货',other_out_stock:'生产领料（其他出）',production_return:'生产退料（其他入）',sales_order:'销售订单',production_in_stock:'生产入库',sales_out_stock:'销售出库',warehouse:'仓库',unit_group:'计量组',unit:'单位'};


$('#login-form').addEventListener('submit', submitLogin);

function setStatus(text, detail = '') {
  $('#status-text').textContent = text;
  $('#status-detail').textContent = detail;
}
function toast(message, tone = 'info') {
  notify(message, tone);
}
let pageDirty = false, pageSaving = false;
const navigation = createNavigation({window, capture: capturePageView, canLeave: canLeavePage, consumeOverlay: closeTopLayer, onChange: applyRoute});
function closeTopLayer() {
  const confirmation = [...document.querySelectorAll('.el-message-box__wrapper')].find(node => node.getClientRects().length);
  if (confirmation) { confirmation.querySelector('.el-message-box__btns button')?.click(); return true; }
  const dialog = [...document.querySelectorAll('dialog[open]')].filter(node => !node.inert).at(-1);
  if (dialog) { if (dialog.dispatchEvent(new Event('cancel', {cancelable: true}))) dialog.close(); return true; }
  return gatewayView?.closeTopDialog() || false;
}
function setPageSaving(form,value) {
  pageSaving=value;
  form.setAttribute('aria-busy',String(value));
  form.querySelectorAll('input,select,textarea,button').forEach(node=>{
    if(value&&!node.disabled){node.dataset.pageSaveOwned='true';node.disabled=true;}
    if(!value&&node.dataset.pageSaveOwned){node.disabled=false;delete node.dataset.pageSaveOwned;}
  });
}
function canLeavePage() {
  if (pageSaving) { toast('正在保存，请等待结果后再离开。', 'warning'); return false; }
  if (gatewayView && !gatewayView.canLeave()) return false;
  return !pageDirty || window.confirm('当前页面有未保存的修改，确定离开并丢弃吗？');
}
function capturePageView() {
  return {scroll: [...document.querySelectorAll('#content-area, #content-area .page, #content-area .table-wrap')].map(node => [node.scrollLeft, node.scrollTop]), gateway: gatewayView?.snapshot()};
}
function restorePageView() {
  const key = routeHash(navigation.route), view = navigation.view;
  requestAnimationFrame(() => {
    if (key !== routeHash(navigation.route)) return;
    document.querySelectorAll('#content-area, #content-area .page, #content-area .table-wrap').forEach((node, index) => {
      const [left, top] = view.scroll?.[index] || [0, 0]; node.scrollTo(left, top);
    });
  });
}
function applyRoute(route) {
  const permitted=allowedRoute(state.session,route);
  if(routeHash(permitted)!==routeHash(route)){navigation.navigate(permitted,{replace:true});return;}
  state.module = route.module; state.context = route.context;
  state.executionTask = route.module === 'execution' ? route.task || '' : state.executionTask;
  state.executionTaskVersion = route.module === 'execution' ? route.version || null : state.executionTaskVersion;
  state.integrationLogTask = route.module === 'integration' ? route.task || '' : state.integrationLogTask;
  state.executionQuery = null; state.data = null; pageDirty = false;
  renderSidebar();
  loadModule();
}
function reloadCurrentPage() {
  const key = routeHash(navigation.route);
  return () => { if (key === routeHash(navigation.route)) loadModule(); };
}
function renderNavigation() {
  const node = $('#page-navigation'), route = navigation.route;
  node.hidden = route.module === 'home'||state.session.role==='collection'&&route.context==='tasks';
  const label = routeLabel(allowedRoute(state.session,navigation.parent));
  node.innerHTML = `<button type="button" class="page-back" data-navigation-back>${icon('back',16)}<span>返回${escapeHtml(label)}</span></button><span class="navigation-divider" aria-hidden="true">/</span><span>${escapeHtml(modules[route.module].title)}</span><span aria-hidden="true">›</span><strong>${escapeHtml(routeLabel(route))}</strong>${route.task ? `<code title="${escapeHtml(route.task)}">${escapeHtml(route.task)}</code>` : ''}`;
}

function navButton(module, key, label) {
  const active = state.module === module && state.context === key;
  return `<button type="button" role="menuitem" class="header-submenu-item ${active ? 'active' : ''}" data-module="${escapeHtml(module)}" data-context="${escapeHtml(key)}" ${active ? 'aria-current="page"' : ''}>${escapeHtml(label)}</button>`;
}
function renderSidebar() {
  renderNavigation();
  const brand=$('.brand');if(brand){brand.dataset.module=state.session.role==='collection'?'collection':'home';brand.href=state.session.role==='collection'?'#collection/tasks':'#home';brand.setAttribute('aria-label',state.session.role==='collection'?'JEV采集服务':'JEV工作台首页');}
  const groups = allowedModules(state.session,modules).map(([key, definition]) => {
    const icons = {home:'⌂', system:'⚙', ocr:'▧', collection:'⇣', integration:'⇄', execution:'▶', gateway:'◇'};
    if (key === 'home') return `<section class="header-menu ${state.module === key ? 'active' : ''}"><button type="button" class="header-menu-trigger" data-module="home" data-context="overview" ${state.module === key ? 'aria-current="page"' : ''}><span class="header-menu-icon" aria-hidden="true">⌂</span><span>首页</span></button></section>`;
    const children = definition.nav.filter(([context])=>state.session.role!=='collection'||context!=='principals').map(([context, label]) => navButton(key, context, label)).join('');
    return `<section class="header-menu ${state.module === key ? 'active' : ''}"><button type="button" class="header-menu-trigger" data-module="${escapeHtml(key)}" aria-haspopup="menu" ${definition.disabled ? 'disabled' : ''}><span class="header-menu-icon" aria-hidden="true">${icons[key] || '•'}</span><span>${escapeHtml(definition.title)}</span>${definition.disabled ? '<small>规划中</small>' : ''}<span class="header-menu-chevron" aria-hidden="true">⌄</span></button><div class="header-submenu" role="menu" aria-label="${escapeHtml(definition.title)}">${children}</div></section>`;
  }).join('');
  const node = $('#sidebar-nav');
  if (node) node.innerHTML = groups;
  const definition = modules[state.module];
  const contextTitle = definition.nav.find(([key]) => key === state.context)?.[1] || definition.nav[0][1];
  const moduleTitle = $('#header-module-title');
  const contextTitleNode = $('#header-context-title');
  if (moduleTitle) moduleTitle.textContent = definition.title;
  if (contextTitleNode) contextTitleNode.textContent = contextTitle;
  const session = $('#session-controls');
  if (session) session.innerHTML = state.session.authenticated
    ? '<span class="session-label"><i class="status-dot status-dot-success"></i>'+escapeHtml(state.session.role==='collection'?state.session.username:'管理员已登录')+'</span><button type="button" class="header-button" data-action="logout">退出</button>'
    : `<button type="button" class="header-button header-button-primary" data-action="login">登录管理面</button>`;
}
function compactPageHeading(title, subtitle = '') {
  return `<header class="page-heading"><div class="page-title-line"><h1>${escapeHtml(title)}</h1>${subtitle ? `<span class="page-subtitle">${escapeHtml(subtitle)}</span>` : ''}</div></header>`;
}
function renderLoading(title = '正在读取服务') {
  return `<section class="page">${compactPageHeading(title)}<div class="state-panel"><div class="spinner"></div><h2>正在加载</h2></div></section>`;
}
function renderError(error) {
  if (state.module === 'gateway' && error?.status !== 401) return `<section class="page"><div class="gateway-load-failure"><span class="eyebrow">JEV · GATEWAY</span><h2>网关页面暂不可用</h2><p>网关独立资源未能加载。其他工具仍可使用，请直接切换顶部菜单。</p><p>请重新读取；若更新版本后仍失败，刷新整个工作台后重试。</p><button class="button primary" data-action="refresh">重新读取</button></div></section>`;
  const auth = error?.code === 'auth_required' || error?.status === 401;
  return `<section class="page">${compactPageHeading(modules[state.module].title, modules[state.module].kicker)}<div class="state-panel state-error"><div class="state-glyph">!</div><h2>${auth ? '需要登录管理面' : '服务暂时不可用'}</h2><p>${auth ? '请使用本机管理员登录后读取业务数据。' : escapeHtml(error?.message || '未收到有效服务响应。')}</p><button class="button primary" data-action="${auth ? 'login' : 'refresh'}">${auth ? '登录' : '重新读取'}</button></div></section>`;
}
function renderEmpty(title, detail) {
  return `<div class="state-panel"><div class="state-glyph">○</div><h2>${escapeHtml(title)}</h2><p>${escapeHtml(detail)}</p></div>`;
}
function pageFrame(title, subtitle, body, actions = '', pageClass = '') {
  return `<section class="page ${escapeHtml(pageClass)}"><header class="page-heading"><div class="page-title-line"><h1>${escapeHtml(title)}</h1>${subtitle ? `<span class="page-subtitle">${escapeHtml(subtitle)}</span>` : ''}</div><div class="page-actions">${actions}</div></header>${body}</section>`;
}
function openApiExampleModal(module,index){
  const selected = apiDocs[module]?.entries?.[index];
  if (selected) openApiReference(selected, {toast, makeDialogWindow});
}
function apiTable(module, entries, title, subtitle) {
  if (!entries.length) return '';
  const rows = entries.map(({entry, index}) => '<tr><td><strong>'+escapeHtml(entry.name)+'</strong><small>'+escapeHtml(entry.summary)+'</small></td><td><span class="api-method api-method-'+entry.method.toLowerCase()+'">'+escapeHtml(entry.method)+'</span><code>'+escapeHtml(entry.path)+'</code></td><td>'+escapeHtml(authDescription(entry))+'</td><td><button type="button" class="table-action" data-action="api-example" data-api-module="'+escapeHtml(module)+'" data-api-index="'+index+'">查看</button></td></tr>').join('');
  return '<article class="panel api-table-panel"><div class="panel-heading"><h2>'+escapeHtml(title)+'</h2><span class="tag tag-muted">'+escapeHtml(subtitle)+'</span></div><div class="table-wrap"><table class="data-table api-table"><thead><tr><th>接口 / 用途</th><th>方法 / 路径</th><th>鉴权</th><th>操作</th></tr></thead><tbody>'+rows+'</tbody></table></div></article>';
}
function renderApiDocs(module, extraContent = '') {
  const doc = apiDocs[module];
  if (!doc) return renderEmpty('暂无接口说明', '当前模块没有可展示的接口目录。');
  const entries = apiEntries(doc);
  const external = entries.filter(({entry}) => apiAudience(module, entry) === 'external');
  const management = entries.filter(({entry}) => apiAudience(module, entry) === 'management');
  const boundary=['integration','ocr','system'].includes(module);
  const managementTable=apiTable(module, management, '工作台内部管理接口', '管理员会话 Cookie · 不在外部调用顺序内');
  const grouped=boundary
    ? apiTable(module, external, '外部调用接口', '按调用顺序 · 固定 URL · 无需管理员登录') + (management.length?'<details class="api-management-reference"><summary>工作台内部管理接口（点击查看）</summary><p class="notice">下表仅用于维护人员排查工作台；不是换取 Token 后的下一步，不接受服务 Token，不应搬入外部事件链。修改配置需管理员会话及 CSRF。</p>'+managementTable+'</details>':'')
    : apiTable(module, entries, '接口目录（管理员会话）', '本模块冻结 · 当前目录不作为外部事件链接口');
  return pageFrame('API接口', doc.intro, '<div class="api-doc-layout"><article class="panel api-overview"><div class="panel-heading"><h2>调用流程</h2><span class="tag tag-muted">接口目录</span></div><p class="panel-copy">' + escapeHtml(doc.flow) + '</p><div class="api-auth-note"><strong>鉴权与数据边界</strong><span>' + escapeHtml(doc.auth) + '</span></div></article>' + grouped + extraContent + '</div>', '', 'api-doc-page');
}

function renderSettings() {
  if (!state.session.authenticated) return renderError(new ApiError('', {status: 401, code: 'auth_required'}));
  const data = state.data || {}; const items = Array.isArray(data.items) ? data.items : [];
  if (!items.length) return pageFrame('运行参数', '', renderEmpty('暂无可维护参数', '未读取到参数配置。'));
  const groupMeta = data.groups || [];
  const itemHtml = (item) => {
    const value = item.kind === 'secret' ? '' : (item.value ?? item.effective_value ?? '');
    const input = item.kind === 'boolean'
      ? '<select data-setting-key="' + escapeHtml(item.key) + '" aria-label="' + escapeHtml(item.label || item.key) + '"' + (item.read_only ? ' disabled' : '') + '><option value="true" ' + (String(value) === 'true' ? 'selected' : '') + '>启用</option><option value="false" ' + (String(value) === 'false' ? 'selected' : '') + '>停用</option></select>'
      : '<input data-setting-key="' + escapeHtml(item.key) + '" aria-label="' + escapeHtml(item.label || item.key) + '" type="' + (item.kind === 'secret' ? 'password' : ['integer', 'number'].includes(item.kind) ? 'number' : 'text') + '" value="' + escapeHtml(value) + '"' + (item.read_only ? ' readonly title="'+escapeHtml(item.owner_label || '受管安装绑定的地址和端口')+'"' : '') + (item.kind === 'secret' ? ' placeholder="留空保持原值"' : '') + (item.kind === 'number' ? ' step="any"' : '') + (item.minimum !== undefined ? ' min="' + item.minimum + '"' : '') + (item.maximum !== undefined ? ' max="' + item.maximum + '"' : '') + '>';
    const flags = [(item.reentry_required ? '凭据不可用，请重新输入' : item.configured ? '已配置' : '未配置'), (item.read_only ? (item.owner_label || '安装绑定') : item.restart_required ? '重启生效' : '')].filter(Boolean);
    return '<label class="setting-row"><span class="setting-identity"><span class="setting-title"><strong>' + escapeHtml(item.label || item.key) + '</strong><code>' + escapeHtml(item.key) + '</code></span><span class="setting-flags">' + flags.map((flag) => '<small>' + escapeHtml(flag) + '</small>').join('') + '</span></span>' + input + '</label>';
  };
  const groups = groupMeta.map(({key, label}) => [key, label, '', items.filter((item) => item.group === key)]).filter(([, , , rows]) => rows.length);
  const cards = groups.map(([key, label, description, rows]) => '<details class="settings-group-card" data-settings-group="' + escapeHtml(key) + '"' + (state.settingsOpenGroup === key ? ' open' : '') + '><summary class="settings-group-head"><span class="settings-group-copy"><h2>' + escapeHtml(label) + '</h2><small>' + escapeHtml(description) + '</small></span><span class="settings-group-meta"><span>' + rows.length + ' 项</span><i class="settings-group-chevron" aria-hidden="true"></i></span></summary><div class="settings-group-body">' + rows.map(itemHtml).join('') + '</div></details>').join('');
  const revision = data.revision ? String(data.revision).slice(0, 12) : '—';
  return pageFrame('模块参数', '保存在业务数据库 · 修改后重启服务生效', '<form id="system-settings-form" class="settings-form"><div class="settings-meta"><span>配置版本 <code>' + escapeHtml(revision) + '</code></span><span>主机、登录及 API Key 请在本机 JEV 控制台设置</span></div><div class="settings-card-grid">' + cards + '</div><div class="settings-actions"><button class="button primary" type="submit">保存参数</button><span class="muted">密钥留空表示不修改</span></div></form>');
}
function renderSystem() {
  if (state.context === 'settings') return renderSettings();
  if (state.context === 'security') return pageFrame('管理安全', '管理员会话与服务凭据', `<div class="settings-grid security-grid"><article class="panel"><div class="panel-heading"><h2>浏览器管理员登录</h2><span class="tag ${state.session.authenticated ? 'tag-success' : 'tag-muted'}">${state.session.authenticated ? '已登录' : '未登录'}</span></div><dl class="detail-list"><div><dt>入口</dt><dd><code>POST /v1/auth/login</code></dd></div><div><dt>凭据</dt><dd>用户名和密码</dd></div><div><dt>会话</dt><dd>JWT · HttpOnly会话恢复</dd></div></dl><div class="panel-actions"><button class="button ${state.session.authenticated ? 'secondary' : 'primary'}" data-action="${state.session.authenticated ? 'logout' : 'login'}">${state.session.authenticated ? '退出登录' : '登录管理面'}</button></div></article><article class="panel"><div class="panel-heading"><h2>模块调用鉴权</h2><span class="tag tag-muted">Bearer JWT</span></div><dl class="detail-list"><div><dt>换取入口</dt><dd><code>POST /v1/auth/login</code></dd></div><div><dt>登录凭据</dt><dd>用户名和密码</dd></div><div><dt>调用令牌</dt><dd>JWT</dd></div></dl><p class="panel-copy security-note">所有部署模式均需登录。密码仅在本机控制台重置；重置后旧令牌立即失效。</p></article></div>`);
  return renderApiDocs('system');
}
function renderLogTable(data, module) {
  let items = Array.isArray(data?.items) ? data.items : [];
  if (module === 'integration' && state.integrationLogTask) {
    items = items.filter((item) => item.config_id === state.integrationLogTask
      || item.task_id === state.integrationLogTask
      || item.source_system === `nx-task:${state.integrationLogTask}`);
  }
  if (!items.length) return renderEmpty('暂无日志', '暂无日志记录。');
  const rows = items.map((item) => {
    const timestamp = item.timestamp || item.updated_at || item.finished_at || item.created_at || item.started_at;
    const action = item.action || item.kind || item.kind_label || '服务事件';
    const objectId = item.object_id || item.job_id || item.run_id || item.source_document_no || item.source_document_id || '—';
    const baseDetail = item.detail || item.error_code || (item.result ? JSON.stringify(item.result) : '');
    const timing = item.performance;
    const timingDetail = Number.isFinite(timing?.total?.ms)
      ? `总耗时 ${timing.total.ms.toFixed(1)} ms · 排队 ${['record_lock_wait', 'capacity_wait', 'configuration_wait'].reduce((sum, key) => sum + (timing[key]?.ms || 0), 0).toFixed(1)} ms · 目标投递 ${(timing.target_dispatch?.ms || 0).toFixed(1)} ms`
      : '';
    const detail = [baseDetail, timingDetail].filter(Boolean).join('；');
    const status = item.status || item.kingdee_submit_status || item.kingdee_save_status || '记录';
    return `<tr><td class="log-time"><code>${showValue(timestamp, '未记录')}</code></td><td><strong>${escapeHtml(action)}</strong></td><td><span class="state-pill">${escapeHtml(status)}</span></td><td><code>${showValue(objectId, '—')}</code></td><td>${showValue(detail, '—')}</td></tr>`;
  }).join('');
  return `<div class="table-wrap log-table-wrap"><table class="data-table log-table"><thead><tr><th>时间</th><th>动作</th><th>状态</th><th>关联对象</th><th>说明</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
function renderUnavailable(title, detail) {
  return `<article class="panel capability-panel"><div class="capability-icon">—</div><div><h2>${escapeHtml(title)}</h2><p>${escapeHtml(detail)}</p><span class="tag tag-muted">等待真实接口契约</span></div></article>`;
}
function renderOcrResult() {
  const result = state.ocrResult;
  if (!result) return renderEmpty('尚未执行识别', '选择本地影像后提交，结果只在当前页面展示，不持久化图片或识别结果。');
  const fields = result.fields || {};
  return '<article class="panel ocr-result"><div class="panel-heading"><h2>最近一次真实响应</h2><span class="state-pill">' + showValue(result.status, '未知') + '</span></div><div class="ocr-summary"><span>request_id <code>' + showValue(result.request_id, '无') + '</code></span><span>侧面 <b>' + showValue(result.side, '未识别') + '</b></span><span>需复核 <b>' + (result.review_required ? '是' : '否') + '</b></span><span>敏感字段揭示 <b>' + (result.sensitive_data_revealed ? '是' : '否') + '</b></span></div><div class="table-wrap"><table class="data-table"><thead><tr><th>字段</th><th>值</th><th>置信度</th><th>校验</th><th>警告</th></tr></thead><tbody>' + Object.entries(fields).map(([key, item]) => '<tr><td><code>' + escapeHtml(key) + '</code></td><td>' + showValue(item?.value, '未识别') + '</td><td>' + showValue(item?.confidence, '未返回') + '</td><td>' + (item?.valid === true ? '通过' : item?.valid === false ? '不通过' : '未校验') + '</td><td>' + escapeHtml(Array.isArray(item?.warnings) ? item.warnings.join('；') : item?.warnings || '') + '</td></tr>').join('') + '</tbody></table></div><div class="editor-callout"><strong>完成状态</strong><span>' + (result.completion?.complete ? '完整' : '未完整') + ' · ' + escapeHtml((result.completion?.missing_fields || []).join('、')) + '</span></div></article>';
}
function renderOcrUpload(data) {
  const templates = Array.isArray(data?.items) ? data.items : [];
  const options = templates.map((item) => `<option value="${escapeHtml(item.id)}">${escapeHtml(item.name || item.id)}（${escapeHtml(item.kind === 'card' ? '银行卡卡号' : '身份证')}）</option>`).join('');
  return `<article class="panel ocr-upload"><div class="panel-heading"><h2>模板识别接口测试</h2><span class="tag tag-muted">不持久化</span></div><p class="panel-copy">先选择固定模板，再按既有 OCR 参数上传影像。template_id 只用于选择识别模板，返回保持既有识别结果对象和字段。</p><form id="ocr-form" class="compact-form"><label class="editor-field"><span>识别模板 *</span><select id="ocr-template-id" required>${options || '<option value="">暂无模板</option>'}</select></label><label class="editor-field"><span>影像文件 *</span><input id="ocr-file" type="file" accept="image/png,image/jpeg,image/webp" required></label><label class="editor-field"><span>请求侧面</span><select id="ocr-side"><option value="auto">自动</option><option value="front">正面</option><option value="back">背面</option></select></label><label class="check-field"><input id="ocr-reveal" type="checkbox"><span>允许揭示敏感字段</span></label><button class="button primary" type="submit" ${templates.length ? '' : 'disabled'}>${state.ocrUploading ? '识别中…' : '开始识别'}</button></form><p class="muted">调用顺序：服务状态 → 模板列表 → template_id 识别。模板样本校正在“模板列表”完成。</p></article>${renderOcrResult()}`;
}
function renderOcrTemplateList(data) {
  const items = Array.isArray(data?.items) ? data.items : [];
  const kindLabel = {identity:'证件识别', card:'卡片识别', custom:'自定义对象'};
  const rows = items.map((item) => `<tr><td><strong>${showValue(item.name, '未命名模板')}</strong><code>${showValue(item.id, '无 ID')}</code></td><td>${escapeHtml(kindLabel[item.kind] || item.kind || '自定义对象')}</td><td>v${showValue(item.version, '1')}</td><td>${showValue(item.sample_count, '0')} <small>${item.sample_summary ? `成功 ${item.sample_summary.succeeded || 0} / 失败 ${item.sample_summary.failed || 0}` : ''}</small></td><td>${showValue(item.status, 'draft')}</td><td>${escapeHtml(item.parameter_notes?.purpose || '字段定位、清洗和校验规则')}<br><small>初始参数已锁定，样本自动校准，可重置</small></td><td><button type="button" class="table-action" data-action="ocr-template-edit" data-template-id="${escapeHtml(item.id)}">详情</button></td></tr>`).join('');
  return `<article class="panel"><div class="panel-heading"><h2>模板列表</h2><span class="tag tag-success">身份证 / 银行卡</span></div><p class="panel-copy">样本用于校准识别区域，原图不保存。</p>${rows ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>模板</th><th>范围</th><th>版本</th><th>样本</th><th>状态</th><th>参数说明</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table></div>` : renderEmpty('暂无OCR模板','请刷新模板目录。')}</article>`;
}
function openOcrTemplateEditor(item, onSaved) {
  if (!item) { toast('模板由系统按原有识别逻辑预置；不支持从空白样本创建。', 'error'); return; }
  const dialog = document.createElement('dialog');
  dialog.className = 'ocr-template-dialog';
  makeDialogWindow(dialog);
  const kindLabel = item.kind === 'card' ? '卡片识别 / 银行卡卡号' : item.kind === 'identity' ? '证件识别 / 身份证' : item.kind;
  const parameters = item.parameters || {};
  const last = item.last_sample_summary || {};
  const summary = item.sample_summary || {};
  dialog.innerHTML = `<form method="dialog" class="ocr-template-shell"><header class="editor-head"><h2>模板详情</h2><div class="editor-window-actions"><button type="button" class="icon-close" data-maximize aria-label="最大化或还原" title="最大化 / 还原">${icon('expand')}</button><button type="button" class="icon-close" data-close title="关闭">${icon('close')}</button></div></header><div class="ocr-template-content"><div class="ocr-template-form"><label class="editor-field"><span>模板名称</span><input value="${escapeHtml(item.name || '识别模板')}" readonly></label><label class="editor-field"><span>模板 ID</span><input value="${escapeHtml(item.id || '')}" readonly></label><label class="editor-field"><span>模板范围</span><input value="${escapeHtml(kindLabel)}" readonly></label><label class="editor-field"><span>基础模型</span><input value="${escapeHtml(item.model || 'RapidOCR / ONNX Runtime')}" readonly></label><label class="editor-field"><span>追加实际样本</span><input name="samples" type="file" accept="image/png,image/jpeg,image/webp" multiple required><small class="field-help">上传实际使用中的不同样本后自动校准位置捕捉和参数画像；不会创建新模板、不保存原图，也不把未确认结果当训练标签。</small></label><div class="editor-callout"><strong>样本累计</strong><span>已处理 ${escapeHtml(summary.processed || 0)} 个；成功 ${escapeHtml(summary.succeeded || 0)}；失败 ${escapeHtml(summary.failed || 0)}；当前版本 v${escapeHtml(item.version || 1)}。</span></div><div class="editor-callout"><strong>最新校准结果</strong><span>本批处理 ${escapeHtml(last.processed || 0)} 个，位置覆盖率 ${escapeHtml(last.calibration?.position_coverage ?? 0)}；模型训练：${last.calibration?.model_training ? '已执行' : '未执行（仅参数画像）'}。</span></div><label class="editor-field"><span>当前参数（只读）</span><pre class="job-result">${escapeHtml(JSON.stringify(parameters, null, 2))}</pre><small class="field-help">初始置信度阈值固定为 90%；样本只产生可回滚的校准画像。需要恢复时点击“恢复初始参数”。</small></label></div></div><footer class="editor-foot"><span class="editor-feedback">原始识别接口保持不变 · 模板 ID 只用于选择能力</span><div class="editor-actions"><button type="button" class="button secondary" data-close>取消</button><button type="button" class="button secondary" data-reset>恢复初始参数</button><button type="submit" class="button primary">上传样本并自动校准</button></div></footer></form>`;
  let saving=false;
  const finish=()=>{dialog.close();dialog.remove();};
  const close=async()=>{if(saving){toast('正在提交模板变更，请等待结果后再关闭。','warning');return;}if(dialog.querySelector('[name=samples]').files.length&&!await confirmAction({title:'取消样本选择',message:'离开后不再保留当前选择的样本文件。',confirmText:'离开',cancelText:'继续编辑'}))return;finish();};
  const setBusy=value=>{saving=value;dialog.setAttribute('aria-busy',String(value));dialog.querySelectorAll('button,input').forEach(node=>node.disabled=value);};
  dialog.querySelector('[name=samples]').addEventListener('change',event=>{dialog.dataset.dirty=String(event.target.files.length>0);});
  dialog.querySelectorAll('[data-close]').forEach((node) => node.addEventListener('click', close));
  dialog.querySelector('[data-maximize]')?.addEventListener('click', () => toggleDialogMaximized(dialog));
  dialog.addEventListener('cancel', (event) => { event.preventDefault(); close(); });
  dialog.querySelector('[data-reset]')?.addEventListener('click', async () => { if(saving||!await confirmAction({title:'恢复初始参数',message:'恢复此模板的初始参数？原有样本校准参数将被替换。',confirmText:'恢复初始参数'}))return;setBusy(true);try { const saved = await api.ocr.resetTemplateParameters(item.id); onSaved?.(saved); finish(); toast('模板已恢复初始参数。','success'); } catch (error) { toast(error.message, 'error'); } finally{setBusy(false);} });
  dialog.querySelector('form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const files = [...event.currentTarget.elements.samples.files];
    if (!files.length) { toast('请先选择至少一个实际样本。', 'error'); return; }
    if(saving)return;setBusy(true);
    try { const saved = await api.ocr.testTemplateSamples(item.id, files); onSaved?.(saved); finish(); }
    catch (error) { toast(error.message, 'error'); }finally{setBusy(false);}
  });
  document.body.append(dialog); dialog.showModal();
}
function renderOcr() {
  if (!state.session.authenticated) return renderError(new ApiError('', {status: 401, code: 'auth_required'}));
  const data = state.data || {};
  if (state.context === 'templates') return pageFrame('模板列表', '证件、卡片和自定义对象统一使用模板元数据管理', renderOcrTemplateList(data));
  if (state.context === 'logs') return pageFrame('日志', '分开查看接口调用日志和模板创建/调整日志', '<div class="settings-grid"><article class="panel"><div class="panel-heading"><h2>接口调用日志</h2></div>' + renderLogTable(data?.calls || data, 'ocr') + '</article><article class="panel"><div class="panel-heading"><h2>模板日志</h2></div>' + renderLogTable(data?.templates || {}, 'ocr-template') + '</article></div>', '<button type="button" class="button secondary" data-action="refresh">刷新</button>');
  return renderApiDocs('ocr', renderOcrUpload(data));
}
function renderAttendanceTable(items, kind) {
  if (!Array.isArray(items) || !items.length) return renderEmpty(kind === 'people' ? '暂无人员缓存' : '暂无考勤记录', '服务没有返回真实缓存数据。');
  const keys = Object.keys(items[0] || {}).slice(0, kind === 'people' ? 6 : 8);
  return '<div class="table-wrap"><table class="data-table"><thead><tr>' + keys.map((key) => '<th>' + escapeHtml(key) + '</th>').join('') + '</tr></thead><tbody>' + items.map((item) => '<tr>' + keys.map((key) => '<td>' + showValue(item[key], '') + '</td>').join('') + '</tr>').join('') + '</tbody></table></div>';
}
function taskSource(task) {
  const sources = Array.isArray(task?.source_entities) ? task.source_entities : [];
  if (!sources.length) return '未配置来源';
  return sources.map((source) => source?.name || source?.entity || source?.table || '未命名来源').join('、');
}
function taskTarget(task) { const value = task?.target_type || task?.target?.type || ''; return integrationTypeLabels[value] ? `${integrationTypeLabels[value]} · ${value}` : (value || '未配置目标'); }
function taskActions(task) { return Array.isArray(task?.target_actions) ? task.target_actions.join(' → ') : (task?.target_actions || '未配置动作'); }
function renderTaskTable(items) {
  if (!items.length) return renderEmpty('暂无集成任务', '暂无任务配置。');
  return `<div class="table-wrap"><table class="data-table task-table"><colgroup><col class="task-col-identity"><col class="task-col-source"><col class="task-col-target"><col class="task-col-actions"><col class="task-col-status"><col class="task-col-version"><col class="task-col-operation"></colgroup><thead><tr><th>任务标识</th><th>来源实体</th><th>目标对象</th><th>动作链</th><th>状态</th><th>发布版本</th><th>操作</th></tr></thead><tbody>${items.map((task) => { const id=task.id||task.task_id||'', version=task.version??'', enabled=task.enabled===true||task.status==='enabled'; return `<tr><td class="task-identity"><span>${showValue(task.name || task.task_name || task.business_no, '未命名任务')}</span><code>${showValue(id, '无 ID')}</code></td><td class="task-source"><span>${escapeHtml(taskSource(task))}</span></td><td><code class="task-object">${escapeHtml(taskTarget(task))}</code></td><td><span class="task-action-chain">${escapeHtml(taskActions(task))}</span></td><td><span class="state-pill ${enabled?'state-enabled':'state-disabled'}">${statusLabel(task.enabled ?? task.status)}</span></td><td class="task-version">${escapeHtml(publicationLabel(task))}${task.has_unpublished_changes?'<small class="task-draft-marker">草稿待发布</small>':''}</td><td class="task-operation"><div class="task-operation-actions">${task.has_unpublished_changes?`<button type="button" class="table-action task-publish-action" data-task-action="publish" data-task-id="${escapeHtml(id)}" data-task-version="${escapeHtml(version)}" data-task-revision="${escapeHtml(task.revision)}">发布</button>`:''}<button type="button" class="icon-action" data-task-action="${enabled?'disable':'enable'}" ${task.published_version==null?'disabled':''} data-task-id="${escapeHtml(id)}" data-task-version="${escapeHtml(version)}" data-task-revision="${escapeHtml(task.revision)}" title="${enabled?'停用任务':'启用任务'}" aria-label="${enabled?'停用任务':'启用任务'}">${icon(enabled?'pause':'play',16)}</button><button type="button" class="icon-action" data-task-action="edit" data-task-id="${escapeHtml(id)}" title="编辑任务" aria-label="编辑任务">${icon('edit',16)}</button><button type="button" class="icon-action" data-task-action="logs" data-task-id="${escapeHtml(id)}" title="查看执行日志" aria-label="查看执行日志">${icon('list',16)}</button><button type="button" class="icon-action" data-task-action="copy" data-task-id="${escapeHtml(id)}" data-task-version="${escapeHtml(version)}" data-task-revision="${escapeHtml(task.revision)}" title="复制任务" aria-label="复制任务">${icon('copy',16)}</button><button type="button" class="icon-action danger-action" data-task-action="delete" data-task-id="${escapeHtml(id)}" data-task-version="${escapeHtml(version)}" data-task-revision="${escapeHtml(task.revision)}" title="删除任务" aria-label="删除任务">${icon('delete',16)}</button></div></td></tr>`; }).join('')}</tbody></table></div>`;
}
async function connectionAction(button) {
  const kind=button.dataset.connectionKind, id=button.dataset.connectionId, action=button.dataset.connectionAction;
  const reload=reloadCurrentPage();button.disabled=true;
  try {
    const item=await api.integration.connection(kind,id);
    if(action!=='delete'){openConnectionEditor(kind,item,reload,{readOnly:action==='view'});return;}
    const usage=await api.integration.connectionUsage(kind,id);
    if(!usage.can_delete){toast('不能删除仍被引用或有未闭合命令的连接。'+connectionUsageText(usage),'warning');return;}
    if(!await confirmAction({title:'删除'+(kind==='source'?'来源':'目标')+'连接',message:'确认删除“'+(item.name||id)+'”？仅删除连接配置，不删除任务历史、来源数据库或金蝶数据；保留恢复快照。',confirmText:'确认删除连接',tone:'warning'}))return;
    await api.integration.deleteConnection(kind,id,item.connection_revision);
    toast('连接已删除，历史与恢复快照已保留。','success');await reload();
  } catch(error){toast(error.message,'error');}
  finally{button.disabled=false;}
}

function renderSourceList(data, connectionKind = 'source') {
  const items = Array.isArray(data?.items) ? data.items : Array.isArray(data) ? data : [];
  if (!items.length) return renderEmpty(connectionKind === 'source' ? '暂无来源连接' : '暂无目标连接', '暂无连接配置。');
  return '<div class="table-wrap"><table class="data-table source-table"><thead><tr><th>连接名称</th><th>类型 / 系统</th><th>地址 / 数据库</th><th>凭据</th><th>操作</th></tr></thead><tbody>' + items.map((item) => { const kind = item.kind || item.type || item.system || (connectionKind === 'source' ? 'SQL Server' : '目标系统'); const address = connectionKind === 'source' ? [item.server || item.host, item.port, item.database].filter(value => value !== undefined && value !== null && value !== '').join(':').replace(/:(\d+):/, ':$1 / ') : (item.base_url || item.host || item.database); return '<tr><td><strong>' + showValue(item.name || item.id, '未命名连接') + '</strong><code>' + showValue(item.id, '无 ID') + '</code></td><td>' + showValue(kind, '未配置') + '</td><td>' + showValue(address, '未配置') + '</td><td>' + (item.password_saved ? '<span class="state-pill">已保存</span>' : '<span class="state-pill">未保存</span>') + '</td><td>' + ['view','edit','delete'].map(action => '<button type="button" class="table-action" data-connection-action="'+action+'" data-connection-kind="'+connectionKind+'" data-connection-id="'+escapeHtml(item.id || '')+'">'+({view:'查看',edit:'修改',delete:'删除'}[action])+'</button>').join('') + '</td></tr>'; }).join('') + '</tbody></table></div>';
}
function renderCatalog(data) {
  const types = Array.isArray(data?.types) ? data.types : [];
  const functions = Array.isArray(data?.functions) ? data.functions : [];
  const variables = Array.isArray(data?.variables) ? data.variables : [];
  if (!types.length && !functions.length && !variables.length) return renderEmpty('暂无集成目录', '服务没有返回目标类型、函数或变量目录。');
  return '<div class="catalog-grid"><article class="panel"><div class="panel-heading"><h2>目标类型</h2><span class="count-badge">' + types.length + '</span></div><div class="catalog-list">' + types.map((item) => '<div class="catalog-item"><strong>' + showValue(item.label || item.code, '未命名') + '</strong><code>' + showValue(item.code, '无 code') + '</code><span>' + (Array.isArray(item.fields) ? item.fields.length : 0) + ' 个字段 · ' + (Array.isArray(item.action_chains) ? item.action_chains.length : 0) + ' 条动作链</span></div>').join('') + '</div></article><article class="panel"><div class="panel-heading"><h2>表达式函数</h2><span class="count-badge">' + functions.length + '</span></div><div class="catalog-list">' + functions.map((item) => '<div class="catalog-item"><strong>' + showValue(item.label || item.name, '未命名函数') + '</strong><code>' + showValue(item.name || item.code, '无标识') + '</code></div>').join('') + '</div><div class="panel-heading catalog-subheading"><h2>共享变量</h2><span class="count-badge">' + variables.length + '</span></div><div class="catalog-list">' + variables.map((item) => '<div class="catalog-item"><strong>' + showValue(item.label || item.name, '未命名变量') + '</strong><code>' + showValue(item.name || item.code, '无标识') + '</code></div>').join('') + '</div></article></div>';
}
function executionTaskLabel(task) {
  return task?.name || task?.id || '未命名任务';
}
function renderExecutionTasks(data) {
  const items = Array.isArray(data?.items) ? data.items : [];
  if (!items.length) return renderEmpty('暂无可执行任务', '任务配置仍由原集成服务维护。');
  return '<div class="table-wrap"><table class="data-table execution-task-table"><thead><tr><th>任务 / 版本</th><th>状态</th><th>来源信息</th><th>目标信息 / 动作链</th><th>操作</th></tr></thead><tbody>' + items.map((task) => {
    const id = task.id || '';
    const enabled = task.enabled === true || task.status === 'enabled';
    return '<tr><td><strong>' + showValue(executionTaskLabel(task)) + '</strong><code>' + escapeHtml(id) + '</code><small>发布版本：' + showValue(task.version, '—') + '</small></td><td><span class="state-pill ' + (enabled ? 'state-enabled' : 'state-disabled') + '">' + statusLabel(task.status || enabled) + '</span></td><td>' + executionSourceSummary(task) + '</td><td>' + executionTargetSummary(task) + '</td><td><div class="task-operation-actions"><button type="button" class="icon-action" data-task-action="' + (enabled ? 'disable' : 'enable') + '" data-task-id="' + escapeHtml(id) + '" data-task-version="' + escapeHtml(task.version ?? '') + '" data-task-revision="' + escapeHtml(task.revision ?? '') + '" title="' + (enabled ? '停用任务' : '启用任务') + '">' + icon(enabled ? 'pause' : 'play', 16) + '</button><button type="button" class="table-action" data-execution-task="' + escapeHtml(id) + '" data-execution-version="' + escapeHtml(task.version ?? '') + '">查看记录</button></div></td></tr>';
  }).join('') + '</tbody></table></div>';
}
function renderExecutionRecords(data) {
  const taskId = state.executionTask;
  if (!taskId) return renderEmpty('请选择任务', '从“任务状态”进入某个任务后查看执行记录。');
  const items = Array.isArray(data?.items) ? data.items : [];
  const query = state.executionQuery;
  const queryPanel = query ? '<article class="panel execution-query-result"><div class="panel-heading"><h2>查询结果</h2><button type="button" class="button secondary" data-action="close-execution-query">返回执行记录</button><span class="tag ' + (query.found ? 'tag-success' : 'tag-muted') + '">' + (query.found ? '已找到' : '未找到') + '</span></div><pre class="code-block">' + escapeHtml(JSON.stringify(query.result || query, null, 2)) + '</pre></article>' : '';
  const table = !items.length ? renderEmpty('暂无执行记录', '该任务尚未产生可查询的JEV投递记录。') : '<div class="table-wrap"><table class="data-table"><thead><tr><th>来源记录</th><th>状态</th><th>目标单据</th><th>耗时 / 错误</th><th>操作</th></tr></thead><tbody>' + items.map((item) => {
    const timing = item.performance?.total?.ms ?? item.performance?.total_ms ?? '';
    const failure = item.error_code || item.error_message || '';
    return '<tr><td><code>' + showValue(item.source_record_id, '—') + '</code><small>' + showValue(item.source_document_no, '') + '</small></td><td><span class="state-pill">' + showValue(item.status, '未知') + '</span><small>' + showValue(item.kingdee_save_status, '') + ' / ' + showValue(item.kingdee_submit_status, '') + '</small></td><td><code>' + showValue(item.kingdee_fid || item.kingdee_bill_no, '—') + '</code></td><td>' + (timing !== '' ? escapeHtml(String(timing)) + ' ms' : '—') + '<small class="error-text">' + escapeHtml(failure) + '</small></td><td><button type="button" class="table-action" data-command-review="' + escapeHtml(item.command_id || '') + '">核查 / 解除</button><small class="recovery-row-state">' + (item.dedupe_retired ? '限制已解除' : '历史去重保护') + '</small></td></tr>';
  }).join('') + '</tbody></table></div>';
  return queryPanel + table;
}
function renderExecutionEvidence(data) {
  const taskId = state.executionTask;
  const items = Array.isArray(data?.items) ? data.items : [];
  const rows = items.length ? '<div class="table-wrap"><table class="data-table"><thead><tr><th>时间 / 版本</th><th>类型</th><th>结论</th><th>内容</th></tr></thead><tbody>' + items.map((item) => '<tr><td>' + showValue(item.created_at, '—') + '<small>v' + showValue(item.task_version, '—') + '</small></td><td>' + escapeHtml(item.kind || '—') + '</td><td><span class="state-pill">' + escapeHtml(item.status || '—') + '</span></td><td><strong>' + escapeHtml(item.title || '') + '</strong><small>' + escapeHtml(item.detail || '') + '</small></td></tr>').join('') + '</tbody></table></div>' : renderEmpty('暂无联调留痕', '每次业务确认、问题和解决结果都应追加记录。');
  const form = taskId ? '<form id="execution-evidence-form" class="panel form-grid"><input type="hidden" name="task_id" value="' + escapeHtml(taskId) + '"><input type="hidden" name="task_version" value="' + escapeHtml(state.executionTaskVersion ?? '') + '"><label>类型<select name="kind"><option value="test_result">测试结果</option><option value="business_confirmation">业务确认</option><option value="issue">问题</option><option value="resolution">解决结果</option><option value="visualization_gap">可视化缺口</option></select></label><label>状态<select name="status"><option value="open">待跟进</option><option value="verified">已验证</option><option value="blocked">阻塞</option><option value="superseded">已被后续记录替代</option></select></label><label>标题<input name="title" maxlength="200" required></label><label>详细说明<textarea name="detail" maxlength="4000" rows="4" required></textarea></label><button class="button primary" type="submit">追加联调留痕</button></form>' : renderEmpty('请选择任务', '先从“任务状态”选择任务，再记录联调结果。');
  return form + rows;
}
function renderExecution() {
  if (!state.session.authenticated) return renderError(new ApiError('', {status: 401, code: 'auth_required'}));
  if (state.context === 'tasks') return pageFrame('任务状态', '与集成服务共用任务；配置和接口在集成服务查看，复测结果在此留痕', renderExecutionTasks(state.data), '<button type="button" class="button secondary" data-action="refresh">刷新</button>');
  if (state.context === 'records') return pageFrame('执行记录', state.executionTask ? '任务：' + escapeHtml(state.executionTask) : '按任务查看状态、失败原因、耗时与目标查询结果', renderExecutionRecords(state.data), (state.executionTask ? '<button type="button" class="button secondary" data-module="execution" data-context="evidence">联调留痕</button>' : '') + '<button type="button" class="button secondary" data-action="refresh">刷新</button>');
  return pageFrame('联调留痕', state.executionTask ? '任务：' + escapeHtml(state.executionTask) : '将业务确认、问题和解决过程关联到任务配置版本', renderExecutionEvidence(state.data), '<button type="button" class="button secondary" data-action="refresh">刷新</button>');
}
function renderIntegration() {
  if (!state.session.authenticated) return renderError(new ApiError('', {status: 401, code: 'auth_required'}));
  const items = Array.isArray(state.data?.items) ? state.data.items : [];
  if (state.context === 'overview') return renderApiDocs('integration');
  if (state.context === 'sources') return pageFrame('来源链接', '来源连接、真实目录发现与只读凭据维护', renderSourceList(state.data, 'source'), '<button type="button" class="button secondary" data-action="refresh">刷新</button><button type="button" class="button primary" data-action="new-source-connection">新增来源连接</button>');
  if (state.context === 'targets') return pageFrame('目标链接', '目标账套、连接测试与凭据维护', renderSourceList(state.data, 'target'), '<button type="button" class="button secondary" data-action="refresh">刷新</button><button type="button" class="button primary" data-action="new-target-connection">新增目标连接</button>');
  if (state.context === 'logs') { const suffix = state.integrationLogTask ? ` · ${escapeHtml(state.integrationLogTask)}` : ''; return pageFrame('任务日志', '只展示后端持久化的只读运行与集成投递状态，不暴露凭据和请求正文' + suffix, renderLogTable(state.data, 'integration'), '<button type="button" class="button secondary" data-action="refresh">刷新</button>' + (state.integrationLogTask ? '<button type="button" class="button secondary" data-action="clear-log-filter">查看全部日志</button>' : '')); }
  return pageFrame('任务列表', '来源、映射、目标与动作链', '<section class="task-table-panel"><div class="toolbar"><div class="toolbar-title">任务列表 <span class="count-badge">' + items.length + '</span></div><span class="toolbar-note">保存草稿 · 发布生效 · 启停不改版本</span></div>' + renderTaskTable(items) + '</section>', '<button type="button" class="button secondary" data-action="refresh">刷新</button><button type="button" class="button primary" data-action="new-task">新建任务</button>');
}
function renderContent() {
  const target = $('#content-area');
  if (state.module !== 'gateway' && gatewayView) { gatewayView.dispose(); gatewayView = null; }
  if (state.module === 'gateway' && !state.loading && !state.error) {
    if (!state.session.authenticated) { target.innerHTML = renderEmpty('请先登录管理面', '网关与其他 JEV 工具共用管理员登录。'); return; }
    if (!gatewayView) target.innerHTML = renderLoading('正在准备网关工作区');
    return;
  }
  if (state.loading) { target.innerHTML = renderLoading(); return; }
  if (state.error) { target.innerHTML = renderError(state.error); return; }
  if (state.module === 'home') {
    target.innerHTML = state.session.authenticated ? renderDashboard(state.data, {hours:state.dashboardHours, stale:state.dashboardStale}) : renderEmpty('请先登录管理面', '登录后查看各模块监控与使用情况。');
  }
  else if (state.module === 'system') target.innerHTML = renderSystem();
  else if (state.module === 'ocr') target.innerHTML = renderOcr();
  else if (state.module === 'collection') {target.innerHTML = renderCollection(state.data, state.context);applyActionIcons(target);applyCollectionPermissions(target,state.data);}
  else if (state.module === 'integration') target.innerHTML = renderIntegration();
  else if (state.module === 'execution') target.innerHTML = renderExecution();
  else target.innerHTML = renderSystem();
}
async function loadModule({background=false}={}) {
  const permitted=allowedRoute(state.session,navigation.route);if(routeHash(permitted)!==routeHash(navigation.route)){navigation.navigate(permitted,{replace:true});return;}
  const sequence = ++state.loadSequence;
  const module = state.module;
  const context = state.context;
  state.error = null;
  if (gatewayView) { gatewayView.dispose(); gatewayView = null; }
  const gatewaySequence = ++gatewayMountSequence;
  if (!state.session.authenticated) { state.loading = false; renderContent(); setStatus('需要登录', `请登录后读取 ${modules[module].title}`); return; }
  if (!background) { state.loading = true; renderContent(); }
  try {
    let data = null;
    if (module === 'gateway') {
      const { mountGateway } = await import('./gateway/workspace.js');
      if (sequence !== state.loadSequence || state.module !== module) return;
      state.loading = false;
      const view = await mountGateway($('#content-area'), {request, context, view: navigation.view.gateway, editor: navigation.route.editor, onOpenEditor: id => navigation.navigate({module:'gateway', context:'apis', editor:id}), onBack: () => navigation.back()});
      if (gatewaySequence !== gatewayMountSequence || state.module !== 'gateway') { view.dispose(); return; }
      gatewayView = view; view.ready.then(() => { if (gatewayView === view) restorePageView(); }); setStatus('网关工作区', '独立模块，异常不影响其他工具'); return;
    }
    if (module === 'home') { data = await request(`/v1/workspace/dashboard?hours=${state.dashboardHours}`); state.dashboardStale = false; }
    if (module === 'system') data = context === 'settings' ? await api.settings() : null;
    if (module === 'ocr') {
      if (context === 'templates') data = await api.ocr.templates(true);
      else if (context === 'logs') data = {calls: await api.ocr.logs(), templates: await api.ocr.templateLogs()};
      else data = await api.ocr.templates(true);
    }
    if (module === 'collection') { const [adapters,tasks,resources,runs,permissions,principals,gatewayActions] = await Promise.all([request('/v1/collection/adapters'),request('/v1/collection/tasks'),request('/v1/collection/resources'),context==='runs'?request('/v1/collection/runs'):Promise.resolve({items:[]}),request('/v1/collection/permissions'),context==='principals'?request('/v1/collection/principals'):Promise.resolve(null),context==='apis'?request('/v1/gateway/actions'):Promise.resolve(null)]); data={adapters,tasks,resources,runs,permissions,principals,gatewayActions}; }

    if (module === 'integration') {
      if (context === 'overview') data = {};
      else if (context === 'tasks') data = await api.integration.tasks();
      else if (context === 'sources') data = await api.integration.sources();
      else if (context === 'targets') data = await api.integration.targets();
      else if (context === 'logs') data = await api.integration.logs();
    }
    if (module === 'execution') {
      if (context === 'tasks') data = await api.integration.executionTasks();
      else if (context === 'records') data = state.executionTask ? await api.integration.executionRecords(state.executionTask) : {items: []};
      else if (context === 'evidence') {data = await api.integration.executionEvidence(state.executionTask);if(state.executionTask&&!state.executionTaskVersion){const task=await api.integration.published(state.executionTask);data.taskVersion=task.version;}}
    }
    if (sequence !== state.loadSequence || module !== state.module || context !== state.context) return;
    if(module==='execution'&&data?.taskVersion)state.executionTaskVersion=data.taskVersion;
    state.data = data; state.loading = false; renderContent(); restorePageView(); setStatus('就绪', `${modules[module].title} 已加载`);
  } catch (error) {
    if (sequence !== state.loadSequence || module !== state.module || context !== state.context) return;
    if (background && module === 'home' && state.data && error.status !== 401) { state.dashboardStale=true; renderContent(); return; }
    state.loading = false; state.error = error; renderContent();
    if (module === 'gateway') { setStatus('网关异常', '独立页面加载失败，其他工具仍可使用'); }
    else { setStatus('服务异常', error.message); if (error.status !== 401) toast(error.message, 'error'); }
  }
}
async function refresh() {
  const routeKey=routeHash(navigation.route);
  let statusError = null;
  try { state.service = await api.status(); } catch (error) { state.service = { ready: false }; statusError = error; }
  if(routeKey!==routeHash(navigation.route))return;
  await loadModule();
  updateConnectionIndicator();
  if (!state.error) toast(statusError ? '服务状态刷新失败：' + statusError.message : '刷新完成。', statusError ? 'error' : 'success');
}
function updateConnectionIndicator() {
  const ready = state.service?.ready === true;
  $('#connection-indicator').innerHTML = `<i class="status-dot ${ready ? 'status-dot-success' : 'status-dot-muted'}"></i><span>${ready ? '服务就绪' : '服务未检查'}</span>`;
}
function openLogin(message = '') {
  state.loadSequence++; gatewayMountSequence++;
  gatewayView?.dispose(); gatewayView = null;
  state.session = {authenticated: false}; state.data = null; state.error = null;
  state.ocrResult = null; state.executionQuery = null;
  state.loading = false; pageDirty = false; pageSaving = false;
  showAuthenticationGate(false, message);
}
window.addEventListener('jev:authentication-required', () => openLogin('登录已过期，请重新登录。'));
async function submitLogin(event) {
  event.preventDefault();
  if ($('#login-submit').disabled) return;
  const password = $('#login-password').value;
  const errorNode = $('#login-error');
  if (!password) { errorNode.textContent = '请输入密码。'; errorNode.hidden = false; return; }
  $('#login-submit').disabled = true; $('#login-form').setAttribute('aria-busy','true');
  errorNode.hidden = true;
  try {
    state.session = await login($('#login-username').value.trim(), password);
    if (!state.session.authenticated || !['admin','collection'].includes(state.session.role)) { clearAuthentication(); state.session = {authenticated:false}; throw new Error('此账户不能登录工作台，请使用管理员或采集账户。'); }
    showAuthenticationGate(true);
    const permitted=allowedRoute(state.session,navigation.route);
    if(routeHash(permitted)!==routeHash(navigation.route))navigation.navigate(permitted,{replace:true});
    else {renderSidebar();await refresh();}
    $('#content-area').setAttribute('tabindex', '-1'); $('#content-area').focus();
  } catch (error) { errorNode.textContent = error.message; errorNode.hidden = false; }
  finally { $('#login-submit').disabled = false; $('#login-form').setAttribute('aria-busy','false'); }
}
async function handleOcrSubmit(event) {
  const routeKey=routeHash(navigation.route),stillHere=()=>routeHash(navigation.route)===routeKey;
  event.preventDefault();
  const templateId = $('#ocr-template-id')?.value;
  if (!templateId) { toast('请选择识别模板。', 'error'); return; }
  const file = $('#ocr-file')?.files?.[0];
  if (!file) { toast('请选择影像文件。', 'error'); return; }
  if (!['image/png', 'image/jpeg'].includes(file.type)) { toast('仅支持 PNG/JPG。', 'error'); return; }
  const requestedSide = $('#ocr-side')?.value || 'auto';
  const revealSensitive = Boolean($('#ocr-reveal')?.checked);
  state.ocrUploading = true; if(stillHere())renderContent();
  try { state.ocrResult = await api.ocr.recognize(templateId, file, requestedSide, revealSensitive); toast('识别响应已返回；图片和结果未持久化。', 'success'); }
  catch (error) { toast(error.message, 'error'); }
  finally { state.ocrUploading = false; if(stillHere())renderContent(); }
}

async function handleTaskOperation(button){
  const reload=reloadCurrentPage();
  const action=button.dataset.taskAction,id=button.dataset.taskId;
  if(!id||button.disabled)return;
  if(action==='publish'){
    button.disabled=true;
    try{
      const task=(state.data?.items||[]).find(item=>item.id===id);
      if(!task)throw new Error('任务列表已改变，请刷新。');
      if(!await confirmAction({title:'发布集成任务',message:`发布“${task.name}”的已保存草稿？校验通过后执行配置生效，${task.enabled?'任务保持启用':'任务仍停用，需另外启用'}。`,confirmText:'确认发布',tone:'warning'}))return;
      const result=await api.integration.publish(id,publicationPayload(task));
      toast(`已发布 ${publicationLabel(result)} · ${result.enabled?'运行中':'未启用'}`,'success');
      await reload();
    }catch(error){toast(error.message,'error');}
    finally{button.disabled=false;}
    return;
  }
  if(action==='copy'){
    button.disabled=true;
    try{
      const task=(state.data?.items||[]).find(item=>item.id===id);
      if(!await confirmAction({title:'复制集成任务',
        message:'确认复制“'+(task?.name||id)+'”？将生成独立任务 ID，名称追加“（副本）”，副本为未发布草稿，默认停用。复制当前已保存草稿的来源、目标和映射配置，不复制执行历史或已确认核查结果。',
        confirmText:'确认复制',tone:'info'}))return;
      const copied=await api.integration.copyTask(id,Number(button.dataset.taskVersion),Number(button.dataset.taskRevision));
      toast('已复制为“'+copied.name+'”；副本尚未发布，可编辑后发布。','success');
      await reload();
    }catch(error){toast(error.message,'error');}
    finally{button.disabled=false;}
    return;
  }
  if(action==='delete'){
    button.disabled=true;
    try{
      const task=(state.data?.items||[]).find(item=>item.id===id);
      const confirmed=await confirmAction({title:'删除集成任务',
        message:'确认删除“'+(task?.name||id)+'”（'+id+'）？删除后不再接受该任务的新触发。仅删除任务配置，保留执行历史、联调留痕和恢复快照；不会删除来源数据或金蝶单据。页面不能直接撤销。',
        confirmText:'确认删除任务',tone:'warning'});
      if(!confirmed)return;
      await api.integration.deleteTask(id,Number(button.dataset.taskVersion),Number(button.dataset.taskRevision));
      if(state.executionTask===id){state.executionTask='';state.executionTaskVersion=null;state.executionQuery=null;}
      toast('任务配置已删除；执行历史与恢复快照已保留。','success');
      await reload();
    }catch(error){toast(error.message,'error');}
    finally{button.disabled=false;}
    return;
  }
  if(action==='edit')return openTaskEditor(id,()=>loadModule()).catch(error=>toast(error.message,'error'));
  if(action==='logs')return navigation.navigate({module:'integration',context:'logs',task:id});
  if(action==='enable'||action==='disable'){
    const enabling=action==='enable';
    const confirmed=await confirmAction({
      title: enabling?'启用集成任务':'停用集成任务',
      message: enabling?'仅启用当前已发布配置，不会发布草稿；启用后可被 NX 触发执行。':'停用后不会再接受新的 NX 触发，已有执行记录不受影响。',
      confirmText: enabling?'确认启用':'确认停用',
      tone: enabling?'warning':'info',
    });
    if(!confirmed)return;
    button.disabled=true;
    try{const result=await api.integration.setStatus(id,enabling?'enabled':'disabled',Number(button.dataset.taskVersion),Number(button.dataset.taskRevision));toast(enabling?'任务已启用':'任务已停用','success');await reload();return result;}
    catch(error){button.disabled=false;toast(error.message,'error');}
  }
}

async function selectExecutionTask(taskId, version = null, context = 'records') {
  return navigation.navigate({module: 'execution', context, task: taskId, version});
}

async function queryExecutionRecord(recordId) {
  if (!state.executionTask || !recordId) return;
  try {
    const key = routeHash(navigation.route);
    const resultData = await api.integration.executionQuery(state.executionTask, recordId);
    if (key !== routeHash(navigation.route)) return;
    state.executionQuery = resultData;
    renderContent();
    const result=state.executionQuery.result;
    toast(!state.executionQuery.found?'未找到该来源记录的执行历史。':result?.kingdee_status_verified?'目标状态查询完成。':result?.error_message||'查询已返回，但目标实时状态尚未确认；请查看查询详情。', !state.executionQuery.found||!result?.kingdee_status_verified?'warning':'success');
  } catch (error) { toast(error.message, 'error'); }
}

async function handleAction(action, source = null) {
  if(action.startsWith('collection-')&&!actionAllowed(state.data,action,source?.dataset||{})){toast('当前账户没有此操作或对象权限，请刷新授权状态。','warning');return;}
  if(action==='collection-backup-plan')return openCollectionBackupPlan(reloadCurrentPage());
  if(action==='collection-public-receipts')return openCollectionReceipts();
  if(action==='collection-principal-audit')return openPrincipalAudit();
  if(action==='collection-principal-audit-archive')return archivePrincipalAudit(reloadCurrentPage()).catch(error=>toast(error.message,'error'));
  if(action==='collection-principal-new')return openPrincipalEditor(state.data,null,reloadCurrentPage());
  if(action==='collection-principal-edit')return openPrincipalEditor(state.data,state.data.principals.items.find(v=>v.id===source.dataset.id),reloadCurrentPage());
  if(action==='collection-principal-archive')return archivePrincipal(state.data,source.dataset.id,reloadCurrentPage()).catch(error=>toast(error.message,'error'));

  if (action === 'login') return openLogin();
  if (action === 'logout') { try { await logout(); openLogin(); toast('已退出工作台', 'success'); } catch (error) { toast(error.message, 'error'); } return; }
  if (action === 'refresh') { pageDirty=false; return refresh(); }
  if (action === 'dashboard-window') {state.dashboardHours=Number(source?.dataset.hours)===1?1:24; return loadModule();}
  if (action === 'clear-log-filter') return navigation.navigate({module:'integration',context:'logs'});
  if (action === 'close-execution-query') { state.executionQuery=null; renderContent(); return; }
  if (action === 'collection-resource-new'&&source.dataset.kind==='databases') return openDatabaseResource(state.data,null,reloadCurrentPage());
  if (action === 'collection-resource-edit'&&source.dataset.kind==='databases') return openDatabaseResource(state.data,state.data?.resources?.databases?.find(r=>r.id===source.dataset.id),reloadCurrentPage());
  if (action === 'collection-database-new') return openDatabaseDraft(editorData(state.data),null,reloadCurrentPage());
  if (action === 'collection-database-copy') {const original=state.data?.tasks?.items?.find(t=>t.id===source.dataset.collectionId);if(original)return openDatabaseDraft(editorData(state.data),{draft:{...original.draft,name:original.draft.name+'（副本）'},releases:[]},reloadCurrentPage());return;}
  if (action === 'collection-database-progress') return openDatabaseProgress(state.data,state.data?.tasks?.items?.find(t=>t.id===source.dataset.collectionId),reloadCurrentPage());
  if (action === 'collection-database-test') {source.disabled=true;try{const result=await request('/v1/collection/databases/'+encodeURIComponent(source.dataset.id)+'/test',{method:'POST'});toast(result.message,'success');}catch(error){toast(error.message,'error');}finally{source.disabled=false;}return;}
  if (action === 'collection-retired-cleanup') return openRetiredCollectionCleanup(reloadCurrentPage());
  if (action === 'collection-table-ddl') return previewCollectionSchema(state.data,state.data?.tasks?.items?.find(t=>t.id===source.dataset.collectionId));
  if (action === 'collection-credential-audit') return openCredentialAudit(source.dataset.kind);
  if (action === 'collection-credential-rotate'||action === 'collection-credential-history') return openCredentialManagement(source.dataset.kind,source.dataset.id,reloadCurrentPage(),action === 'collection-credential-history');
  if (action === 'collection-resource-new') return openCollectionResource(state.data,source.dataset.kind,null,reloadCurrentPage());
  if (action === 'collection-resource-edit') {const kind=source.dataset.kind,item=state.data?.resources?.[kind]?.find(r=>r.id===source.dataset.id);if(item)return openCollectionResource(state.data,kind,item,reloadCurrentPage());return;}
  if (action === 'collection-resource-delete') return deleteCollectionResource(state.data,source.dataset.kind,source.dataset.id,reloadCurrentPage()).catch(error=>toast(error.message,'error'));
  if (action === 'collection-target-backup') return openTargetBackup(source.dataset.id);
  if (action === 'collection-target-ddl') return previewTargetDDL(source.dataset.id,state.data.permissions);
  if (action === 'collection-application-test') {source.disabled=true;try{const result=await request('/v1/collection/applications/'+encodeURIComponent(source.dataset.id)+'/test',{method:'POST'});toast(result.message,result.authorized?'success':'error');}catch(error){toast(error.message,'error');}finally{source.disabled=false;}return;}
  if (action === 'collection-target-test') {source.disabled=true;try{const result=await request('/v1/collection/targets/'+encodeURIComponent(source.dataset.id)+'/test',{method:'POST'});toast(result.message,result.connected?'success':'error');}catch(error){toast(error.message,'error');}finally{source.disabled=false;}return;}
  if (action === 'collection-schedule') return scheduleCollectionTask(state.data,source.dataset.collectionId,reloadCurrentPage()).catch(error=>toast(error.message,'error'));
  if (action === 'collection-publish') return publishCollectionTask(state.data,source.dataset.collectionId,reloadCurrentPage()).catch(error=>toast(error.message,'error'));
  if (action === 'collection-run') return runCollectionTask(state.data,source.dataset.collectionId,()=>navigation.navigate({module:'collection',context:'runs'})).catch(error=>toast(error.message,'error'));
  if (action === 'collection-cancel') return cancelCollectionRun(source.dataset.id,reloadCurrentPage()).catch(error=>toast(error.message,'error'));
  if (action === 'collection-legacy-handover') return openLegacyCollectionHandover(reloadCurrentPage());
  if (action === 'collection-legacy-import') return openLegacyCollectionImport(reloadCurrentPage());
  if (action === 'collection-checkpoint-edit'||action === 'collection-checkpoint-copy') {
    let checkpoint=state.data?.tasks?.checkpoints?.find(t=>t.id===source?.dataset.collectionId);if(!checkpoint)return;
    if(action==='collection-checkpoint-copy')checkpoint={...checkpoint,id:null,editor:{...checkpoint.editor,task_id:null,base_draft_revision:null}};
    const item=checkpoint.editor.task_id?state.data.tasks.items.find(t=>t.id===checkpoint.editor.task_id):null;
    if(checkpoint.editor.task_id&&(!item||item.draft_revision!==checkpoint.editor.base_draft_revision)){notify('原任务草稿已变更或归档，暂存仍保留；可使用“复制新配置”恢复内容，不会覆盖原任务。');return;}
    const open=checkpoint.editor.kind==='database.reader'?openDatabaseDraft:openCollectionDraft;
    return open(editorData(state.data),item,reloadCurrentPage(),checkpoint);
  }
  if (action === 'collection-checkpoint-delete') {
    if(!await confirmAction({title:'删除编辑暂存',message:'仅删除这份未完成配置，不修改任务、发布版本或采集数据。',confirmText:'删除暂存',tone:'warning'}))return;
    await request('/v1/collection/checkpoints/'+encodeURIComponent(source.dataset.collectionId),{method:'DELETE',body:JSON.stringify({expected_revision:state.data.tasks.revision})});return reloadCurrentPage()();
  }
  if (action === 'collection-new') return openCollectionDraft(editorData(state.data),null,reloadCurrentPage());
  if (action === 'collection-edit') {const item=state.data?.tasks?.items?.find(t=>t.id===source?.dataset.collectionId);if(item)return item.draft.source.kind==='database.reader'?openDatabaseDraft(editorData(state.data),item,reloadCurrentPage()):openCollectionDraft(editorData(state.data),item,reloadCurrentPage());return;}
  if (action === 'collection-archives') return openCollectionArchives();
  if (action === 'collection-archive') return archiveCollectionDraft(state.data,source?.dataset.collectionId,reloadCurrentPage()).catch(error=>toast(error.message,'error'));
  if (action === 'new-task') return openNewTaskEditor(reloadCurrentPage()).catch(error=>toast(error.message,'error'));
  if (action === 'new-source-connection') return openConnectionEditor('source', null, reloadCurrentPage());
  if (action === 'new-target-connection') return openConnectionEditor('target', null, reloadCurrentPage());
  if (action === 'api-example') { openApiExampleModal(source?.dataset?.apiModule || '', Number(source?.dataset?.apiIndex || 0)); return; }
  if (action === 'ocr-template-create') return openOcrTemplateEditor(null, reloadCurrentPage());
  if (action === 'ocr-template-edit') { const item = (state.data?.items || []).find((row) => row.id === source?.dataset?.templateId); if (item) return openOcrTemplateEditor(item, reloadCurrentPage()); }
}

document.addEventListener('toggle', (event) => {
  const card = event.target;
  if (!(card instanceof HTMLDetailsElement) || !card.matches('[data-settings-group]')) return;
  const key = card.dataset.settingsGroup;
  if (card.open) {
    state.settingsOpenGroup = key;
    document.querySelectorAll('[data-settings-group][open]').forEach((other) => {
      if (other !== card) other.open = false;
    });
  } else if (state.settingsOpenGroup === key) {
    state.settingsOpenGroup = null;
  }
}, true);


document.addEventListener('submit', (event) => {
  if (event.target.id === 'ocr-form') { handleOcrSubmit(event); return; }
  if (event.target.id === 'execution-evidence-form') { event.preventDefault(); const form = event.target; const taskId = form.elements.task_id.value; const payload = {task_version: Number(form.elements.task_version.value), kind: form.elements.kind.value, status: form.elements.status.value, title: form.elements.title.value.trim(), detail: form.elements.detail.value.trim()}; if(pageSaving)return; setPageSaving(form,true); api.integration.addExecutionEvidence(taskId, payload).then(() => { pageDirty=false; toast('联调留痕已追加', 'success'); loadModule(); }).catch((error) => toast(error.message, 'error')).finally(()=>{setPageSaving(form,false);}); }
});
document.addEventListener('submit', (event) => {
  if (event.target.id === 'system-settings-form') { event.preventDefault(); const form=event.target; const values = {}; form.querySelectorAll('[data-setting-key]:not([disabled]):not([readonly])').forEach((node) => { values[node.dataset.settingKey] = node.value; }); const revision = state.data?.revision; if(pageSaving)return; setPageSaving(form,true); api.saveSettings(revision, values).then((result) => { pageDirty=false; toast(result.message || '设置已保存，重启后生效', 'success'); loadModule(); }).catch((error) => toast(error.message, 'error')).finally(()=>{setPageSaving(form,false);}); return; }
});
document.addEventListener('input', event => {
  if (event.target.closest('#system-settings-form, #execution-evidence-form')) pageDirty = true;
});
document.addEventListener('change', event => {
  if (event.target.closest('#system-settings-form, #execution-evidence-form')) pageDirty = true;
});
document.addEventListener('click', (event) => {
  if (event.target.closest('[data-action=refresh], [data-action=logout]') && !canLeavePage()) { event.preventDefault(); event.stopImmediatePropagation(); }
}, true);
document.addEventListener('click', (event) => {
  if (event.target.closest('[data-navigation-back]')) { event.preventDefault();if(state.session.role==='collection'&&routeHash(allowedRoute(state.session,navigation.parent))!==routeHash(navigation.parent))navigation.navigate({module:'collection',context:'tasks'},{replace:true});else navigation.back(); return; }
  const context = event.target.closest('[data-context]');
  if (context) { event.preventDefault(); navigation.navigate({module:context.dataset.module, context:context.dataset.context, ...(context.dataset.module==='execution'&&state.module==='execution'?{task:state.executionTask,version:state.executionTaskVersion}:{})}); context.blur(); return; }
  const module = event.target.closest('[data-module]');
  if (module) { event.preventDefault(); navigation.navigate({module:module.dataset.module}); return; }
  const taskAction = event.target.closest('[data-task-action]');
  if (taskAction) { handleTaskOperation(taskAction); return; }
  const executionTask = event.target.closest('[data-execution-task]');
  if (executionTask) { selectExecutionTask(executionTask.dataset.executionTask, executionTask.dataset.executionVersion); return; }
  const commandReview = event.target.closest('[data-command-review]');
  if (commandReview) { openCommandRecovery(state.executionTask, commandReview.dataset.commandReview, reloadCurrentPage()); return; }
  const executionQuery = event.target.closest('[data-execution-query]');
  if (executionQuery) { queryExecutionRecord(executionQuery.dataset.executionQuery); return; }
  const action = event.target.closest('[data-action]');
  if (action) { handleAction(action.dataset.action, action); return; }
  const task = event.target.closest('[data-task-id]');
  if (task) { openTaskEditor(task.dataset.taskId, reloadCurrentPage()).catch((error) => toast(error.message, 'error')); return; }
  const connection = event.target.closest('[data-connection-id]');
  if (connection) { void connectionAction(connection); return; }
});
window.addEventListener('beforeunload', (event) => {
  navigation.checkpoint();
  if (pageDirty || pageSaving || taskEditorNeedsProtection() || gatewayView?.needsProtection() || document.querySelector('dialog[data-dirty="true"], dialog[aria-busy="true"]')) { event.preventDefault(); event.returnValue = ''; }
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && event.target.closest('.header-menu')) event.target.blur();
});

setInterval(() => {
  if (state.session.authenticated && document.visibilityState === 'visible') api.session().catch(() => {});
  if (state.module === 'home' && state.session.authenticated && !state.loading && document.visibilityState === 'visible') loadModule({background:true});
}, 30000);

(async function bootstrap() {
  state.module=navigation.route.module; state.context=navigation.route.context;
  state.executionTask=navigation.route.module==='execution'?navigation.route.task||'':''; state.executionTaskVersion=navigation.route.version||null;
  state.integrationLogTask=navigation.route.module==='integration'?navigation.route.task||'':'';
  try { state.session = await api.session(); }
  catch (error) { openLogin(error.status === 401 ? '' : '无法验证登录状态，请检查服务后重试登录。'); return; }
  if (!state.session.authenticated) { openLogin(); return; }
  showAuthenticationGate(true);
  try { state.service = await api.status(); } catch (error) { state.service = {ready: false}; }
  updateConnectionIndicator();
  const permitted=allowedRoute(state.session,navigation.route);
  if(routeHash(permitted)!==routeHash(navigation.route)){navigation.navigate(permitted,{replace:true});return;}
  renderSidebar();  renderContent(); updateConnectionIndicator();
  await loadModule();
})();











