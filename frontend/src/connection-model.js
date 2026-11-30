export function connectionIdentityChanged(kind, original, value) {
  if (!original?.connection_revision) return false;
  const fields = kind === 'source' ? ['server', 'port', 'database'] : ['system', 'base_url', 'account_id'];
  const normalize = (key, item) => key === 'port' ? Number(item ?? 1433) : key === 'base_url' ? String(item || '').trim().replace(/\/+$/, '') : String(item || '').trim();
  return fields.some(key => normalize(key, original[key]) !== normalize(key, value[key]));
}
export function connectionUsageText(usage) {
  const refs = usage.references || [], commands = usage.unresolved_commands || [];
  return [refs.length ? '引用：' + refs.map(x => `${x.name || x.id}（${x.enabled ? '启用' : '停用/草稿'}）`).join('、') : '没有任务或映射引用。',
    commands.length ? '未闭合命令：' + commands.map(x => x.command_id).join('、') : '没有未闭合命令。'].join('\n');
}
