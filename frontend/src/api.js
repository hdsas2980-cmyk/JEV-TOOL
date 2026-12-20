import {setNotificationPreferences} from './notification-preferences.js';
const API_BASE = globalThis.window?.__JEV_CONFIG__?.apiBase || '';

export class ApiError extends Error {
  constructor(message, {status = 0, code = 'network', details = null} = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

let csrfToken = null;
let accessToken = null;
let authGeneration = 0;
let authenticatedSession = false;
export function clearAuthentication() {
  csrfToken = null; accessToken = null; authenticatedSession = false; authGeneration++;
}

async function parseResponse(response) {
  const text = await response.text();
  if (!text) return null;
  try { return JSON.parse(text); } catch { return { detail: text }; }
}

export function responseErrorMessage(payload, status = 0) {
  if (typeof payload?.detail === 'string' && payload.detail.trim()) return payload.detail.trim();
  if (typeof payload?.message === 'string' && payload.message.trim()) return payload.message.trim();
  const errors = Array.isArray(payload?.errors) ? payload.errors.filter(item => typeof item === 'string' && item.trim()) : [];
  if (errors.length) return errors.join('；');
  const issues = Array.isArray(payload?.issues) ? payload.issues.map(item => item?.message).filter(item => typeof item === 'string' && item.trim()) : [];
  if (issues.length) return issues.join('；');
  return status ? `HTTP ${status}` : '请求失败。';
}

export async function request(path, options = {}) {
  const generation = authGeneration;
  const {cookieOnly = false, ...fetchOptions} = options;
  const headers = new Headers(options.headers || {});
  const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;
  if (options.body && !isFormData && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
  if (csrfToken && !headers.has('X-JEV-CSRF')) headers.set('X-JEV-CSRF', csrfToken);
  if (cookieOnly) headers.delete('Authorization');
  if (!cookieOnly && accessToken && !headers.has('Authorization')) headers.set('Authorization', `Bearer ${accessToken}`);
  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...fetchOptions,
      headers,
      credentials: 'same-origin',
      cache: 'no-store'
    });
  } catch (error) {
    throw new ApiError('无法连接工作台服务。', {code: 'network', details: error});
  }
  const payload = await parseResponse(response);
  if (!response.ok) {
    if (response.status === 401 && authenticatedSession && generation === authGeneration && path !== '/v1/auth/login') {
      clearAuthentication();
      globalThis.window?.dispatchEvent(new Event('jev:authentication-required'));
    }
    const detail = responseErrorMessage(payload, response.status);
    const code = response.status === 401 ? 'auth_required' : (payload?.error || payload?.code || 'api');
    throw new ApiError(detail, {status: response.status, code, details: payload});
  }
  return payload;
}

export async function getSession() {
  const generation = authGeneration;
  const session = await request('/v1/workspace/session', {cookieOnly: true});
  if (generation !== authGeneration) return {authenticated: authenticatedSession};
  if (authenticatedSession && !session?.authenticated) {
    clearAuthentication();
    globalThis.window?.dispatchEvent(new Event('jev:authentication-required'));
  }
  setNotificationPreferences(session?.ui_preferences);
  authenticatedSession = session?.authenticated === true;
  if (accessToken !== (session?.access_token || null)) authGeneration++;
  csrfToken = session?.csrf_token || null;
  accessToken = session?.access_token || null;
  return session;
}

export async function login(username, password) {
  const session = await request('/v1/auth/login', {method: 'POST', body: JSON.stringify({username, password})});
  // Verify the browser really retained the HttpOnly cookie. A Bearer echo would
  // mask blocked Secure cookies on LAN HTTP and fail on the next page reload.
  try {
    const restored = await request('/v1/workspace/session', {cookieOnly: true});
    if (!restored?.authenticated || !session?.access_token || restored.access_token !== session.access_token) {
      throw new ApiError('浏览器未能保存登录会话。使用局域网 HTTP 时，请管理员在本机控制台“系统设置”取消“仅HTTPS传输管理会话”，保存并重启服务；要求 HTTPS 的部署请改用 HTTPS 地址。若仍失败，请检查浏览器是否允许本站 Cookie。', {code: 'session_cookie_unavailable'});
    }
  } catch (error) {
    clearAuthentication();
    throw error;
  }
  setNotificationPreferences(session?.ui_preferences);
  authenticatedSession = session?.authenticated === true;
  if (accessToken !== (session?.access_token || null)) authGeneration++;
  csrfToken = session?.csrf_token || null;
  accessToken = session?.access_token || null;
  return session;
}

