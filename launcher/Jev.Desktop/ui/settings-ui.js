export const DEFAULT_PASSWORD = 'lI@223344';
export function deploymentHost(profile) { return profile === 'development' ? '127.0.0.1' : '0.0.0.0'; }
export function storageFieldVisible(key, engine) {
  if (!key.startsWith('JEV_STORAGE_') || key === 'JEV_STORAGE_TARGET') return true;
  if (engine === 'sqlite') return false;
  if (key === 'JEV_STORAGE_MSSQL_PROFILE') return engine === 'mssql';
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

export function backupConfirmation(engine, includeCache) {
  const scope={
    sqlite:`SQLite 在线快照，${includeCache?'包含':'不包含'}缓存。`,
    mssql:'SQL Server 原生 .bak 备份，JEV 必须能访问实例默认备份目录。',
    mysql:'MySQL 使用 mysqldump 导出 .sql，需有效的工具路径和 TLS 证书。',
  }[engine];
  if(!scope)return '运行库未确认，请先刷新数据管理。';
  return scope+'仅保存当前快照，不同步其他库。多库需同一时间点时，请先停服并暂停外部写入。';
}

export function rollbackConfirmation(engine) {
  const source=engine==='mssql'?'SQL Server':'MySQL';
  return `请先停服并暂停外部写入。先备份 ${source}，核对身份和表结构。数据一致时直接切换；有差异时备份现有本地副本，以 ${source} 重建 SQLite，不合并本地独有修改。`;
}

export function migrationConfirmation({items,revision}, inspection={}) {
  const value=key=>items.find(item=>item.key===`JEV_STORAGE_${key}`)?.value;
  const mssql=value('TARGET')==='mssql';
  const port=Number(value('PORT'))||(mssql?1433:3306);
  const destination=`${mssql?'SQL Server':'MySQL'} ${value('HOST')}:${port} / ${value('DATABASE')}`;
  if(mssql&&inspection.preparation?.state==='existing'){
    return {title:'使用已有 JEV 数据库？',confirmLabel:'使用原库',
      text:`目标为 ${destination}。保留原库配置、任务和映射，不迁入本地 SQLite。先备份本地 SQLite，再切换运行数据库。两库不合并、不持续同步。`,
      payload:{expected_revision:revision,confirm:true,existing_identity:inspection.preparation.identity}};
  }
  const preparation=mssql?'库不存在时将自动创建；已有非空库将拒绝迁移。':'仅限已有 MySQL 专用空库；失败后可能留有表，不自动清理或重试。';
  const warning=mssql&&value('MSSQL_PROFILE')==='local-2012'?'仅本机兼容，连接可能不加密。':'';
  return {text:`目标：${destination}。${warning}${preparation}请先停服。备份并核对核心数据后，下次启动使用目标库。保留 SQLite 副本，不持续同步，不迁移采集库。`,
          payload:{expected_revision:revision,confirm:true}};
}
