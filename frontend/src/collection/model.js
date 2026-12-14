import {executionFromValues,scheduleLabel} from './schedule.js';
import {renderPrincipals} from './principal-model.js';
import {credentialActions,runCredentialSummary} from './credential-model.js';
import {renderCheckpoints} from './checkpoint-model.js';
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function draftFromValues(values) {
  const source={kind:'dingtalk.attendance', application_ref:values.application_ref,
    people_scope:values.people_scope, user_ids:values.people_scope==='selected'?values.user_ids.split(/[\s,，]+/).filter(Boolean):[],
    window:values.window, lookback_days:Number(values.lookback_days||2), timezone:'Asia/Shanghai'};
  if(source.window==='fixed'){source.date_from=values.date_from;source.date_to=values.date_to;}
  return {name:values.name,source,execution:executionFromValues(values),
    sink:{connection_ref:values.connection_ref,table:'DingDingAttendanceRecordTable',write_mode:'preserve_existing'}};
}
export function renderCollection(data, context='tasks') {
  if(context==='principals')return renderPrincipals(data);
  if(context==='apis')return renderApiEntry(data);
  if(context==='sources')return renderSources(data);
  if(context==='runs')return renderRuns(data);
  if(context==='databases')return renderDatabases(data);
  if(context==='applications'||context==='targets')return renderResources(data,context);
  const items=(data?.tasks?.items||[]).filter(t=>['dingtalk.attendance','database.reader'].includes(t.draft?.source?.kind)), adapters=(data?.adapters?.items||[]).filter(a=>['dingtalk.attendance','database.reader'].includes(a.id));
  const head='<header class="page-heading"><div><h1>采集列表</h1></div><div class="collection-toolbar"><button class="button secondary" data-action="collection-archives">已归档</button><button class="button secondary" data-action="collection-legacy-import">导入旧考勤配置</button><button class="button secondary" data-action="collection-legacy-handover">确认旧配置迁入</button><button class="button secondary" data-action="refresh">刷新</button></div></header>';
  const cards=adapters.map(a=>'<article class="panel collection-source"><div class="panel-heading"><h2>'+esc(a.title)+'</h2><span class="collection-status">手动 / 计划</span></div><p data-help-description="采集来源">'+esc(a.description)+'</p><button class="button primary" data-action="'+(a.id==='database.reader'?'collection-database-new':'collection-new')+'"'+(a.can_create?'':' disabled')+'>新建任务</button></article>').join('');
  const rows=items.map(t=>{const canPublish=adapters.some(a=>a.id===t.draft.source?.kind&&a.can_publish),published=t.releases.at(-1),id=esc(t.id);
   return '<tr><td class="collection-task-name" data-label="任务">'+esc(t.draft.name)+'<br><button class="button text collection-row-log-action" data-action="collection-task-logs" data-collection-id="'+id+'">查看记录</button>'+(data.tasks?.schedule?.errors?.[t.id]?'<br><small>'+esc(data.tasks.schedule.errors[t.id])+'</small>':'')+'</td><td data-label="来源">'+esc(collectionSourceLabel(t.draft.source))+'</td><td data-label="草稿修订">草稿 r'+esc(t.draft_revision)+'</td><td data-label="发布版本">'+esc(published?'v'+published.version:'未发布')+'</td><td data-label="运行方式">'+esc(scheduleLabel(published?.definition.execution||t.draft.execution))+'</td><td class="collection-task-actions" data-label="操作"><button class="button text" data-action="collection-edit" data-collection-id="'+id+'">编辑</button>'+(t.draft.source?.kind==='database.reader'?'<button class="button text" data-action="collection-database-progress" data-collection-id="'+id+'">采集进度</button>'+(published?'<button class="button text" data-action="collection-database-copy" data-collection-id="'+id+'">复制为新任务</button>':''):'')+(t.draft.sink?.table_schema?'<button class="button text" data-action="collection-table-ddl" data-collection-id="'+id+'">目标结构</button>':'')+(canPublish?'<button class="button text" data-action="collection-publish" data-collection-id="'+id+'">发布</button>':'')+(published? (published.definition.execution?.invocation==='schedule'?'<button class="button text" data-action="collection-schedule" data-collection-id="'+id+'">'+(t.schedule_enabled?'停用计划':'启用计划')+'</button>':'')+'<button class="button text" data-action="collection-run" data-collection-id="'+id+'">'+'执行 v'+esc(published.version)+'</button>':'')+'<button class="button text" data-action="collection-archive" data-collection-id="'+id+'">归档</button></td></tr>';
  }).join('');
  return '<section class="page collection-page">'+head+(data?.tasks?.retirement_pending?'<article class="panel"><div class="panel-heading"><h2>有已退役的采集配置待清理</h2><button class="button secondary" data-action="collection-retired-cleanup">核对并清理</button></div><p>旧来源已停止执行。确认清理前会保留原始配置归档，不删除目标表数据。</p></article>':'')+renderCheckpoints(data?.tasks?.checkpoints||[])+'<div class="collection-source-grid">'+cards+'</div>'+(context==='tasks'?'<article class="panel"><div class="panel-heading"><h2>采集任务</h2><span>'+items.length+' 项</span></div><div class="table-wrap"><table class="data-table collection-actions-table"><thead><tr><th>任务</th><th>来源</th><th>草稿修订</th><th>发布版本</th><th>运行方式</th><th>操作</th></tr></thead><tbody>'+ (rows||'<tr><td colspan="6">尚无采集草稿或采集任务。请先配置来源和目标，再新建任务；有历史配置可选择导入。</td></tr>')+'</tbody></table></div></article>':'')+'</section>';
}

