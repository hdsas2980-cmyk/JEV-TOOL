import {isArrayType, arrayExample, isDateValue} from './arrays.js';
import {serializedParameter, documentationExamples} from './g3.js';
export const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function filterEndpoints(items, search = '', group = '') {
  const term = search.trim().toLowerCase();
  return items.filter(x => (!group || x.group_id === group) && (!term || `${x.name} ${x.path} ${x.description || ''}`.toLowerCase().includes(term)));
}
function inferredType(value) {
  if(Array.isArray(value)){
    if(value.length&&value.every(isDateValue))return 'array_date';
    if(value.length&&value.every(x=>typeof x==='number'))return value.every(Number.isSafeInteger)?'array_integer':'array_number';
    return 'array_string';
  }
  return typeof value==='boolean'?'boolean':typeof value==='number'?(Number.isInteger(value)?'integer':'number'):'string';
}
export function parameterSchema(names, previous = [], values = {}) {
  const old = new Map(previous.map(p => [p.name, p]));
  return names.map(name => old.get(name) || {name, type: inferredType(values[name]), required: true, description: ''});
}
export function endpointPayload(value) {
  const keys = ['name','path','method','request_format','group_id','source_id','sql','mode','multiple_queries','private','max_rows','parameters','conditions','result_fields','cache_ttl_seconds','failure_alert_threshold','description','version'];
  return Object.fromEntries(keys.filter(k => value[k] !== undefined).map(k => [k, k==='parameters'?value[k].map(serializedParameter):value[k]]));
}
export function sampleValues(parameters = []) {
  return Object.fromEntries(parameters.map(p => [p.name, p.default ?? (isArrayType(p.type) ? arrayExample(p.type) : p.type === 'integer' || p.type === 'number' ? 1 : p.type === 'boolean' ? true : p.type === 'date' ? '2026-01-01' : '')]));
}
export function callExample(endpoint, origin) {
  return documentationExamples(endpoint,origin).curl;
}

export function editorProblem(draft, action) {
  if (action !== 'parse') {
    if (!draft.name?.trim()) return {id:'ep-name', message:'请填写接口名称。'};
    if (!/^[a-zA-Z0-9_-]+(?:\/[a-zA-Z0-9_-]+){0,5}$/.test(draft.path || '') || draft.path.length > 150) return {id:'ep-path', message:'路径由字母、数字、下划线、短横线组成，最多六段，不需要 /g/ 前缀。'};
    if (!draft.group_id) return {id:'ep-group', message:'请选择接口分组。'};
    if (!draft.source_id) return {id:'ep-source', message:'请选择 SQL 数据源。'};
    if (!Number.isInteger(draft.max_rows) || draft.max_rows < 1 || draft.max_rows > 1000) return {id:'ep-limit', message:'行数上限必须是 1～1000 的整数。'};
    const cacheTtl=draft.cache_ttl_seconds??0,alertThreshold=draft.failure_alert_threshold??0;
    if (!Number.isInteger(cacheTtl) || cacheTtl < 0 || cacheTtl > 300) return {id:'ep-cache-ttl', message:'响应缓存必须是0～300秒的整数。'};
    if (!Number.isInteger(alertThreshold) || alertThreshold < 0 || alertThreshold > 20) return {id:'ep-alert-threshold', message:'连续失败告警阈值必须是0～20的整数。'};
  }
  for(const [i,p] of (draft.parameters||[]).entries()){try{serializedParameter(p);}catch(error){return {id:`param-default-${i}`,message:`${p.name}：${error.message}`};}}
  if (!draft.sql?.trim()) return {id:'ep-sql', message:'请先编写 SQL。'};
  return null;
}

export function pageItems(items, page = 1, size = 20) {
  const pages=Math.max(1,Math.ceil(items.length/size));
  const current=Math.min(pages,Math.max(1,Number.isFinite(page)?Math.floor(page):1));
  return {items:items.slice((current-1)*size,current*size),page:current,pages,total:items.length};
}
export function filterLogs(items, {query='',status='',caller='',from='',to=''} = {}) {
  const term=query.trim().toLowerCase(),start=from?new Date(from).getTime():-Infinity,end=to?new Date(to).getTime():Infinity;
  return items.filter(x=>(!term||`/g/${x.endpoint} ${x.trace_id} ${x.code}`.toLowerCase().includes(term))&&
    (!caller||x.caller===caller)&&(!status||(status==='success'?x.status>=200&&x.status<300:status==='client'?x.status>=400&&x.status<500:x.status>=500))&&
    new Date(x.created_at).getTime()>=start&&new Date(x.created_at).getTime()<=end);
}
export function selectExport(payload, selectedIds, endpoints) {
  if(!selectedIds.size)return payload;
  const paths=new Set(endpoints.filter(x=>selectedIds.has(x.id)).map(x=>x.path));
  const selected=payload.endpoints.filter(x=>paths.has(x.path));
  if(!selected.length)throw new Error('所选接口已变化，请刷新列表后重新选择。');
  return {...payload,endpoints:selected};
}
