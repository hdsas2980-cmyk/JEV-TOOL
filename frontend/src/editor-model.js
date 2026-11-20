/** Lossless helpers for the existing IntegrationConfig, independent of DOM/API. */
export const clone = value => structuredClone(value);
export const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const steps = [['basic','基本信息'],['source','数据来源'],['filters','筛选条件'],['mapping','字段映射'],['preview','预览检查']];
export function stepComplete(id, {issueCount=0, validation=null} = {}) {
  if (id === 'preview') return validation?.valid === true;
  return issueCount === 0;
}
export const targetPath = field => field.path || field.code || field.name || '';
export function expressionText(node) {
  if (!node) return '';
  const args = (node.args || []).map(expressionText);
  if (node.kind === 'constant') {
    if (node.value == null) return '空';
    if (typeof node.value === 'boolean') return node.value ? '真' : '假';
    return typeof node.value === 'string' ? `'${node.value.replace(/\\/g,'\\\\').replace(/'/g,"\\'")}'` : String(node.value);
  }
  if (['field','variable'].includes(node.kind)) return String(node.value || '');
  if (node.kind === 'comparison') {
    const op = {eq:'=',ne:'<>',gt:'>',lt:'<',ge:'>=',le:'<=',contains:'包含',not_contains:'不包含'}[node.value];
    if (!op || args.length !== 2) throw new Error('不能无损显示未知比较节点，原配置已保留。');
    return `(${args[0]} ${op} ${args[1]})`;
  }
  if (node.kind === 'logical') {
    if (node.value === 'not') return `非 (${args[0]})`;
    if (!['and','or'].includes(node.value)) throw new Error('未知逻辑节点。');
    return `(${args.join(node.value === 'and' ? ' 且 ' : ' 或 ')})`;
  }
  if (node.kind === 'function') {
    const op = {add:'+',sub:'-',mul:'*',div:'/'}[node.value];
    if (op) return `(${args[0]} ${op} ${args[1]})`;
    if (node.value === '取负') return `(-${args[0]})`;
    return `${node.value}(${args.join(', ')})`;
  }
  throw new Error(`不能无损编辑节点 ${node.kind}；请保留原配置。`);
}
export function hasExpression(node) {
  if (!node || !node.kind) return false;
  // ExpressionNode.to_dict omits value for null; {kind:'constant'} is a valid null literal.
  if (node.kind === 'constant') return true;
  if (['field','variable'].includes(node.kind)) return Boolean(String(node.value || '').trim());
  return Boolean(node.value) && (node.args || []).every(hasExpression);
}
export function filterText(filters = []) {
  return filters.map(node => `(${expressionText(node)})`).join(' 且\n');
}
export function mappingFilled(row) {
  return Boolean(row?.target) && (Boolean(row?.use_target_default) || hasExpression(row?.expression));
}
export function mappingChecks(config, type) {
  const rows = config.mappings || [];
  const hasDetailMappings = rows.some(row=>row.scope === 'detail');
  const required = (type?.fields || []).filter(f=>f.required && (f.scope !== 'detail' || hasDetailMappings));
  const missing = required.filter(f=> !rows.some(r=>r.target === targetPath(f) && mappingFilled(r)));
  return {total: rows.length, filled: rows.filter(mappingFilled).length, required: required.length, missing};
}
export function localIssues(config, {type, filterError='', filterPending=false, availableFields, uniqueKeyCandidates, sharedVariableNodes, dependencyIssues=[]} = {}) {
  const issues=[...dependencyIssues];
  const add=(step,field,message)=>issues.push({step,field,message});
  for (const [key,label] of [['name','任务名称'],['source_id','来源连接'],['source_database','来源库'],['target_profile_id','目标连接'],['target_account','目标账套'],['target_type','目标对象']]) if(!String(config[key] || '').trim()) add('basic',key,`请选择或填写${label}。`);
  if(config.target_options?.trigger_selector==='business_no'&&!sourceBusinessField(config))add('basic','target_options/business_parameters/source/business_field','按业务编号触发必须选择来源主表业务编号字段。');
  if(config.execution_mode === 'schedule' && !config.schedule) add('basic','schedule','定时执行需要填写调度规则。');
  if(!config.target_actions?.length) add('basic','target_actions','请选择目标动作链。');
  const entities=config.source_entities || [];
  if(!entities.length) add('source','source_entities','至少选择一个来源表或视图。');
  if(!['record_id','business_no'].includes(config.target_options?.trigger_selector))add('basic','target_options/trigger_selector','请选择触发参数类型：RecordID 或业务编号。');
  const aliases=entities.map(e=>e.alias || e.name);
  entities.forEach((e,i)=>{
    if(!e.name || !e.schema) add('source',`entity-${i}`,'来源实体缺少表名或命名空间。');
    if(!String(e.key||'').trim())add('source',`entity-${i}`,`${e.name||'来源实体'} 尚未配置记录唯一键；所有参与读取的表或视图都必须配置，包括明细表。`);
    if(aliases.filter(a=>a === aliases[i]).length > 1) add('source',`entity-${i}`,'来源别名重复。');
  });
  const businessField=sourceBusinessField(config);
  if(config.target_options?.trigger_selector==='business_no'&&businessField){
    const rootAlias=String(aliases[0]||'').toLowerCase();
    const selectedAlias=businessField.includes('.')?businessField.slice(0,businessField.lastIndexOf('.')).toLowerCase():'';
    if(!selectedAlias)add('basic','target_options/business_parameters/source/business_field','业务编号字段必须使用“来源别名.字段名”格式。');
    else if(selectedAlias!==rootAlias)add('basic','target_options/business_parameters/source/business_field','业务编号字段必须来自来源主表，不能选择明细表或关联表字段。');
  }
  if(uniqueKeyCandidates){
    entities.forEach((entity,i)=>{
      if(entity.kind!=='table'||!String(entity.key||'').trim())return;
      const identity=entityIdentity(entity);
      if(!Object.hasOwn(uniqueKeyCandidates,identity))return;
      const candidates=(uniqueKeyCandidates[identity]||[]).map(value=>String(value).toLowerCase());
      if(!candidates.includes(String(entity.key).toLowerCase()))add('source',`entity-${i}`,`${entity.name||'来源表'} 的记录唯一键 ${entity.key} 不是当前来源表的单字段主键或唯一索引，请重新选择。`);
    });
  }
  if(config.detail_entity && !aliases.includes(config.detail_entity)) add('source','detail_entity','明细实体不在已选来源中。');
  (config.joins || []).forEach((j,i)=>{
    if(!aliases.includes(j.left_entity) || !aliases.includes(j.right_entity) || !j.left_field || !j.right_field || !['LEFT','RIGHT','INNER'].includes(j.join_type)) add('source',`join-${i}`,'请完成关联两侧的实体、字段和方向。');
  });
  if (aliases.length>1) {
    const connected=new Set([aliases[0]]);
    for(let pass=0;pass<aliases.length;pass++) for(const join of config.joins||[]) {
      if(connected.has(join.left_entity)||connected.has(join.right_entity)){connected.add(join.left_entity);connected.add(join.right_entity);}
    }
    if(aliases.some(alias=>!connected.has(alias)))add('source','joins','多个来源实体尚未完成关联，请配置关联关系；不会默认执行笛卡尔积。');
  }
  const shared=config.target_options?.shared_context?.variables||{};
  if(Object.keys(shared).length && !sharedVariableNodes)add('basic','shared_context','共享变量依赖尚未完成检查，请检查本步；不会将未检查视为通过。');
  if ((config.filters || []).some(node => referencedFields(node,sharedVariableNodes).some(value => !value.trim()))) add('filters','filter','筛选条件含已失效的来源字段，请重新选择并解析；不会静默取消过滤。');
  if(filterError) add('filters','filter',filterError);
  else if(filterPending) add('filters','filter','筛选表达式尚未解析。');
  (config.mappings || []).forEach((r,i)=>{
    if(r.target&&type?.fields?.length&&!type.fields.some(f=>targetPath(f)===r.target))add('mapping',`map-${i}`,`第 ${i+1} 行目标字段不属于当前对象：${r.target}。请重新选择或移除。`);
    if(!r.target || (!r.use_target_default && !hasExpression(r.expression))) add('mapping',`map-${i}`,`第 ${i+1} 行缺少目标字段或填充表达式；若使用目标默认值请勾选“目标默认值”。`);
    if((config.mappings || []).filter(x=>x.target === r.target && x.scope === r.scope).length > 1) add('mapping',`map-${i}`,`第 ${i+1} 行目标字段重复。`);
  });
  if (availableFields) {
    const known=new Set(availableFields.map(value=>String(value).toLowerCase()));
    const invalid=node=>referencedFields(node,sharedVariableNodes).filter(value=>value && !known.has(value.toLowerCase()));
    (config.mappings||[]).forEach((row,i)=>{const stale=invalid(row.expression);if(stale.length)add('mapping',`map-${i}`,`第 ${i+1} 行引用不存在的来源字段：${[...new Set(stale)].join('、')}。请重新选择，不会兼容忽略。`);});
    (config.filters||[]).forEach(node=>{const stale=invalid(node);if(stale.length)add('filters','filter',`筛选条件引用不存在的来源字段：${[...new Set(stale)].join('、')}。`);});
    (config.joins||[]).forEach((join,i)=>{if(!known.has(`${join.left_entity}.${join.left_field}`.toLowerCase())||!known.has(`${join.right_entity}.${join.right_field}`.toLowerCase()))add('source',`join-${i}`,'多表关联包含已失效的来源字段，请重新选择。');});
    for(const [name,node] of Object.entries(sharedVariableNodes||{})){const stale=invalid(node);if(stale.length)add('basic','shared_context',`共享变量 ${name} 引用不存在的来源字段：${[...new Set(stale)].join('、')}。请编辑共享变量。`);}
    for(const ref of businessSourceReferences(config)){if(!known.has(ref.value.toLowerCase()))add('basic',ref.path,`${ref.label}引用不存在的来源字段：${ref.value}。请重新选择。`);}
    const push=config.target_options?.push?.source_fid_expression;if(push){const stale=invalid(push);if(stale.length)add('basic','push',`下推来源FID表达式引用失效字段：${stale.join('、')}。`);}
    entities.forEach((entity,i)=>{for(const key of ['key','version_column'])if(entity[key]&&!known.has(`${entity.alias||entity.name}.${entity[key]}`.toLowerCase()))add('source',`entity-${i}`,`${entity.name} 的${key==='key'?'记录唯一键':'变更检测字段'}已不在当前来源目录中。`);});
  }
  if(type?.additional_required?.length)add('mapping','target_metadata',`目标账套存在当前适配器尚未覆盖的必填字段：${type.additional_required.map(f=>f.label||f.key).join('、')}。`);
  for(const row of config.mappings||[]){const field=type?.fields?.find(f=>targetPath(f)===row.target&&f.available===false);if(field?.deprecated_path)add('mapping','target_metadata',`目标引用字段使用旧路径 ${row.target}；请改用 ${field.deprecated_path}。`);else if(field)add('mapping','target_metadata',`已映射目标字段不在当前账套元数据中：${row.target}。`);}
  const check=mappingChecks(config,type);
  check.missing.forEach(f=>add('mapping','required',`目标必填字段未映射：${f.label || targetPath(f)}`));
  if(!config.mappings?.length) add('mapping','mappings','至少配置一个字段映射。');
  return issues;
}
export function cleanConfig(config) {
  const cleaned=Object.fromEntries(Object.entries(clone(config)).filter(([key])=>!key.startsWith('__')));
  const options=cleaned.target_options||{};
  // RTID is a source filter expression, never a business parameter. Remove legacy
  // storage paths from requests while retaining the expression in filters.
  if(options.business_parameters?.source) delete options.business_parameters.source.rtid;
  if(options.route_review) delete options.route_review.source_rtid;
  if(options.route_review) delete options.route_review.state;
  return cleaned;
}
export function nextMappingIndex(rows, current) {
  for(let i=current+1;i<rows.length;i++) if(!mappingFilled(rows[i])) return i;
  return current+1<rows.length ? current+1 : -1;
}
export function entityIdentity(entity) { return `${entity.schema || 'dbo'}::${entity.name || entity.table || ''}`; }