function renderApiEntry(data){
 const catalog=data?.gatewayActions,enabled=catalog?.enabled===true;
 const tasks=(data?.tasks?.items||[]).filter(task=>task.releases?.length);
 const cards=(catalog?.items||[]).filter(action=>action.module==='collection'||(!action.module&&action.path?.startsWith('/g/modules/collection/'))).map(action=>'<article class="panel"><div class="panel-heading"><h2>'+esc(action.title)+'</h2><span class="collection-status">'+esc(action.method)+'</span></div><code>'+esc(action.path)+'</code></article>').join('');
 const rows=tasks.map(task=>{const version=task.releases.at(-1).version;
  return '<tr><td>'+esc(task.draft.name)+'</td><td>v'+esc(version)+'</td><td><code>'+esc('/g/modules/collection/run')+'</code></td><td><code>'+esc(JSON.stringify({task_id:task.id,version,request_id:'caller-unique-request-0001'}))+'</code></td></tr>';
 }).join('');
 return '<section class="page collection-page"><header class="page-heading"><div><h1>接口说明</h1><p>通过网关触发已发布的采集任务</p></div><a class="button secondary" href="#gateway/settings" data-module="gateway" data-context="settings" data-collection-owner-only>网关访问策略</a></header>'+
 '<article class="panel"><div class="panel-heading"><h2>'+ (enabled?'采集接口已接入网关':'网关未启用')+'</h2></div><p>使用登录返回的 Authorization: Bearer access_token。触发只接受 JSON，保存草稿不会改变已发布接口。</p><p>每次新采集使用新的 request_id；网络重试保持原编号和发布版本，返回原运行记录，不会重复执行。收到运行编号表示已受理，不等于采集成功，请查询运行状态。</p><p data-help-description="采集配置">中断状态请核对目标数据后再决定是否发起新请求。接口请求记录独立持久化，不随近期采集日志清理。</p><p>每个登录账户每分钟最多 '+esc(catalog?.rate_limit_per_minute??'—')+' 次，突发 '+esc(catalog?.rate_limit_burst??'—')+' 次；直连IP访问策略由网关统一管理。</p></article>'+cards+
 '<article class="panel"><div class="panel-heading"><h2>已发布任务</h2></div><div class="table-wrap"><table class="data-table"><thead><tr><th>任务</th><th>版本</th><th>POST 路径</th><th>JSON 示例</th></tr></thead><tbody>'+rows+(rows?'':'<tr><td colspan="4">先在采集列表中保存并发布任务。</td></tr>')+'</tbody></table></div></article></section>';
}
function renderSources(data){
 const resources=data?.resources||{},apps=resources.applications||[],dbs=resources.databases||[];
 const appRows=apps.map(r=>'<tr><td>'+esc(r.name)+'<br><small>'+esc(r.id)+'</small></td><td>'+esc(r.app_key)+'</td><td>'+esc(r.secret_configured?'已配置':'未配置')+'</td><td><button class="button text" data-action="collection-resource-edit" data-kind="applications" data-id="'+esc(r.id)+'">编辑</button><button class="button text" data-action="collection-application-test" data-id="'+esc(r.id)+'">授权测试</button>'+credentialActions('applications',r)+'<button class="button text" data-action="collection-resource-delete" data-kind="applications" data-id="'+esc(r.id)+'">删除</button></td></tr>').join('');
 const dbRows=dbs.map(r=>'<tr><td>'+esc(r.name)+'<br><small>'+esc(r.id)+'</small></td><td>'+esc(r.engine)+' · '+(r.engine==='sqlite'?esc(r.file_path):esc(r.host)+':'+esc(r.port||'默认'))+'<br><small>'+esc(r.database)+'</small></td><td>'+esc(r.engine==='sqlite'?'本机文件（只读）':r.username)+'</td><td><button class="button text" data-action="collection-resource-edit" data-kind="databases" data-id="'+esc(r.id)+'">编辑</button><button class="button text" data-action="collection-database-test" data-id="'+esc(r.id)+'">连接测试</button>'+credentialActions('databases',r)+'<button class="button text" data-action="collection-resource-delete" data-kind="databases" data-id="'+esc(r.id)+'">删除</button></td></tr>').join('');
 return '<section class="page collection-page"><header class="page-heading"><div><h1>来源数据</h1><p data-help-description="来源类型">钉钉 API 与只读数据库来源</p></div><div class="collection-toolbar"><button class="button secondary" data-action="collection-credential-audit" data-kind="applications">凭据审计</button><button class="button secondary" data-action="collection-credential-audit" data-kind="databases">数据库凭据审计</button><button class="button secondary" data-module="collection" data-context="principals" data-collection-owner-only>采集账户</button></div></header><article class="panel"><div class="panel-heading"><h2>钉钉应用</h2><button class="button primary" data-action="collection-resource-new" data-kind="applications">新增应用</button></div><div class="table-wrap"><table class="data-table collection-actions-table"><thead><tr><th>名称 / 标识</th><th>AppKey</th><th>凭据</th><th>操作</th></tr></thead><tbody>'+appRows+(appRows?'':'<tr><td colspan="4">尚无应用配置。</td></tr>')+'</tbody></table></div></article><article class="panel"><div class="panel-heading"><h2>数据库来源</h2><button class="button primary" data-action="collection-resource-new" data-kind="databases">新增数据库来源</button></div><div class="table-wrap"><table class="data-table collection-actions-table"><thead><tr><th>名称 / 标识</th><th>地址 / 数据库</th><th>只读账号</th><th>操作</th></tr></thead><tbody>'+dbRows+(dbRows?'':'<tr><td colspan="4">尚无数据库来源。建议配置仅 SELECT 权限的专用账号。</td></tr>')+'</tbody></table></div></article></section>';
}

