// Explanations belong in the example body, never the modal title.
export const integrationTriggerFields = [
  {name: 'task_id', description: 'JEV 已配置并启用的任务 ID；JEV 自动读取并固定本次执行的配置版本，无需调用方传版本、追踪号或幂等键。', example: 'supplier-sync-001'},
  {name: 'record_id', description: 'NX 当前单据主表的真实 RecordID，必须按字符串传递，避免大整数精度丢失。任务需配置 RecordID 定位；JEV 自行读取主表和明细、执行任务筛选。', example: '"123456789012345678"'},
];
export const integrationCommandFields = [
  {name: 'lookup_mode', description: '查询方式。task_record 表示按 task_id + record_id 找到最新历史；command_id 表示按 JEV 技术追踪号精确查询。', example: 'task_record'},
  {name: 'history_count', description: '同一 task_id + record_id 已保存的历史命令数量；大于 1 时默认响应仍是最新一条，旧执行用 command_id 精确追溯。', example: '2'},
  {name: 'delivery_status', description: 'JEV 命令执行状态，不是目标对象的实时业务状态，不能映射到 NX 审核状态或作为锁定依据。', example: 'submitted 表示 JEV 曾执行提交，不保证目标对象现在仍处于该状态'},
  {name: 'failed_operation', description: '执行失败或结果不确定的步骤：push/save/submit/audit；与目标对象实时状态分开。错误由 error_code 和已脱敏的 error_message 说明。', example: 'audit'},
  {name: 'kingdee_fid', description: '兼容字段：保存得到的目标对象内码。业务单据通常为 FID；主数据对应各自内码字段。', example: '9001（不是 NX RecordID，也不是单据编号）'},
  {name: 'kingdee_document_status', description: '按命令原目标账套、表单和内码，实时查询 FDocumentStatus 的原始值；显示名称来自该账套元数据，不从投递结果推算。', example: 'C；kingdee_document_status_name=已审核'},
  {name: 'kingdee_status_verified', description: '兼容字段：只有 true 才表示本次查询核实了目标状态；false 时状态为空，NX 不应拿投递状态补空或固化业务单据。', example: 'true / false'},
  {name: 'kingdee_document_exists', description: '兼容字段：本次按目标内码查询是否找到对象；查询失败时为空。', example: 'true / false / null'},
  {name: 'kingdee_forbid_status', description: '兼容字段：目标对象当前禁用状态（如元数据提供）；与单据审核状态分开。', example: 'A / null'},
  {name: 'kingdee_query_error_code', description: '状态查询失败或无法核实时的稳定错误代码；不返回上游敏感错误文本。', example: 'target_status_query_failed / null'},
  {name: 'kingdee_status_checked_at', description: '兼容字段：本次读取目标状态的 UTC 时间；不是投递完成时间。', example: '2026-11-12T03:00:00Z'},
  {name: 'kingdee_query_status', description: '查询结果：verified 已核实；query_failed 查询失败；not_found 未找到；pending_identity 尚无内码；binding_unavailable 缺少原目标快照；status_unavailable 对象无状态字段；not_applicable 分组目录不适用。', example: 'verified；同时返回 kingdee_status_checked_at 查询时间'},
];

