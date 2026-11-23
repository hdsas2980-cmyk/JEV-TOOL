// Operational metadata only; configuration editing stays in 集成服务.
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[char]));
const value = (text, fallback = '未配置') => escapeHtml(text || fallback);

export function executionSourceSummary(task) {
  const source = task.source || {};
  const entities = Array.isArray(task.source_entities) ? task.source_entities : [];
  return '<strong>' + value(source.name || source.id, '未配置来源连接') + '</strong>'
    + '<small>连接：' + value(source.id) + ' · 数据库：' + value(source.database) + '</small>'
    + (source.connection_available === false ? '<small class="error-text">来源连接不存在</small>' : '')
    + (entities.length ? entities.map(entity => '<small><code>' + value([entity.schema, entity.name].filter(Boolean).join('.'))
      + '</code> · 别名：' + value(entity.alias || entity.name) + ' · 主键：' + value(entity.key) + '</small>').join('') : '<small>未配置来源实体</small>');
}

export function executionTargetSummary(task) {
  const target = task.target || {};
  const actions = Array.isArray(task.target_actions) ? task.target_actions : [];
  return '<strong>' + value(target.name || target.id, '未配置目标连接') + '</strong>'
    + '<small>连接：' + value(target.id) + ' · 系统：' + value(target.system) + '</small>'
    + '<small>账套：' + value(target.account) + ' · 对象：' + value(target.type || task.target_type) + '</small>'
    + '<small>FormId：<code>' + value(target.form_id) + '</code></small>'
    + '<small>动作链：' + value(actions.join(' → ')) + '</small>'
    + (target.connection_available === false ? '<small class="error-text">目标连接不存在</small>' : '');
}
