import {systemEntries, ocrEntries, attendanceEntries, integrationEntries} from './api-contracts.js';
export {integrationTriggerFields, integrationCommandFields} from './api-contracts.js';
const tokenAuth = '外部调用：先用 JEV-API-KEY 换取短期 Token，再选择 Query access_token 或 Authorization: Bearer <access_token>。二选一，不使用管理员 Cookie。';
export const apiDocs = {
  system: {title: '系统管理接口', intro: '服务凭据与管理员会话分开使用。', flow: '外部：换 Token → 调用模块接口。管理：检查会话 → 登录 → 读取/保存参数 → 退出。', auth: tokenAuth, entries: systemEntries},
  ocr: {title: 'OCR识别接口', intro: '上传图片、返回识别或规范图片；模板维护属于管理面。', flow: '换 Token → 读取状态/模板 → 选择模板 → 上传图片识别或裁剪。', auth: tokenAuth, entries: ocrEntries},
  attendance: {title: '考勤采集接口', intro: 'NX只读本地缓存，采集由管理端负责。', flow: '管理端采集 → 数据进入缓存；NX换 Token → 分页读取人员/考勤或查询已有采集任务。', auth: tokenAuth, entries: attendanceEntries},
  integration: {title: '集成服务接口', intro: '任务投递、命令追溯与目标读取分开；不做金蝶到NX自动回填。', flow: '投递：换 Token → task_id + record_id 触发 → 查询命令结果。独立读取：换 Token → task_id + target_number 或 target_id。', auth: tokenAuth, entries: integrationEntries},
};
export function apiAudience(module, entry) { return entry.auth === 'token' || entry.auth === 'service-key' ? 'external' : 'management'; }
export function apiCredential(entry) { return entry.auth; }
export function apiEntries(doc) { return doc.entries.map((entry, index) => ({entry, index})); }
export function authDescription(entry) {
  return {token: '短期 Token（Query 或 Bearer）', 'service-key': 'JEV-API-KEY 请求头', admin: entry.method === 'GET' ? '管理员 Cookie' : '管理员 Cookie + X-JEV-CSRF', public: '无需凭据'}[entry.auth];
}
export function authFields(entry) {
  if (entry.auth === 'token') return [{name: 'access_token', type: 'string', location: 'query', required: '二选一', defaultValue: '—', description: '原始短期Token，不带Bearer前缀。不要同时传两种凭据。', example: '{{access_token}}'}, {name: 'Authorization', type: 'string', location: 'header', required: '二选一', defaultValue: '—', description: '与Query二选一；推荐服务间使用Header，避免URL记录Token。', example: 'Bearer {{access_token}}'}];
  if (entry.auth === 'service-key') return [{name: 'JEV-API-KEY', type: 'string', location: 'header', required: true, defaultValue: '—', description: '长期服务密钥，只用于换Token。', example: '{{jev_api_key}}'}];
  if (entry.auth === 'admin') return [{name: 'Cookie', type: 'string', location: 'header', required: true, defaultValue: '—', description: '浏览器同源请求自动携带；外部工具先登录并保存Cookie。', example: 'jev_admin_session={{admin_session}}'}, ...(entry.method !== 'GET' ? [{name: 'X-JEV-CSRF', type: 'string', location: 'header', required: true, defaultValue: '—', description: '来自管理登录/会话响应，不是API Key。', example: '{{csrf_token}}'}] : [])];
  return [];
}
// Split aliases into individual field rows so request/response tables remain readable.
export function fieldRows(fields) {
  return fields.flatMap(field => {
    const names = field.name.split(' / '), types = field.type.split(' / ');
    return names.map((name, index) => ({...field, name, type: types.length === names.length ? types[index] : field.type}));
  });
}
export function apiExample(entry, scenarioId = entry.scenarios[0].id, transport = 'query', baseUrl = 'http://127.0.0.1:8766') {
  const selected = entry.scenarios.find(item => item.id === scenarioId);
  if (!selected) throw new Error('未知调用场景。');
  if (!['query', 'bearer'].includes(transport)) throw new Error('未知Token传输方式。');
  const input = selected.request, headers = {}, query = {...input.query};
  let url = entry.path.replace(/\{(\w+)\}/g, (_, key) => encodeURIComponent(input.path?.[key] || '{{'+key+'}}'));
  if (entry.auth === 'service-key') headers['JEV-API-KEY'] = '{{jev_api_key}}';
  if (entry.auth === 'token') {
    if (transport === 'bearer') headers.Authorization = 'Bearer {{access_token}}';
    else query.access_token = '{{access_token}}';
  }
  if (entry.auth === 'admin') {
    headers.Cookie = 'jev_admin_session={{admin_session}}';
    if (entry.method !== 'GET') headers['X-JEV-CSRF'] = '{{csrf_token}}';
  }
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
export async function executeTokenExample(url, options, token, fetcher = fetch, origin = window.location.origin, transport = 'query') {
  const parsed = new URL(url, origin), method = String(options.method || 'GET').toUpperCase();
  const readPaths = new Set(['/v1/nx/integration/commands', '/v1/nx/attendance/health', '/v1/nx/attendance/people', '/v1/nx/attendance/records', '/v1/ocr/status', '/v1/ocr/templates']);
  const imagePaths = new Set(['/v1/ocr/recognitions', '/v1/ocr/images/normalize']);
  const readJob = /^\/v1\/nx\/attendance\/sync-jobs\/[^/]+$/.test(parsed.pathname);
  if (parsed.origin !== origin || parsed.username || parsed.password || !((method === 'GET' && (readPaths.has(parsed.pathname) || readJob)) || (method === 'POST' && imagePaths.has(parsed.pathname)))) throw new Error('只允许本站已列出的只读GET或图片POST接口。');
  if (!String(token || '').trim()) throw new Error('请输入短期access_token；不借用管理员会话。');
  if (!['query', 'bearer'].includes(transport)) throw new Error('未知Token传输方式。');
  const headers = new Headers(options.headers || {});
  for (const name of ['Authorization', 'Cookie', 'X-JEV-CSRF', 'JEV-API-KEY']) headers.delete(name);
  parsed.searchParams.delete('access_token');
  if (transport === 'bearer') headers.set('Authorization', 'Bearer '+String(token).trim());
  else parsed.searchParams.set('access_token', String(token).trim());
  const result = await fetcher(parsed.href, {...options, method, headers, credentials: 'omit', cache: 'no-store', redirect: 'error'});
  const out = await result.json();
  if (!result.ok) throw new Error('HTTP '+result.status+' · '+(out.error ? out.error+' · ' : '')+(out.message || out.detail || '请求失败'));
  return out;
}
