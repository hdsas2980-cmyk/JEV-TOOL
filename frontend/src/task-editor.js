import {issueButton,mountIssue} from './shared/field-issue.js';
import {reviewIssues} from './review-issues.js';
import {organizationFields,organizationIssue,applyOrganizationBinding} from './organizations.js';
import {openObjectDirectory} from './object-directory.js';
import {helpTip} from './shared/help-tips.js';
import {renderMappingView} from './mapping-view.js';
import {targetCanMap,targetRequirement,targetPickerItems,targetDirectorySummary,targetFieldPriority,addTargetMappings} from './target-field-model.js';
import customerDraft from './customer-task.json';
import {createUuid} from './identifiers.js';
import { publicationLabel, publicationSummary, publicationPayload } from './task-publication.js';
import {resetTargetForSwitch, rootOrganizationField, appendOrganizationFilter} from './editor-model.js';
import { confirmAction } from './component-library.js';
import { api } from './api.js';
import { clone, esc, steps, targetDefaultState, detectTargetDefaults, unmappedTargetFields, mappingTargetDisplay, draftSavePayload, targetPath, findTargetField, expressionText, filterText, savedFilterText, mappingExpressionText, rememberMappingText, hasExpression, mappingFilled, mappingChecks, localIssues, cleanConfig, nextMappingIndex, entityIdentity, requiredMapping, syncTargetFields, detachSourceReferences, previewRecordKey, setConfigPath, sourceBusinessField, targetBillType, mappedBillTypeExpression, setMappingExpression, isTargetOrganizationCodeParameter, stepComplete, renameSourceAlias } from './editor-model.js';
import { icon, makeDialogWindow, openPicker, suspendParent } from './ui.js';
import { mountExpression, openExpression } from './expression-editor.js';
import {openSharedContext} from './review-dialogs.js';
import { notifyFeedback } from './component-library.js';

let dialog, draft, original, catalog={}, connections={sources:[],targets:[],organizations:[]}, sourceTables=[], columns=new Map(), keyCandidates=new Map(), columnErrors=new Map();
let ui, onSaved=()=>{}, expressionController, openEpoch=0;
const $=selector=>dialog?.querySelector(selector);
const typeNames={text:'文本',decimal:'小数',integer:'整数',date:'日期',datetime:'日期时间',boolean:'布尔'};
const TARGET_TYPES=[
  ['supplier','供应商'],['customer','客户'],['material_group','存货组'],['material','存货档案'],['purchase_order','采购订单'],
  ['purchase_in_stock','采购入库'],['purchase_return','采购退货'],['other_out_stock','生产领料（其他出）'],
  ['production_return','生产退料（其他入）'],['sales_order','销售订单'],['production_in_stock','简单生产入库'],['sales_out_stock','销售出库'],['stock_gain','盘盈单'],['stock_loss','盘亏单'],['warehouse','仓库'],['unit_group','计量组'],['unit','单位']
];
const TARGET_FORM_IDS={supplier:'BD_SUPPLIER',customer:'BD_Customer',material_group:'BD_MATERIAL',material:'BD_MATERIAL',purchase_order:'PUR_PurchaseOrder',purchase_in_stock:'STK_InStock',purchase_return:'PUR_MRB',other_out_stock:'STK_MisDelivery',production_return:'STK_Miscellaneous',sales_order:'SAL_SaleOrder',production_in_stock:'SP_InStock',sales_out_stock:'SAL_OUTSTOCK',stock_gain:'STK_StockCountGain',stock_loss:'STK_StockCountLoss',warehouse:'BD_STOCK',unit_group:'BD_UNITGROUP',unit:'BD_UNIT'};
const targetDefinition=code=>catalog.types?.find(type=>type.code===code);
const targetFormId=code=>targetDefinition(code)?.form_id||TARGET_FORM_IDS[code];
const targetLabel=code=>targetDefinition(code)?.label||TARGET_TYPES.find(([key])=>key===code)?.[1]||code;
const BASIC_GLOBAL_PARAMETER_KEYS=new Set(['mapping.business_type','mapping.stock_direction']);

