const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function renderCheckpoints(items) {
 if(!items.length)return '';
 const names={'dingtalk.attendance':'钉钉考勤','database.reader':'数据库读取'};
 return '<article class="panel collection-checkpoints"><div class="panel-heading"><h2>未完成配置</h2><span>'+items.length+' 项 · 不可发布或执行</span></div><div class="table-wrap"><table class="data-table"><thead><tr><th>名称</th><th>来源</th><th>暂存修订</th><th>操作</th></tr></thead><tbody>'+items.map(item=>'<tr><td>'+esc(item.editor.values.name||'未命名配置')+(item.editor.task_id?'<small> · 既有任务编辑副本</small>':'')+'</td><td>'+esc(names[item.editor.kind])+'</td><td>r'+esc(item.revision)+'</td><td><button class="button text" data-action="collection-checkpoint-edit" data-collection-id="'+esc(item.id)+'">继续编辑</button><button class="button text" data-action="collection-checkpoint-copy" data-collection-id="'+esc(item.id)+'">复制新配置</button><button class="button text" data-action="collection-checkpoint-delete" data-collection-id="'+esc(item.id)+'">删除暂存</button></td></tr>').join('')+'</tbody></table></div></article>';
}
