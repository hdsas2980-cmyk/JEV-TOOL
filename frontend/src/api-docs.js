import {systemEntries, ocrEntries, integrationEntries} from './api-contracts.js';
export {integrationTriggerFields, integrationCommandFields} from './api-contracts.js';
const tokenAuth = '统一鉴权：用户名和密码登录获取JWT，模块调用携带 Authorization: Bearer JWT；不接受API-Key或URL令牌。';
export const apiDocs = {
  system: {title: '登录与管理认证接口', intro: 'Web与模块共用JWT认证。', flow: '外部：登录获取JWT → 调用模块接口。管理：检查会话 → 登录 → 退出。', auth: tokenAuth, entries: systemEntries},
  ocr: {title: 'OCR识别接口', intro: '上传图片、返回识别或规范图片；模板维护属于管理面。', flow: '登录获取JWT → 读取状态/模板 → 选择模板 → 上传图片识别或裁剪。', auth: tokenAuth, entries: ocrEntries},
  integration: {title: '集成服务接口', intro: '任务投递、命令追溯与目标读取分开；NX 回填按任务显式启用，仅调用两个受限过程。', flow: '任务列表复制任务 ID → 获取 JWT → JSON 传 task_id 和 record_id 或 business_no。主数据（含仓库）多组织传 org_codes；仅提示时直接显示 message；后续动作依赖成功时才判断本次 success=true；单组织传 org_code（NX ORGT.orgID，如 "01"），有 command_id 时可查询原回执。固定任务独立读取：task_id + target_number 或 target_id。', auth: tokenAuth, entries: integrationEntries},
};
export function apiAudience(module, entry) { return entry.auth === 'token' || entry.id === 'login' ? 'external' : 'management'; }
export function apiCredential(entry) { return entry.auth; }
export function apiEntries(doc) { return doc.entries.map((entry, index) => ({entry, index})); }
export function authDescription(entry) {
  return {token:'Bearer JWT',admin:'管理员JWT',public:'无需令牌（登录需用户名密码）'}[entry.auth];
}
export function authFields(entry) {
  if (['token','admin'].includes(entry.auth)) return [{name:'Authorization',type:'string',location:'header',required:true,defaultValue:'—',description:'用户名和密码登录后返回的JWT。',example:'Bearer {{access_token}}'}];
  return [];
}
// Split aliases into individual field rows so request/response tables remain readable.
export function fieldRows(fields) {
  return fields.flatMap(field => {
    const names = field.name.split(' / '), types = field.type.split(' / ');
    return names.map((name, index) => ({...field, name, type: types.length === names.length ? types[index] : field.type}));
  });
}
export function apiExample(entry, scenarioId = entry.scenarios[0].id, transport = 'bearer', baseUrl = 'http://127.0.0.1:8766') {
  const selected = entry.scenarios.find(item => item.id === scenarioId);
  if (!selected) throw new Error('未知调用场景。');
  if (transport !== 'bearer') throw new Error('未知Token传输方式。');
  const input = selected.request, headers = {}, query = {...input.query};
  let url = entry.path.replace(/\{(\w+)\}/g, (_, key) => encodeURIComponent(input.path?.[key] || '{{'+key+'}}'));
  if (['token','admin'].includes(entry.auth)) headers.Authorization = 'Bearer {{access_token}}';
  const encode = value => encodeURIComponent(String(value)).replaceAll('%7B', '{').replaceAll('%7D', '}');
  if (Object.keys(query).length) url += '?' + Object.entries(query).map(([key, value]) => encode(key)+'='+encode(value)).join('&');
  // Preserve editable placeholders in the documentation; actual clients must substitute them.
  url = url.replaceAll('%7B', '{').replaceAll('%7D', '}');
  if (input.body !== undefined || input.bodyFile) headers['Content-Type'] = 'application/json';
  if (input.encoding === 'urlencoded') headers['Content-Type'] = 'application/x-www-form-urlencoded';
  const request = {method: entry.method, url, headers, body: input.body ?? null, form: input.form, files: input.files, bodyFile: input.bodyFile, outputFile: input.outputFile, encoding: input.encoding};
  const quote = value => "'" + String(value).replaceAll("'", "'\\''") + "'";
  const command = ['curl --request '+entry.method+' '+quote(baseUrl.replace(/\/$/, '')+url)];
  for (const [key, value] of Object.entries(headers)) command.push('  --header '+quote(key+': '+value));
  if (input.body !== undefined) command.push('  --data-raw '+quote(JSON.stringify(input.body)));
  if (input.bodyFile) command.push('  --data-binary '+quote('@'+input.bodyFile));
  for (const [key, value] of Object.entries(input.form || {})) command.push('  '+(input.encoding === 'urlencoded' ? '--data-urlencode ' : '--form-string ')+quote(key+'='+String(value)));
  for (const [key, files] of Object.entries(input.files || {})) for (const file of Array.isArray(files) ? files : [files]) command.push('  --form '+quote(key+'=@'+file));
  if (input.outputFile) command.push('  --output '+quote(input.outputFile));
  const bodyText = input.body !== undefined ? JSON.stringify(input.body, null, 2) : input.bodyFile ? '[JSON文件：'+input.bodyFile+']' : input.form ? [...Object.entries(input.form).map(([k,v]) => k+'='+v), ...Object.entries(input.files||{}).map(([k,v]) => k+'=@'+(Array.isArray(v)?v.join(', @'):v))].join('\n') : '';
  const http = [entry.method+' '+url, ...Object.entries(headers).map(([k,v]) => k+': '+v), ...(input.form && !input.encoding ? ['Content-Type: multipart/form-data; boundary=<由客户端生成>'] : []), '', bodyText].join('\n').trimEnd();
  return {request, responses: selected.responses, scenario: selected, curl: command.join(' \\\n'), http};
}
export function canDebug(entry) {
  return entry.auth === 'token' && (entry.method === 'GET' || entry.debug === 'image');
}
// Strict route+method allowlist: no business dispatch or administrator credentials.
export async function executeTokenExample(url, options, token, fetcher = fetch, origin = window.location.origin, transport = 'bearer') {
  const parsed = new URL(url, origin), method = String(options.method || 'GET').toUpperCase();
  const readPaths = new Set(['/g/modules/integration/commands', '/g/modules/ocr/status', '/g/modules/ocr/templates', '/v1/nx/integration/commands', '/v1/ocr/status', '/v1/ocr/templates']);
  const imagePaths = new Set(['/g/modules/ocr/recognitions', '/g/modules/ocr/images/normalize', '/v1/ocr/recognitions', '/v1/ocr/images/normalize']);
  if (parsed.origin !== origin || parsed.username || parsed.password || !((method === 'GET' && readPaths.has(parsed.pathname)) || (method === 'POST' && imagePaths.has(parsed.pathname)))) throw new Error('只允许本站已列出的只读GET或图片POST接口。');
  if (!String(token || '').trim()) throw new Error('请输入JWT；不会借用当前管理会话。');
  if (transport !== 'bearer') throw new Error('未知Token传输方式。');
  const headers = new Headers(options.headers || {});
  for (const name of ['Authorization', 'Cookie', 'X-JEV-CSRF', 'JEV-API-KEY']) headers.delete(name);
  parsed.searchParams.delete('access_token');
  headers.set('Authorization', 'Bearer '+String(token).trim());
  const result = await fetcher(parsed.href, {...options, method, headers, credentials: 'omit', cache: 'no-store', redirect: 'error'});
  const out = await result.json();
  if (!result.ok) throw new Error('HTTP '+result.status+' · '+(out.error ? out.error+' · ' : '')+(out.message || out.detail || '请求失败'));
  return out;
}
