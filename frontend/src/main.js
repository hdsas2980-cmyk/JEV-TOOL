import {renderOrganizations, manageOrganization} from './organizations.js';
import {openModuleReference} from './collection/module-reference.js';
import {helpTip} from './shared/help-tips.js';
import {filterTasks} from './task-list-model.js';
import {mountTaskFilters} from './task-list-filters.js';
import './integration-references.css';
import {openCollectionBackupPlan} from './collection/backup-plan-editor.js';
import {openCollectionReceipts} from './collection/receipt-editor.js';
import {openTargetBackup} from './collection/backup-editor.js';
import {openRetiredCollectionCleanup} from './collection/retirement-editor.js';
import {applyActionIcons} from './ui.js';
import {openPrincipalAudit,archivePrincipalAudit} from './collection/principal-audit.js';
import {isBusinessModule,actionAllowed,allowedModules,allowedRoute,applyCollectionPermissions,editorData} from './collection/permissions.js';
import {openPrincipalEditor,archivePrincipal} from './collection/principal-editor.js';
import {openCredentialManagement,openCredentialAudit} from './collection/credential-editor.js';
import {openDatabaseResource,openDatabaseDraft,openDatabaseProgress} from './collection/database-editor.js';
import {renderCollection} from './collection/model.js';
import {openCollectionArchives, openLegacyCollectionHandover, previewCollectionSchema, openLegacyCollectionImport, openCollectionDraft, archiveCollectionDraft, openCollectionResource, deleteCollectionResource, previewTargetDDL, publishCollectionTask, runCollectionTask, cancelCollectionRun, scheduleCollectionTask} from './collection/editor.js';
import './collection/styles.css';
import {renderSyncWorkspace,mountSyncWorkspace} from './collection/sync-workspace.js';
import './collection/sync-workspace.css';
import {renderDirectory,mountDirectory} from './collection/ding-directory.js';
import {connectionUsageText} from './connection-model.js';
import {openTaskLogs} from './task-log-dialog.js';
import { modules, createNavigation, createReadCoalescer, moduleLanding, parseRoute, routeHash, routeLabel } from './navigation.js';
import { createAppShell } from './app-shell.js';
import './app-shell.css';
import { openCommandReview } from './command-recovery.js';
import { publicationLabel, publicationPayload } from './task-publication.js';
import {renderDashboard} from './dashboard.js';
import './dashboard.css';
import {apiDocs, apiEntries, apiAudience, authDescription} from './api-docs.js';
import {openApiReference} from './api-reference-dialog.js';
import {showAuthenticationGate} from './auth-dialog.js';
import { api, ApiError, login, logout, request, clearAuthentication } from './api.js';
import { openTaskEditor, openNewTaskEditor, taskEditorNeedsProtection, protectedTaskId } from './task-editor.js';
import { openConnectionEditor } from './connection-editor.js';
import { icon, makeDialogWindow } from './ui.js';
import { confirmAction, notify } from './component-library.js';
import './shared/form-controls.css';
import { integrationLogTaskId, renderIntegrationRecords } from './integration-history.js';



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
  integrationTaskFilters: {organization:'',query:''},
  integrationTaskId: ''
};

let disposeTaskFilters = null;
let gatewayView = null;
let gatewayMountSequence = 0;
let renderedLoad = -1, gatewayWrites = 0, pendingScroll = null;
const routeReads = createReadCoalescer();
const $ = (selector, root = document) => root.querySelector(selector);
const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (char) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const showValue = (value, fallback = '未配置') => value === undefined || value === null || value === '' ? fallback : escapeHtml(value);
const statusLabel = (value) => value === true || value === 'enabled' ? '启用' : value === false || value === 'disabled' ? '停用' : showValue(value, '未知');
const integrationTypeLabels = {department:'部门',customer:'客户',purchase_requisition:'采购申请单',supplier:'供应商',material_group:'存货组',material:'存货档案',purchase_order:'采购订单',purchase_in_stock:'采购入库',purchase_return:'采购退货',other_out_stock:'生产领料（其他出）',production_return:'生产退料（其他入）',sales_order:'销售订单',production_in_stock:'简单生产入库',sales_out_stock:'销售出库',stock_gain:'盘盈单',stock_loss:'盘亏单',warehouse:'仓库',unit_group:'计量组',unit:'单位'};


$('#login-form').addEventListener('submit', submitLogin);

function setStatus(text, detail = '') {
  $('#status-text').textContent = text;
  $('#status-detail').textContent = detail;
}
function toast(message, tone = 'info') {
  notify(message, tone);
}
const shell = createAppShell($('#app'));
const navigation = createNavigation({window, capture: capturePageView, canLeave: canLeavePage, consumeOverlay: closeTopLayer, onChange: applyRoute});
function closeTopLayer() {
  const confirmation = [...document.querySelectorAll('.el-message-box__wrapper')].filter(node => node.getClientRects().length).at(-1);
  if (confirmation) { confirmation.querySelector('.el-message-box__btns button')?.click(); return true; }
  const dialog = [...document.querySelectorAll('dialog[open]:not(.shell-nav-drawer)')].filter(node => !node.inert).at(-1);
  if (dialog) { if (dialog.dispatchEvent(new Event('cancel', {cancelable: true}))) dialog.close(); return true; }
  return gatewayView?.closeTopDialog() || shell.closeDrawer() || shell.closeFlyout() || shell.closeAccount({focus:true});
}
function canLeavePage() {
  if (gatewayWrites) { toast('正在保存，请等待结果后再离开。', 'warning'); return false; }
  return !gatewayView || gatewayView.canLeave();
}
function capturePageView() {
  if (renderedLoad !== state.loadSequence || !state.session.authenticated || state.error) return;
  return {...(pendingScroll || captureScroll()), gateway: gatewayView?.snapshot()};
}
function captureScroll() {
  return {scroll: [...document.querySelectorAll('#content-area, #content-area .page, #content-area .table-wrap')].map(node => [node.scrollLeft, node.scrollTop])};
}
function restorePageView(view = navigation.view) {
  const sequence = state.loadSequence;
  pendingScroll = view;
  requestAnimationFrame(() => {
    if (sequence !== state.loadSequence) return;
    pendingScroll = null;
    document.querySelectorAll('#content-area, #content-area .page, #content-area .table-wrap').forEach((node, index) => {
      const [left, top] = view.scroll?.[index] || [0, 0]; node.scrollTo(left, top);
    });
  });
}
function applyRoute(route) {
  const permitted=allowedRoute(state.session,route);
  if(routeHash(permitted)!==routeHash(route)){navigation.navigate(permitted,{replace:true});return;}
  state.module = route.module; state.context = route.context;
  state.integrationTaskId = route.module === 'integration' ? route.task || '' : '';
  state.data = null; renderedLoad = -1;
  renderSidebar();
  const hadFlyout = shell.closeFlyout({focus:false});
  const hadDrawer = shell.closeDrawer({focus:false});
  const hadAccountFocus = !!document.activeElement?.closest('.account-menu[open]');
  shell.closeAccount();
  if (hadDrawer || hadFlyout || hadAccountFocus) $('#content-area').focus({preventScroll:true});
  loadModule({coalesce:true});
}
function reloadCurrentPage() {
  const key = routeHash(navigation.route);
  return () => { if (key === routeHash(navigation.route)) loadModule(); };
}
function renderNavigation() {
  const node = $('#page-navigation'), route = navigation.route;
  const hadFocus = node.contains(document.activeElement);
  node.hidden = route.module === 'home'||state.session.role==='collection'&&route.context==='tasks';
  const label = routeLabel(allowedRoute(state.session,navigation.parent));
  node.innerHTML = `<button type="button" class="page-back" data-navigation-back>${icon('back',16)}<span>返回${escapeHtml(label)}</span></button><span class="navigation-divider" aria-hidden="true">/</span><span>${escapeHtml(modules[route.module].title)}</span><span aria-hidden="true">›</span><strong>${escapeHtml(routeLabel(route))}</strong>${route.task ? `<code title="${escapeHtml(route.task)}">${escapeHtml(route.task)}</code>` : ''}`;
  if (hadFocus) (node.hidden ? $('#content-area') : node.querySelector('button')).focus({preventScroll:true});
}