function renderResources(data,kind) {
 const target=kind==='targets',items=data?.resources?.[kind]||[];
 return '<section class="page collection-page"><header class="page-heading"><div><h1>'+ (target?'目标数据':'钉钉应用')+'</h1><p data-help-description="采集配置">'+(target?'采集库独立于核心配置库；保存不会建表或切换旧任务。':'固定平台接口与鉴权；凭据不写入任务草稿。')+'</p></div><div class="collection-toolbar">'+(target&&data?.permissions?.owner?'<button class="button secondary" data-action="collection-backup-plan">配对备份与计划</button>':'')+'<button class="button secondary" data-action="collection-credential-audit" data-kind="'+kind+'">凭据审计</button><button class="button primary" data-action="collection-resource-new" data-kind="'+kind+'">新增'+(target?'目标':'应用')+'</button></div></header><article class="panel"><div class="table-wrap"><table class="data-table collection-actions-table"><thead><tr><th>名称 / 标识</th><th>'+(target?'类型 / 主机':'应用标识')+'</th><th>凭据</th><th>操作</th></tr></thead><tbody>'+items.map(r=>'<tr><td>'+esc(r.name)+'<br><small>'+esc(r.id)+'</small></td><td>'+esc(target?(r.engine==='sqlite'?'SQLite · '+(r.database||'JEV_SC')+'.db':r.engine+' · '+r.host+':'+(r.port||'默认')+' / '+(r.database||'JEV_SC')):r.app_key)+'</td><td>'+esc(r.secret_configured?'已保存':target&&r.engine==='sqlite'?'不需要':'未配置')+'</td><td><button class="button text" data-action="collection-resource-edit" data-kind="'+kind+'" data-id="'+esc(r.id)+'">编辑</button>'+(target?'<button class="button text" data-action="collection-target-backup" data-id="'+esc(r.id)+'">备份</button><button class="button text" data-action="collection-target-test" data-id="'+esc(r.id)+'">连接测试</button><button class="button text" data-action="collection-target-ddl" data-id="'+esc(r.id)+'">钉钉表初始化</button>':'<button class="button text" data-action="collection-application-test" data-id="'+esc(r.id)+'">授权测试</button>')+credentialActions(kind,r)+'<button class="button text" data-action="collection-resource-delete" data-kind="'+kind+'" data-id="'+esc(r.id)+'">删除</button></td></tr>').join('')+(items.length?'':'<tr><td colspan="4">尚无配置。旧配置未自动导入。</td></tr>')+'</tbody></table></div></article></section>';
}

