export const DEFAULT_PASSWORD = 'lI@223344';
export function deploymentHost(profile) { return profile === 'development' ? '127.0.0.1' : '0.0.0.0'; }
export function storageFieldVisible(key, engine) {
  if (!key.startsWith('JEV_STORAGE_') || key === 'JEV_STORAGE_TARGET') return true;
  if (engine === 'sqlite') return false;
  return !['JEV_STORAGE_TLS_CA', 'JEV_STORAGE_BACKUP_TOOL'].includes(key) || engine === 'mysql';
}