/** Target constraints come from the catalog, never from an editable checkbox. */
export function requiredMapping(row, type) {
  const field=type?.fields?.find(f=>targetPath(f)===row?.target);
  if(field?.available===false)return false;
  if(type?.fields?.length&&!field)return false;
  return typeof field?.required === 'boolean' ? field.required : Boolean(row?.required);
}
export function syncTargetFields(config, type, {addMissing=true,readOnly=false}={}) {
  const result = {added: 0, updated: 0};
  if(readOnly)return result;
  const rows = config.mappings ??= [];
  for (const field of type?.fields || []) {
    const path = targetPath(field);
    let row = rows.find(item => item.target === path);
    if (!row && field.required && addMissing) {
      row = {target: path, expression: {kind: 'field', value: ''}, scope: field.scope || 'header', required: true, target_type: field.value_type || 'text'};
      rows.push(row); result.added++;
    } else if (row) {
      const next = {scope: field.scope || row.scope, required: typeof field.required === 'boolean' ? field.required : Boolean(row.required), target_type: field.value_type || row.target_type};
      if (Object.entries(next).some(([key, value]) => row[key] !== value)) {Object.assign(row, next); result.updated++;}
    }
  }
  // Newly discovered required organization fields must inherit the task's explicitly
  // selected organization code/source, just like existing organization mappings.
  if(addMissing)syncOrganizationMappings(config,{onlyEmpty:true});
  return result;
}
export function referencedFields(node, sharedNodes={}, seen=new Set()) {
  if (!node || typeof node !== 'object') return [];
  let nested=[];
  if(node.kind==='variable'&&String(node.value).startsWith('任务.')){const name=String(node.value).slice(3);if(!seen.has(name)&&sharedNodes?.[name])nested=referencedFields(sharedNodes[name],sharedNodes,new Set([...seen,name]));}
  return [...(node.kind === 'field' ? [String(node.value || '')] : []),...nested,...(node.args || []).flatMap(child=>referencedFields(child,sharedNodes,seen))];
}
export function businessSourceReferences(config){
  const refs=[],options=config.target_options||{};
  for(const [group,entries] of Object.entries(options.business_parameters||{}))for(const [key,value] of Object.entries(entries||{}))if(value&&(key.endsWith('_source_field')||(group==='source'&&key==='business_field')))refs.push({path:'target_options/business_parameters/'+group+'/'+key,value:String(value),label:group==='source'&&key==='business_field'?'业务编号字段（当前业务参数）':'业务参数 '+group+'.'+key});
  return refs;
}
/** Clear only field AST nodes: a constant containing "table.field" is not a reference. */
export function detachSourceReferences(config, entity, sharedNodes={}) {
  const tokens = new Set([entity?.alias, entity?.name].filter(Boolean));
  const uses = value => [...tokens].some(token => String(value).toLowerCase().startsWith(`${token}.`.toLowerCase()));
  const counts = {joins: 0, mappings: 0, filters: 0, detail: false, business: 0, shared: 0, parameters: 0, push: 0};
  const joins = config.joins || [];
  config.joins = joins.filter(join => !tokens.has(join.left_entity) && !tokens.has(join.right_entity));
  counts.joins = joins.length - config.joins.length;
  for (const row of config.mappings || []) {
    if (referencedFields(row.expression,sharedNodes).some(uses)) {row.expression = {kind: 'field', value: ''}; counts.mappings++;}
  }
  const clearFields = node => {
    if (node.kind === 'variable' && referencedFields(node,sharedNodes).some(uses)) {counts.filters++;return;}
    if (node.kind === 'field' && uses(node.value)) {node.value = ''; counts.filters++;}
    for (const arg of node.args || []) clearFields(arg);
  };
  for (const node of config.filters || []) clearFields(node);
  if (tokens.has(config.detail_entity)) {config.detail_entity = ''; counts.detail = true;}
  counts.shared=Object.values(sharedNodes).filter(node=>referencedFields(node,sharedNodes).some(uses)).length;
  const clearOptions=(value,path=[])=>{
    if(Array.isArray(value)){value.forEach((item,index)=>clearOptions(item,[...path,String(index)]));return;}
    if(!value||typeof value!=='object')return;
    const kinds=['field','constant','variable','function','comparison','logical','conditional'];
    if(kinds.includes(value.kind)&&("value" in value||"args" in value)){
      if(value.kind==='field'&&uses(value.value)){value.value='';if(path[0]==='push')counts.push++;return;}
      if(value.kind==='variable'&&referencedFields(value,sharedNodes).some(uses)){value.kind='field';value.value='';delete value.args;if(path[0]==='push')counts.push++;return;}
      for(const [index,arg] of (value.args||[]).entries())clearOptions(arg,[...path,'args',String(index)]);
      return;
    }
    for(const [key,child] of Object.entries(value)){
      const keyName=key.toLowerCase(),childPath=[...path,key];
      const sourceSlot=keyName.endsWith('_source_field')||keyName==='source_field'||(keyName==='business_field'&&path[0]==='business_parameters'&&path[1]==='source');
      if(sourceSlot&&typeof child==='string'&&uses(child)){
        value[key]='';
        if(path[0]==='business_parameters')counts.parameters++;else counts.business++;
      }else clearOptions(child,childPath);
    }
  };
  const options=config.target_options||{};
  for(const [key,value] of Object.entries(options))if(key!=='shared_context')clearOptions(value,[key]);
  return counts;
}

