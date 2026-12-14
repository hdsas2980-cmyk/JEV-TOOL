export const DEFAULT_PASSWORD = 'lI@223344';
export function deploymentHost(profile) { return profile === 'development' ? '127.0.0.1' : '0.0.0.0'; }
export function storageFieldVisible(key, engine) {
  if (!key.startsWith('JEV_STORAGE_') || key === 'JEV_STORAGE_TARGET') return true;
  if (engine === 'sqlite') return false;
  return !['JEV_STORAGE_TLS_CA', 'JEV_STORAGE_BACKUP_TOOL'].includes(key) || engine === 'mysql';
}

export function deploymentView({profile={},status}) {
  const name=value=>value==='development'?'开发模式':value==='production'?'生产模式':'待核对';
  const actual=profile.deployment_profile;
  const saved=Object.hasOwn(profile,'saved_deployment_profile')?profile.saved_deployment_profile:actual;
  const differs=saved&&status!=='stopped'&&actual!==saved;
  const note=differs?(actual?`当前运行：${name(actual)}，重启后生效`:'运行模式待核对，请重启服务') : '';
  return {label:name(saved),note};
}