export const apiDocs = {
  system: {title:'系统管理接口', intro:'浏览器管理面使用同源会话；服务间调用使用独立的短期凭据，不把机器密钥当作人工登录密码。', flow:'启动检查会话 → 未登录时建立管理会话 → 读取/保存运行参数 → 服务间按需换短期 Token → 退出时销毁会话。', auth:'管理接口：HttpOnly Cookie + X-JEV-CSRF；服务间接口：JEV-API-KEY 仅用于换取短期 Token。', entries:[
    ['GET','/v1/workspace/session','无','authenticated, csrf_token','启动时检查已有会话；仅本机测试开发模式可在回环地址自动建立会话。'],
    ['POST','/v1/workspace/login','{"password":"管理员密码"}','authenticated, csrf_token, expires_at','会话检查未通过时建立浏览器管理会话；密码只在登录请求中提交。'],
    ['GET','/v1/workspace/settings','无','revision, items[], save_effect','登录后读取白名单运行参数；secret 只返回是否已配置。'],
    ['PUT','/v1/workspace/settings','{"expected_revision":"sha256","values":{}}','revision, updated_keys[], restart_required','按版本并发控制保存 jev.env，重启后生效。'],
    ['POST','/v1/auth/tokens','Header: JEV-API-KEY: <长期服务间密钥>','access_token, token_type, expires_in','外部调用方以机器身份换短期 Token；不替代人工登录，不把密钥放在 JSON 或 URL。'],
    ['POST','/v1/workspace/logout','无','logged_out','管理操作结束后销毁当前管理会话。']
  ]},
  ocr: {title:'OCR识别接口', intro:'识别接口保持既有 OCR 调用契约，只负责上传影像并返回识别结果详情；模板列表负责样本积累、参数校正、字段定位和置信度优化。', flow:'先获取服务状态 → 获取身份证/银行卡模板列表 → 选择 template_id 调用识别 → 返回既有 OCR 识别结果详情。模板样本上传只在模板详情中用于校正，不进入识别接口。', auth:'外部调用方先用 JEV-API-KEY 换短期 Token；OCR运行接口支持 Query 参数 access_token（原始Token）或 Authorization: Bearer <token>，模板维护仍由管理面会话执行。图片和结果当前不持久化。', entries:[
    ['GET','/v1/ocr/status','Query: access_token=<access_token> 或 Header: Authorization: Bearer <access_token>（或管理会话）','status, engine, model_status, persist_uploads','先读取识别服务能力状态；不等同于识别结果。'],
    ['GET','/v1/ocr/templates','Query access_token 或 Authorization: Bearer Header（或管理会话）','items[], total','读取固定的身份证识别模板和银行卡卡号识别模板；模板不是由样本临时创建。'],
    ['POST','/v1/ocr/recognitions','Query access_token（原始Token）或 Header Authorization: Bearer <access_token>；文件或纯Base64表单：template_id, image, requested_side, reveal_sensitive；可选 return_image, print_mode, corners','既有 fields 响应结构保持不变；可选 processing.normalized_image.data_base64','色阶增强为共用能力，按需重试；return_image=true 附带规范图片。角点不可靠时返回 needs_corners，不伪造裁剪成功。'],
    ['POST','/v1/ocr/images/normalize','Query access_token（原始Token）或 Header Authorization: Bearer <access_token>；文件或纯Base64表单：template_id, image；可选 corners, print_mode, output_type(base64/binary)','image.data_base64、四角、1011×638、300DPI；或 image/jpeg 文件','仅裁剪、不运行OCR。先找四角再透视矫正；默认保留颜色，print_mode=true 输出轻度提亮灰度图。corners 是按 EXIF 转正后的 0–1 坐标四点数组。无可靠四角返回422；不会猜测缺角。'],
    ['POST','/v1/ocr/template-samples/test','管理会话 + multipart: template_id, samples[]','last_sample_summary, sample_summary, parameters, version, status','明确上传实际样本后自动生成校准候选并合并到模板；只保存统计与定位元数据，不保存原图，不把置信度当真值训练。模板 ID 位于表单字段，不拼接在 URL 中。'],
    ['POST','/v1/ocr/template-parameters/reset','管理员会话 Cookie + X-JEV-CSRF；X-JEV-CSRF；JSON {template_id}','rules, parameters, version','恢复内置模板的初始参数；模板 ID 位于请求体，不拼接在 URL 中。参数不提供人工 PUT 修改。'],
    ['GET','/v1/ocr/logs?limit=100','管理员会话；Query: limit（1-100）','items[]','查看识别接口调用日志，不保存图片正文。'],
    ['GET','/v1/ocr/template-logs?limit=100','管理员会话；Query: limit（1-100）','items[]','查看模板创建、样本校正和参数调整日志。']
  ]},
  attendance: {title:'考勤采集接口', intro:'管理端负责采集和调度；NX 接口只读取本地缓存，不直接调用钉钉。', flow:'管理端触发采集 → 钉钉数据写入本地缓存 → NX 使用短期 Token 读取缓存。', auth:'采集接口使用管理员会话；NX 只读接口使用 Query access_token 或 Authorization: Bearer <access_token>。钉钉密钥只由服务端读取。', entries:[
    ['POST','/v1/auth/tokens','Header: JEV-API-KEY: <长期服务间密钥>','access_token, token_type, expires_in','NX 调用考勤只读接口前换取短期 Token。'],
    ['GET','/v1/attendance/collection-status','无','status, stats, collection_modes','先读取当前采集状态、缓存统计和手动/定时/实时能力边界。'],
    ['GET','/v1/attendance/overview','无','scheduler, latest_jobs, stats','读取采集调度与缓存概况。'],
    ['POST','/v1/attendance/sync/people','无','job_id, status','手动启动人员采集任务。'],
    ['POST','/v1/attendance/sync/records','{"work_date_from":"YYYY-MM-DD","work_date_to":"YYYY-MM-DD"}','job_id, status','手动启动指定日期范围的考勤采集任务。'],
    ['GET','/v1/attendance/jobs/{job_id}','无','job_id, status, result, error_message','轮询异步任务直到终态。'],
    ['GET','/v1/attendance/logs?limit=100','limit（1-500）','items[]','查看采集日志与错误，不直接触发采集。'],
    ['GET','/v1/nx/attendance/health','短期 Token','status, cache, dingtalk_configured, nx_sink_configured, scheduler','读取考勤缓存和采集组件状态。'],
    ['GET','/v1/nx/attendance/people?limit=100','短期 Token；limit、cursor、updated_since、include_inactive','data_version, items[], next_cursor, source','分页读取人员缓存，不触发人员采集。'],
    ['GET','/v1/nx/attendance/records?work_date_from=2026-11-01&work_date_to=2026-11-01','短期 Token；日期、ding_userid、limit、cursor','items[], next_cursor, source','按日期和人员读取考勤缓存；日期格式错误或开始日期晚于结束日期时返回 422。'],
    ['GET','/v1/nx/attendance/sync-jobs/{job_id}','短期 Token','job_id, kind, status, result, error_code, error_message','读取已有采集任务状态；NX 不能通过该接口创建采集任务。']
  ]},
  integration: {title:'集成服务接口', intro:'外部调用方只使用下方接口：换 Token → 触发任务 → 查询结果。来源/目标目录及任务编辑属于工作台内部管理，不是换 Token 后的下一步。', flow:'准备工作：在工作台配置并启用任务，记录任务 ID。外部调用：① 换短期 Token → ② 仅传 task_id + record_id 触发同步 → ③ 仍用 task_id + record_id 查询该来源的最新 JEV 命令和目标实时状态。调用方无需固化 command_id；command_id 只用于精确追溯某次旧执行。任务动作可选择保存 → 提交 → 审核；追踪号、幂等及任务版本由 JEV 管理。', auth:'来源目录、目标目录、任务配置、校验、预览和对账属于管理面，只接受管理员会话；外部调用统一使用短期 Token 的 Query 参数 access_token 或 Authorization: Bearer <access_token> 调用固定触发地址。JEV 内部使用目标连接会话执行操作。', entries:[
    ['POST','/v1/auth/tokens','Header: JEV-API-KEY: <长期服务间密钥>','access_token, token_type, expires_in','① 通用换 Token 接口；无请求体、无登录 Cookie。成功后将原始 access_token 放入 Query，或使用 Authorization: Bearer <access_token> Header；过期或服务重启后重新换取。'],
    ['GET','/v1/integration/sources','管理员会话 Cookie','items[]','管理面接口；读取来源连接目录，不接受 NX 短期 Token。'],
    ['GET','/v1/integration/targets','管理员会话 Cookie','items[]','管理面接口；读取目标连接与账套目录，不接受 NX 短期 Token。'],
    ['GET','/v1/integration/tasks','管理员会话 Cookie','items[]','管理面接口；读取任务列表、版本与当前启停状态，不接受 NX 短期 Token。'],
    ['POST','/v1/integration/tasks/{id}/copy','管理员会话 Cookie + X-JEV-CSRF；{expected_version}','id, name, version, enabled, status','复制配置为新 ID 的独立任务；版本 1、默认停用，不复制执行历史和确认结果，不写来源或目标。'],
    ['DELETE','/v1/integration/tasks/{id}?expected_version={version}','管理员会话 Cookie + X-JEV-CSRF；当前版本','deleted, history_preserved, recovery_snapshot_saved, target_written','仅删除任务配置并保存恢复快照；执行历史保留，不删除来源记录或金蝶单据。'],
    ['POST','/v1/integration/tasks/validate','管理员会话 Cookie + X-JEV-CSRF；任务配置 JSON','valid, ready_for_enable, issues[], errors[], warnings[]','管理面接口；校验来源、目标、映射和实际配置约束；任务状态是唯一启停控制。'],
    ['POST','/v1/integration/tasks/{id}/preview','管理员会话 Cookie + X-JEV-CSRF；预览请求 JSON','preview_id, rows, warnings[]','管理面只读预览，不写入目标；任务 ID 仍在管理面路径中，不用于 NX 外部接口。'],
    ['POST','/v1/integration/tasks/{id}/inspection','管理员会话 Cookie + X-JEV-CSRF；{"confirm_readonly":true}','inspection_id, checks[]','管理面只读核查；不写入业务数据。'],
    ['POST','/v1/integration/tasks/{id}/reconciliation','管理员会话 Cookie + X-JEV-CSRF；对账条件 JSON','run_id, summary','管理面对账接口，默认不改变业务数据。'],
    ['POST','/v1/nx/integration/external-executions','Query: access_token=<access_token> 或 Header: Authorization: Bearer <access_token>；JSON Body 仅 {task_id, record_id}，均为字符串','command_id, request_id, delivery_status, kingdee_fid, kingdee_bill_no, kingdee_status_verified, responseJson','② 固定 URL；只传任务 ID 和 NX RecordID。JEV 自动生成追踪号，按完整来源报文防重复并固定执行版本。触发返回仅证明命令执行情况，目标实时状态须通过第三步查询，不能据此锁定 NX 单据。'],
    ['GET','/v1/nx/integration/commands','默认：task_id + record_id；精确追溯：command_id。两种方式二选一；Token 可放 Query access_token 或 Authorization: Bearer Header','lookup_mode, history_count, has_previous_commands, command_id, delivery_status, kingdee_fid, kingdee_bill_no, kingdee_document_status, kingdee_document_status_name, kingdee_forbid_status, kingdee_document_exists, kingdee_status_verified, kingdee_query_status, kingdee_query_error_code, kingdee_status_checked_at, nx_writeback_persisted, responseJson','③ NX 默认继续用 task_id + record_id 查询最新历史，无需保存 command_id。查询直接读取 JEV outbox，不重读、校验或触发当前任务；任务停用、改版或删除后历史仍可查。command_id 仅用于精确查看某次旧执行。'],
  ]}
};

