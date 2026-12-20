import {searchField} from '../ui.js';
import {escapeHtml as e} from './model.js';
const modules={collection:'同步与考勤',dingtalk:'钉钉集成',integration:'集成',ocr:'OCR'};
export function moduleConflictNotice(conflicts=[]) {
 return conflicts.length?`<div class="notice amber" role="alert"><p>发现 ${conflicts.length} 个 SQL 接口占用模块保留路径。冲突请求不会执行，请在 SQL API 列表核对后改名或删除：${conflicts.map(item=>e('/g/'+item.path)).join('、')}</p></div>`:'';
}
export function filterModuleActions(items=[],{module='',search=''}={}) {
 const query=search.trim().toLowerCase();
 return items.filter(item=>(!module||item.module===module)&&(!query||[item.title,item.path,item.method,modules[item.module]||item.module].join(' ').toLowerCase().includes(query)));
}
export function moduleActionsPanel(items=[],conflicts=[],filters={}) {
 const visible=filterModuleActions(items,filters);
 const groups=[...new Set(items.map(item=>item.module))];
 return moduleConflictNotice(conflicts)+`<section class="panel module-directory" aria-label="模块接口目录">
 <form class="toolbar" id="module-filter-form"><div class="toolbar-start">
 <label class="directory-filter">所属模块<select id="module-filter" aria-label="所属模块"><option value="">全部模块</option>${groups.map(id=>`<option value="${e(id)}" ${filters.module===id?'selected':''}>${e(modules[id]||id)}</option>`).join('')}</select></label>
 ${searchField({id:'search-module',label:'搜索模块接口',placeholder:'搜索动作、路径或请求方法',value:filters.search||'',className:'gateway-search'})}
 <button type="submit" class="btn">搜索</button>${filters.module||filters.search?'<button type="button" class="btn quiet" data-act="clear-module-filter">清除筛选</button>':''}
 </div><span class="hint" role="status">${visible.length} / ${items.length} 个接口</span></form>
 ${visible.length?`<div class="table-scroll"><table><thead><tr><th>模块 / 动作</th><th>请求地址</th><th>调用权限</th><th>操作</th></tr></thead><tbody>${visible.map(item=>`<tr><td><span class="cell-sub module-label">${e(modules[item.module]||item.module)}</span><div class="cell-title">${e(item.title)}</div></td><td><div class="module-route"><span class="method ${item.method==='POST'?'post':''}">${e(item.method)}</span><code>${e(item.path)}</code></div></td><td class="module-authority">${e(item.authorization||'遵循模块授权')}</td><td><button type="button" class="btn quiet small" data-act="module-doc" data-id="${e(item.id)}">调用说明</button></td></tr>`).join('')}</tbody></table></div>`:`<div class="empty"><h2>${items.length?'没有匹配的模块接口':'暂无模块接口'}</h2><p>${items.length?'请更换关键词或清除筛选。':'模块接口目录尚未提供，请刷新后重试。'}</p></div>`}
 </section>`;
}
const quote=value=>"'"+String(value).replaceAll("'",`'"'"'`)+"'";
function moduleCommand(action,origin) {
 const example=action.example||{},query=new URLSearchParams(example.query||{}).toString();
 const url=origin.replace(/\/$/,'')+action.path+(query?'?'+query:'');
 const command=['curl -X '+action.method+' '+quote(url),'  -H "Authorization: Bearer $JEV_ACCESS_TOKEN"'];
 if(example.json){command.push('  -H "Content-Type: application/json"','  --data '+quote(JSON.stringify(example.json)));}
 for(const [name,path] of Object.entries(example.files||{}))command.push('  -F '+quote(name+'=@'+path));
 for(const [name,value] of Object.entries(example.form||{}))command.push('  -F '+quote(name+'='+value));
 return command.join(' \\\n');
}
export function moduleActionDocs(action,origin) {
 const fields=Object.entries({...action.path_parameters,...(action.body||action.query||{})}).map(([name,description])=>'- `'+name+'`：'+description).join('\n');
 return '# '+action.title+'\n\n'+action.method+' '+action.path+'\n\n'+
 '## 登录与权限\n\n需启用网关，关闭时公共入口返回503；Web管理与主机恢复不依赖网关。\n\n先通过 POST /v1/auth/login 使用用户名、密码获取JWT。请求头携带 Authorization: Bearer <access_token>；不使用Query token或API-Key。\n\n'+(action.authorization||'遵循模块授权')+'。\n\n'+
 '## 参数与格式\n\n'+(action.formats||[]).join(' / ')+'\n\n'+fields+'\n\n'+
 '## 调用示例（Shell / cURL）\n\n将路径占位标识（若有）及示例值替换成实际值；JEV_ACCESS_TOKEN由调用方安全保存。\n\n```sh\n'+moduleCommand(action,origin)+'\n```\n\n'+
 (action.legacy_path?'## 旧地址兼容\n\n`'+action.legacy_path+'` 仍可调用，同样经过网关鉴权、IP策略、限流与审计。关闭网关时旧地址也返回503；新配置使用上面的网关地址。\n\n':'')+
 '## 结果与重试\n\n'+(action.retry||'查询不触发新业务执行。')+'\n\nHTTP响应保留模块原有业务格式，不套用SQL结果结构。网关返回X-JEV-Trace用于核对调用日志；日志不保存业务参数、图片或口令。\n';
}

export function moduleActionReference(action,origin) {
 const fields=Object.entries({...action.path_parameters,...(action.body||action.query||{})});
 return `<div class="notice"><p>只查看说明，不调用接口、不执行业务。公共入口需要启用网关。</p></div>
 <h3>请求地址</h3><pre>${e(action.method+' '+origin.replace(/\/$/,'')+action.path)}</pre>
 <h3>登录与权限</h3><p>通过 <code>POST /v1/auth/login</code> 登录，携带 <code>Authorization: Bearer &lt;access_token&gt;</code>。</p><p>${e(action.authorization||'遵循模块授权')}</p>
 <h3>参数与格式</h3><p>${e((action.formats||[]).join(' / '))}</p>${fields.length?`<table><thead><tr><th>参数</th><th>说明</th></tr></thead><tbody>${fields.map(([name,description])=>`<tr><td><code>${e(name)}</code></td><td>${e(description)}</td></tr>`).join('')}</tbody></table>`:'<p class="hint">无需额外业务参数；路径中若有标识，请替换为实际值。</p>'}
 <h3>cURL 示例（Shell）</h3><p class="hint">将示例标识替换为实际值，令牌通过 JEV_ACCESS_TOKEN 传入。</p><pre style="white-space:pre-wrap;overflow-wrap:anywhere">${e(moduleCommand(action,origin))}</pre>
 ${action.legacy_path?`<h3>旧地址兼容</h3><p><code>${e(action.legacy_path)}</code> 仍可调用，同样经过网关鉴权、IP策略、限流与审计。关闭网关时旧地址也返回503；新配置使用上面的网关地址。</p>`:''}
 <h3>结果与重试</h3><p>${e(action.retry||'查询不触发新业务执行。')}</p><p class="hint">响应保留模块原有格式；使用 X-JEV-Trace 核对网关日志，不将业务响应套成SQL结果。</p>`;
}