export async function logout() {
  const result = await request('/v1/workspace/logout', {method: 'POST'});
  clearAuthentication();
  return result;
}

export const api = {
  status: () => request('/v1/workspace/status'),
  session: getSession,
  login,
  logout,
  integration: {
    status: () => request('/v1/integration/status'),
    logs: (limit = 100) => request(`/v1/integration/logs?limit=${encodeURIComponent(limit)}`),
    tasks: () => request('/v1/integration/tasks'),
    initialPush: (id, page) => request(`/v1/integration/tasks/${encodeURIComponent(id)}/initial-push`,
      page ? {method:'POST', body:JSON.stringify(page)} : {}),
    copyTask: (id, expected_version, expected_revision) => request(
      '/v1/integration/tasks/' + encodeURIComponent(id) + '/copy',
      {method: 'POST', body: JSON.stringify({expected_version, expected_revision})}),
    deleteTask: (id, expected_version, expected_revision) => request(`/v1/integration/tasks/${encodeURIComponent(id)}?expected_version=${encodeURIComponent(expected_version)}&expected_revision=${encodeURIComponent(expected_revision)}`, {method: 'DELETE'}),
    task: (id) => request(`/v1/integration/tasks/${encodeURIComponent(id)}`),
    createTask: (config) => request('/v1/integration/tasks', {method: 'POST', body: JSON.stringify(config)}),
    organizations: () => request('/v1/integration/organizations'),
    saveOrganization: (id,payload) => request('/v1/integration/organizations'+(id?'/'+encodeURIComponent(id):''),{method:id?'PUT':'POST',body:JSON.stringify(payload)}),
    deleteOrganization: (id,revision) => request(`/v1/integration/organizations/${encodeURIComponent(id)}?revision=${encodeURIComponent(revision)}`,{method:'DELETE'}),
    sources: () => request('/v1/integration/sources'),
    source: (id) => request(`/v1/integration/sources/${encodeURIComponent(id)}`),
    sourceTables: (id) => request(`/v1/integration/sources/${encodeURIComponent(id)}/tables`),
    sourceColumns: (id, schema, table) => request(`/v1/integration/sources/${encodeURIComponent(id)}/columns?schema=${encodeURIComponent(schema)}&table=${encodeURIComponent(table)}`),
    discoverDatabases: (config, password = '') => request('/v1/integration/sources/discover-databases', {method: 'POST', body: JSON.stringify({config, password})}),
    saveSource: (id, config, password = '', options = {}) => request(`/v1/integration/sources/${encodeURIComponent(id)}`, {method: 'PUT', body: JSON.stringify({config, password, ...options})}),
    nxTokenSyncStatus: (id) => request(`/v1/integration/sources/${encodeURIComponent(id)}/nx-token-sync`),
    refreshNxToken: (id) => request(`/v1/integration/sources/${encodeURIComponent(id)}/nx-token-sync/refresh`, {method:'POST', body: JSON.stringify({})}),
    connectionUsage: (kind, id) => request(`/v1/integration/${kind === 'source' ? 'sources' : 'targets'}/${encodeURIComponent(id)}/usage`),
    connection: (kind, id) => request(`/v1/integration/${kind === 'source' ? 'sources' : 'targets'}/${encodeURIComponent(id)}`),
    deleteConnection: (kind, id, revision) => request(`/v1/integration/${kind === 'source' ? 'sources' : 'targets'}/${encodeURIComponent(id)}?expected_revision=${encodeURIComponent(revision)}`, {method:'DELETE'}),
    targets: () => request('/v1/integration/targets'),
    targetOrganizations: (id) => request(`/v1/integration/targets/${encodeURIComponent(id)}/organizations`),
    discoverAccounts: (base_url, system) => request('/v1/integration/targets/discover-accounts', {method: 'POST', body: JSON.stringify({base_url, system})}),
    testTarget: (config, password = '') => request('/v1/integration/targets/test', {method: 'POST', body: JSON.stringify({config, password})}),
    saveTarget: (id, config, password = '', options = {}) => request(`/v1/integration/targets/${encodeURIComponent(id)}`, {method: 'PUT', body: JSON.stringify({config, password, ...options})}),
    catalog: () => request('/v1/integration/catalog'),
    parseExpression: (expression, filterContext) => request('/v1/integration/expressions/parse', {method: 'POST', body: JSON.stringify({expression, filter_context: filterContext})}),
    targetLicenses: data => request('/v1/integration/target-licenses',{method:'POST',body:JSON.stringify(data)}),
    targetDirectory: params => request('/v1/integration/target-directory?'+new URLSearchParams(params)),
    targetFields: (config) => request('/v1/integration/tasks/target-fields', {method:'POST',body:JSON.stringify(config)}),
    dependencies: (config) => request('/v1/integration/tasks/dependencies', {method: 'POST', body: JSON.stringify(config)}),
    validate: (config) => request('/v1/integration/tasks/validate', {method: 'POST', body: JSON.stringify(config)}),
    save: (id, config) => request(`/v1/integration/tasks/${encodeURIComponent(id)}`, {method: 'PUT', body: JSON.stringify(config)}),
    published: (id) => request(`/v1/integration/tasks/${encodeURIComponent(id)}/published`),
    publish: (id, payload) => request(`/v1/integration/tasks/${encodeURIComponent(id)}/publish`, {method: 'POST', body: JSON.stringify(payload)}),
    discardDraft: (id, payload) => request(`/v1/integration/tasks/${encodeURIComponent(id)}/discard-draft`, {method: 'POST', body: JSON.stringify(payload)}),
    preview: (id, payload) => request(`/v1/integration/tasks/${encodeURIComponent(id)}/preview`, {method: 'POST', body: JSON.stringify(payload)}),
    runInspection: (id) => request(`/v1/integration/tasks/${encodeURIComponent(id)}/inspection`, {method: 'POST', body: JSON.stringify({confirm_readonly: true})}),
    reconciliation: (id, payload) => request(`/v1/integration/tasks/${encodeURIComponent(id)}/reconciliation`, {method: 'POST', body: JSON.stringify(payload)}),
    readonlyRuns: (id, limit = 50) => request(`/v1/integration/tasks/${encodeURIComponent(id)}/readonly-runs?limit=${encodeURIComponent(limit)}`),
    readonlyPlan: (id) => request(`/v1/integration/tasks/${encodeURIComponent(id)}/readonly-plan`),
    setStatus: (id, status, expected_version, expected_revision) => request(`/v1/integration/tasks/${encodeURIComponent(id)}/status`, {method: 'POST', body: JSON.stringify({status, expected_version, expected_revision})}),
    dispatchRecords: (id, limit = 100) => request(`/v1/integration/tasks/${encodeURIComponent(id)}/records?limit=${encodeURIComponent(limit)}`),
    reviewCommand: (id, commandId, options = {}) => request(`/v1/integration/tasks/${encodeURIComponent(id)}/commands/${encodeURIComponent(commandId)}/review`, options),
  },
  ocr: {
    status: () => request('/v1/workspace/ocr/status'),
    logs: (limit = 100) => request(`/v1/workspace/ocr/logs?limit=${encodeURIComponent(limit)}`),
    templateLogs: (limit = 100) => request(`/v1/workspace/ocr/template-logs?limit=${encodeURIComponent(limit)}`),
    templates: (include_examples = false) => request(`/v1/workspace/ocr/templates?include_examples=${include_examples ? 'true' : 'false'}`),
    testTemplateSamples: (id, files) => { const body = new FormData(); body.append('template_id', id); for (const file of files) body.append('samples', file); return request('/v1/workspace/ocr/template-samples/test', {method:'POST', body}); },
    resetTemplateParameters: (id) => request('/v1/workspace/ocr/template-parameters/reset', {method:'POST', body: JSON.stringify({template_id: id})}),
    createTemplate: (payload) => request('/v1/workspace/ocr/templates', {method:'POST', body: JSON.stringify(payload)}),
    recognize: (template_id, file, requested_side = 'auto', reveal_sensitive = false) => {
      const body = new FormData(); body.append('template_id', template_id); body.append('image', file); body.append('requested_side', requested_side); body.append('reveal_sensitive', String(reveal_sensitive));
      return request('/v1/workspace/ocr/recognitions', {method: 'POST', body});
    }
  }
};
