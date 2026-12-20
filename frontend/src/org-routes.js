import {helpTip} from './shared/help-tips.js';
import {esc,clearAccountBoundOrganizationMappings,setConfigPath} from './editor-model.js';
const lookup=(rows,id)=>rows.find(row=>row.id===id);
const label=(rows,id)=>lookup(rows,id)?.name||(id?'连接已失效':'未绑定');
export function organizationFields(config,connections){
  const ids=config.target_options?.organization_ids||[];
  const options=connections.organizations.map(o=>`<label><input type="checkbox" data-task-org="${esc(o.id)}" ${ids.includes(o.id)?'checked':''}> ${esc(o.name)} · ${esc(o.code)}<small>${esc(label(connections.sources,o.source_id))} → ${esc(label(connections.targets,o.target_id))}</small></label>`).join('');
  return `<div class="editor-field org-picker"><span>组织分类 <b class="required-mark">*</b>${helpTip('组织分类','可多选，仅限定允许范围，不自动群发。单个组织传 org_code，业务单据只支持单个组织。主数据（含仓库）可用 org_codes 数组指定 2–5 个组织，同一次请求执行相同操作。')}</span><div tabindex="0" data-org-picker>${options||'请先在组织管理中创建组织并绑定连接。'}</div></div>`;
}
export function deriveOrganizations(ids,connections){
  const rows=ids.map(id=>lookup(connections.organizations,id));
  if(!rows.length||rows.length>64||new Set(ids).size!==ids.length||rows.some(r=>!r))throw new Error('请在第一步选择组织分类。');
  const source=lookup(connections.sources,rows[0].source_id);
  if(!source||rows.some(o=>!lookup(connections.targets,o.target_id)))throw new Error('所选组织缺少来源或目标连接，请在组织管理中补齐。');
  if(rows.some(o=>o.source_id!==source.id))throw new Error('同一任务的组织必须共用一个 NX 来源连接。');
  const routes=rows.map(o=>{const t=lookup(connections.targets,o.target_id);return {org_code:o.code,binding:{profile_id:t.id,system:t.system,base_url:t.base_url,account_id:t.account_id}};});
  if(new Set(routes.map(r=>r.binding.base_url)).size!==1||new Set(routes.map(r=>r.binding.account_id)).size!==ids.length)throw new Error('所选组织须使用同一金蝶服务，且数据中心不能重复。');
  const first=routes[0].binding;
  return {source_id:source.id,source_database:source.database,target_profile_id:first.profile_id,target_account:first.account_id,
    options:{organization_ids:ids,source_binding:{server:source.server,port:source.port,database:source.database},org_routes:routes}};
}
export function organizationIssue(config,connections,expected){
  try{
    const opts=config.target_options||{},wanted=expected||deriveOrganizations(opts.organization_ids||[],connections);
    const {options,...fields}=wanted;
    const equal=(a,b)=>a===b||(a&&b&&typeof a==='object'&&typeof b==='object'&&Object.keys(a).length===Object.keys(b).length&&Object.keys(a).every(k=>equal(a[k],b[k])));
    if(Object.keys(fields).some(k=>config[k]!==fields[k])||!equal(options.org_routes,opts.org_routes)||!equal(options.source_binding,opts.source_binding))return '组织绑定已变化，请重新选择组织并核对连接。';
    return '';
  }catch(err){return err.message;}
}

export function applyOrganizationBinding(draft,ids,connections,selected=ids.length?deriveOrganizations(ids,connections):null){
  const options=draft.target_options??={};
  const changedTarget=!selected||draft.target_profile_id!==selected.target_profile_id||draft.target_account!==selected.target_account||options.org_routes?.[0]?.binding?.base_url!==selected.options.org_routes[0].binding.base_url;
  if(draft.target_profile_id&&changedTarget){
    clearAccountBoundOrganizationMappings(draft,String(options.business_parameters?.target?.organization_code||'').trim());
    if(options.business_parameters?.target?.organization_code!=='')setConfigPath(draft,'target_options/business_parameters/target/organization_code','');
    for(const key of ['confirmation_review_binding','confirmation_records','target_default_evidence','reference_binding','reference_resolution'])delete options[key];
  }
  if(selected){const {options:proof,...fields}=selected;Object.assign(draft,fields);Object.assign(options,proof);}
  else{delete options.organization_ids;delete options.org_routes;delete options.source_binding;Object.assign(draft,{source_id:'',source_database:'',target_profile_id:'',target_account:''});}
  if(changedTarget)delete options.target_metadata_review;
}