function renderSidebar() {
  renderNavigation();
  shell.render(state.session, navigation.route, allowedModules(state.session, modules));
}
function compactPageHeading(title, subtitle = '') {
  return `<header class="page-heading"><div class="page-title-line"><h1>${escapeHtml(title)}</h1>${helpTip(title,subtitle)}</div></header>`;
}
function renderLoading(title = '正在读取服务') {
  return `<section class="page">${compactPageHeading(title)}<div class="state-panel"><div class="spinner"></div><h2>正在加载</h2></div></section>`;
}
function renderError(error) {
  if (state.module === 'gateway' && error?.status !== 401) return `<section class="page"><div class="gateway-load-failure"><span class="eyebrow">JEV · GATEWAY</span><h2>网关页面暂不可用</h2><p>网关独立资源未能加载。其他工具仍可使用，请从左侧导航进入其他模块。</p><p>请重新读取；若更新版本后仍失败，刷新整个工作台后重试。</p><button class="button primary" data-action="refresh">重新读取</button></div></section>`;
  const auth = error?.code === 'auth_required' || error?.status === 401;
  return `<section class="page">${compactPageHeading(modules[state.module].title, modules[state.module].kicker)}<div class="state-panel state-error"><div class="state-glyph">!</div><h2>${auth ? '需要登录管理面' : '服务暂时不可用'}</h2><p>${auth ? '请使用本机管理员登录后读取业务数据。' : escapeHtml(error?.message || '未收到有效服务响应。')}</p><button class="button primary" data-action="${auth ? 'login' : 'refresh'}">${auth ? '登录' : '重新读取'}</button></div></section>`;
}
function renderEmpty(title, detail) {
  return `<div class="state-panel"><div class="state-glyph">○</div><h2>${escapeHtml(title)}</h2><p>${escapeHtml(detail)}</p></div>`;
}
function pageFrame(title, subtitle, body, actions = '', pageClass = '') {
  return `<section class="page ${escapeHtml(pageClass)}"><header class="page-heading"><div class="page-title-line"><h1>${escapeHtml(title)}</h1>${helpTip(title,subtitle)}</div><div class="page-actions">${actions}</div></header>${body}</section>`;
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
  return pageFrame('接口说明', doc.intro, '<div class="api-doc-layout"><article class="panel api-overview"><div class="panel-heading"><h2>调用流程</h2><span class="tag tag-muted">接口目录</span></div><p class="panel-copy">' + escapeHtml(doc.flow) + '</p><div class="api-auth-note"><strong>鉴权与数据边界</strong><span>' + escapeHtml(doc.auth) + '</span></div></article>' + grouped + extraContent + '</div>', '', 'api-doc-page');
}