export function previewRecordKey(raw, selector) {
  const value = String(raw || '').trim();
  if (!value) throw new Error('请填写预览触发定位值。');
  if (selector === 'business_no') return value;
  if (selector !== 'record_id') throw new Error('请先在基本信息选择触发参数类型：RecordID 或业务编号。');
  return /^-?\d+$/.test(value) && Number.isSafeInteger(Number(value)) ? Number(value) : value;
}

export function sourceBusinessField(config) {
  const options=config.target_options||{};
  return String(options.business_parameters?.source?.business_field??'').trim();
}
export function targetBillType(config) {
  const options=config.target_options||{};
  const configured=options.business_parameters?.target?.bill_type || options.route_review?.bill_type;
  if(configured)return configured;
  const row=(config.mappings||[]).find(item=>item.target==='Model.FBillTypeID.FNumber');
  return row?.expression?.kind==='constant' ? String(row.expression.value ?? '') : '';
}
export function setMappingExpression(config,row,node) {
  row.expression=node;
  if(row.target==='Model.FBillTypeID.FNumber'){
    const value=node?.kind==='constant' ? String(node.value ?? '') : '';
    setConfigPath(config,'target_options/route_review/bill_type',value);
  }
}
const ORGANIZATION_TARGET_SUFFIXES=["fstockorgid.fnumber","fpurchaseorgid.fnumber","fuseorgid.fnumber","fcreateorgid.fnumber","frequireorgid.fnumber","fentrysettleorgid.fnumber","fsettleorgid.fnumber"];
export const TARGET_ORGANIZATION_CODE_PATH='target_options/business_parameters/target/organization_code';
export const isTargetOrganizationCodeParameter=path=>path===TARGET_ORGANIZATION_CODE_PATH;
export function syncOrganizationMappings(config,{onlyEmpty=false}={}){
  const options=config.target_options||{},parameters=options.business_parameters||{};
  const code=String(parameters.target?.organization_code??'').trim();
  const source=String(parameters.mapping?.organization_source_field??'').trim();
  let updated=0;
  for(const row of config.mappings||[]){
    if(onlyEmpty&&hasExpression(row.expression))continue;
    const target=String(row.target||'').toLowerCase();
    if(!ORGANIZATION_TARGET_SUFFIXES.some(suffix=>target.endsWith(suffix)))continue;
    const expression=code?{kind:'constant',value:code}:source?{kind:'field',value:source}:null;
    if(expression&&JSON.stringify(row.expression)!==JSON.stringify(expression)){row.expression=expression;updated++;}
  }
  return updated;
}
export function setConfigPath(config,path,value) {
  const assign=(key,val)=>{const parts=key.split('/');let obj=config;for(const part of parts.slice(0,-1))obj=obj[part]??={};obj[parts.at(-1)]=val;};
  assign(path,value);
  const links={
    'target_options/route_review/form_id':'target_options/business_parameters/target/form_id',
    'target_options/route_review/bill_type':'target_options/business_parameters/target/bill_type',
  };
  if(links[path])assign(links[path],value);
  if(path==='target_options/route_review/bill_type' && value!==''){
    for(const row of config.mappings||[])if(row.target==='Model.FBillTypeID.FNumber')row.expression={kind:'constant',value};
  }
  if(path==='target_options/business_parameters/target/organization_code'||path==='target_options/business_parameters/mapping/organization_source_field')syncOrganizationMappings(config);
}


