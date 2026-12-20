import {targetCanMap,targetRequirement,targetRequiredActive,isBillTypePath,addTargetMappings} from './target-field-model.js';
/** Lossless helpers for the existing IntegrationConfig, independent of DOM/API. */
export const clone = value => structuredClone(value);
export const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const steps = [['basic','基本信息'],['source','数据来源'],['filters','筛选条件'],['mapping','字段映射'],['preview','预览检查']];
export function stepComplete(id, {issueCount=0, validation=null} = {}) {
  if (id === 'preview') return validation?.valid === true;
  return issueCount === 0;
}
export const targetPath = field => field.path || field.code || field.name || '';
const targetKey=path=>String(path||'').toLowerCase();
export const sameTargetPath=(left,right)=>targetKey(left)===targetKey(right);
export const findTargetField=(type,path)=>path?type?.fields?.find(field=>sameTargetPath(targetPath(field),path)):undefined;

export function renameSourceAlias(config,index,requestedAlias){
  const entity=config?.source_entities?.[index];
  if(!entity)throw new Error('来源实体不存在。');
  const alias=String(requestedAlias??'').trim()||String(entity.name||'').trim();
  if(!/^[A-Za-z_][A-Za-z0-9_]{0,127}$/.test(alias))throw new Error('别名仅支持字母、数字和下划线，且不能以数字开头。');
  const oldAlias=entity.alias||entity.name;
  if(config.source_entities.some((item,i)=>i!==index&&(item.alias||item.name)===alias))throw new Error('来源别名重复，请使用不同别名。');
  if(oldAlias===alias){entity.alias=alias===entity.name?'':alias;return false;}
  const replacePath=value=>typeof value==='string'?value.replace(new RegExp(`(^|[^A-Za-z0-9_])${oldAlias.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')}\\.`, 'g'),`$1${alias}.`):value;
  entity.alias=alias===entity.name?'':alias;
  if(config.detail_entity===oldAlias)config.detail_entity=alias;
  for(const [path,source] of Object.entries(config.target_options?.collection_sources||{})){
    if(source===oldAlias)config.target_options.collection_sources[path]=alias;
  }
  for(const join of config.joins||[]){if(join.left_entity===oldAlias)join.left_entity=alias;if(join.right_entity===oldAlias)join.right_entity=alias;}
  const rewrite=(value)=>{
    if(Array.isArray(value)){for(let i=0;i<value.length;i++)value[i]=rewrite(value[i]);return value;}
    if(!value||typeof value!=='object')return value;
    for(const [key,item] of Object.entries(value)){
      if(key==='value'&&typeof item==='string')value[key]=replacePath(item);
      else if(key==='business_field'&&typeof item==='string')value[key]=replacePath(item);
      else value[key]=rewrite(item);
    }
    return value;
  };
  rewrite(config.filters||[]);rewrite(config.mappings||[]);rewrite(config.target_options||{});
  if(config.editor_state){
    if(typeof config.editor_state.filter_text==='string')config.editor_state.filter_text=replacePath(config.editor_state.filter_text);
    for(const item of config.editor_state.mapping_texts||[])if(typeof item.text==='string')item.text=replacePath(item.text);
  }
  return true;
}
export function rootOrganizationField(root, fields) {
  const alias=root?.alias||root?.name;
  if(!alias)return '';
  const path=`${alias}.org`.toLowerCase();
  return fields.find(item=>item.value.toLowerCase()===path)?.value||'';
}

// Preserve the user's spelling, including the grouping of a top-level OR.
export function appendOrganizationFilter(text, node, field, name) {
  const unit=name.trim();
  if(!field)throw new Error('请在第二步选择含 org 字段的来源主表。');
  if(!unit||/[,，]/.test(unit))throw new Error('请输入一个组织名称。匹配多个组织请用“或者”连接条件。');
  const usesOrg=n=>n?.kind==='field'&&[field.toLowerCase(),'org'].includes(String(n.value).toLowerCase())||n?.args?.some(usesOrg);
  if(usesOrg(node))throw new Error(`已有 ${field} 条件，请在表达式中直接修改；匹配多个组织可用“或者”连接。`);
  const condition=`组织包含(${field}, ${expressionText({kind:'constant',value:unit})})`;
  const left=text.trim();
  if(!left)return condition;
  const isOr=node?.kind==='logical'&&node.value==='or'||node?.kind==='function'&&node.value==='或者';
  return `${isOr?`(${left})`:left} 并且 ${condition}`;
}

