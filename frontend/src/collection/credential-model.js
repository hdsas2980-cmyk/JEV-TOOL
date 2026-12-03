const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const formatTime=value=>{const d=new Date(value);return Number.isNaN(d.getTime())?'时间不可用':new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',dateStyle:'short',timeStyle:'medium',hourCycle:'h23'}).format(d);};
export const rotationReasons={scheduled:'定期轮换',expired:'凭据失效',revoked:'凭据撤销或泄露',operator:'管理员更换'};
export function credentialActions(kind,item){
 if(!['applications','databases','targets'].includes(kind))return '';
 if(['targets','databases'].includes(kind)&&item.engine==='sqlite')return '';
 return '<button class="button text" data-action="collection-credential-rotate" data-kind="'+kind+'" data-id="'+esc(item.id)+'">轮换凭据</button><button class="button text" data-action="collection-credential-history" data-kind="'+kind+'" data-id="'+esc(item.id)+'">轮换记录</button>';
}
export function credentialOverview(view){
 const labels={app_key:'应用AppKey',root_department_id:'根部门',engine:'数据库类型',host:'主机',port:'端口',username:'账号',database:'来源库',tls:'TLS',ca_file:'CA文件',tls_ca:'CA文件'};
 return '<div class="wide collection-credential-identity"><strong>'+esc(view.name)+'</strong><span>配置 r'+esc(view.resource_revision)+' · 凭据 r'+esc(view.credential_revision)+'</span><dl>'+Object.entries(view.identity).map(([k,v])=>'<div><dt>'+esc(labels[k]||k)+'</dt><dd>'+esc(v===true?'启用':v===false?'关闭':v||'—')+'</dd></div>').join('')+'</dl></div><section class="wide"><h3>引用范围</h3>'+(view.tasks.length?'<ul>'+view.tasks.map(t=>'<li>'+esc(t.name)+' · '+(t.archived?'已归档':t.schedule_enabled?'计划启用':'计划停用')+'</li>').join('')+'</ul>':'<p>没有任务引用。</p>')+(view.checkpoint_count?'<p>'+esc(view.checkpoint_count)+' 份编辑暂存引用此配置。</p>':'')+'</section>'+(view.blockers.length?'<ul class="wide collection-credential-blockers">'+view.blockers.map(b=>'<li>'+esc(b)+'</li>').join('')+'</ul>':'');
}
export function credentialHistory(view){
 return '<section class="wide"><h3>轮换记录 · '+esc(view.history_count)+' 项</h3><div class="table-wrap"><table class="data-table"><thead><tr><th>时间 / 操作者</th><th>凭据修订</th><th>原因 / 影响范围</th></tr></thead><tbody>'+view.history.map(e=>'<tr><td>'+esc(formatTime(e.at))+'<br>'+esc(e.actor)+'<br><small>'+esc(e.kind)+' · '+esc(e.resource_id)+'</small></td><td>r'+esc(e.previous_credential_revision)+' → r'+esc(e.credential_revision)+'</td><td>'+esc(rotationReasons[e.reason]||e.reason)+'<br>'+esc(e.task_ids.length)+' 个任务'+(e.acknowledged_run_ids.length?' · 核对中断 '+esc(e.acknowledged_run_ids.length)+' 条':'')+'</td></tr>').join('')+(view.history.length?'':'<tr><td colspan="3">尚无轮换记录；历史凭据不会回显或保存到审计。</td></tr>')+'</tbody></table></div></section>';
}
export function runCredentialSummary(run){
 const adapter=run.adapter?'<small>适配器 '+esc(run.adapter.id)+' · v'+esc(run.adapter.version)+'</small><br>':'<small>历史记录未固定适配器版本</small><br>';
 const snap=run.resource_snapshot;if(!snap)return adapter+'<small>历史记录未固定凭据修订</small>';
 return adapter+'<small>来源 '+esc(snap.source.id)+' · 配置 r'+esc(snap.source.resource_revision)+' / 凭据 r'+esc(snap.source.credential_revision)+'<br>目标 '+esc(snap.target.id)+' · 配置 r'+esc(snap.target.resource_revision)+' / 凭据 r'+esc(snap.target.credential_revision)+'</small>';
}