const currentType=()=>ui?.targetMetadata&&draft&&ui.targetMetadata.code===draft.target_type&&ui.targetMetadata.profile_id===draft.target_profile_id&&ui.targetMetadata.account_id===draft.target_account?ui.targetMetadata:catalog.types?.find(t=>t.code===draft.target_type)||{code:draft.target_type,label:TARGET_TYPES.find(([code])=>code===draft.target_type)?.[1]||draft.target_type,fields:[],action_chains:[]};
const safeExpression=node=>{try{return expressionText(node);}catch{return '[当前节点需人工核对，原值已保留]';}};
const feedback=(message,error=false,silent=false)=>{
  ui.feedback=message;ui.feedbackError=error;
  const node=$('#editor-feedback');
  if(node){
    node.hidden=!message;
    if(error&&message)node.replaceChildren(issueButton(message));else node.textContent=message;
    node.classList.toggle('error-text',error);
  }
  if(!silent&&!dialog?.open)notifyFeedback(message,error);
};
const backendIssues=result=>Array.isArray(result?.issues)?result.issues.filter(item=>item?.message):[];
const issueStep=item=>steps.some(([id])=>id===item?.step)?item.step:'preview';
const issueText=item=>{
  const label=steps.find(([id])=>id===issueStep(item))?.[1]||'预览检查';
  const field=item?.field&&item.field!=='configuration'?` · ${item.field}`:'';
  return `${label}${field}：${item.message}`;
};
function changed(){
  ui.revision++;const discard=$('[data-action="discard-local"]');if(discard)discard.hidden=false;const publish=$('[data-action="publish"]');if(publish)publish.disabled=true;ui.validation=null;ui.preview=null;ui.previewError='';ui.reviewVisible=false;if(!ui.feedbackError||$('#step-validation-summary,[data-task-issue]'))feedback('有未保存修改',false,true);clearStepIssues();updateSteps();
}
function inputValue(input){
  const {type,value}=input;
  if(type==='checkbox')return input.checked;
  if(input.inputMode==='numeric')return /^\d+$/.test(value)&&Number.isSafeInteger(Number(value))?Number(value):value;
  return type==='number'&&value!==''?Number(value):value;
}
function field(label,path,value,{readonly=false,required=false,type='text',numeric=false,hint=''}={}){
  return `<label class="editor-field" for="task-field-${esc(path)}"><span>${esc(label)}${required?'<b class="required-mark"> *</b>':''}${helpTip(label,hint)}</span><input id="task-field-${esc(path)}" type="${type}" ${numeric?'inputmode="numeric"':''} data-path="${esc(path)}" value="${esc(value)}" ${readonly?'readonly data-task-readonly':''} ${required?'required':''}></label>`;
}
function textarea(label,path,value,{hint=''}={}){
  return `<label class="editor-field" for="task-field-${esc(path)}"><span>${esc(label)}${helpTip(label,hint)}</span><textarea id="task-field-${esc(path)}" data-path="${esc(path)}" rows="3">
${esc(value)}</textarea></label>`;
}
function select(label,path,value,items,required=false){
  const choices=items.map(x=>Array.isArray(x)?{value:x[0],label:x[1]}:x);
  if(value!=='' && value!==undefined && !choices.some(i=>String(i.value)===String(value)))choices.unshift({value,label:`${value}（已保存值）`});
  return `<label class="editor-field"><span>${esc(label)}${required?'<b class="required-mark"> *</b>':''}</span><select id="task-field-${esc(path)}" data-path="${esc(path)}" ${required?'aria-required="true"':''}><option value="">请选择</option>${choices.map(i=>`<option value="${esc(i.value)}" ${String(value)===String(i.value)?'selected':''}>${esc(i.label||i.value)}</option>`).join('')}</select></label>`;
}
const pick=(label,value,attrs='',disabled=false)=>`<button type="button" class="picker-trigger" ${attrs} ${disabled?'disabled':''} title="${esc(value || label)}"><span>${esc(value || label)}</span>${icon('search',14)}</button>`;
const cardHead=(title,detail='',badge='',actions='')=>`<div class="editor-section-head"><div><h3>${esc(title)}${helpTip(title,detail)}</h3></div><div class="editor-section-head-side">${badge?`<span class="tag tag-muted">${esc(badge)}</span>`:''}${actions}</div></div>`;
function sourceFields(){return (draft.source_entities||[]).flatMap(e=>(columns.get(entityIdentity(e))||[]).map(f=>({value:`${e.alias||e.name}.${f.name||f.column||f.code}`,label:f.label||f.name||f.column||f.code,type:f.type||f.data_type||'',group:e.alias||e.name,tableGroup:e.alias&&e.alias!==e.name?`${e.schema||'dbo'}.${e.name}（${e.alias}）`:`${e.schema||'dbo'}.${e.name}`})));}
function variables(){
  const base=(catalog.variables||[]).map(i=>({...i,value:i.name,label:i.name}));
  for(const [name,item] of Object.entries(draft.target_options?.shared_context?.variables||{})) base.push({value:`任务.${name}`,label:`共享变量 · ${name}`,type:item.type,description:item.expression});
  return base;
}
function parameterExpression(identity){
  const escaped=String(identity).replace(/\\/g,'\\\\').replace(/'/g,"\\'");
  return `目标参数('${escaped}')`;
}
function targetCatalogIdentity(kind,path,label){
  return `${kind}:`+JSON.stringify([String(path),String(label)]);
}
function accountGlobalValues(){
  const account=String(draft.target_account||'').trim();
  const values=[];
  const add=(item,group,description,identity)=>{
    if(item?.value===undefined||item?.value===null||String(item.value)==='')return;
    values.push({
      value:String(item.value),expression:parameterExpression(identity||`jev:${item.key}`),
      label:item.label||item.key||String(item.value),
      group:group||item.group||'受控全局参数',disabled:Boolean(item.disabled),onSelect:item.onSelect,
      description:`${description||item.description||'JEV受控全局参数'}${account?`（账套 ${account}）`:''}`
    });
  };
  const grouped=catalog.global_parameter_groups||[];
  if(grouped.length){
    for(const group of grouped) for(const item of group.items||[]) add(item,group.label,item.description||group.description,`jev:${item.key}`);
  }else{
    for(const item of catalog.global_parameters||[]) add(item,item.group,item.description,`jev:${item.key}`);
  }
  const metadata=currentType();
  const seen=new Set();
  const enumParameters=Array.isArray(metadata.enum_parameters)?metadata.enum_parameters:[];
  if(enumParameters.length){
    for(const parameter of enumParameters){
      for(const item of parameter.values||[]){
        const label=String(item.label||item.value);
        const key=`${parameter.path}\u0000${label}`;
        if(seen.has(key))continue;seen.add(key);
        const state=[parameter.locked===true?'目标系统新建锁定':parameter.visible===false?'目标系统新建隐藏':'可配置',parameter.required?'必填':'非必填'].join(' · ');
        const meaning=item.description||parameter.description||'';
        add({value:item.value,label:`${parameter.label||parameter.path} · ${label}`,disabled:parameter.editable===false},`目标目录枚举 · ${parameter.label||parameter.path}`,`来自当前账套 ${account||''} 目标字段 ${parameter.path} 的有效 Value；执行时按参数身份重新解析，不保存为手工常量。${state}。${meaning?`${meaning} `:''}`,targetCatalogIdentity('target.enum',parameter.path,label));
      }
    }
  }else{
    for(const field of metadata.fields||[]){
      for(const item of field.enum_values||[]){
        const label=String(item.label||item.value),key=`${field.path}\u0000${label}`;
        if(seen.has(key))continue;seen.add(key);
        add({value:item.value,label:`${field.label||field.path} · ${label}`},`目标目录枚举 · ${field.label||field.path}`,`来自当前账套目标字段 ${field.path} 的有效 Value；执行时按参数身份重新解析。`,targetCatalogIdentity('target.enum',field.path,label));
      }
    }
  }
  for(const parameter of metadata.reference_parameters||[]){
    for(const item of parameter.values||[]){
      const label=String(item.label||item.value),key=`${parameter.path}\u0000${label}`;
      if(seen.has(key))continue;seen.add(key);
      add({value:item.value,label:`${parameter.label||parameter.path} · ${label}`},`目标引用目录 · ${parameter.label||parameter.path}`,`${parameter.description||'来自当前账套的有效引用编码'}；目标字段 ${parameter.path} 写入 FNumber，不写名称或内码；执行时从当前目标目录解析编码，不写死为常量。`,targetCatalogIdentity('target.reference',parameter.path,label));
    }
  }
  for(const item of metadata.bill_types||[]){
    const label=String(item.label||item.value||'');
    if(!label||item.value===undefined||item.value===null)continue;
    const formId=String(metadata.form_id||draft.target_options?.route_review?.form_id||'');
    add({value:item.value,label:`单据类型 · ${label}`},'当前账套单据类型',`来自当前账套表单 ${formId||'未绑定'} 的有效单据类型；切换目标或表单后按新目录解析。`,`target.bill_type:`+JSON.stringify([formId,label]));
  }
  add({value:'默认组织',label:'默认组织'},'当前账套组织目录','优先使用任务选择的组织。未选择时仅使用当前账套唯一可用组织，多组织需明确选择。','target.organization:default');
  for(const item of ui?.targetOrganizations||[]) if(item?.number) add({
    value:item.number,label:`组织编码 · ${item.name||item.number}`,
    onSelect:()=>{draft.target_options??={};draft.target_options.business_parameters??={};draft.target_options.business_parameters.target??={};draft.target_options.business_parameters.target.organization_code=String(item.number);changed();}
  },'当前账套组织目录',`选中当前账套组织；目标连接变更后需从新账套重新选择，引用本身保持不变。`,`target.organization:selected`);
  return values;
}
function sourceDirectoryComplete(){return !ui.sourceError&&!columnErrors.size&&Boolean(draft.source_entities?.length)&&draft.source_entities.every(entity=>columns.get(entityIdentity(entity))?.length);}
function expressionOptions({filter=false}={}){
  const fields=sourceFields(),variableItems=variables();
  const filterContext=filter?{
    source_fields:sourceDirectoryComplete()?Object.fromEntries(fields.map(item=>[item.value,item.type])):null,
    shared_variables:Object.fromEntries(variableItems.filter(item=>item.value.startsWith('任务.')&&item.type).map(item=>[item.value,item.type]))
  }:undefined;
  return {fields,variables:variableItems,functions:catalog.functions||[],globalValues:filter?[]:accountGlobalValues(),filterContext};
}
function issues(){const complete=sourceDirectoryComplete();const verifiedKeys=complete?Object.fromEntries((draft.source_entities||[]).filter(entity=>entity.kind==='table').map(entity=>[entityIdentity(entity),(keyCandidates.get(entityIdentity(entity))||[]).filter(item=>!String(item.columns||'').includes(',')).map(item=>String(item.columns||''))])):undefined;const result=localIssues(draft,{type:currentType(),filterError:ui.filterError,filterPending:ui.filterDirty && Boolean(ui.filterText.trim()),availableFields:complete?sourceFields().map(item=>item.value):undefined,uniqueKeyCandidates:verifiedKeys,sharedVariableNodes:ui.dependencyReview?.shared_nodes,dependencyIssues:ui.dependencyReview?.issues||[]});const orgError=organizationIssue(draft,connections);if(orgError)result.unshift({step:'basic',field:'organization_ids',message:orgError});if(ui.sourceError||columnErrors.size)result.push({step:'source',field:'source_metadata',message:'来源目录未完整读取，无法核实字段依赖；请重新读取目录或检查来源连接。'});return result;}
function setPath(path,value){const previous=path.split('/').reduce((object,key)=>object?.[key],draft);if(Object.is(previous,value))return;setConfigPath(draft,path,value,currentType());}
async function reviewDependencies(){
  const epoch=openEpoch,signature=JSON.stringify(draft),result=await api.integration.dependencies(cleanConfig(draft));
  if(epoch!==openEpoch||signature!==JSON.stringify(draft))throw new Error('检查期间配置已变化，请重新检查。');
  ui.dependencyReview=result;return result;
}
async function loadTargetOrganizations(){
  const epoch=openEpoch;ui.targetOrganizations=[];ui.targetOrganizationsError='';
  if(!draft.target_profile_id)return;
  const profile=connections.targets.find(item=>item.id===draft.target_profile_id);
  if(!profile){ui.targetOrganizationsError='所选目标连接不存在，无法读取组织目录。';return;}
  if(String(profile.account_id||'')!==String(draft.target_account||'')){ui.targetOrganizationsError='任务账套ID与目标连接账套不一致，组织目录不可用于此任务。';return;}
  try{
    const result=await api.integration.targetOrganizations(profile.id);
    if(epoch!==openEpoch||draft.target_profile_id!==profile.id||String(draft.target_account)!==String(profile.account_id))return;
    ui.targetOrganizations=(result.items||[]).filter(item=>item?.number&&item?.name);
    if(!ui.targetOrganizations.length)ui.targetOrganizationsError='当前账套未返回可选择的组织；未使用内码或其他账套目录代替编码。';
  }catch(error){if(epoch===openEpoch&&draft?.target_profile_id===profile.id)ui.targetOrganizationsError=error.message;}
}
async function refreshTargetMetadata(persist=false){
  const epoch=openEpoch,identity=[draft.target_type,draft.target_profile_id,draft.target_account].join('|');
  try{const result=await api.integration.targetFields(cleanConfig(draft));if(epoch!==openEpoch||identity!==[draft.target_type,draft.target_profile_id,draft.target_account].join('|'))throw new Error('读取期间目标绑定已改变，请重新刷新。');result.label=targetLabel(result.code);ui.targetMetadata=result;ui.targetMetadataError='';const synced=syncTargetFields(draft,result,{addMissing:persist,readOnly:ui.readOnlyOnly});if(persist&&!ui.readOnlyOnly){draft.target_options??={};draft.target_options.target_metadata_review=clone(result);}if(!ui.readOnlyOnly&&(persist||synced.added||synced.updated))changed();return {...result,synced};}
  catch(error){if(epoch===openEpoch&&identity===[draft?.target_type,draft?.target_profile_id,draft?.target_account].join('|'))ui.targetMetadataError=error.message;throw error;}
}
async function pickObject(){
  const epoch=openEpoch, profile_id=draft.target_profile_id, account_id=draft.target_account;
  const active=()=>epoch===openEpoch&&dialog.open&&profile_id===draft?.target_profile_id&&account_id===draft?.target_account;
  if(!profile_id||!account_id)return feedback('请先选择目标连接，再选择业务对象。',true);
  if(ui.loadingDirectory)return;
  const state=ui;state.loadingDirectory=true;
  try{
    const params={profile_id,account_id,purpose:'picker'};
    const snapshot=await api.integration.targetDirectory(params);
    if(!active())return;
    const value=await openObjectDirectory(dialog,draft.target_type,snapshot,form_id=>api.integration.targetDirectory({...params,form_id,scope:snapshot.scope}));
    if(!active()||!value||value===draft.target_type)return;
    const metadataDriven=['customer','purchase_requisition','department'];
    if(metadataDriven.includes(value)||metadataDriven.includes(draft.target_type)){
      if(draft.mappings?.length&&!await confirmAction({title:'切换目标对象',message:`将清除当前草稿的 ${draft.mappings.length} 条字段映射，并重置目标操作。已发布版本不变。`,confirmText:'切换并重设',cancelText:'保留当前对象'}))return;
      if(!active())return;
      resetTargetForSwitch(draft);
    }
    setPath('target_type',value);changed();
    delete draft.target_options?.action_options?.delete_missing_entries;
    delete draft.target_options?.action_options?.ignore_negative_stock;
      if(['stock_gain','stock_loss'].includes(draft.target_type)){
        setPath('target_options/action_options/stock_fid_column',draft.target_type==='stock_loss'?'kdCode2':'kdCode');
        draft.target_actions=['Save'];
      }else if(draft.target_options?.action_options)delete draft.target_options.action_options.stock_fid_column;
      ui.targetMetadata=null;delete draft.target_options?.target_metadata_review;const route=draft.target_options??={};route.route_review??={};const form=targetFormId(draft.target_type);if(form)setPath('target_options/route_review/form_id',form);const chains=currentType()?.action_chains||[];if(!chains.some(chain=>chain.join('|')===(draft.target_actions||[]).join('|')))draft.target_actions=[...(chains.find(chain=>chain.join('|')==='Save|Submit|Audit')||chains[0]||[])];syncTargetFields(draft,currentType());try{if(draft.target_profile_id&&draft.target_account)await refreshTargetMetadata();}catch{}render();
  }finally{state.loadingDirectory=false;}
}
function applyOrganizationSelection(ids){
  applyOrganizationBinding(draft,ids,connections);
  ui.targetMetadata=null;ui.orgInput='';
}
function ensure(){
  if(dialog)return;
  dialog=document.createElement('dialog');dialog.id='task-editor-dialog';dialog.className='task-editor-dialog';makeDialogWindow(dialog,{kind:'wizard',size:'large'});dialog.setAttribute('aria-labelledby','editor-title');
  document.body.append(dialog);
  dialog.addEventListener('cancel',e=>{e.preventDefault();closeEditor();});
  dialog.addEventListener('click',event=>handleClick(event).catch(error=>feedback(error.message,true)));
  dialog.addEventListener('dblclick',event=>{
    const source=event.target.closest('[data-fill-field]');if(source)assignSource(source.dataset.fillField);
    const expression=event.target.closest('[data-edit-expression]');if(expression){event.preventDefault();editExpression(Number(expression.dataset.editExpression)).catch(error=>feedback(error.message,true));}
  });
  dialog.addEventListener('input',event=>{
    const path=event.target.dataset.path;if(path&&event.target.tagName!=='SELECT'&&!path.endsWith('/use_target_default')){setPath(path,inputValue(event.target));changed();}
    const search=event.target.dataset.search;if(search){ui[search]=event.target.value;filterLists(search);if(search==='sourceSearch'){const q=ui.sourceSearch.trim().toLowerCase();const count=sourceTables.filter(t=>`${t.schema||'dbo'} ${t.name||t.table||''} ${t.kind||t.type||''}`.toLowerCase().includes(q)).length;const node=dialog.querySelector('[data-source-count]');if(node)node.textContent=`目录命中 ${count} / ${sourceTables.length} 项 · 已选 ${draft.source_entities.length} 项`;}}
    if(event.target.matches('[data-filter-org]'))ui.orgInput=event.target.value;
    const preview=event.target.dataset.preview;if(preview)ui.previewInputs[preview]=event.target.value;
  });
  dialog.addEventListener('change',async event=>{
    if(event.target.hasAttribute('data-nx-writeback')){
      draft.target_options??={};
      if(event.target.checked)draft.target_options.nx_writeback={template_id:0};
      else delete draft.target_options.nx_writeback;
      changed();render();return;
    }
    if(event.target.dataset.alias!==undefined){try{renameSourceAlias(draft,Number(event.target.dataset.alias),event.target.value);changed();render();}catch(error){feedback(error.message,true);render();}return;}
    const path=event.target.dataset.path;
    if(event.target.hasAttribute('data-task-org')){
      const ids=[...dialog.querySelectorAll('[data-task-org]:checked')].map(el=>el.dataset.taskOrg);
      try{applyOrganizationSelection(ids);}
      catch(error){event.target.checked=!event.target.checked;locateBlocker('basic','organization_ids',error.message);return;}
      changed();render();
      if(!ids.length){ui.reviewVisible=true;showIssues('basic',{focus:true});return;}
      const current=ui,version=ui.revision;
      await loadSource();if(current!==ui||version!==ui.revision)return;
      await loadTargetOrganizations();if(current!==ui||version!==ui.revision)return;
      try{if(draft.target_type)await refreshTargetMetadata();await reviewDependencies();}catch(error){if(current===ui)feedback(error.message,true);}
      if(current===ui&&version===ui.revision)render();return;
    }
    if(path?.endsWith('/use_target_default')&&event.target.checked) {
      const row=draft.mappings[Number(path.split('/')[1])];
      if(ui.targetMetadataError||!targetDefaultState(findTargetField(currentType(),row.target)).allowed){event.target.checked=false;feedback('该字段未确认默认值，请先刷新目标字段或填写表达式。',true);return;}
      draft.target_options??={};draft.target_options.target_metadata_review=clone(ui.targetMetadata);
    }
    if(path && path!=='target_actions') { const value=inputValue(event.target); setPath(path,value); changed(); }
    if(['target_type','target_profile_id','source_id'].includes(path)&&draft.target_options?.action_options){
      delete draft.target_options.action_options.delete_missing_entries;
      delete draft.target_options.action_options.ignore_negative_stock;
    }
    if(path==='execution_mode'||path==='target_options/business_parameters/target/organization_code'||path==='target_options/business_parameters/mapping/organization_source_field'||path?.includes('/use_target_default'))render();
    if(path==='target_actions'){draft.target_actions=String(event.target.value).split('|').filter(Boolean);changed();}
    if(event.target.matches('[data-directory-select]')){const key=event.target.dataset.directorySelect;event.target.checked?ui.directorySelected.add(key):ui.directorySelected.delete(key);const count=dialog.querySelector('[data-source-selection-count]'),add=dialog.querySelector('[data-action="add-selected"]');if(count)count.textContent=`${ui.directorySelected.size} 项已选`;if(add)add.disabled=ui.directorySelected.size===0;}
    if(event.target.matches('[data-detail-entity]')){const index=Number(event.target.dataset.detailEntity),entity=draft.source_entities[index],value=entity?.alias||entity?.name||'';draft.detail_entity=event.target.checked?value:'';dialog.querySelectorAll('[data-detail-entity]').forEach(node=>{if(node!==event.target)node.checked=event.target.checked?false:false;});changed();render();}
  });
}
function shell(){
  dialog.innerHTML=`<div class="task-editor-shell${ui.readOnlyOnly?' readonly-mode':''}">
    <header class="editor-head"><div class="task-editor-caption"><h2 id="editor-title">${ui.readOnlyOnly?'核查任务':ui.isNew?'新建任务':'编辑任务'}</h2>${draft.name?`<span class="task-editor-name" title="${esc(draft.name)}">${esc(draft.name)}</span>`:''}</div><div class="editor-window-actions"><span class="tag tag-muted">${draft.published_version==null?'':draft.enabled?'已启用 · ':'已停用 · '}${esc(publicationSummary(draft))}</span><button type="button" class="icon-close" data-action="collapse" aria-label="收起任务草稿" title="收起草稿">${icon('minimize')}</button><button type="button" class="icon-close" data-action="close" aria-label="关闭编辑器" title="返回任务列表">${icon('close')}</button></div></header>
    <nav class="editor-steps" aria-label="集成配置步骤">${steps.map(([id,label],i)=>`<button type="button" class="editor-step" data-step="${id}" aria-describedby="task-step-status-${id}"><b aria-hidden="true">${i+1}</b><strong>${label}</strong><small id="task-step-status-${id}" class="task-step-status" data-step-label="${id}">待配置</small></button>`).join('')}</nav>
    <section class="editor-body"><div id="editor-content" class="editor-scroll"></div></section>
    <footer class="editor-foot"><div class="editor-actions"><div class="task-footer-group"><button type="button" class="button secondary" data-action="check-step">检查本步</button><button type="button" class="button secondary" data-action="save">保存草稿</button><details class="task-more-actions"><summary class="button secondary">更多</summary><div class="task-more-panel"><button type="button" class="button secondary" data-action="save-close">保存并返回</button><button type="button" class="button secondary" data-action="discard-local" hidden>放弃本次修改</button><button type="button" class="button secondary" data-action="discard-draft">放弃草稿修改</button></div></details></div><span id="editor-feedback" class="editor-feedback" role="status"></span><div class="task-footer-group task-footer-navigation"><button type="button" class="button secondary" data-action="prev">上一步</button><button type="button" class="button primary" data-action="next">下一步${icon('arrow',16)}</button><button type="button" class="button primary" data-action="publish">发布</button></div></div></footer>
  </div>`;
}
function updateSteps(){
  if(!draft || !$('#editor-title'))return;
  const all=[...issues(),...backendIssues(ui.validation)];
  steps.forEach(([id],index)=>{
    const problems=all.filter(i=>issueStep(i)===id),count=problems.length;
    const blocked=problems.some(i=>i.severity!=='warning')&&(ui.visited.has(id)||ui.reviewVisible);
    const complete=stepComplete(id,{issueCount:count,validation:ui.validation});
    const b=$(`[data-step="${id}"]`);b.classList.toggle('active',ui.step===id);b.classList.toggle('completed',complete);b.classList.toggle('error',blocked);b.setAttribute('aria-current',ui.step===id?'step':'false');
    b.querySelector('b').innerHTML=blocked?'!':complete?icon('check',14):index+1;
    b.querySelector('small').textContent=id==='preview'?(ui.validation?ui.validation.valid?(ui.validation.ready_for_enable===false?'可保存，待确认':'结构通过'):'校验未通过':ui.isNew||ui.revision?'保存后可检查':'可检查'):count?`${count} 项待完善`:id==='filters'&&!ui.filterText.trim()?'无附加条件':'已填写';
  });
}
function render(){
  expressionController?.dispose();expressionController=null;if(!draft)return;
  const previousStep=ui.renderedStep;
  const sameStep=previousStep===ui.step;
  const oldScroll=sameStep?($('.editor-scroll')?.scrollTop||0):0;
  const details=sameStep?new Map([...dialog.querySelectorAll('[data-task-disclosure]')].map(node=>[node.dataset.taskDisclosure,node.open])):new Map();
  const innerScroll=sameStep?[...dialog.querySelectorAll('.source-viewport,.mapping-viewport,.table-scroll')].map(node=>({top:node.scrollTop,left:node.scrollLeft})):[];
  const focusedPath=sameStep?document.activeElement?.dataset?.path:null;
  ui.renderedStep=ui.step;
  shell();dialog.classList.toggle('mapping-step-active',ui.step==='mapping');updateSteps();feedback(ui.feedback,ui.feedbackError,true);
  $('#editor-title').textContent=ui.readOnlyOnly?'核查任务':ui.isNew?'新建任务':'编辑任务';
  const index=steps.findIndex(([id])=>id===ui.step);
  $('[data-action="prev"]').disabled=index<=0;
  $('[data-action="prev"]').hidden=ui.readOnlyOnly||index<=0;
  $('[data-action="next"]').hidden=ui.readOnlyOnly||ui.step==='preview'||ui.step==='readonly';
  $('[data-action="save"]').hidden=ui.readOnlyOnly;
  $('[data-action="save-close"]').hidden=ui.readOnlyOnly;
  $('[data-action="publish"]').hidden=ui.readOnlyOnly||ui.step!=='preview';
  $('.task-more-actions').hidden=ui.readOnlyOnly;
  $('[data-action="publish"]').disabled=ui.isNew||Boolean(ui.revision)||!draft.has_unpublished_changes;
  $('[data-action="publish"]').title=ui.isNew||ui.revision?'请先保存当前草稿':'校验后发布；不自动启用任务';
  $('[data-action="discard-local"]').hidden=ui.readOnlyOnly||!ui.revision;
  $('[data-action="discard-draft"]').hidden=ui.readOnlyOnly||draft.published_version==null||!draft.has_unpublished_changes;

  $('[data-action="check-step"]').hidden=ui.readOnlyOnly;
  $('[data-action="check-step"]').disabled=false;
  $('[data-action="check-step"]').title='只检查当前配置，不执行目标写入。';
  if(ui.readOnlyOnly)$('.editor-steps').hidden=true;
  const body=ui.step==='basic'?renderBasic():ui.step==='source'?renderSource():ui.step==='filters'?renderFilters():ui.step==='mapping'?renderMapping():ui.step==='readonly'?renderReadonly():renderPreview();
  $('#editor-content').innerHTML=body;
  if(ui.step==='basic'){
    const picker=$('[data-org-picker]'),reason=organizationConnectionError();
    if(reason){
      const badge=issueButton(reason);badge.id='task-org-connection-error';
      mountIssue(picker.closest('.editor-field'),badge);
      picker.setAttribute('aria-invalid','true');picker.setAttribute('aria-describedby',badge.id);
    }
  }
  if(ui.step==='basic'&&ui.targetMetadataError){
    const picker=$('[data-action="pick-object"]');
    const reason=issueButton(ui.targetMetadataError);reason.id='task-object-error';
    mountIssue(picker.closest('.editor-field'),reason);picker.setAttribute('aria-invalid','true');picker.setAttribute('aria-describedby',reason.id);
  }
  dialog.querySelectorAll('[data-task-disclosure]').forEach(node=>{if(details.has(node.dataset.taskDisclosure))node.open=details.get(node.dataset.taskDisclosure);});
  dialog.querySelectorAll('.source-viewport,.mapping-viewport,.table-scroll').forEach((node,i)=>{if(innerScroll[i]){node.scrollTop=innerScroll[i].top;node.scrollLeft=innerScroll[i].left;}});
  if(focusedPath)dialog.querySelector(`[data-path="${CSS.escape(focusedPath)}"]`)?.focus({preventScroll:true});
  const scroll=$('.editor-scroll');if(scroll)scroll.scrollTop=oldScroll;
  if(ui.step==='filters')expressionController=mountExpression($('#filter-expression'),{...expressionOptions({filter:true}),text:ui.filterText,filter:true,onChange:text=>{ui.filterText=text;ui.filterDirty=true;ui.filterError='';changed();},onParsed:(node,text)=>{
    const edited=ui.filterDirty;ui.filterError='';
    if(edited){draft.filters=node?[node]:[];ui.filterText=text;ui.filterDirty=false;changed();}
    else updateSteps();
  },onParseError:message=>{ui.filterError=message;updateSteps();}});
  if(ui.step!=='preview'&&(ui.reviewVisible||backendIssues(ui.validation).some(item=>issueStep(item)===ui.step)))showIssues(ui.step);
}
function scheduleSelect(){
  const presets=[['每隔 15 分钟','每隔 15 分钟'],['每隔 2 小时','每隔 2 小时'],['每天 08:30','每天 08:30']];
  if(draft.schedule && !presets.some(([value])=>value===draft.schedule))presets.unshift([draft.schedule,`已保存规则 · ${draft.schedule}`]);
  return `<label class="editor-field" for="task-schedule"><span>定时规则${helpTip('定时规则','仅作为兜底调度规则；NX 主动触发逻辑不受影响。')}</span><select id="task-schedule" aria-label="定时规则" data-path="schedule" ${draft.execution_mode!=='schedule'?'disabled':''}><option value="">请选择规则</option>${presets.map(([value,label])=>`<option value="${esc(value)}" ${draft.schedule===value?'selected':''}>${esc(label)}</option>`).join('')}</select></label>`;
}
const orgLoadError=message=>/^(来源连接|目标连接|组织管理)：/.test(message);
function organizationConnectionError(){
  const errors=ui.loadErrors.filter(orgLoadError);
  const ids=draft.target_options.organization_ids||[];
  if(!errors.length&&ids.length){
    const issue=organizationIssue(draft,connections);
    if(issue)return '';
    for(const org of connections.organizations.filter(o=>ids.includes(o.id))){
      for(const [kind,rows,id] of [['来源',connections.sources,org.source_id],['目标',connections.targets,org.target_id]]){
        const row=rows.find(item=>item.id===id);
        if(row?.password_saved===false)errors.push(`${kind}连接「${row.name}」未配置密码。`);
      }
    }
  }
  return [...new Set(errors)].join('\n');
}
function renderBasic(){
  const type=currentType(),generalErrors=ui.loadErrors.filter(message=>!orgLoadError(message));
  return `<section class="editor-section task-identity-section">${cardHead('基本信息','')}<div class="task-primary-fields">${organizationFields(draft,connections)}
    ${field('任务名称','name',draft.name,{required:true})}
    ${textarea('任务备注','remark',draft.remark,{hint:'备注供识别任务用途，不参与执行。'})}
    <label class="editor-field"><span>目标业务对象<b class="required-mark"> *</b></span>${pick('选择业务对象',draft.target_type?targetLabel(draft.target_type):'', 'id="task-field-target_type" data-action="pick-object"')}</label></div></section>
    <section class="editor-section task-execution-section">${cardHead('执行与触发')}<div class="task-execution-fields">${select('默认目标动作链','target_actions',(draft.target_actions||[]).join('|'),(type?.action_chains||[draft.target_actions||[]]).map(chain=>({value:chain.join('|'),label:chain.join(' → ')})),true)}${stockIdentity()}${select('执行时机','execution_mode',draft.execution_mode,[['manual','手动触发'],['schedule','定时兜底']])}${draft.execution_mode==='schedule'?scheduleSelect():''}</div>${generalErrors.map(message=>`<p class="task-operation-message error-text" role="alert">${esc(message)}</p>`).join('')}${draft.target_type==='material_group'?'<p class="task-operation-message">物料组仅支持保存（GroupSave），不支持提交或审核。</p>':''}<details class="parameter-details" data-task-disclosure="trigger" open><summary>触发参数与目标对象 ${helpTip('记录定位','触发字段用于找到记录；记录唯一键用于稳定读取和去重；变更检测字段用于识别记录变化。三者不能互相替代。')}</summary>${routeEditor()}</details></section><section class="editor-section task-business-section">${cardHead('任务设置','','',`<button type="button" class="button secondary" data-action="edit-shared">共享变量</button>`)}${renderNxWriteback()}${saveOptions()}<details class="parameter-details" data-task-disclosure="variables"><summary>变量与函数 ${helpTip('字段填充','字段映射可使用来源字段、共享变量、函数或绑定账套的全局参数。引用字段按目标目录使用目标系统编码。')}</summary><div class="shared-variable-summary">${variables().filter(item=>item.value.startsWith('任务.')).map(item=>`<span class="tag tag-muted">${esc(item.label)} = ${esc(item.description||'')}</span>`).join('')||'<span class="muted">尚未定义任务变量。</span>'}</div></details><div class="metadata-line"><span>任务编号 <code>${esc(draft.id)}</code></span><span>发布版本 <code>${esc(publicationLabel(draft))}</code>${helpTip('发布版本','保存仅更新草稿，发布才生效；启停不增加版本。')}</span></div></section>`;
}
const routeBillTypeChoices=()=>{
  if(ui.targetMetadata?.code===draft.target_type&&ui.targetMetadata.bill_types?.length)return ui.targetMetadata.bill_types.map(item=>({value:item.value,label:`${item.label} · ${item.value}`}));
  const candidates=draft.target_options?.route_review?.candidates;
  return Array.isArray(candidates)?candidates.filter(item=>item?.bill_type).map(item=>({value:item.bill_type,label:`${item.label||item.bill_type} · ${item.bill_type}`})):[];
};

function stockIdentity(){
  if(draft.target_type==='material_group')return '';
  const options=draft.target_options?.action_options||{};
  return ['stock_gain','stock_loss'].includes(draft.target_type)
    ?select('目标内码来源','target_options/action_options/stock_fid_column',options.stock_fid_column||'kdCode',[['kdCode','kdCode'],['kdCode2','kdCode2']],true):'';
}
function saveOptions(){
  if(draft.target_type==='material_group')return '';
  const options=draft.target_options?.action_options||{};
  return `<section class="kingdee-options" aria-label="金蝶操作参数"><h4>金蝶操作参数</h4><div class="kingdee-switches"><div class="task-save-check"><label><input type="checkbox" data-path="target_options/action_options/verify_base_data" ${options.verify_base_data===true?'checked':''}>校验基础资料</label>${helpTip('校验基础资料','保存时由金蝶校验供应商、物料、仓库等引用，返回无效的编码。仅影响保存，不额外查询。IsVerifyBaseDataField。')}</div><div class="task-save-check task-delete-entries"><label><input type="checkbox" data-path="target_options/action_options/delete_missing_entries" ${options.delete_missing_entries===true?'checked':''}>删除未传入的分录</label>${helpTip('删除未传入的分录','仅更新已有单据且传入明细时生效。勾选后，金蝶将删除本次未提交的原分录，包括被筛选掉的行。仅在来源提供完整明细时开启；不勾选则保留原分录。IsDeleteEntry。')}</div><div class="task-save-check"><label><input type="checkbox" data-path="target_options/action_options/ignore_negative_stock" ${options.ignore_negative_stock===true?'checked':''}>忽略负库存</label>${helpTip('忽略负库存','仅在审核时确认金蝶允许忽略的库存检查提示，不改变仓库禁止负库存的规则。InterationFlags: STK_InvCheckResult。')}</div></div>
    <details class="parameter-details" data-task-disclosure="kingdee-policy"><summary>校验与交互规则 · 系统管理</summary>
    <div class="kingdee-rules">${[
      ['保存校验','开启','ValidateFlag = true。必录、业务条件或单据状态不符合要求时，查看金蝶返回的字段和行号。'],
      ['按编码查找','开启','NumberSearch = true。基础资料按 FNumber 和组织解析，不能用内码替代编码。'],
      ['审核流程校验','开启','IsVerifyProcInst = true。审批流程和操作权限由金蝶判断，不能替代指定审批人。'],
      ['跳过全部交互','关闭','IgnoreInterationFlag 留空。遇到库存以外的提示，请按金蝶原始提示处理。'],
      ['提交与审核','分步','不传 IsAutoSubmitAndAudit。使用默认动作链或本次显式操作，保存不会自动绕过岗位审核。'],
      ['组织与岗位','金蝶默认','CreateOrgId、UseOrgId 和提交岗位 SelectedPostId 使用 0。请核对账套用户的组织和岗位权限。'],
      ['更新与回填字段','按映射','不固定 NeedUpDateFields、NeedReturnFields。按映射更新，按目标回查结果返回内码及状态。'],
      ['分录批量填充','金蝶默认','不指定 IsEntryBatchFill，分录按实际来源逐行组装。'],
      ['并发控制','金蝶默认','NetworkCtrl 留空。目标单据被占用时，请等待对方完成操作再执行。']
    ].map(([name,value,hint])=>`<span>${name}${helpTip(name,hint)}<b>${value}</b></span>`).join('')}</div></details></section>`;
}
function routeEditor(){
  const options=draft.target_options||{},params=options.business_parameters||{},route={...options.route_review,form_id:params.target?.form_id??options.route_review?.form_id,bill_type:targetBillType(draft,currentType())},businessField=sourceBusinessField(draft), formId=targetFormId(draft.target_type)||route.form_id||'';
  const formItems=formId?[{value:formId,label:`${formId} · ${currentType()?.label||draft.target_type}`}]:[];
  const billTypes=routeBillTypeChoices();
  const triggerItems=(catalog.trigger_selectors||[]).map(item=>({value:item.code,label:item.label}));
  const selector=draft.target_options?.trigger_selector||'',root=draft.source_entities?.[0],rootAlias=root?.alias||root?.name||'来源主表';
  const lookupField=selector==='record_id'?`<label class="editor-field"><span>RecordID 查找字段${helpTip('RecordID 查找字段','找到记录后转换为第二步配置的记录唯一键。')}</span>${pick('来源主表.RecordID',`${rootAlias}.RecordID`,'',true)}</label>`:selector==='business_no'?`<label class="editor-field"><span>业务编号字段<b class="required-mark"> *</b>${helpTip('业务编号字段','必须来自来源主表，并保持前导零。')}</span>${pick('选择来源主表业务编号字段',businessField,`data-route-business-key`)}</label>`:`<label class="editor-field"><span>触发查找字段</span>${pick('请先选择触发参数类型','', '',true)}</label>`;
  return `<div class="editor-grid two">${select('触发参数类型','target_options/trigger_selector',selector,triggerItems,true)}${field('运行状态','runtime_status',draft.published_version==null?'未发布':(draft.enabled?'已启用':'已停用'),{readonly:true,hint:'在任务列表独立启停；编辑草稿不改变当前运行状态。'})}${lookupField}${ui.targetOrganizations?.length>1||params.target?.organization_code?select('任务默认组织','target_options/business_parameters/target/organization_code',params.target?.organization_code||'',ui.targetOrganizations.map(o=>({value:o.number,label:o.name+' · '+o.number}))):''}${formItems.length?select('目标表单标识','target_options/route_review/form_id',route.form_id||formId,formItems,true):field('目标表单标识','target_options/route_review/form_id',route.form_id,{hint:'当前目标对象未提供适配器枚举；必须填写目标服务返回的实际 FormId，不能填写显示名称。'})}${mappedBillTypeExpression(draft,currentType())?field('单据类型标识','mapped_bill_type','由第四步字段映射确定',{readonly:true}):billTypes.length?select('单据类型标识','target_options/route_review/bill_type',route.bill_type||'',billTypes,false):field('单据类型标识','target_options/route_review/bill_type',route.bill_type,{hint:'当前服务未返回单据类型枚举；必须填写当前目标环境的实际单据类型编码，不能填写显示名称。'})}</div>${route.form_id?`<div class="route-code-note"><span>当前表单：<code>${esc(route.form_id)}</code></span>${route.bill_type?`<span>当前单据类型：<code>${esc(route.bill_type)}</code></span>`:''}</div>`:''}`;
}
function businessEditor(){
  const specs=(catalog.business_parameters||[]).filter(i=>i.editable!==false&&BASIC_GLOBAL_PARAMETER_KEYS.has(i.key)),groups=[...new Set(specs.map(s=>s.key.split('.')[0]))];
  return groups.map(group=>`<div class="parameter-group"><h4>${esc({source:'来源参数',target:'目标参数',mapping:'填充业务参数',kingdee:'目标系统参数'}[group]||group)}</h4><div class="editor-grid two">${specs.filter(s=>s.key.startsWith(group+'.')).map(spec=>{
    const key=spec.key.slice(group.length+1),path=`target_options/business_parameters/${group}/${key}`,v=draft.target_options?.business_parameters?.[group]?.[key]??'';
    if(spec.type==='field')return `<label class="editor-field"><span>${esc(spec.label)}</span>${pick('选择来源字段',v,`data-business-pick="${esc(path)}"`)}<small>从真实来源字段目录选择</small></label>`;
    if(isTargetOrganizationCodeParameter(path)&&ui.targetOrganizations?.length){const orgs=ui.targetOrganizations.map(item=>({value:item.number,label:`${item.name} · 编码 ${item.number} · 内码 ${item.id}`,description:'当前目标连接绑定账套的实时组织目录'}));return `${select(spec.label,path,v,orgs)}<small class="field-hint">取值为当前目标连接账套的组织编码。选择后仅更新本任务组织参数；更换目标连接时会清除旧账套组织值，需重新选择并核对。</small>`;}
    const hint=isTargetOrganizationCodeParameter(path)?(ui.targetOrganizationsError?`组织目录未读取：${ui.targetOrganizationsError} 可暂时手动录入编码，但必须人工核实。`:'先选择目标连接后读取账套组织目录。'):(spec.type==='enum'?'当前目录未提供枚举值；保留原值，须按实际目标确认':'可选；留空不新增默认编码');
    return field(spec.label,path,v,{type:spec.type==='integer'?'number':'text',hint});
  }).join('')}</div></div>`).join('')||'<div class="editor-empty">服务未提供可维护业务参数目录。</div>';
}
function detachEntityReferences(entity){
  const counts=detachSourceReferences(draft,entity,ui.dependencyReview?.shared_nodes||{}),removed=[];
  if(counts.joins)removed.push(`移除 ${counts.joins} 条多表关联`);
  if(counts.mappings)removed.push(`清空 ${counts.mappings} 行失效填充（目标字段保留）`);
  if(counts.filters)removed.push(`清空 ${counts.filters} 处筛选字段（过滤结构保留，必须重新选择）`);
  if(counts.detail)removed.push('清空报文明细实体选择');
  if(counts.business)removed.push('清空业务定位来源字段');
  if(counts.shared)removed.push(`标记 ${counts.shared} 个共享变量引用失效，请在基本信息中编辑共享变量`);
  if(counts.parameters)removed.push(`清空 ${counts.parameters} 项失效业务参数`);
  if(removed.length){ui.removedReferences??=[];ui.removedReferences.push(`来源实体 ${entity.name} 变更：${removed.join('、')}。请重新检查，不会忽略失效引用。`);ui.filterText=filterText(draft.filters);ui.filterDirty=counts.filters>0;ui.filterError=counts.filters?'来源字段已变更，请重新选择筛选字段并解析。':'';}
}

function renderNxWriteback(){
  const value=draft.target_options?.nx_writeback;
  return `<div class="task-nx-writeback"><div class="task-save-check"><label><input type="checkbox" data-nx-writeback ${value?'checked':''}>回填 NX 投递结果</label>${helpTip('回填 NX 投递结果','启用前在来源库安装 SP_KD_MDB_WriteBack 和 SP_KD_MM_WriteBack，并只授予连接账号过程执行权限。主数据回填共享映射表；已验证的采购订单、采购入库回填原单主从。不会修改 NX 库存和业务状态。')}</div>${value?field('NX 来源模板 ID','target_options/nx_writeback/template_id',value.template_id||'',{numeric:true,required:true,hint:'填写 JU_Template.TemplateID，不是 TableID。此项保存在 JEV 任务内，无需 NX 接口新增参数。'}):''}</div>`;
}
function renderSource(){
  const selectedRows=draft.source_entities.map((e,i)=>{
    const directoryError=columnErrors.get(entityIdentity(e));
    const label=e.name||'选择表或视图', joins=(draft.joins||[]).filter(join=>join.left_entity===(e.alias||e.name)||join.right_entity===(e.alias||e.name));
    return `<tr data-entity-row="${i}" class="${ui.selectedEntity===i?'selected':''}" tabindex="0"><td><button type="button" class="picker-trigger entity-picker" data-entity-select="${i}" title="选择来源表或视图"><span><strong>${esc(label)}</strong><small>${esc(e.schema||'dbo')} · ${e.kind==='view'?'视图':'表'}${i===0?' · 来源主表':''}</small></span>${icon('search',14)}</button>${directoryError?`<p class="task-operation-message error-text" role="alert">${esc(directoryError)}</p>`:''}</td><td><label class="entity-alias-field"><span>查询别名</span><input data-alias="${i}" value="${esc(e.alias||'')}" placeholder="${esc(e.name||'表名')}" aria-label="${esc(label)}查询别名"><small>留空使用表名</small></label></td><td class="detail-entity-cell"><input type="checkbox" aria-label="${esc(label)}作为报文明细实体" data-detail-entity="${i}" ${draft.detail_entity===(e.alias||e.name)?'checked':''}><small>明细实体</small></td><td>${pick('选择记录唯一键',e.key,`data-entity-pick="${i}" data-key="key"`)}</td><td>${pick('选择变更检测字段',e.version_column,`data-entity-pick="${i}" data-key="version_column"`)}</td><td><button type="button" class="table-action" data-join-editor="${i}">${joins.length?`已配置 ${joins.length} 条关联`:'配置多表关联'}</button></td><td><button type="button" class="table-action" data-remove-entity="${i}" title="移除实体并清理其关联引用">${icon('close',14)}移除</button></td></tr>`;
  }).join('');
  return `<section class="editor-section source-list-section">${cardHead('来源表与视图','记录唯一键从实时主键/唯一索引目录选择；变更检测字段从真实字段目录选择。切换实体会清理旧关联引用。','',`<button type="button" class="button secondary" data-action="reload-source">${icon('refresh',16)}重新读取</button>`)}${ui.sourceError?`<div class="notice error-text">${esc(ui.sourceError)}；已保存实体仍然保留。</div>`:''}${ui.removedReferences?.length?`<div class="notice warning-text source-reference-warning">${ui.removedReferences.map(esc).join('；')}</div>`:''}<div class="source-viewport source-single-list"><table class="entity-table"><colgroup><col style="width:27%"><col style="width:13%"><col style="width:9%"><col style="width:18%"><col style="width:18%"><col style="width:10%"><col style="width:5%"></colgroup><thead><tr><th>来源表 / 视图</th><th>查询别名</th><th>报文明细</th><th>记录唯一键${helpTip('记录唯一键','使用单字段主键或唯一索引，用于稳定读取及去重，不决定触发参数。')}</th><th>变更检测字段${helpTip('变更检测字段','选填，用于判断读取期间记录是否改变，不参与触发查找。')}</th><th>多表关联</th><th>操作</th></tr></thead><tbody>${selectedRows}<tr class="source-add-row"><td colspan="7"><button type="button" class="picker-trigger empty-picker" data-entity-select="-1">${icon('add',14)}${selectedRows?'添加来源表或视图':'选择来源表或视图'}</button></td></tr></tbody></table></div></section><section class="editor-section join-summary-section">${cardHead('关联关系','多表关联统一通过弹窗选择实体、字段和方向；不在表内堆叠下拉框。')}<div class="table-scroll"><table class="join-table"><thead><tr><th>左侧实体</th><th>左侧字段</th><th>方向</th><th>右侧实体</th><th>右侧字段</th><th>操作</th></tr></thead><tbody>${(draft.joins||[]).map((join,i)=>`<tr><td>${esc(join.left_entity||'未选择')}</td><td>${esc(join.left_field||'未选择')}</td><td>${esc({LEFT:'左关联',INNER:'内关联',RIGHT:'右关联'}[join.join_type]||'未选择')}</td><td>${esc(join.right_entity||'未选择')}</td><td>${esc(join.right_field||'未选择')}</td><td><button type="button" class="table-action" data-join-edit-row="${i}">编辑</button><button type="button" class="table-action" data-remove-join="${i}">删除</button></td></tr>`).join('')||'<tr><td colspan="6" class="empty-cell">当前没有多表关联；单表任务无需配置。</td></tr>'}</tbody></table></div></section>`;
}
function renderFilters(){
  const org=rootOrganizationField(draft.source_entities?.[0],sourceFields());
  const add=org?`<label class="editor-field"><input data-filter-org aria-label="来源组织名称" placeholder="来源组织名称" value="${esc(ui.orgInput)}"></label><button type="button" class="button secondary" data-action="add-org-filter">添加组织条件</button>${helpTip('来源组织',`按 ${org} 中的完整名称匹配，支持单选和逗号分隔的多选。空值不匹配。不会修改目标组织。`)}`:'';
  const actions=`${add}<button type="button" class="button secondary" data-action="format-filters">整理格式</button>`;
  return `<section class="editor-section filter-list-section">${cardHead('筛选条件','使用并且、或者组合条件。主表有 org 列时可添加组织条件。检查只核对写法与来源目录，不读取业务记录。','',actions)}<div id="filter-expression"></div></section>`;
}
function renderMapping(){
  return renderMappingView(draft,currentType(),ui,catalog.types||[],select);
}
function renderPreview(){
  const check=mappingChecks(draft,currentType()),all=issues(),result=ui.validation,remote=backendIssues(result),displayed=[...all,...remote],status=ui.isNew?'尚未保存':ui.revision?'有未保存修改':'与已保存版本一致';
  const checkRows=steps.slice(0,4).map(([id,label])=>{const count=displayed.filter(item=>issueStep(item)===id).length;return `<li><span>${count?'<b class="warning-text">!</b>':icon('check',16)}${label}</span><button type="button" class="table-action" data-step="${id}">${count?`${count} 项待处理`:'查看配置'}</button></li>`;}).join('')+`<li><span>${icon('list',16)}配置 JSON</span><button type="button" class="table-action" data-action="view-config">查看配置</button></li>`;
  const validationBadge=result?(result.valid?(result.ready_for_enable===false?'可保存，待确认':'结构通过'):'未通过'):'尚未校验';
  const notices=result?(result.valid?result.warnings:result.errors)||[]:[];
  const other=notices.filter(text=>!remote.some(item=>item.message===text));
  const rows=reviewIssues(displayed,{issueStep,issueText,metadataFailed:!!ui.targetMetadataError});
  return `<section class="editor-section task-review-results">${cardHead('配置检查',`${status}。检查结构和目标字段，不创建业务单据。`,validationBadge)}${other.length?`<details class="review-group"><summary>${result.valid?'提示':'检查未通过'} · ${other.length} 项</summary>${other.map(text=>`<p>${esc(text)}</p>`).join('')}</details>`:''}${rows}<ul class="review-checks">${checkRows}</ul></section><section class="editor-section">${cardHead('配置摘要')}<dl class="detail-list"><div><dt>来源</dt><dd>${esc(draft.source_database)} · ${draft.source_entities.length} 个实体 / ${draft.joins.length} 条关联</dd></div><div><dt>目标</dt><dd>${esc(currentType()?.label||draft.target_type)} · 数据中心 ID：${esc(draft.target_account)}</dd></div><div><dt>动作链</dt><dd>${(draft.target_actions||[]).map(esc).join(' → ')}</dd></div><div><dt>字段映射</dt><dd>${check.filled}/${check.total} 已填写 · ${check.missing.length} 项必填缺失</dd></div><div><dt>筛选条件</dt><dd>${ui.filterError?'解析失败':ui.filterDirty?'有未解析修改':ui.filterText.trim()?'已配置':'无附加条件'}</dd></div></dl></section><section class="editor-section">${cardHead('读取真实预览','触发定位值只决定第一条来源查询；找到记录后系统会转为第二步记录唯一键稳定读取。单据上限限制业务单据数，行数上限限制单页来源行数。',ui.isNew||ui.revision?'需先保存当前修改':'可读取',`<button type="button" class="button secondary" data-action="preview" ${ui.isNew||ui.revision?'disabled':''}>读取预览</button>`)}<div class="preview-controls"><label class="editor-field"><span>触发定位值（可选）</span><input data-preview="record_key" value="${esc(ui.previewInputs.record_key)}"><small>${draft.target_options?.trigger_selector==='record_id'?'填写来源主表 RecordID；系统找到记录后会转换为第二步记录唯一键':draft.target_options?.trigger_selector==='business_no'?'填写第一步所选业务编号字段的值，并保留前导零':'未选择触发参数类型时只能读取首批来源数据'}；留空读取首批来源数据，只读且不写入目标。</small></label><label class="editor-field"><span>单据上限</span><input type="number" data-preview="document_limit" value="${esc(ui.previewInputs.document_limit)}" min="1" max="100"><small>限制本次最多读取多少张来源业务单据。</small></label><label class="editor-field"><span>行数上限</span><input type="number" data-preview="row_limit" value="${esc(ui.previewInputs.row_limit)}" min="1" max="1000"><small>限制本次来源查询最多返回多少行。</small></label></div>${ui.previewError?`<p class="error-text">${esc(ui.previewError)}</p>`:''}${ui.preview?`<div class="preview-result-grid"><section class="preview-result-panel"><h4>来源数据（只读）</h4><p class="muted">读取 ${ui.preview.source_rows?.length||0} 行，命中筛选 ${ui.preview.matched_count||0} 行；不会写入来源或目标系统。</p><pre class="preview-output">${esc(JSON.stringify({source_fields:ui.preview.source_fields||[],source_rows:ui.preview.source_rows||[]},null,2))}</pre></section><section class="preview-result-panel"><h4>转换后目标数据</h4><p class="muted">生成 ${ui.preview.documents?.length||0} 张业务单据预览；目标默认值不会出现在本地报文中。</p><pre class="preview-output">${esc(JSON.stringify({documents:ui.preview.documents||[],errors:ui.preview.errors||[],issues:ui.preview.issues||[],warnings:ui.preview.warnings||[]},null,2))}</pre></section></div>`:'<div class="editor-empty">尚未读取真实预览；保存任务后可按触发定位值读取指定来源记录，留空则读取首批来源数据。</div>'}</section>`;
}
function renderReadonly(){
  const detail=Boolean(draft.detail_entity),fields=['fields','keys','detail_fields','detail_keys'];
  return `<section class="editor-section">${cardHead('只读核查','从任务列表进入的独立核查工具，不是预览第五步，也不是模拟写入。','仅查询',`<button type="button" class="button secondary" data-readonly="plan">读取只读计划</button><button type="button" class="button secondary" data-readonly="inspection">目标只读核查</button><button type="button" class="button secondary" data-readonly="runs">只读任务记录</button>`)}<div class="readonly-help"><p><strong>只读计划：</strong>查看已保存任务的读取范围与执行安排，不创建或执行调度任务。</p><p><strong>目标只读核查：</strong>查询当前绑定账套的对象、编码和记录状态，不执行 Save / Submit / Audit，不写回来源。</p><p><strong>只读任务记录：</strong>查看既有只读任务的历史记录，不代表业务同步成功。核查结果不能代替业务确认、启用校验或真实单据验收。</p></div></section><section class="editor-section">${cardHead('差异对账（可选）','读取来源与目标已存在的数据，按明确选择的同层级字段和键比较；不会补单、修复、提交或回写。','不写业务数据',`<button type="button" class="button secondary" data-readonly="reconcile">执行只读对账</button>`)}<div class="editor-grid two">${fields.map((key,i)=>`<label class="editor-field"><span>${['表头对比字段 *','表头匹配键 *',detail?'明细对比字段 *':'明细对比字段（无明细可留空）',detail?'明细匹配键 *':'明细匹配键（无明细可留空）'][i]}</span><input data-recon="${key}" value="${esc(ui.recon[key]||'')}" placeholder="多个目标字段路径用逗号分隔"><small>${i%2?'匹配键必须包含在相应对比字段中，用于关联两侧同一条记录。':'填写已保存映射中的目标字段路径，表头和明细不可混用。'}</small></label>`).join('')}</div><div class="readonly-help"><p>含分录的单据必须选择主要分录字段及匹配键，不能仅凭表头一致认定整单一致。${detail?'当前任务含明细，两个明细项必填。':''}</p><p>查询失败、结果超限、配置或数据变化会明确报错；只读结果不是跨系统事务快照。请按业务范围确认字段与键后再执行。</p></div></section>${ui.readonlyResult?`<section class="editor-section">${cardHead('只读核查结果','接口真实响应；不代表写入成功或生产验收通过。')}<pre class="preview-output">${esc(JSON.stringify(ui.readonlyResult,null,2))}</pre></section>`:''}`;
}
function filterLists(key){
  const scope=key==='sourceSearch'?'.source-directory-placeholder':key==='fieldSearch'?'.mapping-tree':'.mapping-table';
  const nodes=key==='sourceSearch'?dialog.querySelectorAll('.directory-row'):dialog.querySelectorAll(`${scope} [data-search-text]`);
  const query=(ui[key]||'').trim().toLowerCase();nodes.forEach(n=>{n.hidden=query&&!n.dataset.searchText.includes(query);});
}
async function loadColumns(entity,epoch=openEpoch){
  const key=entityIdentity(entity),sourceId=draft.source_id;if(!sourceId)return;
  const current=()=>epoch===openEpoch&&draft.source_id===sourceId&&entityIdentity(entity)===key;
  try{const result=await api.integration.sourceColumns(sourceId,entity.schema,entity.name);if(!current())return;columns.set(key,result.items||[]);keyCandidates.set(key,result.key_candidates||[]);columnErrors.delete(key);}
  catch(error){if(current()){columns.set(key,[]);keyCandidates.delete(key);columnErrors.set(key,error.message);}}
}
async function loadSource(){
  const epoch=openEpoch,sourceId=draft.source_id;sourceTables=[];columns=new Map();keyCandidates=new Map();columnErrors=new Map();ui.sourceError='';ui.directorySelected.clear();
  if(!sourceId)return;
  feedback('正在读取来源表与字段目录…');
  try{const result=await api.integration.sourceTables(sourceId);if(epoch!==openEpoch||draft.source_id!==sourceId)return;sourceTables=result.items||[];}
  catch(error){if(epoch===openEpoch)ui.sourceError=error.message;}
  // Never request columns when credentials are blocked; keep persisted entities intact.
  if(!ui.sourceError)await Promise.all(draft.source_entities.map(e=>loadColumns(e,epoch)));
  if(ui.step==='source')feedback(ui.sourceError?'':'来源目录已读取',false,true);
  else if(ui.feedback==='正在读取来源表与字段目录…')feedback('',false,true);
}
function clearStepIssues(){
  $('#step-validation-summary')?.remove();
  dialog.querySelectorAll('.mapping-invalid-cell').forEach(node=>node.classList.remove('mapping-invalid-cell'));
  dialog.querySelectorAll('[data-task-issue]').forEach(node=>node.remove());
  dialog.querySelectorAll('[data-task-invalid]').forEach(node=>{
    const previous=node.dataset.taskInvalid;
    if(previous)node.setAttribute('aria-describedby',previous);else node.removeAttribute('aria-describedby');
    if(node.dataset.beforeIssue)node.setAttribute('aria-invalid',node.dataset.beforeIssue);else node.removeAttribute('aria-invalid');
    delete node.dataset.beforeIssue;delete node.dataset.taskInvalid;
  });
}
function issueAnchor(field){
  if(['source_id','source_database','target_account','target_profile_id','organization_ids'].includes(field)||String(field).startsWith('target_options/org_routes'))return $('[data-org-picker]');
  if(field==='target_type')return $('[data-action="pick-object"]');
  const key=CSS.escape(String(field||''));
  const exact=$(`[data-path="${key}"]`);
  if(exact)return exact;
  const row=String(field||'').match(/^(entity|map|join)-(\d+)$/);
  if(row){const [,kind,index]=row;return $(kind==='entity'?`[data-entity-row="${index}"]`:kind==='map'?`[data-mapping-row="${index}"]`:`[data-join-edit-row="${index}"]`);}
  return $({
    collection:'.mapping-sources select',source_entities:'[data-entity-select="-1"]',source_metadata:'[data-action="reload-source"]',joins:'.join-summary-section h3',detail_entity:'.source-list-section h3',
    filter:'#filter-expression textarea',shared_context:'[data-action="edit-shared"]','target_options/business_parameters/source/business_field':'[data-route-business-key]'
  }[field]||'[data-task-unknown-issue]');
}
function showIssues(step,{focus=false,field}={}){
  clearStepIssues();
  const errors=[...issues(),...backendIssues(ui.validation)].filter(item=>issueStep(item)===step);
  if(!errors.length)return false;
  let target,preferred;const unplaced=[],byAnchor=new Map();
  errors.forEach(item=>{
    const anchor=issueAnchor(item.field);
    if(!anchor||step==='preview'){unplaced.push(item);return;}
    if(!byAnchor.has(anchor))byAnchor.set(anchor,[]);
    byAnchor.get(anchor).push(item);
  });
  [...byAnchor].forEach(([anchor,items],index)=>{
    const message=issueButton([...new Set(items.map(item=>item.message))].join('\n'),{warning:items.every(item=>item.severity==='warning')});
    message.id=`task-issue-${index}`;message.dataset.taskIssue='';
    const host=(anchor.matches('[data-mapping-row]')?anchor.cells?.[2]:anchor.cells?.[0])||anchor.closest('td,.editor-field')||anchor.closest('#filter-expression')?.querySelector('.expression-result')||anchor.parentElement;
    mountIssue(host,message);
    if(anchor.matches('[data-mapping-row]'))host.classList.toggle('mapping-invalid-cell',items.some(item=>item.severity!=='warning'));
    anchor.dataset.beforeIssue=anchor.getAttribute('aria-invalid')||'';
    anchor.dataset.taskInvalid=anchor.getAttribute('aria-describedby')||'';
    anchor.setAttribute('aria-describedby',[anchor.dataset.taskInvalid,message.id].filter(Boolean).join(' '));
    if(items.some(item=>item.severity!=='warning'))anchor.setAttribute('aria-invalid','true');
    if(!target)target=anchor;
    if(items.some(item=>item.field===field))preferred=anchor;
  });
  if(unplaced.length){
    const panel=issueButton(unplaced.map(item=>item.message).join('\n'),{warning:unplaced.every(item=>item.severity==='warning')});
    panel.id='step-validation-summary';$('.task-editor-caption').append(panel);
    if(!target||unplaced.some(item=>item.field===field))preferred=panel;
  }
  if(focus&&ui.feedback==='正在检查本步…')feedback('',false,true);
  if(focus&&(preferred||target)){
    const anchor=preferred||target;
    for(let node=anchor.parentElement;node&&node!==dialog;node=node.parentElement)if(node.matches('details'))node.open=true;
    if(!anchor.matches('input,select,textarea,button,[tabindex]'))anchor.tabIndex=-1;
    anchor.focus({preventScroll:true});anchor.scrollIntoView({block:'nearest',inline:'nearest'});
  }
  return true;
}
async function navigateStep(step,enforce=false){
  if(ui.busy)return;
  ui.visited.add(ui.step);
  if(enforce){
    if(ui.step==='filters'){
      const controller=expressionController;
      try{await controller.parse();}catch(error){if(controller===expressionController)locateBlocker('filters','filter',error.message);return;}
      if(controller!==expressionController)return;
    }
    if(showIssues(ui.step,{focus:true})){ui.reviewVisible=true;feedback('',false,true);updateSteps();return;}
  }
  ui.step=step;render();
}
function locateBlocker(step,field,message){
  ui.step=step;ui.reviewVisible=true;ui.validation={issues:[{step,field,message}]};
  feedback('',false,true);render();showIssues(step,{focus:true,field});
}
async function perform(action,work){
  if(ui.busy)return;
  ui.busy=true;const epoch=openEpoch;
  dialog.querySelectorAll('button, input, select, textarea').forEach(b=>{if(!b.disabled){b.dataset.busyOwned='true';b.disabled=true;}});
  feedback(action);
  try{return await work();}catch(error){if(epoch===openEpoch){
    const msg=error.message;
    const field=/当前目标对象/.test(msg)?'target_type':/组织分类|组织绑定|NX orgID|数据中心|org_code/.test(msg)?'organization_ids':/来源.*连接|来源库/.test(msg)?'source_id':/目标.*连接|账套/.test(msg)?'target_profile_id':/任务名称|配置名称/.test(msg)?'name':null;
    if(field)return locateBlocker('basic',field,msg);
    feedback(msg,true);
  }}
  finally{if(epoch===openEpoch){ui.busy=false;dialog.querySelectorAll('[data-busy-owned]').forEach(b=>{b.disabled=false;delete b.dataset.busyOwned;});}}
}
async function checkStep(){
  const step=ui.step,controller=expressionController;ui.visited.add(step);
  try{
    const orgIssue=organizationIssue(draft,connections);
    if(orgIssue){ui.step='basic';ui.reviewVisible=true;render();showIssues('basic',{focus:true,field:'organization_ids'});feedback('',false,true);return;}
    if(['source','filters','mapping','preview'].includes(step)&&(ui.sourceError||columnErrors.size)){
      ui.step='source';ui.reviewVisible=true;render();showIssues('source',{focus:true,field:'source_metadata'});return;
    }
    const expressionCheck=step==='filters'?(await controller.parse()).check:null;
    if(step==='filters'&&controller!==expressionController)return;
    if(['mapping','preview'].includes(step))await refreshTargetMetadata();
    await reviewDependencies();
    const local=issues().filter(item=>step==='preview'||item.step===step);
    if(local.length){ui.step=issueStep(local[0]);ui.reviewVisible=true;render();showIssues(ui.step,{focus:true,field:local[0].field});feedback('',false,true);return;}
    if(step==='preview'){
      const result=await api.integration.validate(cleanConfig(draft));ui.validation=result;ui.reviewVisible=true;render();
      const blocker=backendIssues(result).find(item=>item.severity!=='warning'&&issueStep(item)!=='preview'&&item.field);
      if(!result.valid&&blocker){ui.step=issueStep(blocker);render();showIssues(ui.step,{focus:true,field:blocker.field});return;}
      const details=backendIssues(result).map(issueText);
      const messages=details.length>1?[`有 ${details.length} 项待处理，请查看配置检查。`]:details;
      feedback(result.valid?(result.ready_for_enable===false?messages.join('；'):'配置与当前账套字段检查通过；仍需真实业务验收。'):messages.join('；')||(result.errors||[]).join('；'),!result.valid);return;
    }
    if(step==='filters'){if(controller===expressionController)feedback(expressionCheck?.message||'无附加条件',false,true);return;}
    render();feedback(`${steps.find(([id])=>id===step)?.[1]||'本步'}检查通过。`);
  }catch(error){
    if(step==='filters'){if(controller===expressionController)locateBlocker('filters','filter',error.message);return;}
    feedback(error.message,true);render();
  }
}
function openConfigJson(){
  const resume=suspendParent(dialog),child=document.createElement('dialog');child.className='json-preview-dialog';makeDialogWindow(child);child.setAttribute('aria-labelledby','config-json-title');child.innerHTML=`<div class="json-preview-shell"><header class="editor-head"><h2 id="config-json-title">查看配置</h2><button type="button" class="icon-close" data-json-close aria-label="关闭配置 JSON">${icon('close')}</button></header><div class="json-preview-body"><p class="notice">当前任务配置，只读。</p><pre>${esc(JSON.stringify(cleanConfig(draft),null,2))}</pre></div><footer class="editor-foot"><span class="muted">只读</span><button type="button" class="button primary" data-json-close>关闭</button></footer></div>`;
  child.addEventListener('click',event=>{if(event.target.closest('[data-json-close]')){child.close();child.remove();resume();}});child.addEventListener('cancel',event=>{event.preventDefault();child.close();child.remove();resume();});document.body.append(child);child.showModal();
}

async function handleClick(event){
  if(ui.busy)return;
  const addTarget=event.target.closest('[data-add-target]');
  if(addTarget){
    const field=unmappedTargetFields(draft,currentType()).find(f=>targetPath(f)===addTarget.dataset.addTarget);
    if(!field||!targetCanMap(field))return;
    if(!addTargetMappings(draft,[field]))return;
    ui.selectedMapping=draft.mappings.length-1;changed();render();return;
  }
  const suggestion=event.target.closest('[data-suggested-target]');
  if(suggestion){
    const row=draft.mappings[Number(suggestion.dataset.suggestedTarget)],field=findTargetField(currentType(),row?.target);
    if(field?.suggested_value===undefined||ui.targetMetadataError)return;
    row.use_target_default=false;setMappingExpression(draft,row,{kind:'constant',value:field.suggested_value});changed();render();return;
  }
  const step=event.target.closest('[data-step]');if(step){
    const field=step.dataset.reviewField;
    if(field!==undefined){ui.reviewVisible=true;await navigateStep(step.dataset.step);showIssues(ui.step,{focus:true,field});return;}
    return navigateStep(step.dataset.step);
  }
  const entityRow=event.target.closest('[data-entity-row]');if(entityRow){ui.selectedEntity=Number(entityRow.dataset.entityRow);dialog.querySelectorAll('[data-entity-row]').forEach(row=>row.classList.toggle('selected',row===entityRow));}
  const entitySelect=event.target.closest('[data-entity-select]');if(entitySelect)return chooseSource(Number(entitySelect.dataset.entitySelect));
  const joinEditor=event.target.closest('[data-join-editor]');if(joinEditor)return editJoinForEntity(Number(joinEditor.dataset.joinEditor));
  const joinEditRow=event.target.closest('[data-join-edit-row]');if(joinEditRow)return editJoin(Number(joinEditRow.dataset.joinEditRow));
  const mappingRow=event.target.closest('[data-mapping-row]');if(mappingRow){ui.selectedMapping=Number(mappingRow.dataset.mappingRow);dialog.querySelectorAll('[data-mapping-row]').forEach(row=>row.classList.toggle('selected',row===mappingRow));}
  const entityPick=event.target.closest('[data-entity-pick]');if(entityPick)return chooseEntityColumn(Number(entityPick.dataset.entityPick),entityPick.dataset.key);
  const target=event.target.closest('[data-target-pick]');if(target)return chooseTarget(Number(target.dataset.targetPick));
  const applyOrgCode=event.target.closest('[data-apply-org-code]');if(applyOrgCode){const row=draft.mappings[Number(applyOrgCode.dataset.applyOrgCode)],code=String(draft.target_options?.business_parameters?.target?.organization_code||'').trim();if(!row||!code)return feedback('请先在基本信息维护并核实任务组织编码。',true);setMappingExpression(draft,row,{kind:'constant',value:code});changed();render();feedback(`已将任务组织编码 ${code} 填入 ${row.target}；请业务负责人确认该字段确实使用此组织。`);return;}
  const expression=event.target.closest('[data-edit-expression]');if(expression){const index=Number(expression.dataset.editExpression);ui.selectedMapping=index;dialog.querySelectorAll('[data-mapping-row]').forEach(row=>row.classList.toggle('selected',Number(row.dataset.mappingRow)===index));if(event.detail===0)return editExpression(index);return;}
  const routeBusiness=event.target.closest('[data-route-business-key]');if(routeBusiness){const root=draft.source_entities?.[0],rootAlias=root?.alias||root?.name,items=sourceFields().filter(item=>item.group===rootAlias);const item=await openPicker({title:'选择来源主表业务编号字段',items,value:sourceBusinessField(draft),parent:dialog,allowEmpty:true,empty:'请先在第二步选择来源主表并读取字段目录。'});if(item){setPath('target_options/business_parameters/source/business_field',item.value);changed();render();}return;}
  const business=event.target.closest('[data-business-pick]');if(business){const item=await openPicker({title:'选择业务参数来源字段',items:sourceFields(),parent:dialog,allowEmpty:true});if(item){setPath(business.dataset.businessPick,item.value);changed();render();}return;}
  const removeEntity=event.target.closest('[data-remove-entity]');if(removeEntity){const index=Number(removeEntity.dataset.removeEntity),entity=draft.source_entities[index];if(!entity)return;await reviewDependencies();detachEntityReferences(entity);draft.source_entities.splice(index,1);ui.selectedEntity=-1;changed();await reviewDependencies();render();feedback('来源实体已从草稿移除，尚未保存。');return;}
  const removeJoin=event.target.closest('[data-remove-join]');if(removeJoin){draft.joins.splice(Number(removeJoin.dataset.removeJoin),1);changed();render();feedback('关联已从草稿移除，尚未保存。');return;}
  const removeMap=event.target.closest('[data-remove-mapping]');if(removeMap){const row=draft.mappings[Number(removeMap.dataset.removeMapping)];if(requiredMapping(row,currentType()))return feedback('目标操作已确认的必填字段不能删除；请通过填充表达式完成映射。',true);draft.mappings.splice(Number(removeMap.dataset.removeMapping),1);ui.selectedMapping=Math.max(0,Math.min(ui.selectedMapping,draft.mappings.length-1));changed();render();feedback('字段映射已从草稿移除，尚未保存。');return;}
  const readonly=event.target.closest('[data-readonly]');if(readonly)return readOnly(readonly.dataset.readonly);
  const action=event.target.closest('[data-action]')?.dataset.action;
  if(action==='pick-object')return pickObject();
  if(action==='close')return closeEditor();
  if(action==='discard-local'){if(!await confirmAction({title:'放弃本次修改',message:'只丢弃当前未保存的编辑；已保存草稿和已发布任务均不改变。',confirmText:'放弃修改',cancelText:'继续编辑'}))return;ui.revision=0;return closeEditor();}
  if(action==='collapse'){dialog.close();renderDock();return;}
  if(action==='check-step')return perform('正在检查本步…',checkStep);
  if(action==='view-config')return openConfigJson();
  if(action==='edit-shared'){const context=await openSharedContext(dialog,draft,expressionOptions());if(context){draft.target_options??={};draft.target_options.shared_context=context;changed();await reviewDependencies();render();}return;}
  if(action==='prev'){const i=steps.findIndex(([id])=>id===ui.step);return navigateStep(steps[Math.max(0,i-1)][0]);}
  if(action==='next'){const i=steps.findIndex(([id])=>id===ui.step);return navigateStep(steps[Math.min(4,i+1)][0],true);}
  if(action==='reload-source')return perform('正在读取来源目录…',async()=>{await loadSource();render();});
  if(action==='refresh-target')return perform('正在读取当前账套的真实字段元数据…',async()=>{
    try{
      const result=await refreshTargetMetadata(true);
      render();
      const count=targetDirectorySummary(result,draft.mappings);feedback(`字段已刷新 · ${count.available} 个可用字段${result.synced.added?`，新增 ${result.synced.added} 项接口必填`:''}。`,Boolean(result.additional_required?.length));
    }catch(error){render();throw error;}
  });
  if(action==='add-source')return chooseSource();
  if(action==='add-org-filter')return perform('正在检查组织条件…',async()=>{
    const org=rootOrganizationField(draft.source_entities?.[0],sourceFields());
    const name=$('[data-filter-org]').value;
    const {node}=await expressionController.parse();
    const text=appendOrganizationFilter(ui.filterText,node,org,name);
    const result=await api.integration.parseExpression(text,expressionOptions({filter:true}).filterContext);
    if(result.check?.status==='error')throw new Error(result.check.message);
    draft.filters=[result.node];ui.filterText=text;ui.filterDirty=false;ui.filterError='';ui.orgInput='';
    changed();render();expressionController.showCheck(result.check);feedback('已添加来源组织条件，尚未保存。',false,true);
  });
  if(action==='format-filters')return perform('正在检查并整理筛选条件…',async()=>{
    let check;
    try{({check}=await expressionController.parse());}catch(error){feedback(error.message,true,true);return;}
    const formatted=filterText(draft.filters);if(ui.filterText!==formatted){ui.filterText=formatted;changed();}render();feedback(check?.status==='warning'?check.message:'已整理格式；未改变筛选条件。',false,true);
  });
  if(action==='detect-defaults')return perform('正在检测当前账套的目标默认值…',async()=>{
    const result=await refreshTargetMetadata(true),counts=detectTargetDefaults(draft,result);
    if(counts.selected)changed();render();
    feedback(`已采用 ${counts.selected} 项默认值${counts.preserved?`，保留 ${counts.preserved} 项已有填充内容`:''}。`);
  });
  if(action==='mapping-info'){ui.mappingInfo=!ui.mappingInfo;render();return;}
  if(action==='browse-target'||action==='add-mapping'){
    const mapped=new Set(draft.mappings.map(row=>String(row.target).toLowerCase()));
    const items=targetPickerItems(currentType()?.fields||[]).sort((a,b)=>targetFieldPriority(a.field,draft.mappings)-targetFieldPriority(b.field,draft.mappings)).map(item=>({...item,disabled:item.disabled||mapped.has(String(item.value).toLowerCase()),description:item.description+(mapped.has(String(item.value).toLowerCase())?' · 已添加':'')}));
    const selected=await openPicker({title:'添加目标字段',items,parent:dialog,multiple:true,initialFilter:items.length>12?'needed':'all',filters:[{value:'needed',label:'需配置',matches:item=>targetFieldPriority(item.field,draft.mappings)<3},{value:'optional',label:'其他字段',matches:item=>targetFieldPriority(item.field,draft.mappings)>=3},{value:'all',label:'全部字段'}],empty:'当前分类没有字段，可切换其他分类查看。'});
    if(selected?.length&&addTargetMappings(draft,selected.map(item=>item.field))){ui.selectedMapping=draft.mappings.length-1;changed();render();}
    return;
  }
  if(action==='validate')return checkStep();
  if(action==='save'||action==='save-close'){
    const saved=await perform('正在保存草稿…',async()=>{
      if(draft.target_options?.organization_ids?.length){const issue=organizationIssue(draft,connections);if(issue)throw new Error(issue);}
      const payload=draftSavePayload(draft,{step:ui.step,filterText:ui.filterText,filterDirty:ui.filterDirty});
      const response=ui.isNew?await api.integration.createTask(payload):await api.integration.save(draft.id,payload);
      draft=clone(response.config||response);original=clone(draft);ui.isNew=false;ui.revision=0;ui.validation=null;ui.preview=null;
      ui.filterText=savedFilterText(draft);ui.filterDirty=Boolean(draft.editor_state?.filter_dirty);render();
      feedback(`草稿已保存，可关闭后查看其他任务；发布前仍需完成检查。`);onSaved(draft);return true;
    });
    if(saved&&action==='save-close')closeEditor();return;
  }
  if(action==='publish'){
    const first=issues().find(r=>r.severity!=='warning');
    if(first){ui.step=issueStep(first);ui.reviewVisible=true;render();showIssues(ui.step,{focus:true,field:first.field});feedback('',false,true);return;}
  }
  if(action==='publish'||action==='discard-draft')return perform(action==='publish'?'正在校验并发布…':'正在恢复发布配置…',async()=>{
    if(ui.isNew||ui.revision)throw new Error('请先保存当前修改，再操作已保存草稿。');
    const publishing=action==='publish';
    if(!await confirmAction({title:publishing?'发布任务':'放弃草稿修改',
      message:publishing?`发布“${draft.name}”？通过校验后，后续执行将使用新配置。${draft.enabled?'任务保持启用。':'发布后仍停用，请在列表中显式启用。'}`:'将已保存草稿恢复为当前发布配置；未发布修改将丢失，运行配置不变。',
      confirmText:publishing?'确认发布':'放弃修改',tone:'warning'}))return;
    draft=clone(await (publishing?api.integration.publish(draft.id,publicationPayload(draft)):api.integration.discardDraft(draft.id,publicationPayload(draft))));
    original=clone(draft);ui.revision=0;ui.validation=null;ui.preview=null;ui.filterText=savedFilterText(draft);ui.filterDirty=false;ui.targetMetadata=draft.target_options?.target_metadata_review||null;render();
    if(!publishing){await Promise.all([loadSource(),loadTargetOrganizations(),reviewDependencies()]);render();}
    feedback(publishing?`已发布 ${publicationLabel(draft)} · ${draft.enabled?'运行中':'未启用'}`:'已恢复为发布配置。');onSaved(draft);
  });
  if(action==='preview')return perform('正在读取已保存草稿的真实预览…',async()=>{
    if(ui.revision||ui.isNew)throw new Error('请先保存当前修改，再读取已保存草稿的预览。');const raw=ui.previewInputs.record_key.trim();
    const limits=['document_limit','row_limit'].map(key=>Number(ui.previewInputs[key]));if(limits.some(number=>!Number.isInteger(number)||number<1))throw new Error('预览上限必须为正整数。');
    ui.preview=await api.integration.preview(draft.id,{record_key:raw?previewRecordKey(raw,draft.target_options?.trigger_selector):null,document_limit:limits[0],row_limit:limits[1]});render();feedback('已读取真实预览，未提交目标系统。');
  });
  if(action==='readonly'){ui.step='readonly';render();}
}
async function chooseSource(entityIndex=null){
  if(entityIndex!==null&&entityIndex<0)entityIndex=null;
  const items=sourceTables.filter(table=>{
    const same=draft.source_entities.some(entity=>entityIdentity(entity)===entityIdentity(table));
    return !same||(entityIndex!==null&&entityIdentity(draft.source_entities[entityIndex])===entityIdentity(table));
  }).map(table=>({value:entityIdentity(table),label:`${table.schema||'dbo'}.${table.name||table.table}`,description:`${table.kind||table.type||'表'} · 选择后读取字段目录`,entity:table}));
  const current=entityIndex===null?null:draft.source_entities[entityIndex];
  const item=await openPicker({title:entityIndex===null?'选择来源表或视图':'更换来源表或视图',items,value:current?entityIdentity(current):'',parent:dialog,empty:ui.sourceError||'来源目录为空，请先保存凭据并重新读取目录。'});
  if(!item||(current&&item.value===entityIdentity(current)))return;
   await reviewDependencies();
  const selected=item.entity||sourceTables.find(table=>entityIdentity(table)===item.value);if(!selected)return;
  const name=selected.name||selected.table;
  if(entityIndex===null){const entity={kind:String(selected.kind||selected.type).toLowerCase().includes('view')?'view':'table',schema:selected.schema||'dbo',name,alias:'',key:'',version_column:''};draft.source_entities.push(entity);ui.selectedEntity=draft.source_entities.length-1;await loadColumns(entity);}
  else{const entity=draft.source_entities[entityIndex];const old=clone(entity);detachEntityReferences(old);entity.kind=String(selected.kind||selected.type||'table').toLowerCase().includes('view')?'view':'table';entity.schema=selected.schema||'dbo';entity.name=name;entity.alias='';entity.key='';entity.version_column='';await loadColumns(entity);}
  changed();await reviewDependencies();render();
}
async function editJoinForEntity(index){
  const alias=draft.source_entities[index]?.alias||draft.source_entities[index]?.name;if(!alias)return;
  const existing=draft.joins.findIndex(j=>j.left_entity===alias||j.right_entity===alias);
  await editJoin(existing<0?null:existing,{preferredEntity:alias});
}
async function editJoin(index,options={}){
  const current=index===null?{left_entity:options.preferredEntity||'',left_field:'',join_type:'LEFT',right_entity:'',right_field:''}:clone(draft.joins[index]);
  const pickValue=async(key)=>{
    let items=[];
    if(key==='join_type')items=[{value:'LEFT',label:'左关联',description:'保留左表全部数据，右侧仅匹配行'},{value:'INNER',label:'内关联',description:'只保留左右匹配的数据'},{value:'RIGHT',label:'右关联',description:'保留右表全部数据，左侧仅匹配行'}];
    else if(key.endsWith('entity'))items=draft.source_entities.map(e=>({value:e.alias||e.name,label:e.name,description:e.schema||'dbo'}));
    else{const entity=draft.source_entities.find(e=>(e.alias||e.name)===current[key.startsWith('left')?'left_entity':'right_entity']);items=(columns.get(entityIdentity(entity||{}))||[]).map(f=>({value:f.name||f.column||f.code,label:f.label||f.name||f.column,description:f.type||f.data_type||''}));}
    const item=await openPicker({title:{left_entity:'选择左侧实体',right_entity:'选择右侧实体',left_field:'选择左侧字段',right_field:'选择右侧字段',join_type:'选择关联方向'}[key],items,value:current[key],parent:dialog,empty:ui.sourceError||'先选择对应实体并读取字段目录。'});
    return item?.value||'';
  };
  for(const key of ['left_entity','left_field','join_type','right_entity','right_field']){
    const value=await pickValue(key);if(!value)return;
    current[key]=value;
    if(key==='left_entity')current.left_field='';
    if(key==='right_entity')current.right_field='';
  }
  if(index===null)draft.joins.push(current);else draft.joins[index]=current;
  changed();render();
}
async function chooseEntityColumn(index,key){
  const e=draft.source_entities[index],identity=entityIdentity(e),items=key==='key'?(keyCandidates.get(identity)||[]).filter(item=>!String(item.columns||'').includes(',')).map(item=>({value:item.columns,label:`${item.columns} · ${item.is_primary_key?'主键':'唯一索引'}`,description:item.index_name||'来源数据库唯一约束'})):(columns.get(identity)||[]).map(f=>({value:f.name||f.column||f.code,label:f.label||f.name||f.column,description:f.type||f.data_type||''}));
  const item=await openPicker({title:key==='key'?'选择记录唯一键（主键 / 唯一索引）':'选择变更检测字段',items,value:e[key],empty:columnErrors.get(identity)||ui.sourceError||(key==='key'?'当前实体没有可用的单字段主键或唯一索引。':'请先读取来源字段目录。'),parent:dialog,allowEmpty:true});
  if(item){e[key]=item.value;changed();render();}
}
async function chooseJoin(index,key){
  const join=draft.joins[index];let items=[];
  if(key==='join_type')items=[{value:'LEFT',label:'左关联',description:'保留左表全部数据，右侧仅匹配行'},{value:'INNER',label:'内关联',description:'只保留左右匹配的数据'},{value:'RIGHT',label:'右关联',description:'保留右表全部数据，左侧仅匹配行'}];
  else if(key.endsWith('entity'))items=draft.source_entities.map(e=>({value:e.alias||e.name,label:e.name,description:e.schema}));
  else{const e=draft.source_entities.find(e=>(e.alias||e.name)===join[key.startsWith('left')?'left_entity':'right_entity']);items=(columns.get(entityIdentity(e||{}))||[]).map(f=>({value:f.name||f.column||f.code,label:f.label||f.name||f.column,description:f.type||f.data_type}));}
  const item=await openPicker({title:{left_entity:'选择左侧实体',right_entity:'选择右侧实体',left_field:'选择左侧字段',right_field:'选择右侧字段',join_type:'选择关联方向'}[key],items,value:join[key],parent:dialog,empty:ui.sourceError||'先选择对应实体并读取字段目录。'});
  if(item){join[key]=item.value;if(key.endsWith('entity'))join[key.startsWith('left')?'left_field':'right_field']='';changed();render();}
}
async function chooseTarget(index){
  const row=draft.mappings[index];if(requiredMapping(row,currentType()))return feedback('目标必填字段不可替换，请编辑填充内容。',true);const item=await openPicker({title:'选择目标字段',items:targetPickerItems(currentType()?.fields||[]),value:row.target,parent:dialog});
  if(item){row.target=item.value;row.target_type=item.field.value_type||row.target_type||'text';row.scope=item.field.scope||'header';row.required=targetRequirement(item.field).required;row.use_target_default=false;changed();render();}
}
function assignSource(path){
  if(!sourceFields().some(f=>f.value===path))return;
  const row=draft.mappings[ui.selectedMapping];if(!row)return feedback('请先补入并选择一个目标字段行，再双击左侧来源字段填入。',true);
  setMappingExpression(draft,row,{kind:'field',value:path});const assigned=ui.selectedMapping+1;const next=nextMappingIndex(draft.mappings,ui.selectedMapping);ui.selectedMapping=next>=0?next:-1;changed();render();feedback(`已填入第 ${assigned} 行${next>=0?`，下一待填行为第 ${next+1} 行`:'；所有现有映射行已完成，请新增目标字段行后继续'}。`);
}
async function editExpression(index){
  const row=draft.mappings[index];if(!row)return;
  let text;try{text=mappingExpressionText(draft,row);}catch(error){feedback(error.message,true);return;}
  let raw=text;
  const node=await openExpression({...expressionOptions(),onParsed:(_node,value)=>{raw=value;},parent:dialog,title:`填充表达式 · ${row.target||`第 ${index+1} 行`}`,text});if(node){setMappingExpression(draft,row,node);rememberMappingText(draft,row,raw);changed();render();}
}
async function readOnly(kind){
  for(const input of dialog.querySelectorAll('[data-recon]'))ui.recon[input.dataset.recon]=input.value;
  return perform('正在请求只读接口…',async()=>{
    if(ui.isNew||ui.revision||draft.has_unpublished_changes)throw new Error('核查与对账只使用已发布配置；请先发布或放弃草稿修改，避免证据归属混淆。');
    if(kind==='plan')ui.readonlyResult=await api.integration.readonlyPlan(draft.id);
    if(kind==='inspection')ui.readonlyResult=await api.integration.runInspection(draft.id);
    if(kind==='runs')ui.readonlyResult=await api.integration.readonlyRuns(draft.id);
    if(kind==='reconcile'){const payload=Object.fromEntries(Object.entries(ui.recon).map(([k,v])=>[k,v.split(',').map(x=>x.trim()).filter(Boolean)]));if(!payload.fields?.length||!payload.keys?.length)throw new Error('必须明确对比字段和匹配键。');ui.readonlyResult=await api.integration.reconciliation(draft.id,payload);}
    render();feedback('只读响应已返回；不代表写入或生产通过。');
  });
}
function renderDock(){
  document.querySelector('#task-draft-dock')?.remove();const dock=document.createElement('button');dock.id='task-draft-dock';dock.className='task-draft-dock';dock.innerHTML=`${icon('edit',18)}<span>继续配置 · ${esc(draft.name||'新建任务')}</span>${icon('restore',16)}`;dock.addEventListener('click',()=>{dock.remove();dialog.showModal();});document.body.append(dock);
}
function closeEditor(){
  if(ui?.busy)return;
  if(ui?.revision){feedback('草稿已收起，未保存的修改仍保留；点击右下方继续配置。');dialog.close();renderDock();return;}
  dialog.close();document.querySelector('#task-draft-dock')?.remove();openEpoch++;draft=null;expressionController?.dispose();
}
async function loadEditor(id,callback,startStep='basic',readOnlyOnly=false,customer=false){
  ensure();
  if(draft && (dialog.open||ui.revision)){if(!dialog.open){document.querySelector('#task-draft-dock')?.remove();dialog.showModal();}feedback('当前草稿尚在编辑，请先保存；不会用另一项任务覆盖。',true);return;}
  const epoch=++openEpoch;onSaved=callback||(()=>{});
  dialog.classList.add('maximized');dialog.innerHTML='<div class="editor-loading"><h2>正在读取任务与目录</h2><button type="button" class="button secondary" data-action="close">取消并返回任务列表</button></div>';dialog.showModal();
  ui={step:startStep,isNew:!id,readOnlyOnly,revision:0,visited:new Set(),reviewVisible:false,validation:null,preview:null,filterText:'',filterDirty:false,filterError:'',sourceError:'',loadErrors:[],removedReferences:[],feedback:'配置已读取',feedbackError:false,targetOrganizations:[],targetOrganizationsError:'',directorySelected:new Set(),selectedEntity:-1,selectedMapping:0,sourceSearch:'',fieldSearch:'',mappingSearch:'',previewInputs:{record_key:'',document_limit:'10',row_limit:'100'},recon:{fields:'',keys:'',detail_fields:'',detail_keys:''},busy:false};
  try{
    const loaded=id?clone(await (readOnlyOnly?api.integration.published(id):api.integration.task(id))):customer?{...clone(customerDraft),published_version:null,has_unpublished_changes:true}:{id:`task-${createUuid()}`,name:'',target_system:'kingdee',target_type:'',source_id:'',source_database:'',target_account:'',target_profile_id:'',execution_mode:'manual',schedule:'',enabled:false,status:'draft',published_version:null,has_unpublished_changes:true,source_entities:[],joins:[],filters:[],mappings:[],target_actions:['Save','Submit','Audit'],target_options:{action_options:{verify_base_data:true}},version:1,remark:'',detail_entity:''};
    if(epoch!==openEpoch)return;
    draft=loaded.config||loaded;if(readOnlyOnly){draft.published_version=draft.version;draft.has_unpublished_changes=false;}draft.target_options??={};draft.target_options.shared_context??={variables:{}};draft.target_options.shared_context.variables??={};original=clone(draft);ui.targetMetadata=draft.target_options?.target_metadata_review||null;
    const result=await Promise.allSettled([api.integration.catalog(),api.integration.sources(),api.integration.targets(),api.integration.organizations()]);if(epoch!==openEpoch)return;
    catalog=result[0].status==='fulfilled'?result[0].value:{};connections={organizations:result[3].status==='fulfilled'?result[3].value.items||[]:[],sources:result[1].status==='fulfilled'?result[1].value.items||[]:[],targets:result[2].status==='fulfilled'?result[2].value.items||[]:[]};result.forEach((r,i)=>{if(r.status==='rejected')ui.loadErrors.push(`${['业务目录','来源连接','目标连接','组织管理'][i]}：${r.reason.message}`);});
    ui.step=readOnlyOnly?startStep:(draft.editor_state?.step||startStep);ui.filterText=savedFilterText(draft);ui.filterDirty=Boolean(draft.editor_state?.filter_dirty);render();
    // Do not block the first paint on source columns, organization catalogs, or target metadata.
    const background=[];
    background.push(loadSource().then(()=>{if(epoch===openEpoch){render();}}));
    background.push(reviewDependencies().then(()=>{if(epoch===openEpoch){render();}}).catch(error=>{if(epoch===openEpoch)ui.loadErrors.push(`依赖检查：${error.message}`);}));
    if(draft.target_profile_id&&draft.target_account)background.push(loadTargetOrganizations().then(()=>{if(epoch===openEpoch)render();}));
    if(draft.target_type&&draft.target_profile_id&&draft.target_account)background.push(refreshTargetMetadata().then(()=>{if(epoch===openEpoch)render();}).catch(()=>{}));
    await Promise.allSettled(background);
    if(epoch===openEpoch)render();
  }catch(error){if(epoch!==openEpoch)return;draft=null;dialog.close();throw error;}
}
export async function openTaskEditor(id,callback,blocker=''){
  await loadEditor(id,callback,'basic',false);
  if(blocker&&draft?.id===id&&dialog.open){
    locateBlocker('basic',/当前目标对象/.test(blocker)?'target_type':'organization_ids',blocker);
  }
}
export const openNewTaskEditor=(callback,customer=false)=>loadEditor(null,callback,'basic',false,customer===true);



export const taskEditorNeedsProtection=()=>Boolean(ui?.revision||ui?.busy);

export const protectedTaskId=()=>taskEditorNeedsProtection()?draft?.id:null;