export function apiAudience(module, entry) {
  const url = entry[1];
  if (module === 'integration') return url.startsWith('/v1/nx/') || url === '/v1/auth/tokens' ? 'external' : 'management';
  if (module === 'attendance') return url.startsWith('/v1/nx/') || url === '/v1/auth/tokens' ? 'external' : 'management';
  if (module === 'system') return url === '/v1/auth/tokens' ? 'external' : 'management';
  if (module === 'ocr') return ['/v1/ocr/status', '/v1/ocr/templates', '/v1/ocr/recognitions', '/v1/ocr/images/normalize'].includes(url) ? 'external' : 'management';
  return 'management';
}

export function apiCredential(entry) {
  const [method, url] = entry;
  if (url === '/v1/auth/tokens') return 'service-key';
  if (url.startsWith('/v1/nx/') || ['/v1/auth/token-clock', '/v1/ocr/status', '/v1/ocr/templates', '/v1/ocr/recognitions', '/v1/ocr/images/normalize'].includes(url)) return 'query-token';
  if (url === '/v1/workspace/session' || url === '/v1/workspace/login') return 'public';
  return method ? 'admin' : 'public';
}
export function apiExample(entry) {
  const [method, url, , response, note] = entry;
  const credential = apiCredential(entry);
  const headers = credential === 'service-key' ? {'JEV-API-KEY': '{{jev_api_key}}'}
    : credential === 'query-token' ? {}
      : credential === 'admin' ? {Cookie: 'jev_admin_session=<由浏览器自动携带>'} : {};
  if (credential === 'admin' && method !== 'GET') headers['X-JEV-CSRF'] = '<管理员会话返回的 csrf_token>';
  let body = null;
  let requestUrl = url;
  if (credential === 'query-token') requestUrl += (requestUrl.includes('?') ? '&' : '?') + 'access_token={{access_token}}';
  if (url === '/v1/workspace/login') body = {password: '<管理员密码，仅供管理面使用>'};
  else if (url === '/v1/nx/integration/external-executions') {
    body = {task_id: '{{task_id}}', record_id: '{{record_id}}'};
  } else if (url === '/v1/nx/integration/commands') requestUrl += (requestUrl.includes('?') ? '&' : '?') + 'task_id={{task_id}}&record_id={{record_id}}';
  else if (['/v1/ocr/recognitions', '/v1/ocr/images/normalize'].includes(url)) {
    body = {content_type: 'multipart/form-data', fields: {template_id: '{{template_id}}'}};
    if (url.endsWith('/recognitions')) Object.assign(body.fields, {requested_side: 'auto', reveal_sensitive: false, return_image: true, print_mode: false});
    else Object.assign(body.fields, {print_mode: false, output_type: 'base64'});
  } else if (url === '/v1/ocr/template-samples/test') body = {content_type: 'multipart/form-data', fields: {template_id: '{{template_id}}', samples: '<一个或多个样本文件>'}};
  else if (url === '/v1/ocr/template-parameters/reset') body = {template_id: '{{template_id}}'};
  else if (url.includes('/integration/') && method !== 'GET') {
    if (url.endsWith('/preview')) body = {record_key: null, document_limit: 5, row_limit: 200};
    else if (url.endsWith('/inspection')) body = {confirm_readonly: true};
    else if (url.endsWith('/validate')) body = '<从任务向导导出的完整配置 JSON>';
    else if (url.endsWith('/reconciliation')) body = '<按任务实际主键、字段选择生成对账请求，不通用猜填>';
  } else if (url.endsWith('/attendance/sync/records')) body = {work_date_from: '2026-11-01', work_date_to: '2026-11-01'};
  if (body !== null && typeof body !== 'string' && !body.content_type) headers['Content-Type'] = 'application/json';
  let result = {status: 200, body: Object.fromEntries(response.split(', ').filter(Boolean).map(key => [key, '<value>']))};
  if (url === '/v1/auth/tokens') result = {status: 200, body: {access_token: '<短期令牌>', token_type: 'Bearer', expires_in: 600}};
  if (url === '/v1/nx/integration/external-executions') result = {
    status: '200（执行终态）或 202（已受理/结果待核查）；不代表目标审核状态',
    body: {command_id: '<命令 ID>', request_id: '<JEV 自动生成>', delivery_status: 'submitted',
      kingdee_fid: '9001', kingdee_bill_no: '<目标单号或主数据编码>', kingdee_document_status: null,
      kingdee_status_verified: false, kingdee_query_status: 'not_queried', nx_writeback_persisted: false},
    note: '触发只接收 task_id + record_id；查询时可继续使用相同业务键，不要求 NX 固化 command_id。不得把 delivery_status 写成 NX 审核状态。',
  };
  if (url === '/v1/nx/integration/commands') result = {
    status: 200,
    body: {task_id: '{{task_id}}', record_id: '{{record_id}}', lookup_mode: 'task_record',
      history_count: 1, has_previous_commands: false, command_id: '<JEV 最新命令 ID>', delivery_status: 'submitted', kingdee_fid: '9001',
      kingdee_bill_no: '<目标单号或主数据编码>', kingdee_document_status: 'C', kingdee_document_status_name: '已审核',
      kingdee_forbid_status: null, kingdee_document_exists: true, kingdee_status_verified: true, kingdee_query_status: 'verified', kingdee_query_error_code: null, kingdee_status_checked_at: '<本次查询 UTC 时间>',
      nx_writeback_persisted: false},
    note: '默认按 task_id + record_id 返回最新命令；history_count 大于 1 时，可改用 command_id 精确追溯旧执行。查询不会重新触发任务。提交记录与目标实时状态分层。',
  };
  return {credential, request: {method, url: requestUrl, headers, body}, response: result, note,
    disclaimer: url.endsWith('/external-executions') ? '该接口会写入业务数据，本窗口不执行。请求参数为 task_id + record_id。' : '请求头与请求体分开填写。'};
}
export function apiEntries(doc){ return doc.entries.map((entry,index)=>({entry,index})); }

// External example tests must not borrow the browser administrator cookie or CSRF.
export async function executeTokenExample(url, options, token, fetcher = fetch, origin = window.location.origin) {
  const parsed = new URL(url, origin);
  const allowed = new Set(['/v1/nx/integration/commands', '/v1/nx/attendance/health', '/v1/nx/attendance/people', '/v1/nx/attendance/records', '/v1/ocr/status', '/v1/ocr/templates', '/v1/ocr/recognitions', '/v1/ocr/images/normalize']);
  if (parsed.origin !== origin || !allowed.has(parsed.pathname)) throw new Error('只允许调用本机已列出的只读或图片接口。');
  if (!String(token || '').trim()) throw new Error('请输入短期 access_token；此测试会放入 Query，不会借用管理员登录会话。');
  const headers = new Headers(options.headers || {});
  headers.delete('Authorization');
  headers.delete('X-JEV-CSRF');
  parsed.searchParams.set('access_token', String(token).trim());
  const response = await fetcher(parsed.href, {...options, headers, credentials: 'omit', cache: 'no-store'});
  const out = await response.json();
  if (!response.ok) throw new Error(out.message || out.detail || ('HTTP ' + response.status));
  return out;
}