function renderSystem() {
  if (state.context === 'security') return pageFrame('管理安全', '管理员会话与服务凭据', `<div class="settings-grid security-grid"><article class="panel"><div class="panel-heading"><h2>浏览器管理员登录</h2><span class="tag ${state.session.authenticated ? 'tag-success' : 'tag-muted'}">${state.session.authenticated ? '已登录' : '未登录'}</span></div><dl class="detail-list"><div><dt>入口</dt><dd><code>POST /v1/auth/login</code></dd></div><div><dt>凭据</dt><dd>用户名和密码</dd></div><div><dt>会话</dt><dd>JWT · HttpOnly会话恢复</dd></div></dl><div class="panel-actions"><button class="button ${state.session.authenticated ? 'secondary' : 'primary'}" data-action="${state.session.authenticated ? 'logout' : 'login'}">${state.session.authenticated ? '退出登录' : '登录管理面'}</button></div></article><article class="panel"><div class="panel-heading"><h2>模块调用鉴权</h2><span class="tag tag-muted">Bearer JWT</span></div><dl class="detail-list"><div><dt>换取入口</dt><dd><code>POST /v1/auth/login</code></dd></div><div><dt>登录凭据</dt><dd>用户名和密码</dd></div><div><dt>调用令牌</dt><dd>JWT</dd></div></dl><p data-help-description="会话与密码" class="panel-copy security-note">所有部署模式均需登录。密码仅在本机控制台重置；重置后旧令牌立即失效。运行参数请在本机控制台的“运行参数”菜单维护。</p></article></div>` + renderApiDocs('system'));
  return renderApiDocs('system');
}
function renderLogTable(data, module) {
  let items = Array.isArray(data?.items) ? data.items : [];
  const integration = module === 'integration';
  if (integration && state.integrationTaskId) items = items.filter(item => integrationLogTaskId(item) === state.integrationTaskId);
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
    const detail = [integration&&item.org_code?`组织 ${item.org_code}`:'',integration&&item.batch_id?`批次 ${item.batch_id}`:'',baseDetail, timingDetail].filter(Boolean).join('；');
    const status = item.status || item.kingdee_submit_status || item.kingdee_save_status || '记录';
    const task = integration ? integrationLogTaskId(item) : '';
    return `<tr><td class="log-time"><code>${showValue(timestamp, '未记录')}</code></td><td><strong>${escapeHtml(action)}</strong></td><td><span class="state-pill">${escapeHtml(status)}</span></td><td><code>${showValue(objectId, '—')}</code></td><td>${showValue(detail, '—')}</td>${integration ? `<td>${task ? integrationHistoryLink('records', task, '执行记录', {className:'table-action'}) : '—'}</td>` : ''}</tr>`;
  }).join('');
  return `<div class="table-wrap log-table-wrap"><table class="data-table log-table"><thead><tr><th>时间</th><th>动作</th><th>状态</th><th>关联对象</th><th>说明</th>${integration ? '<th>操作</th>' : ''}</tr></thead><tbody>${rows}</tbody></table></div>`;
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
  return `<article class="panel ocr-upload"><div class="panel-heading"><h2>模板识别接口测试</h2><span class="tag tag-muted">不持久化</span></div><p data-help-description="模板识别">选择模板和影像后开始识别；测试结果不保存。</p><form id="ocr-form" class="compact-form"><label class="editor-field"><span>识别模板 *</span><select id="ocr-template-id" required>${options || '<option value="">暂无模板</option>'}</select></label><label class="editor-field"><span>影像文件 *</span><input id="ocr-file" type="file" accept="image/png,image/jpeg,image/webp" required></label><label class="editor-field"><span>请求侧面</span><select id="ocr-side"><option value="auto">自动</option><option value="front">正面</option><option value="back">背面</option></select></label><label class="check-field"><input id="ocr-reveal" type="checkbox"><span>允许揭示敏感字段</span></label><button class="button primary" type="submit" ${templates.length ? '' : 'disabled'}>${state.ocrUploading ? '识别中…' : '开始识别'}</button></form></article>${renderOcrResult()}`;
}
function renderOcrTemplateList(data) {
  const items = Array.isArray(data?.items) ? data.items : [];
  const kindLabel = {identity:'证件识别', card:'卡片识别', custom:'自定义对象'};
  const rows = items.map((item) => `<tr><td><strong>${showValue(item.name, '未命名模板')}</strong><code>${showValue(item.id, '无 ID')}</code></td><td>${escapeHtml(kindLabel[item.kind] || item.kind || '自定义对象')}</td><td>v${showValue(item.version, '1')}</td><td>${showValue(item.sample_count, '0')} <small>${item.sample_summary ? `成功 ${item.sample_summary.succeeded || 0} / 失败 ${item.sample_summary.failed || 0}` : ''}</small></td><td>${showValue(item.status, 'draft')}</td><td>${escapeHtml(item.parameter_notes?.purpose || '字段定位、清洗和校验规则')}<br><small>初始参数已锁定，样本自动校准，可重置</small></td><td><button type="button" class="table-action" data-action="ocr-template-edit" data-template-id="${escapeHtml(item.id)}">详情</button></td></tr>`).join('');
  return `<article class="panel"><div class="panel-heading"><h2>模板列表</h2><span class="tag tag-success">身份证 / 银行卡</span></div><p data-help-description="识别样本">样本用于校准识别区域，原图不保存。</p>${rows ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>模板</th><th>范围</th><th>版本</th><th>样本</th><th>状态</th><th>参数说明</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table></div>` : renderEmpty('暂无OCR模板','请刷新模板目录。')}</article>`;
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
  dialog.innerHTML = `<form method="dialog" class="ocr-template-shell"><header class="editor-head"><h2>模板详情</h2><div class="editor-window-actions"><button type="button" class="icon-close" data-close title="关闭">${icon('close')}</button></div></header><div class="ocr-template-content"><div class="ocr-template-form"><label class="editor-field"><span>模板名称</span><input value="${escapeHtml(item.name || '识别模板')}" readonly></label><label class="editor-field"><span>模板 ID</span><input value="${escapeHtml(item.id || '')}" readonly></label><label class="editor-field"><span>模板范围</span><input value="${escapeHtml(kindLabel)}" readonly></label><label class="editor-field"><span>基础模型</span><input value="${escapeHtml(item.model || 'RapidOCR / ONNX Runtime')}" readonly></label><label class="editor-field"><span>追加实际样本</span><input name="samples" type="file" accept="image/png,image/jpeg,image/webp" multiple required><small class="field-help">上传实际使用中的不同样本后自动校准位置捕捉和参数画像；不会创建新模板、不保存原图，也不把未确认结果当训练标签。</small></label><div class="editor-callout"><strong>样本累计</strong><span>已处理 ${escapeHtml(summary.processed || 0)} 个；成功 ${escapeHtml(summary.succeeded || 0)}；失败 ${escapeHtml(summary.failed || 0)}；当前版本 v${escapeHtml(item.version || 1)}。</span></div><div class="editor-callout"><strong>最新校准结果</strong><span>本批处理 ${escapeHtml(last.processed || 0)} 个，位置覆盖率 ${escapeHtml(last.calibration?.position_coverage ?? 0)}；模型训练：${last.calibration?.model_training ? '已执行' : '未执行（仅参数画像）'}。</span></div><label class="editor-field"><span>当前参数（只读）</span><pre class="job-result">${escapeHtml(JSON.stringify(parameters, null, 2))}</pre><small class="field-help">初始置信度阈值固定为 90%；样本只产生可回滚的校准画像。需要恢复时点击“恢复初始参数”。</small></label></div></div><footer class="editor-foot"><span class="editor-feedback">原始识别接口保持不变 · 模板 ID 只用于选择能力</span><div class="editor-actions"><button type="button" class="button secondary" data-close>取消</button><button type="button" class="button secondary" data-reset>恢复初始参数</button><button type="submit" class="button primary">上传样本并自动校准</button></div></footer></form>`;
  let saving=false;
  const finish=()=>{dialog.close();dialog.remove();};
  const close=async()=>{if(saving){toast('正在提交模板变更，请等待结果后再关闭。','warning');return;}if(dialog.querySelector('[name=samples]').files.length&&!await confirmAction({title:'取消样本选择',message:'离开后不再保留当前选择的样本文件。',confirmText:'离开',cancelText:'继续编辑'}))return;finish();};
  const setBusy=value=>{saving=value;dialog.setAttribute('aria-busy',String(value));dialog.querySelectorAll('button,input').forEach(node=>node.disabled=value);};
  dialog.querySelector('[name=samples]').addEventListener('change',event=>{dialog.dataset.dirty=String(event.target.files.length>0);});
  dialog.querySelectorAll('[data-close]').forEach((node) => node.addEventListener('click', close));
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
function taskTarget(task) {
  const type=task.target_type||task.target?.type;
  return integrationTypeLabels[type]||type||'未配置目标';
}
function taskActions(task) {
  const actions=task.target_actions;
  if(!Array.isArray(actions))return actions||'未配置动作';
  const names={Save:'保存',Submit:'提交',Audit:'审核',GroupSave:'分组保存'};
  return actions.map(action=>names[action]||action).join(' → ')||'未配置动作';
}
function taskModifiedTime(task) {
  const date=new Date(task.modified_at);
  if(!Number.isFinite(date.getTime()))return '';
  return `<small title="${escapeHtml(date.toLocaleString())}"><time datetime="${date.toISOString()}">${date.toLocaleDateString()}</time></small>`;
}
function taskIdentifier(id) {
  if (!id) return '';
  return `<div class="task-api-id"><span>ID</span><code>${escapeHtml(id)}</code><button type="button" class="icon-action" data-copy-task-id aria-label="复制任务 ID" title="复制任务 ID">${icon('copy',14)}</button></div>`;
}
async function copyTaskIdentifier(button) {
  const code = button.previousElementSibling;
  try {
    await navigator.clipboard.writeText(code.textContent);
  } catch {
    // Intranet HTTP or a denied clipboard permission: keep manual copy available.
    if (!code.isConnected) return;
    const selection = window.getSelection();
    selection.selectAllChildren(code);
    let copied = false;
    try { copied = document.execCommand('copy'); } catch { /* Selection remains available. */ }
    if (!copied) { toast('任务 ID 已选中，请按 Ctrl+C 复制。'); return; }
    selection.removeAllRanges();
  }
  toast('已复制任务 ID。','success');
}
function renderTaskTable(items) {
  if (!items.length) return renderEmpty('暂无集成任务', '暂无任务配置。');
  return `<div class="table-wrap"><table class="data-table task-table"><colgroup><col class="task-col-identity"><col class="task-col-source"><col class="task-col-target"><col class="task-col-actions"><col class="task-col-status"><col class="task-col-version"><col class="task-col-operation"></colgroup><thead><tr><th>任务 / 组织</th><th>来源实体</th><th>目标对象</th><th>动作链</th><th>状态</th><th>发布版本</th><th class="task-operation">操作</th></tr></thead><tbody>${items.map((task) => { const id=task.id||task.task_id||'', version=task.version??'', enabled=task.enabled===true||task.status==='enabled'; return `<tr><td class="task-identity" data-label="任务"><span>${showValue(task.name || task.task_name || task.business_no, '未命名任务')}</span>${taskIdentifier(id)}<small class="task-reference-label">${escapeHtml((task.target_options?.organization_ids||[]).map(oid=>{const o=state.data?.connections?.organizations?.find(o=>o.id===oid);return o?`${o.name} · ${o.code}`:'组织已失效';}).join('、')||'未选择组织')}</small></td><td class="task-source" data-label="来源"><span>${escapeHtml(taskSource(task))}</span></td><td data-label="目标"><code class="task-object" title="${escapeHtml(task.target_type||'')}">${escapeHtml(taskTarget(task))}</code></td><td data-label="动作"><span class="task-action-chain">${escapeHtml(taskActions(task))}</span></td><td data-label="状态"><span class="state-pill ${enabled?'state-enabled':'state-disabled'}">${statusLabel(task.enabled ?? task.status)}</span></td><td class="task-version" data-label="发布版本">${escapeHtml(publicationLabel(task))}${task.has_unpublished_changes?'<small class="task-draft-marker">草稿待发布</small>':''}${task.modified_at?taskModifiedTime(task):''}</td><td class="task-operation" data-label="操作"><div class="task-operation-actions">${task.initial_push_available===true?`<button type="button" class="table-action" data-task-action="initial-push" data-task-id="${escapeHtml(id)}">批量核对</button>`:''}${task.has_unpublished_changes?`<button type="button" class="table-action task-publish-action" data-task-action="publish" data-task-id="${escapeHtml(id)}" data-task-version="${escapeHtml(version)}" data-task-revision="${escapeHtml(task.revision)}">发布</button>`:''}<button type="button" class="icon-action" data-task-action="${enabled?'disable':'enable'}" ${task.published_version==null?'disabled':''} data-task-id="${escapeHtml(id)}" data-task-version="${escapeHtml(version)}" data-task-revision="${escapeHtml(task.revision)}" title="${task.published_version==null?'请先发布任务':enabled?'停用任务':'启用任务'}" aria-label="${task.published_version==null?'请先发布任务':enabled?'停用任务':'启用任务'}">${icon(enabled?'pause':'play',16)}</button><button type="button" class="icon-action" data-task-action="edit" data-task-id="${escapeHtml(id)}" title="编辑任务" aria-label="编辑任务">${icon('edit',16)}</button>${integrationHistoryLink('records', id, '执行记录', {className:'icon-action', content:icon('list',16)})}<button type="button" class="icon-action task-more" data-more-actions aria-expanded="false" aria-label="更多操作" title="更多操作">•••</button><div class="task-more-panel" popover="auto"><button type="button" class="icon-action" data-task-action="copy" data-task-id="${escapeHtml(id)}" data-task-version="${escapeHtml(version)}" data-task-revision="${escapeHtml(task.revision)}" title="复制任务" aria-label="复制任务">${icon('copy',16)}复制任务</button><button type="button" class="icon-action danger-action" data-task-action="delete" data-task-id="${escapeHtml(id)}" data-task-version="${escapeHtml(version)}" data-task-revision="${escapeHtml(task.revision)}" title="删除任务" aria-label="删除任务">${icon('delete',16)}删除任务</button></div></div></td></tr>`; }).join('')}</tbody></table></div>`;
}
async function connectionAction(button) {
  const kind=button.dataset.connectionKind, id=button.dataset.connectionId, action=button.dataset.connectionAction;
  const reload=reloadCurrentPage();button.disabled=true;
  try {
    const item=await api.integration.connection(kind,id);
    if(action!=='delete'){openConnectionEditor(kind,item,reload,{readOnly:action==='view',organizations:state.data.organizations});return;}
    const usage=await api.integration.connectionUsage(kind,id);
    if(!usage.can_delete){toast('不能删除仍被引用的连接。'+connectionUsageText(usage),'warning');return;}
    if(!await confirmAction({title:'删除'+(kind==='source'?'来源':'目标')+'连接',message:'确认删除“'+(item.name||id)+'”？仅删除连接配置，不删除任务历史、来源数据库或金蝶数据；保留恢复快照。',confirmText:'确认删除连接',tone:'warning'}))return;
    await api.integration.deleteConnection(kind,id,item.connection_revision);
    toast('连接已删除，历史与恢复快照已保留。','success');await reload();
  } catch(error){toast(error.message,'error');}
  finally{button.disabled=false;}
}

function renderSourceList(data, kind = 'source') {
  const items = data?.items || [];
  if (!items.length) return renderEmpty(kind === 'source' ? '暂无来源连接' : '暂无目标连接', '暂无连接配置。');
  const source=kind==='source';
  const byConnection=new Map();
  for(const org of data.organizations?.items||[]){
    const id=org[kind+'_id'];
    if(!id)continue;
    if(!byConnection.has(id))byConnection.set(id,[]);
    byConnection.get(id).push([org.name,org.code].filter(Boolean).join(' · '));
  }
  const cards=items.map(item=>{
    const address=source?[item.server,item.port].filter(Boolean).join(':'):item.base_url;
    const system=source?(item.kind||item.type||'SQL Server'):(item.system==='kingdee'?'金蝶云星空':item.system||'目标系统');
    const organizations=byConnection.get(item.id)?.join('、')||(data.organizations?'未绑定':'组织信息未加载');
    const actions=Object.entries({view:'查看',edit:'修改',delete:'删除'}).map(([action,label])=>
      `<button type="button" data-connection-action="${action}" data-connection-kind="${kind}" data-connection-id="${escapeHtml(item.id)}">${icon({view:'eye',edit:'edit',delete:'delete'}[action],15)}${label}</button>`).join('');
    const context=source?`<dt>数据库</dt><dd>${escapeHtml(item.database||'未配置')}</dd>`:
      `<dt>数据中心</dt><dd>${item.account_id?`<details><summary>核对 ID</summary><code>${escapeHtml(item.account_id)}</code></details>`:'未配置'}</dd>`;
    return `<article class="connection-card" data-binding-id="${escapeHtml(item.id)}">
      <header><span class="connection-symbol">${icon(source?'database':'link',19)}</span><h2>${escapeHtml(item.name||'未命名连接')}</h2><span class="connection-system">${escapeHtml(system)}</span></header>
      <dl><dt>所属组织</dt><dd>${escapeHtml(organizations)}</dd>
        <dt>${source?'服务器':'服务地址'}</dt><dd class="connection-address">${escapeHtml(address||'未配置')}</dd>${context}</dl>
      <footer><span class="credential-state${item.password_saved?' saved':''}">${item.password_saved?'凭据已保存':'凭据未保存'}</span><div>${actions}</div></footer>
    </article>`;
  });
  return `<div class="connection-cards" data-bindings="${kind}">${cards.join('')}</div>`;
}

function integrationHistoryLink(context, task, label, {className = 'button secondary', content = escapeHtml(label)} = {}) {
  const href = routeHash({module:'integration', context, task});
  return `<a class="${className}" data-module="integration" href="${escapeHtml(href)}" title="${escapeHtml(label)}" aria-label="${escapeHtml(label)}">${content}</a>`;
}
function renderIntegration() {
  if (!state.session.authenticated) return renderError(new ApiError('', {status: 401, code: 'auth_required'}));
  const items = Array.isArray(state.data?.items) ? state.data.items : [];
  const refreshButton = '<button type="button" class="button secondary" data-action="refresh">刷新</button>';
  if (state.context === 'overview') return renderApiDocs('integration');
  if (state.context === 'organizations') return pageFrame('组织管理','',renderOrganizations(state.data),refreshButton+'<button class="button primary" data-action="org-new">新增组织</button>','directory-page');
  if (state.context === 'sources') return pageFrame('来源链接', '来源连接、真实目录发现与只读凭据维护', renderSourceList(state.data, 'source'), '<button type="button" class="button secondary" data-action="refresh">刷新</button><button type="button" class="button primary" data-action="new-source-connection">新增来源连接</button>','directory-page');
  if (state.context === 'targets') return pageFrame('目标链接', '目标账套、连接测试与凭据维护', renderSourceList(state.data, 'target'), '<button type="button" class="button secondary" data-action="refresh">刷新</button><button type="button" class="button primary" data-action="new-target-connection">新增目标连接</button>','directory-page');
  const task = state.integrationTaskId;
  if (state.context === 'records') return pageFrame('执行记录', '按原投递命令查询目标状态。', renderIntegrationRecords(state.data),
    integrationHistoryLink('logs', task, '任务活动') + refreshButton);
  if (state.context === 'logs') return pageFrame(task ? '任务活动' : '任务日志', '查看预检与投递摘要；核查目标状态请打开执行记录。', renderLogTable(state.data, 'integration'),
    (task ? integrationHistoryLink('records', task, '执行记录') + integrationHistoryLink('logs', '', '查看全部日志') : '') + refreshButton);
  const filtered=filterTasks(items,state.integrationTaskFilters,integrationTypeLabels,state.data?.connections);
  const customerAction=items.some(t=>t.target_type==='customer'||t.id==='nx-110-customer')?'':'<button type="button" class="button secondary" data-action="customer-draft" title="从 SDC 模板 110 创建未发布的客户任务">补齐客户任务</button>';
  return pageFrame('任务列表', '来源、映射、目标与动作链', '<section class="task-table-panel"><div id="task-advanced-filters"></div><div data-task-filter-results>' + renderTaskResults(filtered,items.length) + '</div></section>', '<span class="task-filter-count" data-task-filter-count role="status">' + filtered.length + ' / ' + items.length + ' 项</span><div data-task-filters></div><button type="button" class="button secondary" data-action="refresh">刷新</button>'+customerAction+'<button type="button" class="button primary" data-action="new-task">新建任务</button>', 'task-list-page');
}
function renderTaskResults(items,total) {
  return !items.length&&total ? renderEmpty('没有匹配的任务','请调整组织分类或搜索条件。') : renderTaskTable(items);
}
function renderContent() {
  if(disposeTaskFilters){disposeTaskFilters();disposeTaskFilters=null;}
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
  else if (isBusinessModule(state.module)) {
    const data=state.data;
    if(data?.noAccess)target.innerHTML=renderEmpty('暂无业务授权','请联系管理员分配任务、来源或目标权限。');
    else if(state.module==='sync'&&state.context==='tasks') {
      target.innerHTML=renderSyncWorkspace(data);
      mountSyncWorkspace(target,data);
    } else if(state.module==='dingtalk'&&state.context==='people') {
      target.innerHTML=renderDirectory(data);
      mountDirectory(target,data);
    } else target.innerHTML=renderCollection(data,state.context);
    applyActionIcons(target);applyCollectionPermissions(target,data);
  }
  else if (state.module === 'integration') target.innerHTML = renderIntegration();
  else target.innerHTML = renderSystem();

  const filtersHost=target.querySelector('[data-task-filters]');
  if(filtersHost){
    const items=Array.isArray(state.data?.items)?state.data.items:[];
    disposeTaskFilters=mountTaskFilters(filtersHost,{advancedHost:target.querySelector('#task-advanced-filters'),items,filters:state.integrationTaskFilters,connections:state.data?.connections,onChange:filters=>{
      state.integrationTaskFilters=filters;
      const filtered=filterTasks(items,filters,integrationTypeLabels,state.data?.connections);
      target.querySelector('[data-task-filter-results]').innerHTML=renderTaskResults(filtered,items.length);
      target.querySelector('[data-task-filter-count]').textContent=`${filtered.length} / ${items.length} 项`;
    }});
  }
}
// This dispatcher contains page reads only. Writes keep their own lifetime and feedback.
async function readPage(module, context, task, hours) {
  let data = null;
  if (module === 'home') data = await request(`/v1/workspace/dashboard?hours=${hours}`);
  if (module === 'system') data = null;
  if (module === 'ocr') {
    if (context === 'templates') data = await api.ocr.templates(true);
    else if (context === 'logs') data = {calls: await api.ocr.logs(), templates: await api.ocr.templateLogs()};
    else data = await api.ocr.templates(true);
  }
  if (isBusinessModule(module)) {
    if(state.session.role==='collection'&&!state.session.domains?.length)return {noAccess:true};
    const shared=context==='principals';
    const read=name=>request('/v1/collection/'+name+(shared?'':'?domain='+module));
    const showTasks=shared||['tasks','runs','apis'].includes(context);
    const [adapters,tasks,resources,runs,permissions,principals,gatewayActions] = await Promise.all([
      context==='tasks'?read('adapters'):null,showTasks?read('tasks'):{items:[]},
      ['runs','apis'].includes(context)?{}:read('resources'),
      context==='runs'||(module==='sync'&&context==='tasks')?read('runs'):{items:[]},
      request('/v1/collection/permissions'),shared?read('principals'):null,
      context==='apis'?request('/v1/gateway/actions'):Promise.resolve(null)
    ]);
    data={domain:module,adapters,tasks,resources,runs,permissions,principals,gatewayActions};
  }

  if (module === 'integration') {
    if (context === 'overview') data = {};
    else if (context === 'tasks') {
      const [tasks,orgs] = await Promise.all([api.integration.tasks(),api.integration.organizations()]);
      data = {...tasks,connections:{organizations:orgs.items}};
    }
    else if (context === 'organizations') {
      const [orgs,sources,targets]=await Promise.all([api.integration.organizations(),api.integration.sources(),api.integration.targets()]);
      data={...orgs,sources:sources.items,targets:targets.items};
    } else if (context === 'sources'||context === 'targets') {
      const [connections,organizations]=await Promise.all([api.integration[context](),api.integration.organizations().catch(()=>null)]);
      data={...connections,organizations};
    }
    else if (context === 'logs') data = await api.integration.logs(task ? 200 : 100);
    else if (context === 'records') data = await api.integration.dispatchRecords(task);
  }
  return data;
}

async function loadModule({background=false,coalesce=false}={}) {
  const permitted=allowedRoute(state.session,navigation.route);if(routeHash(permitted)!==routeHash(navigation.route)){navigation.navigate(permitted,{replace:true});return;}
  const viewAtStart = capturePageView() || navigation.view;
  const sequence = ++state.loadSequence;
  pendingScroll = null;
  if (!coalesce && !background) routeReads.clear();
  const {module, context, integrationTaskId:task, dashboardHours:hours} = state;
  const routeKey = routeHash(navigation.route);
  state.error = null;
  if (gatewayView) { gatewayView.dispose(); gatewayView = null; }
  const gatewaySequence = ++gatewayMountSequence;
  if (!state.session.authenticated) { state.loading = false; renderContent(); setStatus('需要登录', `请登录后读取 ${modules[module].title}`); return; }
  if (!background) { state.loading = true; renderContent(); }
  try {
    let data = null;
    if (module === 'gateway') {
      const { mountGateway } = await import('./gateway/workspace.js');
      if (sequence !== state.loadSequence) return;
      const view = mountGateway($('#content-area'), {request: gatewayRequest, context, view: viewAtStart.gateway, editor: navigation.route.editor, onOpenEditor: id => navigation.navigate({module:'gateway', context:'apis', editor:id}), onBack: () => navigation.back(), onNavigate: context => navigation.navigate({module:'gateway', context})});
      if (gatewaySequence !== gatewayMountSequence || state.module !== 'gateway') { view.dispose(); return; }
      gatewayView = view;
      await view.ready;
      if (gatewayView !== view || sequence !== state.loadSequence) return;
      state.loading = false; renderedLoad = sequence; restorePageView(viewAtStart);
      setStatus('网关工作区', '独立模块，异常不影响其他工具'); return;
    }
    const read = () => readPage(module, context, task, hours);
    data = await (coalesce ? routeReads.run(JSON.stringify([routeKey,hours]), read) : read());
    if (sequence !== state.loadSequence || module !== state.module || context !== state.context) return;
    if (module === 'home') state.dashboardStale = false;
    const viewAtCommit = background ? captureScroll() : viewAtStart;
    state.data = data; state.loading = false; renderContent(); renderedLoad = sequence; restorePageView(viewAtCommit);
    setStatus('就绪', `${modules[module].title} 已加载`);
  } catch (error) {
    if (sequence !== state.loadSequence || module !== state.module || context !== state.context) return;
    if (background && module === 'home' && state.data && error.status !== 401) { const view = captureScroll(); state.dashboardStale=true; renderContent(); renderedLoad=sequence; restorePageView(view); return; }
    state.loading = false; state.error = error; renderContent();
    if (module === 'gateway') { setStatus('网关异常', '独立页面加载失败，其他工具仍可使用'); }
    else { setStatus('服务异常', error.message); if (error.status !== 401) toast(error.message, 'error'); }
  }
}
async function gatewayRequest(path, options) {
  // Gateway disposal may abort reads, never a submitted mutation.
  if (!options?.method || /^(GET|HEAD)$/i.test(options.method)) return request(path, options);
  const writeOptions = {...options};
  delete writeOptions.signal;
  gatewayWrites++;
  try { return await request(path, writeOptions); }
  finally { gatewayWrites--; }
}
async function refresh() {
  const routeKey=routeHash(navigation.route), sequence=state.loadSequence;
  let statusError = null;
  try { state.service = await api.status(); } catch (error) { state.service = { ready: false }; statusError = error; }
  if(sequence!==state.loadSequence || routeKey!==routeHash(navigation.route))return;
  if (gatewayWrites || gatewayView?.needsProtection()) return;
  const loading = loadModule(), refreshSequence = state.loadSequence;
  await loading;
  if(refreshSequence!==state.loadSequence)return;
  updateConnectionIndicator();
  // A successful directory refresh is already visible. Don't carry a success toast over the next dialog.
  if(!statusError&&state.module==='integration'&&['sources','targets','organizations'].includes(state.context))return;
  if (!state.error) toast(statusError ? '服务状态刷新失败：' + statusError.message : '刷新完成。', statusError ? 'error' : 'success');
}
function updateConnectionIndicator() {
  const ready = state.service?.ready === true;
  $('#connection-indicator').innerHTML = `<i aria-hidden="true" class="status-dot ${ready ? 'status-dot-success' : 'status-dot-muted'}"></i><span>${ready ? '服务就绪' : '服务未检查'}</span>`;
}
function openLogin(message = '') {
  state.loadSequence++; gatewayMountSequence++;
  routeReads.clear(); shell.closeDrawer({focus:false}); shell.closeFlyout({focus:false}); shell.closeAccount();
  gatewayView?.dispose(); gatewayView = null;
  state.session = {authenticated: false}; state.data = null; state.error = null;
  state.ocrResult = null;
  state.loading = false;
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
    state.session = await withDomains(await login($('#login-username').value.trim(), password));
    if (!state.session.authenticated || !['admin','collection'].includes(state.session.role)) { clearAuthentication(); state.session = {authenticated:false}; throw new Error('此账户不能登录工作台，请使用管理员或业务账户。'); }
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
  const action=button.dataset.taskAction,id=button.dataset.taskId;
  if(!id||button.disabled)return;
  const task=state.data?.items?.find(item=>item.id===id);
  if(!task){toast('任务列表已改变，请刷新。','warning');return;}
  const reload=reloadCurrentPage(),scope='';
  if(action==='initial-push'){
    if(task.has_unpublished_changes||task.published_version==null||!task.enabled){toast('批量核对使用已发布且启用的主数据任务，请先发布草稿并启用任务。','warning');return;}
    button.disabled=true;
    try{const {openInitialPush}=await import('./initial-push.js');await openInitialPush(id);}catch(error){toast(error.message,'error');}finally{button.disabled=false;}
    return;
  }
  if(action==='publish'){
    button.disabled=true;
    try{
      if(!await confirmAction({title:'发布集成任务',message:`${scope}发布“${task.name||id}”的已保存草稿？校验通过后执行配置生效，${task.enabled?'任务保持启用':'任务仍停用，需另外启用'}。`,confirmText:'确认发布',tone:'warning'}))return;
      const result=await api.integration.publish(id,publicationPayload(task));
      toast(`已发布 ${publicationLabel(result)} · ${result.enabled?'运行中':'未启用'}`,'success');
      await reload();
    }catch(error){
      toast(error.message,'error');
      if(/组织|连接|数据中心|org_code/.test(error.message))await openTaskEditor(id,reload,error.message).catch(e=>toast(e.message,'error'));
    }finally{button.disabled=false;}
    return;
  }
  if(action==='copy'){
    button.disabled=true;
    try{
      if(!await confirmAction({title:'复制集成任务',
        message:scope+'确认复制“'+(task.name||id)+'”？将生成独立任务 ID，名称追加“（副本）”，副本为未发布草稿，默认停用。复制当前已保存草稿的来源、目标和映射配置，不复制执行历史或已确认核查结果。',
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
      const confirmed=await confirmAction({title:'删除集成任务',
        message:scope+'确认删除“'+(task.name||id)+'”（'+id+'）？删除后不再接受该任务的新触发。仅删除任务配置，保留执行历史、命令审计和恢复快照；不会删除来源数据或金蝶单据。页面不能直接撤销。',
        confirmText:'确认删除任务',tone:'warning'});
      if(!confirmed)return;
      await api.integration.deleteTask(id,Number(button.dataset.taskVersion),Number(button.dataset.taskRevision));
      toast('任务配置已删除；执行历史与恢复快照已保留。','success');
      await reload();
    }catch(error){toast(error.message,'error');}
    finally{button.disabled=false;}
    return;
  }
  if(action==='edit')return openTaskEditor(id,reload).catch(error=>toast(error.message,'error'));
  if(action==='enable'||action==='disable'){
    const enabling=action==='enable';
    const confirmed=await confirmAction({
      title: enabling?'启用集成任务':'停用集成任务',
      message: scope+(enabling?'仅启用当前已发布配置，不会发布草稿；启用后可被 NX 触发执行。':'停用当前已发布配置后不会再接受新的 NX 触发，已有执行记录不受影响。'),
      confirmText: enabling?'确认启用':'确认停用',
      tone: enabling?'warning':'info',
    });
    if(!confirmed)return;
    button.disabled=true;
    try{const result=await api.integration.setStatus(id,enabling?'enabled':'disabled',Number(button.dataset.taskVersion),Number(button.dataset.taskRevision));toast(enabling?'任务已启用':'任务已停用','success');await reload();return result;}
    catch(error){button.disabled=false;toast(error.message,'error');}
  }
}

async function handleAction(action, source = null) {
  if(action.startsWith('collection-')&&!actionAllowed(state.data,action,source?.dataset||{})){toast('当前账户没有此操作或对象权限，请刷新授权状态。','warning');return;}
  if(action==='collection-task-logs'){const task=(state.data?.tasks?.items||[]).find(item=>item.id===source.dataset.collectionId);if(!task)return;return openTaskLogs({taskId:task.id,taskName:task.draft?.name||task.id,load:()=>request('/v1/collection/runs?domain='+state.module)});}
  if(action==='collection-backup-plan')return openCollectionBackupPlan(reloadCurrentPage());
  if(action==='collection-public-receipts')return openCollectionReceipts(state.module);
  if(action==='collection-principal-audit')return openPrincipalAudit();
  if(action==='collection-principal-audit-archive')return archivePrincipalAudit(reloadCurrentPage()).catch(error=>toast(error.message,'error'));
  if(action==='collection-principal-new')return openPrincipalEditor(state.data,null,reloadCurrentPage());
  if(action==='collection-principal-edit')return openPrincipalEditor(state.data,state.data.principals.items.find(v=>v.id===source.dataset.id),reloadCurrentPage());
  if(action==='collection-principal-archive')return archivePrincipal(state.data,source.dataset.id,reloadCurrentPage()).catch(error=>toast(error.message,'error'));

  if (action === 'login') return openLogin();
  if (action === 'logout') { try { await logout(); openLogin(); toast('已退出工作台', 'success'); } catch (error) { toast(error.message, 'error'); } return; }
  if (action === 'refresh') { if (gatewayWrites || gatewayView?.needsProtection()) { toast('请先处理当前页的修改或等待操作完成。', 'warning'); return; } return refresh(); }
  if (action === 'dashboard-window') {state.dashboardHours=Number(source?.dataset.hours)===1?1:24; return loadModule();}
  if (action === 'collection-resource-new'&&source.dataset.kind==='databases') return openDatabaseResource(state.data,null,reloadCurrentPage());
  if (action === 'collection-resource-edit'&&source.dataset.kind==='databases') return openDatabaseResource(state.data,state.data?.resources?.databases?.find(r=>r.id===source.dataset.id),reloadCurrentPage());
  if (action === 'collection-database-new') return openDatabaseDraft(editorData(state.data),null,reloadCurrentPage());
  if (action === 'collection-database-copy') {const original=state.data?.tasks?.items?.find(t=>t.id===source.dataset.collectionId);if(original)return openDatabaseDraft(editorData(state.data),{draft:{...original.draft,name:original.draft.name+'（副本）'},releases:[]},reloadCurrentPage());return;}
  if (action === 'collection-database-progress') return openDatabaseProgress(state.data,state.data?.tasks?.items?.find(t=>t.id===source.dataset.collectionId),reloadCurrentPage());
  if (action === 'collection-database-test') {source.disabled=true;try{const result=await request('/v1/collection/databases/test?identifier='+encodeURIComponent(source.dataset.id),{method:'POST'});toast(result.message,'success');}catch(error){toast(error.message,'error');}finally{source.disabled=false;}return;}
  if (action === 'collection-retired-cleanup') return openRetiredCollectionCleanup(reloadCurrentPage());
  if (action === 'collection-table-ddl') return previewCollectionSchema(state.data,state.data?.tasks?.items?.find(t=>t.id===source.dataset.collectionId));
  if (action === 'collection-credential-audit') return openCredentialAudit(source.dataset.kind);
  if (action === 'collection-credential-rotate'||action === 'collection-credential-history') return openCredentialManagement(source.dataset.kind,source.dataset.id,reloadCurrentPage(),action === 'collection-credential-history');
  if (action === 'collection-resource-new') return openCollectionResource(state.data,source.dataset.kind,null,reloadCurrentPage());
  if (action === 'collection-resource-edit') {const kind=source.dataset.kind,item=state.data?.resources?.[kind]?.find(r=>r.id===source.dataset.id);if(item)return openCollectionResource(state.data,kind,item,reloadCurrentPage());return;}
  if (action === 'collection-resource-delete') return deleteCollectionResource(state.data,source.dataset.kind,source.dataset.id,reloadCurrentPage()).catch(error=>toast(error.message,'error'));
  if (action === 'collection-target-backup') return openTargetBackup(source.dataset.id);
  if (action === 'collection-target-ddl') return previewTargetDDL(source.dataset.id,state.data.permissions);
  if (action === 'collection-application-test') {source.disabled=true;try{const result=await request('/v1/collection/applications/test?identifier='+encodeURIComponent(source.dataset.id),{method:'POST'});toast(result.message,result.authorized?'success':'error');}catch(error){toast(error.message,'error');}finally{source.disabled=false;}return;}
  if (action === 'collection-target-test') {source.disabled=true;try{const result=await request('/v1/collection/targets/test?identifier='+encodeURIComponent(source.dataset.id),{method:'POST'});toast(result.message,result.connected?'success':'error');}catch(error){toast(error.message,'error');}finally{source.disabled=false;}return;}
  if (action === 'collection-schedule') return scheduleCollectionTask(state.data,source.dataset.collectionId,reloadCurrentPage()).catch(error=>toast(error.message,'error'));
  if (action === 'collection-publish') return publishCollectionTask(state.data,source.dataset.collectionId,reloadCurrentPage()).catch(error=>toast(error.message,'error'));
  if (action === 'collection-run') return runCollectionTask(state.data,source.dataset.collectionId,state.module==='sync'?reloadCurrentPage():()=>navigation.navigate({module:'dingtalk',context:'runs'})).catch(error=>toast(error.message,'error'));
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
    await request('/v1/collection/checkpoints/item?identifier='+encodeURIComponent(source.dataset.collectionId),{method:'DELETE',body:JSON.stringify({expected_revision:state.data.tasks.revision})});return reloadCurrentPage()();
  }
  if (action === 'collection-new') return openCollectionDraft(editorData(state.data),null,reloadCurrentPage());
  if (action === 'collection-edit') {const item=state.data?.tasks?.items?.find(t=>t.id===source?.dataset.collectionId);if(item)return item.draft.source.kind==='database.reader'?openDatabaseDraft(editorData(state.data),item,reloadCurrentPage()):openCollectionDraft(editorData(state.data),item,reloadCurrentPage());return;}
  if (action === 'collection-archives') return openCollectionArchives(state.module);
  if (action === 'collection-archive') return archiveCollectionDraft(state.data,source?.dataset.collectionId,reloadCurrentPage()).catch(error=>toast(error.message,'error'));
  if(action.startsWith('org-')&&state.module==='integration'&&state.context==='organizations')return manageOrganization(action,source?.dataset.id,state.data,reloadCurrentPage(),openTaskEditor,protectedTaskId).catch(error=>toast(error.message,'error'));
  if (action === 'new-task'||action === 'customer-draft')return openNewTaskEditor(reloadCurrentPage(),action==='customer-draft').catch(error=>toast(error.message,'error'));
  if (action === 'new-source-connection'||action==='new-target-connection'){
    if(!state.data.organizations?.items?.length){toast('请先在组织管理中创建组织分类。','warning');return;}
    return openConnectionEditor(action==='new-source-connection'?'source':'target', null, reloadCurrentPage(),{organizations:state.data.organizations});
  }
  if(action==='module-reference')return openModuleReference(state.data?.gatewayActions?.items?.find(item=>item.id===source.dataset.id));
  if (action === 'api-example') { openApiExampleModal(source?.dataset?.apiModule || '', Number(source?.dataset?.apiIndex || 0)); return; }
  if (action === 'ocr-template-create') return openOcrTemplateEditor(null, reloadCurrentPage());
  if (action === 'ocr-template-edit') { const item = (state.data?.items || []).find((row) => row.id === source?.dataset?.templateId); if (item) return openOcrTemplateEditor(item, reloadCurrentPage()); }
}

document.addEventListener('submit', (event) => {
  if (event.target.id === 'ocr-form') { handleOcrSubmit(event); return; }
});
document.addEventListener('click', (event) => {
  if (event.target.closest('[data-action=refresh], [data-action=logout]') && !canLeavePage()) { event.preventDefault(); event.stopImmediatePropagation(); }
}, true);
document.addEventListener('click', (event) => {
  if (event.target.closest('[data-navigation-back]')) {
    event.preventDefault();
    if(state.session.role==='collection'&&routeHash(allowedRoute(state.session,navigation.parent))!==routeHash(navigation.parent))navigation.navigate(allowedRoute(state.session,navigation.parent),{replace:true});else navigation.back();
    return;
  }
  const link = event.target.closest('[data-module]');
  if (link) {
    // Real anchors support copy-link/new-tab; ordinary activation uses guarded history.
    if (link.matches('a[href]') && (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)) return;
    event.preventDefault();
    const {module, context} = link.dataset;
    const href = link.getAttribute('href');
    const route = allowedRoute(state.session, href?.startsWith('#') ? parseRoute(href) : context ? {module, context} : moduleLanding(module));
    if (routeHash(route) === routeHash(navigation.route)) {
      shell.closeDrawer(); shell.closeFlyout(); shell.closeAccount({focus:true});
    } else navigation.navigate(route);
    return;
  }
  const copyId=event.target.closest('[data-copy-task-id]');
  if(copyId){void copyTaskIdentifier(copyId);return;}
  const more=event.target.closest('[data-more-actions]');
  if(more){
    const panel=more.nextElementSibling;
    if(panel.matches(':popover-open')){panel.hidePopover();return;}
    const anchor=more.getBoundingClientRect();
    panel.ontoggle=()=>more.setAttribute('aria-expanded',String(panel.matches(':popover-open')));
    panel.showPopover();
    const top=anchor.bottom+panel.offsetHeight+8>innerHeight?anchor.top-panel.offsetHeight-4:anchor.bottom+4;
    Object.assign(panel.style,{top:Math.max(4,top)+'px',left:Math.max(4,anchor.right-panel.offsetWidth)+'px'});
    panel.querySelector('button').focus();
    return;
  }
  const taskAction = event.target.closest('[data-task-action]');
  if(taskAction)taskAction.closest('[popover]')?.hidePopover();
  if (taskAction) { handleTaskOperation(taskAction); return; }
  const commandReview = event.target.closest('[data-command-review]');
  if (commandReview && state.module === 'integration' && state.context === 'records' && state.integrationTaskId) {
    openCommandReview(state.integrationTaskId, commandReview.dataset.commandReview);
    return;
  }
  const action = event.target.closest('[data-action]');
  if (action) { handleAction(action.dataset.action, action); return; }
  const task = event.target.closest('[data-task-id]');
  if (task) { openTaskEditor(task.dataset.taskId, reloadCurrentPage()).catch((error) => toast(error.message, 'error')); return; }
  const connection = event.target.closest('[data-connection-id]');
  if (connection) { void connectionAction(connection); return; }
});
window.addEventListener('beforeunload', (event) => {
  navigation.checkpoint();
  if (gatewayWrites || taskEditorNeedsProtection() || gatewayView?.needsProtection() || document.querySelector('dialog[data-dirty="true"], dialog[aria-busy="true"]')) { event.preventDefault(); event.returnValue = ''; }
});

// Poll only an active queue, never a hidden tab, a wizard or a user typing a filter.
let queueRefreshing=false;
const queueIdle=()=>state.module==='sync'&&state.context==='tasks'&&state.session.authenticated&&!state.loading&&
  document.visibilityState==='visible'&&!document.querySelector('dialog[open]')&&!document.activeElement?.matches('input,textarea,select,[contenteditable]');
setInterval(async()=>{
  if(queueRefreshing||!queueIdle()||!state.data?.runs?.items?.some(run=>['queued','running','cancelling'].includes(run.status)))return;
  queueRefreshing=true;
  const sequence=state.loadSequence;
  try{
    const runs=await request('/v1/collection/runs?domain=sync');
    if(sequence!==state.loadSequence||!queueIdle())return;
    const view=captureScroll();state.data.runs=runs;renderContent();restorePageView(view);
  }catch(error){if(error.status===401&&sequence===state.loadSequence)openLogin();}
  finally{queueRefreshing=false;}
},5000);

setInterval(() => {
  if (state.session.authenticated && document.visibilityState === 'visible') api.session().catch(() => {});
  if (state.module === 'home' && state.session.authenticated && !state.loading && document.visibilityState === 'visible') loadModule({background:true});
}, 30000);

async function withDomains(session) {
  if(session.authenticated&&session.role==='collection') {
    const {domains}=await request('/v1/collection/permissions');
    return {...session,domains};
  }
  return session;
}
(async function bootstrap() {
  state.module=navigation.route.module; state.context=navigation.route.context;
  state.integrationTaskId=navigation.route.module==='integration'?navigation.route.task||'':'';
  try { state.session = await withDomains(await api.session()); }
  catch (error) { openLogin(error.status === 401 ? '' : '无法验证登录状态，请检查服务后重试登录。'); return; }
  if (!state.session.authenticated) { openLogin(); return; }
  try { state.service = await api.status(); } catch (error) { state.service = {ready: false}; }
  if (!state.session.authenticated) return;
  showAuthenticationGate(true);
  updateConnectionIndicator();
  const permitted=allowedRoute(state.session,navigation.route);
  if(routeHash(permitted)!==routeHash(navigation.route)){navigation.navigate(permitted,{replace:true});return;}
  renderSidebar();
  await loadModule({coalesce:true});
})();
