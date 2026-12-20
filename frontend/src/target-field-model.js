/** Target observations are display evidence; task mappings remain user data. */
export const requirementLabels = Object.freeze({interface_required:'接口必填',conditional_required:'条件必填',business_required:'业务必填',recommended:'推荐配置',optional:'可选',unknown:'按业务选择'});
export function targetRequirement(field) {
  const rule=field?.requirement;
  const level=field?.source==='legacy_protocol_hint'?'unknown':rule?.level in requirementLabels?rule.level:'unknown';
  return {level,label:requirementLabels[level],required:level==='interface_required'&&rule?.hard_required===true,reason:rule?.reason||'未取得目标操作的明确约束，不据此推定必填或可选。'};
}
export function targetCanMap(field) {
  return Boolean(field?.path&&field.available!==false&&field.mapping_supported!==false&&!field.deprecated_path);
}
export function mappingRequirementDisplay(field) {
  const rule = targetRequirement(field);
  const allowEmpty = !rule.required;
  return {
    allowEmpty,
    nullabilityLabel: allowEmpty ? '允许为空' : '',
    nullabilityMark: allowEmpty ? '✔' : '',
    nullabilityClass: allowEmpty ? 'is-optional' : 'is-required',
    nullabilityTitle: allowEmpty
      ? '目标接口未声明必须提供此字段。'
      : '目标接口要求提供此字段。',
  };
}

export function targetFieldDescription(field) {
  const requirement=targetRequirement(field);
  return [field?.entity||'操作参数',field?.scope==='detail'?'明细':'表头',requirement.label,
    field?.mapping_supported===false?`暂不能组装：${field.mapping_limitation||'未提供对应组装器'}`:field?.mapping_limitation||''].filter(Boolean).join(' · ');
}
export function targetPickerItems(fields=[]) {
  return fields.map((field,index)=>({value:field.path||`unresolved:${field.observation_id||index}`,label:field.label||field.key||'未命名字段',
    description:targetFieldDescription(field),group:field.entity||'操作参数',disabled:!targetCanMap(field),field}));
}
export function targetRequiredActive(field,rows=[]) {
  if(!targetRequirement(field).required||!targetCanMap(field))return false;
  const collections=field.collection_paths||(field.path.includes('[].')?[field.path.split('[].')[0]+'[]']:[]);
  return collections.every(collection=>rows.some(row=>!row.use_target_default&&String(row.target||'').toLowerCase().startsWith(collection.toLowerCase()+'.')));
}

export function targetFieldPriority(field,rows=[]) {
  const rule=targetRequirement(field);
  if(rule.required)return 0;
  if(rule.level==='conditional_required'&&field.requirement?.conditional_rule?.entity_participation&&
    field.collection_paths?.some(path=>!rows.some(row=>String(row.target||'').toLowerCase().startsWith(path.toLowerCase()+'.'))))return 3;
  if(['business_required','conditional_required'].includes(rule.level))return 1;
  if(rule.level==='recommended'||field?.requirement?.recommended)return 2;
  return 3;
}
export function targetDirectorySummary(catalog={},rows=[]) {
  const fields=catalog.fields||[],mapped=new Set(rows.map(row=>String(row.target).toLowerCase()));
  return {total:fields.length,available:fields.filter(targetCanMap).length,configured:rows.length,
    addable:fields.filter(f=>targetCanMap(f)&&!mapped.has(String(f.path).toLowerCase())).length,
    needed:fields.filter(f=>targetCanMap(f)&&targetFieldPriority(f,rows)<3&&!mapped.has(String(f.path).toLowerCase())).length};
}
// Kingdee uses FBillType for simple production receipts and FBillTypeID for sales issues.
export const isBillTypePath=path=>/^Model\.FBillType(?:ID)?\.FNumber$/i.test(path||'');
export function addTargetMappings(config,fields=[]) {
  config.mappings??=[];const seen=new Set(config.mappings.map(row=>String(row.target).toLowerCase()));let added=0;
  for(const field of fields){const key=String(field?.path||'').toLowerCase();if(!targetCanMap(field)||seen.has(key))continue;
    const options=config.target_options;
    const billType=isBillTypePath(field.path)&&(options?.business_parameters?.target?.bill_type||options?.route_review?.bill_type);
    const expression=billType?{kind:'constant',value:billType}:{kind:'field',value:''};
    config.mappings.push({target:field.path,expression,scope:field.scope||'header',
      required:targetRequirement(field).required,target_type:field.value_type||'text',use_target_default:false});seen.add(key);added++;
  }return added;
}