function providerErrorSummary(run) {
 if(typeof run.error_code!=='string'||!run.error_code.startsWith('dingtalk_'))return '';
 const codes=[run.provider_error?.code,run.provider_error?.subcode].filter(value=>Number.isInteger(value)&&value>=-1&&value<=999999999);
 return codes.length?'<small class="collection-run-code">平台代码 '+codes.map(value=>esc(String(value))).join(' / ')+'</small>':'';
}

function renderRuns(data) {
 const labels={queued:'排队中',running:'执行中',cancelling:'停止中',completed:'完成',cancelled:'已停止',failed:'失败',interrupted:'中断待核对'};
 const rows=(data?.runs?.items||[]).map(r=>{const task=data?.tasks?.items?.find(t=>t.id===r.task_id),active=['queued','running'].includes(r.status);
 return '<tr><td>'+esc(task?.draft?.name||r.task_id)+'<br><small>v'+esc(r.version)+' · '+esc(r.id)+'</small><br>'+runCredentialSummary(r)+'</td><td>'+esc(labels[r.status]||r.status)+'</td><td>'+esc(r.created_at)+'</td><td>'+esc(r.result?'采集 '+r.result.collected+' / 写入 '+r.result.stored:r.message||'')+providerErrorSummary(r)+'</td><td>'+(active?'<button class="button text" data-action="collection-cancel" data-id="'+esc(r.id)+'">停止</button>':'—')+'</td></tr>';
 }).join('');
 return '<section class="page collection-page"><header class="page-heading"><div><h1>采集日志</h1><p data-help-description="采集配置">仅保留执行摘要，不显示人员明细或应用凭据。</p></div><div class="collection-toolbar">'+(data?.permissions?.owner?'<button class="button secondary" data-action="collection-public-receipts">接口回执</button>':'')+'<button class="button secondary" data-action="refresh">刷新</button></div></header><article class="panel"><div class="table-wrap"><table class="data-table collection-runs-table"><thead><tr><th>任务 / 版本 / 记录</th><th>状态</th><th>提交时间</th><th>结果</th><th>操作</th></tr></thead><tbody>'+ (rows||'<tr><td colspan="5">尚无执行记录。保存草稿或发布不会自动开始采集。</td></tr>')+'</tbody></table></div></article></section>';
}