function stableValue(value){
  if(value===undefined)return null;
  if(Array.isArray(value))return value.map(stableValue);
  if(!value||typeof value!=='object')return value;
  return Object.fromEntries(Object.keys(value).sort().map(key=>[key,stableValue(value[key])]));
}
export function confirmationBinding(config){
  const options=config.target_options||{},route=options.route_review||{};
  return stableValue({
    source_id:config.source_id,source_database:config.source_database,source_entities:config.source_entities,
    joins:config.joins,detail_entity:config.detail_entity,filters:config.filters,
    mappings:(config.mappings||[]).map(row=>({target:row.target,scope:row.scope,expression:row.expression,use_target_default:Boolean(row.use_target_default)})),
    target_profile_id:config.target_profile_id,target_account:config.target_account,target_system:config.target_system,
    target_type:config.target_type,target_actions:config.target_actions,
    business_parameters:options.business_parameters,
    route_review:Object.fromEntries(['form_id','bill_type'].map(key=>[key,route[key]])),
    shared_context:options.shared_context,push:options.push,action_parameters:options.action_parameters,
    action_options:options.action_options,trigger_selector:options.trigger_selector,
  });
}
export function confirmationBindingChanged(before,after){
  return JSON.stringify(confirmationBinding(before||{}))!==JSON.stringify(confirmationBinding(after||{}));
}
export function confirmationReviewMatches(config){
  const marker=config?.target_options?.confirmation_review_binding;
  return Boolean(marker)&&JSON.stringify(marker)===JSON.stringify(confirmationBinding(config||{}));
}

