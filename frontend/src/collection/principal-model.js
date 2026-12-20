export const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const formatTime=value=>{const date=new Date(value);return Number.isNaN(date.getTime())?'—':new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',dateStyle:'short',timeStyle:'medium',hourCycle:'h23'}).format(date);};
export const kindNames={tasks:'任务',applications:'钉钉应用',databases:'数据库来源',targets:'目标存储'};
export const permissionRows=[...Object.keys(kindNames).map(kind=>({permission:'read',kind,title:'查看'+kindNames[kind]})),
 ...['applications','databases'].flatMap(kind=>[{permission:'source.manage',kind,title:'维护'+kindNames[kind]},{permission:'source.use',kind,title:'使用'+kindNames[kind]}]),
 ...[['task.edit','编辑'],['task.publish','发布'],['task.execute','执行 / 计划']].map(([permission,title])=>({permission,kind:'tasks',title})),
 ...[['target.manage','维护目标'],['target.use','使用目标'],['target.ddl','初始化库表']].map(([permission,title])=>({permission,kind:'targets',title})),
 ...[['dingtalk.read','查询通讯录与在离职'],['dingtalk.write','预览并确认通讯录变更']].map(([permission,title])=>({permission,kind:'applications',title}))];
export function scopeValues(data,kind,current=[]) {
 const values=kind==='tasks'?(data?.tasks?.items||[]).map(t=>({id:t.id,name:(t.draft?.source?.kind==='database.reader'?'[同步] ':t.draft?.source?.kind==='dingtalk.attendance'?'[钉钉] ':'')+(t.draft?.name||t.id)})):(data?.resources?.[kind]||[]);
 const unique=new Map(values.map(v=>[v.id,{id:v.id,name:v.name}]));
 for(const id of current)if(id!=='*'&&!unique.has(id))unique.set(id,{id,name:id+'（不在当前列表）'});
 return [...unique.values()];
}
export function definitionFromForm(form) {
 const grants=[];
 for(let i=0;i<permissionRows.length;i++) {
  const {permission,kind}=permissionRows[i],mode=form.elements.namedItem('mode-'+i).value;
  if(mode==='none')continue;
  const ids=mode==='all'?['*']:[...form.elements.namedItem('scope-'+i).selectedOptions].map(o=>o.value);
  if(!ids.length)throw new Error('请为“'+permissionRows[i].title+'”选择对象，或改为不授权。');
  grants.push({permission,kind,ids});
 }
 const definition={name:form.elements.name.value.trim(),enabled:form.elements.enabled.checked,grants};
 const password=form.elements.password.value,confirmation=form.elements.password_confirmation.value;
 if(password||confirmation) {
  if(password!==confirmation)throw new Error('两次输入的密码不一致。');
  if(password.length<8||password.length>256||!/[A-Z]/.test(password)||!/[a-z]/.test(password)||!/[0-9]/.test(password)||!/[!-/:-@\[-`{-~]/.test(password)||/[\x00-\x1f\x7f]/.test(password))throw new Error('密码须为8～256字符，包含大写、小写字母、数字和符号。');
  definition.password=password;definition.password_confirmation=confirmation;
 }
 return definition;
}
export function renderPrincipals(data) {
 const accounts=data?.principals?.items||[];
 return '<section class="page collection-page"><header class="page-heading"><div><h1>业务账户</h1><p>按任务、应用、数据库和目标存储分别授权。</p></div><button class="button primary" data-action="collection-principal-new">新增账户</button></header><article class="panel"><div class="table-wrap"><table class="data-table"><thead><tr><th>账户</th><th>状态</th><th>权限</th><th>操作</th></tr></thead><tbody>'+accounts.map(a=>'<tr><td>'+esc(a.name)+'<br><small>'+esc(a.username)+'</small></td><td>'+esc(a.archived?'已归档':a.enabled?'启用':'停用')+'</td><td>'+esc(a.grants.length)+' 项 · r'+esc(a.version)+'</td><td>'+(!a.archived?'<button class="button text" data-action="collection-principal-edit" data-id="'+esc(a.id)+'">编辑授权</button><button class="button text" data-action="collection-principal-archive" data-id="'+esc(a.id)+'">归档</button>':'只读')+'</td></tr>').join('')+(accounts.length?'':'<tr><td colspan="4">尚无业务账户。新增账户默认停用且没有权限。</td></tr>')+'</tbody></table></div></article><article class="panel"><div class="panel-heading"><h2>授权变更记录</h2><span>当前 '+esc(data?.principals?.audit_count??data?.principals?.audit?.length??0)+' / '+esc(data?.principals?.audit_capacity??10000)+' 条 · 已归档 '+esc(data?.principals?.archived_audit_count??0)+' 条</span><div class="button-row"><button class="button secondary" data-action="collection-principal-audit">查看全部记录</button><button class="button secondary" data-action="collection-principal-audit-archive">归档当前记录</button></div></div><div class="table-wrap"><table class="data-table"><thead><tr><th>时间（UTC+8）</th><th>账户</th><th>操作</th><th>操作者 / 修订</th></tr></thead><tbody>'+(data?.principals?.audit||[]).slice(-50).reverse().map(a=>'<tr><td>'+esc(formatTime(a.at))+'</td><td>'+esc(a.principal_id)+'</td><td>'+esc({create:'创建',update:'更新',archive:'归档',audit_archive:'审计归档'}[a.action]||a.action)+'</td><td>'+esc(a.actor)+' · r'+esc(a.revision)+'</td></tr>').join('')+'</tbody></table></div></article></section>';
}
