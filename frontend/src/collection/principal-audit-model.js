import {esc,formatTime} from './principal-model.js';
export function auditRows(items) {
 return '<div class="table-wrap"><table class="data-table"><thead><tr><th>时间（UTC+8）</th><th>账户</th><th>操作</th><th>操作者 / 修订</th></tr></thead><tbody>'+items.map(item=>'<tr><td>'+esc(formatTime(item.at))+'</td><td>'+esc(item.principal_id)+'</td><td>'+esc({create:'创建',update:'更新',archive:'账户归档',audit_archive:'审计归档'}[item.action]||item.action)+(item.record_count?' · '+esc(item.record_count)+' 条':'')+'</td><td>'+esc(item.actor)+' · r'+esc(item.revision)+'</td></tr>').join('')+(items.length?'':'<tr><td colspan="4">暂无授权变更记录。</td></tr>')+'</tbody></table></div>';
}
export function auditPage(page,canReturn=false) {
 return '<p class="collection-hint">'+(page.archive_id?'归档批次 '+esc(page.archive_id)+' · 完整性已核验':'当前记录')+' · '+esc(page.total)+' 条；本页 '+esc(page.items.length)+' 条</p>'+auditRows(page.items)+'<footer class="button-row"><button class="button secondary" data-audit-nav="current">当前记录</button><button class="button secondary" data-audit-nav="return"'+(canReturn?'':' disabled')+'>返回上一批</button><button class="button secondary" data-audit-nav="previous"'+(page.previous_offset===null?' disabled':'')+'>上一页</button><button class="button secondary" data-audit-nav="next"'+(page.next_offset===null?' disabled':'')+'>下一页</button><button class="button secondary" data-audit-nav="older"'+(page.older_archive?'':' disabled')+'>更早归档</button></footer>';
}
export function auditArchiveMessage(preview) {
 return '将当前 '+preview.count+' 条（修订 '+preview.first_revision+'～'+preview.last_revision+'）保存为核心数据库内的只读归档。历史不删除，账户和权限不变；归档后可继续维护账户。';
}
