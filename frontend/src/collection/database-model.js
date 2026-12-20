import {executionFromValues} from './schedule.js';
import {tlsDefinition} from './tls-fields.js';
export function databaseConnection(values) {
 if(values.engine==='sqlite')return {name:values.name,engine:'sqlite',file_path:values.file_path||''};
 return {name:values.name,engine:values.engine,host:values.host,port:Number(values.port),database:values.database,username:values.username,...tlsDefinition(values),...(values.password?{password:values.password}:{})};
}
export const databasePollingNotice='这是有上界的分页轮询，不是CDC或跨页一致快照。增量水位必须随新增、修改单调推进；删除不会传播，回填旧水位可能漏读。唯一键须保持不变；必要时停用计划、重置进度并全量核对。';
const keyTypes=new Set(['int','bigint','smallint','tinyint','decimal','numeric','date']);
export function usableKeys(metadata) {
 const columns=new Map(metadata.columns.map(c=>[c.name,c]));
 return metadata.unique_keys.filter(keys=>keys.every(name=>{const c=columns.get(name);return c&&!c.nullable&&keyTypes.has(c.type);}));
}
export function suggestedColumns(metadata, names) {
 return metadata.columns.filter(c=>names.includes(c.name)).map(c=>{
  let type='text';
  if(['int','bigint','smallint','tinyint','mediumint'].includes(c.type))type='integer';
  if(['decimal','numeric','money','smallmoney'].includes(c.type))type='decimal';
  if(c.type==='bit')type='boolean';
  if(['datetime','datetime2','smalldatetime','datetimeoffset','timestamp'].includes(c.type))type='timestamp';
  if(type==='text'&&(!c.length||c.length<1||c.length>2048)&&c.type!=='date')throw new Error('字段 '+c.name+' 的类型或长度不能直接推导，请手动配置目标或调整读取字段。');
  if(type==='decimal'&&metadata.query&&(!Number.isInteger(c.precision)||!Number.isInteger(c.scale)))throw new Error('SQL结果字段 '+c.name+' 的小数精度尚不能自动确定，请手动配置映射；需要无损保留时使用文本。');
  if(type==='decimal'&&((c.scale||0)>8||(c.precision||0)-(c.scale||0)>20))throw new Error('字段 '+c.name+' 超出目标decimal(28,8)精度，请明确使用文本保留或调整来源。');
  return {name:c.name,source_field:c.name,type,nullable:c.nullable,...(type==='text'?{max_length:c.type==='date'?10:c.length}:{})};
 });
}
export function databaseDraft(values, metadata, columns) {
 if(!metadata||metadata.table!==values.source_table||metadata.namespace!==values.namespace)throw new Error('请先发现并确认当前来源表字段。');
 const key=JSON.parse(values.key_fields||'[]');
 if(!usableKeys(metadata).some(k=>JSON.stringify(k)===JSON.stringify(key)))throw new Error('请选择真实的受支持唯一索引。');
 const selected=values.columns||[];
 const cursor=values.mode==='incremental'?[...new Set([values.watermark,...key])]:[];
 if(!selected.length||[...key,...cursor].some(k=>!selected.includes(k)))throw new Error('读取字段须包含唯一键及增量水位。');
 if(!values.acknowledge_polling_limits)throw new Error('请确认分页轮询与增量边界。');
 return {name:values.name,source:{kind:'database.reader',connection_ref:values.source_ref,namespace:metadata.namespace,table:metadata.table,columns:selected,key_fields:key,mode:values.mode,cursor_fields:cursor,batch_size:Number(values.batch_size),schema_fingerprint:metadata.fingerprint,naive_utc_offset_minutes:Number(values.naive_utc_offset_minutes),acknowledge_polling_limits:true},execution:executionFromValues(values),sink:{connection_ref:values.target_ref,table:values.target_table,write_mode:'upsert',table_schema:{table:values.target_table,columns}}};
}

// The public progress projection contains a flag and a summary, never the raw cursor.
export function databaseProgressPath(id, reset = false) {
  return `/v1/collection/tasks/progress${reset ? '/reset' : ''}?identifier=${encodeURIComponent(id)}`;
}

export function databaseResultSummary(result) {
  const counts = [['collected', '读'], ['stored', '增'], ['updated', '改'], ['duplicates', '未变'], ['pages', '批次']];
  return counts.filter(([key]) => Number.isSafeInteger(result?.[key]) && result[key] >= 0)
    .map(([key, label]) => `${label} ${result[key]}`).join(' / ');
}

const syncClock = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
});
export function databaseTime(value) {
  const ms = Date.parse(value);
  return Number.isFinite(ms) ? syncClock.format(ms) : '—';
}