// Precedence matches the server parser: OR < AND < comparison < +/- < */ < unary.
// Keep equal-precedence right branches grouped: arithmetic is not freely associative.
export function expressionText(node) {
  function print(n) {
    if (!n) return {text:'', precedence:100};
    const args=(n.args||[]).map(print);
    const wrap=(arg,p,equal=false)=>arg.precedence<p||(equal&&arg.precedence===p)?`(${arg.text})`:arg.text;
    if(n.kind==='constant') {
      const text=n.value==null?'空':typeof n.value==='boolean'?(n.value?'真':'假'):typeof n.value==='string'?`'${n.value.replace(/\\/g,'\\\\').replace(/'/g,"\\'")}'`:String(n.value);
      return {text,precedence:100};
    }
    if(n.kind==='target_parameter'){const value=String(n.value||'').replace(/\\/g,'\\\\').replace(/'/g,"\\'");return {text:`目标参数('${value}')`,precedence:100};}
    if(['field','variable'].includes(n.kind)){const value=String(n.value||'');return {text:n.kind==='field'&&(/^(true|false|null|none|真|假|空)$/i.test(value)||value.startsWith('任务.')||['当前日期','当前日期时间','当前时间','当前执行批次号','当前配置编号','上次成功执行时间'].includes(value))?`[${value}]`:value,precedence:100};}
    if(n.kind==='comparison') {
      const op={eq:'=',ne:'<>',gt:'>',lt:'<',ge:'>=',le:'<=',contains:'包含',not_contains:'不包含'}[n.value];
      if(!op||args.length!==2)throw new Error('不能无损显示未知比较节点，原配置已保留。');
      return {text:`${wrap(args[0],30,true)} ${op} ${wrap(args[1],30,true)}`,precedence:30};
    }
    const logic=n.kind==='logical'?n.value:n.kind==='function'?({'并且':'and','或者':'or','非':'not'}[n.value]):null;
    if(logic) {
      if(logic==='not')return {text:`非 (${args[0].text})`,precedence:60};
      if(!['and','or'].includes(logic))throw new Error('未知逻辑节点。');
      const p=logic==='and'?20:10;
      return {text:args.map(a=>wrap(a,p)).join(logic==='and'?' 并且 ':' 或者 '),precedence:p};
    }
    if(n.kind==='function') {
      const op={add:'+',sub:'-',mul:'*',div:'/'}[n.value];
      if(op) {const p=['add','sub'].includes(n.value)?40:50;return {text:`${wrap(args[0],p)} ${op} ${wrap(args[1],p,true)}`,precedence:p};}
      if(n.value==='取负')return {text:`-${wrap(args[0],60,true)}`,precedence:60};
      return {text:`${n.value}(${args.map(a=>a.text).join(', ')})`,precedence:100};
    }
    throw new Error(`不能无损编辑节点 ${n.kind}；请保留原配置。`);
  }
  return print(node).text;
}
export function hasExpression(node) {
  if (!node || !node.kind) return false;
  // ExpressionNode.to_dict omits value for null; {kind:'constant'} is a valid null literal.
  if (node.kind === 'constant') return true;
  if (['field','variable','target_parameter'].includes(node.kind)) return Boolean(String(node.value || '').trim());
  return Boolean(node.value) && (node.args || []).every(hasExpression);
}
export function filterText(filters = []) {
  const isLogic=(node,op,name)=>node?.kind==='logical'&&node.value===op||node?.kind==='function'&&node.value===name;
  const flatten=node=>isLogic(node,'and','并且')?(node.args||[]).flatMap(flatten):[node];
  const conditions=filters.flatMap(flatten);
  return conditions.map(node=>conditions.length>1&&isLogic(node,'or','或者')?`(${expressionText(node)})`:expressionText(node)).join(' 并且 ');
}
export function targetDefaultState(field) {
  const value=field?.metadata_default;
  const targetRule=field?.default_evidence?.api_omission_allowed===true&&field?.default_evidence?.kind==='target_rule'&&field?.default_evidence?.operation_source;
  const allowed=Boolean(field&&field.available===true&&!field.deprecated_path&&field.default_evidence?.api_omission_allowed!==false&&(targetRule||(['string','boolean','number'].includes(typeof value)&&(typeof value!=='string'||value.trim()!==''))));
  return {allowed,value,reason:targetRule?(field.default_evidence.description||'由目标系统生成'):allowed?(field.default_evidence?.api_omission_allowed===true?`目标接口默认值：${String(value)}`:`表单默认值：${String(value)}；接口自动填充尚未确认，勾选后省略此字段，由目标校验。`):'无目标默认值或接口明确禁止省略；请填写表达式'};
}
export function detectTargetDefaults(config,type) {
  let selected=0, preserved=0;
  for(const row of config.mappings||[]) {
    const field=findTargetField(type,row.target);
    if(!targetDefaultState(field).allowed||row.use_target_default)continue;
    if(hasExpression(row.expression)){preserved++;continue;}
    row.use_target_default=true;selected++;
  }
  return {selected,preserved};
}
export function unmappedTargetFields(config,type) {
  const mapped=new Set((config.mappings||[]).map(row=>targetKey(row.target)));
  return (type?.fields||[]).filter(field=>targetCanMap(field)&&!mapped.has(targetKey(targetPath(field))));
}
export function mappingFilled(row) {
  return Boolean(row?.target) && (Boolean(row?.use_target_default) || hasExpression(row?.expression));
}
export function mappingChecks(config, type) {
  const rows = config.mappings || [];
  const required = (type?.fields || []).filter(f=>targetRequiredActive(f,rows));
  const valid=r=>mappingFilled(r)&&(!r.use_target_default||targetDefaultState(findTargetField(type,r.target)).allowed);
  const missing = required.filter(f=> !rows.some(r=>sameTargetPath(r.target,targetPath(f)) && valid(r)));
  return {total: rows.length, filled: rows.filter(valid).length, required: required.length, missing};
}
export function localIssues(config, {type, filterError='', filterPending=false, availableFields, uniqueKeyCandidates, sharedVariableNodes, dependencyIssues=[]} = {}) {
  const issues=[...dependencyIssues];
  const add=(step,field,message)=>issues.push({step,field,message});
  for (const [key,label] of [['name','任务名称'],['source_id','来源连接'],['source_database','来源库'],['target_profile_id','目标连接'],['target_account','目标账套'],['target_type','目标对象']]) if(!String(config[key] || '').trim()) add('basic',key,`请选择或填写${label}。`);
  if(config.target_options?.trigger_selector==='business_no'&&!sourceBusinessField(config))add('basic','target_options/business_parameters/source/business_field','按业务编号触发必须选择来源主表业务编号字段。');
  if(config.execution_mode === 'schedule' && !config.schedule) add('basic','schedule','定时执行需要填写调度规则。');
  if(!config.target_actions?.length) add('basic','target_actions','请选择目标动作链。');
  const entities=config.source_entities || [];
  const writeback=config.target_options?.nx_writeback;
  if(writeback){
    if(!['department','customer','supplier','material_group','material','unit_group','unit','warehouse','purchase_order','purchase_in_stock'].includes(config.target_type))add('basic','target_options/nx_writeback/template_id','该业务单据尚未验证分录来源对应，不能启用 NX 自动回填。');
    if(!Number.isInteger(writeback.template_id)||writeback.template_id<=0)add('basic','target_options/nx_writeback/template_id','请填写 NX 来源模板的正整数 ID，不是来源表 ID。');
    if(entities.length&&(entities[0].kind!=='table'||entities[0].schema!=='dbo'||String(entities[0].key||'').toLowerCase()!=='recordid'))add('source','entity-0','NX 回填要求 dbo 实体主表及 RecordID 唯一键。');
    if(!config.target_options?.org_routes?.length)add('basic','target_options/nx_writeback/template_id','NX 回填要求已配置的组织路由。');
  }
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
    if(r.target&&type?.field_authority==='target'&&!findTargetField(type,r.target))add('mapping',`map-${i}`,`第 ${i+1} 行目标字段不属于当前目标对象：${r.target}。请重新选择或移除。`);
    if(r.use_target_default&&!targetDefaultState(findTargetField(type,r.target)).allowed)add('mapping',`map-${i}`,`第 ${i+1} 行未确认目标默认值，请取消勾选并填写表达式，或刷新目标字段。`);
    if(!r.target || (!r.use_target_default && !hasExpression(r.expression))) add('mapping',`map-${i}`,`第 ${i+1} 行缺少目标字段或填充表达式；若使用目标默认值请勾选“目标默认值”。`);
    if((config.mappings || []).filter(x=>sameTargetPath(x.target,r.target) && x.scope === r.scope).length > 1) add('mapping',`map-${i}`,`第 ${i+1} 行目标字段重复。`);
  });
  const branches=collectionRows(config);
  for(const {path,source} of branches){
    if(!source||!entities.some(e=>(e.alias||e.name)===source&&e.key))add('mapping','collection',`请为 ${path} 选择带唯一键的明细来源。`);
  }
  if(branches.length>1&&config.target_options?.action_options?.delete_missing_entries)add('basic','action_options','多组明细请取消“删除未传入的分录”，保留未传行。');
  if (availableFields) {
    const known=new Set(availableFields.map(value=>String(value).toLowerCase()));
    const invalid=node=>referencedFields(node,sharedVariableNodes).filter(value=>value && !known.has(value.toLowerCase()));
    (config.mappings||[]).forEach((row,i)=>{const stale=invalid(row.expression);if(stale.length)add('mapping',`map-${i}`,`第 ${i+1} 行引用不存在的来源字段：${[...new Set(stale)].join('、')}。请重新选择，不会兼容忽略。`);});
    const bareCounts=new Map();for(const path of availableFields){const name=String(path).split('.').at(-1);bareCounts.set(name,(bareCounts.get(name)||0)+1);}
    (config.filters||[]).forEach(node=>{const stale=invalid(node).filter(value=>bareCounts.get(value)!==1);if(stale.length)add('filters','filter',`筛选条件引用不存在或同名的来源字段：${[...new Set(stale)].join('、')}。请使用别名.字段。`);});
    (config.joins||[]).forEach((join,i)=>{if(!known.has(`${join.left_entity}.${join.left_field}`.toLowerCase())||!known.has(`${join.right_entity}.${join.right_field}`.toLowerCase()))add('source',`join-${i}`,'多表关联包含已失效的来源字段，请重新选择。');});
    for(const [name,node] of Object.entries(sharedVariableNodes||{})){const stale=invalid(node);if(stale.length)add('basic','shared_context',`共享变量 ${name} 引用不存在的来源字段：${[...new Set(stale)].join('、')}。请编辑共享变量。`);}
    for(const ref of businessSourceReferences(config)){if(!known.has(ref.value.toLowerCase()))add('basic',ref.path,`${ref.label}引用不存在的来源字段：${ref.value}。请重新选择。`);}

    entities.forEach((entity,i)=>{for(const key of ['key','version_column'])if(entity[key]&&!known.has(`${entity.alias||entity.name}.${entity[key]}`.toLowerCase()))add('source',`entity-${i}`,`${entity.name} 的${key==='key'?'记录唯一键':'变更检测字段'}已不在当前来源目录中。`);});
  }
  if(type?.additional_required?.length)add('mapping','target_metadata',`目标账套存在当前适配器尚未覆盖的必填字段：${type.additional_required.map(f=>f.label||f.key).join('、')}。`);
  for(const row of config.mappings||[]){const field=findTargetField(type,row.target);if(field?.available!==false)continue;if(field?.deprecated_path)add('mapping','target_metadata',`目标引用字段使用旧路径 ${row.target}；请改用 ${field.deprecated_path}。`);else if(field)add('mapping','target_metadata',`已映射目标字段不在当前账套元数据中：${row.target}。`);}
  const check=mappingChecks(config,type);
  check.missing.forEach(f=>add('mapping','required',`目标必填字段未映射：${f.label || targetPath(f)}`));
  if(!config.mappings?.length) add('mapping','mappings','至少配置一个字段映射。');
  return issues;
}
export function collectionRows(config) {
  const paths=new Set(),bindings=config.target_options?.collection_sources||{};
  for(const row of config.mappings||[]){
    if(row.use_target_default)continue;
    const target=String(row.target||'');
    for(const match of target.matchAll(/\[\]\./g)){
      const path=target.slice(0,match.index+2);
      if(!['Model.FInStockEntry[].FInStockEntry_Link[]','Model.FPURMRBENTRY[].FPURMRBENTRY_Link[]'].includes(path))paths.add(path);
    }
  }
  const top=[...paths].filter(p=>!p.includes('[].'));
  if(paths.size===1&&!Object.hasOwn(bindings,top[0]))return [];
  return [...paths].map(path=>({path,source:bindings[path]??(top.length===1&&path===top[0]?config.detail_entity:'')}));
}
export function cleanConfig(config) {
  const cleaned=Object.fromEntries(Object.entries(clone(config)).filter(([key])=>!key.startsWith('__')));
  const options=cleaned.target_options||{};
  if(options.collection_sources){
    const active=new Set(collectionRows(cleaned).map(row=>row.path));
    for(const path of Object.keys(options.collection_sources))if(!active.has(path))delete options.collection_sources[path];
    if(!Object.keys(options.collection_sources).length)delete options.collection_sources;
  }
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
  const field=findTargetField(type,row?.target);
  return targetCanMap(field)&&targetRequirement(field).required;
}
export function syncTargetFields(config, type, {addMissing=true,readOnly=false}={}) {
  const result = {added: 0, updated: 0};
  if(readOnly)return result;
  const rows = config.mappings ??= [];
  for (const field of type?.fields || []) {
    const path = targetPath(field);
    const row = rows.find(item => sameTargetPath(item.target,path));
    if (!row && addMissing && targetRequiredActive(field,rows)) {
      rows.push({target:path,expression:{kind:'field',value:''},scope:field.scope||'header',required:true,target_type:field.value_type||'text'});
      result.added++;
    }
    // Refresh must not rewrite saved conversions, scopes, expressions or local
    // non-empty checks. Incompatibilities are reported, never silently migrated.
  }
  if(result.added)syncOrganizationMappings(config,{onlyEmpty:true});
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
  const counts = {joins: 0, mappings: 0, filters: 0, detail: false, business: 0, shared: 0, parameters: 0};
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
  for(const [path,source] of Object.entries(config.target_options?.collection_sources||{})){
    if(tokens.has(source)){delete config.target_options.collection_sources[path];counts.detail=true;}
  }
  counts.shared=Object.values(sharedNodes).filter(node=>referencedFields(node,sharedNodes).some(uses)).length;
  const clearOptions=(value,path=[])=>{
    if(Array.isArray(value)){value.forEach((item,index)=>clearOptions(item,[...path,String(index)]));return;}
    if(!value||typeof value!=='object')return;
    const kinds=['field','constant','variable','function','comparison','logical','conditional'];
    if(kinds.includes(value.kind)&&("value" in value||"args" in value)){
      if(value.kind==='field'&&uses(value.value)){value.value='';return;}
      if(value.kind==='variable'&&referencedFields(value,sharedNodes).some(uses)){value.kind='field';value.value='';delete value.args;return;}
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
// Only a unique bill-type reference from the current form may create a new row.
function billTypeField(type) {
  const fields=(type?.fields||[]).filter(f=>targetCanMap(f)&&f.scope==='header'&&f.reference_form==='BOS_BillType'&&isBillTypePath(f.path));
  return fields.length===1?fields[0]:null;
}
function billTypeRow(config,type) {
  const field=billTypeField(type);
  if(type?.fields?.length&&!field)return undefined;
  return (config.mappings||[]).find(row=>field?sameTargetPath(row.target,field.path):isBillTypePath(row.target));
}
export function mappedBillTypeExpression(config,type) {
  const row=billTypeRow(config,type);
  return row&&(row.use_target_default||(row.expression?.kind!=='constant'&&hasExpression(row.expression)));
}
export function targetBillType(config,type) {
  const options=config.target_options||{};
  if(mappedBillTypeExpression(config,type))return '';
  const configured=options.business_parameters?.target?.bill_type || options.route_review?.bill_type;
  if(configured!=null)return configured;
  const row=billTypeRow(config,type);
  return row?.expression?.kind==='constant' ? String(row.expression.value ?? '') : '';
}
export function setMappingExpression(config,row,node) {
  row.expression=node;
  row.use_target_default=false;
  if(isBillTypePath(row.target)){
    const value=node?.kind==='constant' ? String(node.value ?? '') : '';
    const options=config.target_options??={};
    (options.route_review??={}).bill_type=value;
    ((options.business_parameters??={}).target??={}).bill_type=value;
  }
}
const ORGANIZATION_TARGET_SUFFIXES=["fstockorgid.fnumber","fpurchaseorgid.fnumber","fuseorgid.fnumber","fcreateorgid.fnumber","frequireorgid.fnumber","fentrysettleorgid.fnumber","fsettleorgid.fnumber"];
export const TARGET_ORGANIZATION_CODE_PATH='target_options/business_parameters/target/organization_code';
export const isTargetOrganizationCodeParameter=path=>path===TARGET_ORGANIZATION_CODE_PATH;
export function clearAccountBoundOrganizationMappings(config,oldCode){
  const code=String(oldCode??'').trim();let cleared=0;
  if(!code)return cleared;
  for(const row of config.mappings||[]){
    const target=String(row.target||'').toLowerCase();
    if(!ORGANIZATION_TARGET_SUFFIXES.some(suffix=>target.endsWith(suffix)))continue;
    if(row.expression?.kind==='constant'&&String(row.expression.value??'')===code){
      row.expression={kind:'field',value:''};row.use_target_default=false;cleared++;
    }
  }
  return cleared;
}
export function syncOrganizationMappings(config,{onlyEmpty=false}={}){
  const options=config.target_options||{},parameters=options.business_parameters||{};
  const code=String(parameters.target?.organization_code??'').trim();
  const source=String(parameters.mapping?.organization_source_field??'').trim();
  let updated=0;
  for(const row of config.mappings||[]){
    if(onlyEmpty&&hasExpression(row.expression))continue;
    const target=String(row.target||'').toLowerCase();
    if(!ORGANIZATION_TARGET_SUFFIXES.some(suffix=>target.endsWith(suffix)))continue;
    if(row.expression?.kind==='target_parameter'&&row.expression.value==='target.organization:default')continue;
    const expression=code?{kind:'target_parameter',value:'target.organization:selected'}:source?{kind:'field',value:source}:null;
    if(expression&&(row.use_target_default||JSON.stringify(row.expression)!==JSON.stringify(expression))){row.expression=expression;row.use_target_default=false;updated++;}
  }
  return updated;
}
// Called only after explicit confirmation; never during metadata refresh or draft loading.
export function resetTargetForSwitch(config) {
  config.mappings=[];
  config.target_actions=['Save'];
  const opts=config.target_options??={};
  for(const key of ['collection_sources','route_review','target_metadata_review','reference_binding',
    'reference_resolution','target_default_evidence','confirmation_review_binding','confirmation_records',
    'pending_confirmations'])delete opts[key];
  opts.action_options={verify_base_data:true};
  if(opts.business_parameters){
    delete opts.business_parameters.target;
    delete opts.business_parameters.mapping;
  }
}
export function setConfigPath(config,path,value,type) {
  const selectingBillType=path==='target_options/route_review/bill_type';
  if(selectingBillType&&mappedBillTypeExpression(config,type))return;
  const assign=(key,val)=>{const parts=key.split('/');let obj=config;for(const part of parts.slice(0,-1))obj=obj[part]??={};obj[parts.at(-1)]=val;};
  if(path==='target_type' && config.target_type && value!==config.target_type){
    delete config.target_options?.collection_sources;
    // An account's bill-type choices belong to one physical form only.
    // Keep existing mapping expressions visible for explicit review.
    assign('target_options/route_review/bill_type','');
    assign('target_options/business_parameters/target/bill_type','');
    delete config.target_options.route_review.candidates;
  }
  assign(path,value);
  const links={
    'target_options/route_review/form_id':'target_options/business_parameters/target/form_id',
    'target_options/route_review/bill_type':'target_options/business_parameters/target/bill_type',
  };
  if(links[path])assign(links[path],value);
  if(selectingBillType){
    const row=billTypeRow(config,type),field=billTypeField(type);
    if(row)row.expression=value?{kind:'constant',value}:{kind:'field',value:''};
    else if(value&&field)addTargetMappings(config,[field]);
    const options=type?.bill_types||[], matches=options.filter(item=>String(item.value)===String(value));
    const mapped=billTypeRow(config,type),label=matches[0]?.label;
    if(mapped&&value&&type?.form_id&&matches.length===1&&label&&options.filter(item=>item.label===label).length===1){
      setMappingExpression(config,mapped,{kind:'target_parameter',value:'target.bill_type:'+JSON.stringify([type.form_id,label])});
    }
  }
  if(path==='target_options/business_parameters/target/organization_code'||path==='target_options/business_parameters/mapping/organization_source_field')syncOrganizationMappings(config);
  const mappedParameterPaths={
    'target_options/business_parameters/mapping/business_type':'model.fbiztype',
    'target_options/business_parameters/mapping/stock_direction':'model.fstockdirect',
  };
  const target=mappedParameterPaths[path];
  if(target)for(const row of config.mappings||[]){
    if(String(row.target||'').toLowerCase()===target)setMappingExpression(config,row,{kind:'constant',value});
  }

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
    ...(options.org_routes?.length?{org_routes:options.org_routes}:{}),
    ...(Object.keys(options.collection_sources||{}).length?{collection_sources:options.collection_sources}:{}),
    mappings:(config.mappings||[]).map(row=>({target:row.target,scope:row.scope,expression:row.expression,use_target_default:Boolean(row.use_target_default)})),
    target_profile_id:config.target_profile_id,target_account:config.target_account,target_system:config.target_system,
    target_type:config.target_type,target_actions:config.target_actions,
    business_parameters:options.business_parameters,
    route_review:Object.fromEntries(['form_id','bill_type'].map(key=>[key,route[key]])),
    shared_context:options.shared_context,action_parameters:options.action_parameters,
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

// Labels are presentation evidence, never authority to grant a target mapping.
export function mappingTargetDisplay(row, type, catalogTypes=[]) {
  const path=String(row?.target||''),match=field=>sameTargetPath(targetPath(field),path);
  const field=path?type?.fields?.find(match):null;
  const descriptive=field=>field?.label && field.label.toLowerCase()!==path.toLowerCase();
  const known=descriptive(field)?field:catalogTypes.flatMap(item=>item.fields||[]).find(item=>match(item)&&descriptive(item));
  const label=known?.label || (path?'未识别目标字段':'选择目标字段');
  const warning=!path?'':field?.mapping_supported===false?`目标字段存在，但暂不能组装：${field.mapping_limitation||'未提供对应组装器'}`:field?.available===false?'当前账套不可用，请核对或更换':!field?(type?.field_authority==='target'?'不属于当前目标对象，请重新选择或删除':'尚未取得当前目标字段依据，已保留原映射'):'';
  return {label,warning,field};
}
export function draftSavePayload(config,{step='basic',filterText='',filterDirty=false}={}) {
  const value=cleanConfig(config);
  value.editor_state={...value.editor_state,step,filter_text:filterText,filter_dirty:Boolean(filterDirty),...(!filterDirty?{filter_ast:expressionFingerprint(value.filters||[])}:{})};
  return value;
}

/** Raw spelling is editable metadata; the AST remains execution authority. */
export function savedFilterText(config) {
  const editor=config.editor_state||{};
  if(typeof editor.filter_text==='string'&&(editor.filter_dirty||editor.filter_ast===expressionFingerprint(config.filters||[])))return editor.filter_text;
  return filterText(config.filters||[]);
}

export function expressionFingerprint(value) {
  const normalized=node=>[node?.kind||'',node?.value??null,(node?.args||[]).map(normalized)];
  return JSON.stringify(Array.isArray(value)?value.map(normalized):normalized(value));
}
export function mappingExpressionText(config,row) {
  const saved=config.editor_state?.mapping_texts?.find(item=>item.target===row.target&&item.ast===expressionFingerprint(row.expression));
  return saved?.text??expressionText(row.expression);
}
export function rememberMappingText(config,row,text) {
  config.editor_state??={};
  const saved=(config.editor_state.mapping_texts||[]).filter(item=>item.target!==row.target);
  saved.push({target:row.target,ast:expressionFingerprint(row.expression),text});
  config.editor_state.mapping_texts=saved;
}
