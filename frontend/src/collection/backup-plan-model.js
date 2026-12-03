import {formatArchiveTime} from './model.js';
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function backupDefinition(formValues,selected){
 if(selected.length>20)throw Error('每组最多选择20个目标。');
 if(formValues.kind==='daily'){
  if(!/^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/.test(formValues.daily_at||''))throw Error('请选择每日备份时间（北京时间）。');
  return {target_ids:selected,interval_hours:null,daily_at:formValues.daily_at};
 }
 const hours=Number(formValues.interval_hours);
 if(!Number.isInteger(hours)||hours<1||hours>168)throw Error('备份间隔为1至168小时。');
 return {target_ids:selected,interval_hours:hours,daily_at:null};
}
export function backupPlanForm(data){
 const p=data.policy,d=p.definition;
 return '<form class="collection-form" data-backup-form><p class="wide collection-hint">'+esc(data.scope)+'</p><p class="wide caption">'+esc(data.requirements||'')+'</p><fieldset class="wide"><legend>纳入本组的采集目标（最多20个）</legend><div class="collection-backup-targets">'+data.targets.map(t=>'<label><input type="checkbox" name="target" value="'+esc(t.id)+'" '+(d.target_ids.includes(t.id)?'checked':'')+'><span>'+esc(t.name)+'<small>'+esc(t.engine)+' · '+esc(t.database)+'</small></span></label>').join('')+(data.targets.length?'':'<p>请先在目标数据新增连接；保存不会初始化数据库。</p>')+'</div></fieldset><label>备份计划<select name="kind"><option value="interval" '+(!d.daily_at?'selected':'')+'>间隔备份</option><option value="daily" '+(d.daily_at?'selected':'')+'>每日定时</option></select></label><label data-hours>间隔（小时）<input type="number" min="1" max="168" name="interval_hours" value="'+esc(d.interval_hours||24)+'"></label><label data-daily>每日时间（北京时间）<input type="time" name="daily_at" step="60" value="'+esc(d.daily_at||'02:00')+'"></label><p class="wide caption">保存范围与时间后，自动计划保持停用；请核对后另行启用。运行时与重启后等待下个时刻，不补跑离线周期。</p><footer class="wide"><button type="button" class="button secondary" data-close>返回目标数据</button><button type="submit" class="button primary">保存备份计划</button></footer></form>';
}
export function backupPlanStatus(data){
 const labels={queued:'排队中',running:'备份中',completed:'完成',failed:'失败',skipped:'本次跳过',interrupted:'中断待核对'};
 return '<div class="panel-heading"><h3>备份状态</h3><div class="collection-toolbar"><button type="button" class="button secondary" data-backup-action="refresh">刷新</button><button type="button" class="button secondary" data-backup-action="enable" '+(data.running||(!data.policy.enabled&&(!data.supported||!!data.binding_error))?'disabled':'')+'>'+(data.policy.enabled?'停用自动备份':'启用自动备份')+'</button><button type="button" class="button primary" data-backup-action="run" '+(data.running||!data.supported||data.binding_error?'disabled':'')+'>立即配对备份</button></div></div><p>自动计划：'+(data.policy.enabled?'已启用':'已停用')+' · 下次：'+(data.next_due?esc(formatArchiveTime(data.next_due)):'—')+'（北京时间）</p>'+(data.running?'<p class="collection-hint">备份正在后台执行，可关闭此窗口；退出JEV会等待备份完成后关闭核心仓储。</p>':'')+(!data.supported?'<p role="alert">当前平台不支持安全配置封套，不会明文落盘；配对备份不可启用。</p>':'')+'<p class="collection-hint">'+esc(data.binding_error||data.scheduler_error||'')+'</p><p class="caption">'+esc(data.retention)+'</p><div class="table-wrap"><table class="data-table"><thead><tr><th>提交时间</th><th>触发</th><th>状态</th><th>结果 / 范围</th><th>操作</th></tr></thead><tbody>'+data.runs.map(r=>'<tr><td>'+esc(formatArchiveTime(r.created_at))+'</td><td>'+(r.trigger==='schedule'?'自动计划':'手动')+'</td><td>'+esc(labels[r.status]||r.status)+'</td><td>'+esc(r.message||'')+(r.result?'<br><code>'+esc(r.result.id)+'</code><br><small>核心库 + '+esc(r.target_ids?.length||0)+' 个目标 + 配置身份</small>':'')+'</td><td>'+(r.result?'<button type="button" class="button text" data-backup-action="verify" data-id="'+esc(r.result.id)+'">校验整组</button>':'—')+'</td></tr>').join('')+(data.runs.length?'':'<tr><td colspan="5">尚无配对备份记录。保存计划不会立即备份。</td></tr>')+'</tbody></table></div>';
}
export function backupPairDetails(value){
 return '<h3>整组校验通过</h3><p>组编号：<code>'+esc(value.id)+'</code></p><ul>'+value.components.map(c=>'<li>'+(c.role==='core'?'核心库':'目标 '+esc(c.target_id))+' · '+esc(c.engine)+' · '+esc(c.database)+' · <code>'+esc(c.id)+'</code></li>').join('')+'</ul><p>已包含配对主机配置与账户身份。清单：'+esc(value.pair_manifest)+'</p><p class="collection-hint">这不是跨库同一事务快照；未冻结其他模块或外部系统写入。恢复前停服并保留当前副本，使用原Windows账户核验本组，再按原实例/库映射恢复核心与选定目标、配对配置与身份，最后核对兼容性及业务数据。未选目标须另行提供对应副本。不会自动恢复。</p>';
}