function renderDatabases(data){
 const items=data?.resources?.databases||[];
 return '<section class="page collection-page"><header class="page-heading"><div><h1>数据库来源</h1><p data-help-description="采集配置">SQLite、SQL Server、MySQL只读来源。</p></div><div class="collection-toolbar"><button class="button secondary" data-action="collection-credential-audit" data-kind="databases">凭据审计</button><button class="button primary" data-action="collection-resource-new" data-kind="databases">新增数据库来源</button></div></header><article class="panel"><div class="table-wrap"><table class="data-table collection-actions-table"><thead><tr><th>名称 / 标识</th><th>地址 / 数据库</th><th>只读账号</th><th>操作</th></tr></thead><tbody>'+items.map(r=>'<tr><td>'+esc(r.name)+'<br><small>'+esc(r.id)+'</small></td><td>'+esc(r.engine)+' · '+(r.engine==='sqlite'?esc(r.file_path):esc(r.host)+':'+esc(r.port||'默认'))+'<br><small>'+esc(r.database)+'</small></td><td>'+esc(r.engine==='sqlite'?'本机文件（只读）':r.username)+'</td><td><button class="button text" data-action="collection-resource-edit" data-kind="databases" data-id="'+esc(r.id)+'">编辑</button><button class="button text" data-action="collection-database-test" data-id="'+esc(r.id)+'">连接测试</button>'+credentialActions('databases',r)+'<button class="button text" data-action="collection-resource-delete" data-kind="databases" data-id="'+esc(r.id)+'">删除</button></td></tr>').join('')+(items.length?'':'<tr><td colspan="4">尚无数据库来源。建议配置仅SELECT权限的专用账号。</td></tr>')+'</tbody></table></div></article></section>';
}

export function formatArchiveTime(value) {
  if (!value) return "历史归档";
  const date=new Date(value);
  if (Number.isNaN(date.getTime())) return "时间不可用";
  return new Intl.DateTimeFormat("zh-CN",{timeZone:"Asia/Shanghai",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"}).format(date);
}


export function collectionRunMessage(release, resources={}) {
 const definition=release.definition,kind=definition.source.kind;
 const sourceText={'dingtalk.attendance':'调用钉钉获取考勤记录','database.reader':'只读查询来源数据库，并按唯一键新增或更新目标记录'}[kind];
 if(!sourceText)throw new Error('当前版本不支持该来源，不能执行。');
 const target=resources.targets?.find(value=>value.id===definition.sink.connection_ref);
 const destination=target?target.name+' / '+(target.database||'JEV_SC')+' / '+definition.sink.table:definition.sink.connection_ref+' / '+definition.sink.table;
 return definition.name+' · v'+release.version+'。将'+sourceText+'。写入目标：'+destination+'。这是实际采集并写入，不是只读预览；未发布草稿不会参与执行。';
}

export function collectionSourceLabel(source){return source?.kind==='database.reader'?(source.query?'数据库 · SQL查询':'数据库 · 表读取'):source?.kind==='dingtalk.attendance'?'钉钉考勤':'未知来源';}