export function confirmationText(row){
  return String(row.revised_item||'').trim() || (typeof row.item==='string'?row.item:JSON.stringify(row.item));
}
export function confirmationRows(config){
  const rows=(config.target_options?.confirmation_records||[]).map(item=>({...clone(item)}));
  for(const item of config.target_options?.pending_confirmations||[]){const key=JSON.stringify(item),row=rows.find(r=>JSON.stringify(r.item)===key);if(row)row.confirmed=false;else rows.push({item:clone(item),confirmed:false,evidence:''});}
  return rows;
}
export function applyConfirmationReview(config,rows){
  config.target_options??={};
  if(rows.some(row=>row.confirmed&&!String(row.evidence||'').trim()))throw new Error('已确认事项必须填写依据。');
  config.target_options.confirmation_records=clone(rows);
  config.target_options.pending_confirmations=rows.filter(row=>!row.confirmed).map(row=>clone(row.item));
  if(rows.some(row=>row.confirmed))config.target_options.confirmation_review_binding=confirmationBinding(config);
  else delete config.target_options.confirmation_review_binding;
}
export function invalidateConfirmations(config){
  const rows=confirmationRows(config),hadConfirmed=rows.some(row=>row.confirmed),hadMarker=Boolean(config?.target_options?.confirmation_review_binding);
  delete config?.target_options?.confirmation_review_binding;
  if(hadConfirmed){applyConfirmationReview(config,rows.map(row=>({...row,confirmed:false})));delete config.target_options.confirmation_review_binding;}
  return hadConfirmed||hadMarker;
}
