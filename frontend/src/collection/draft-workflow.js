import {sourceEvidence,sourceConfirmationText} from './source-confirmation.js';
import {request} from '../api.js';
import {fieldRow} from './schema-editor.js';

// Editor checkpoints never contain executable definitions or connection secrets.
export function editorSnapshot(form,kind,item,checkpoint,sourceColumns=[]) {
 const values={};
 for(const input of form.querySelectorAll('[name]')) {
  if(input.name==='discovered_table')continue;
  values[input.name]=input.type==='checkbox'?input.checked:input.value;
 }
 const columns=[...form.querySelectorAll('.collection-schema tbody tr')].map(row=>Object.fromEntries(
  [...row.querySelectorAll('[data-column]')].map(n=>[n.dataset.column,n.type==='checkbox'?n.checked:n.value])));
 return {kind,values,columns,source_columns:sourceColumns,
  task_id:checkpoint?.editor.task_id??item?.id??null,
  base_draft_revision:checkpoint?.editor.base_draft_revision??(item?.id?item.draft_revision:null)};
}

export function restoreCheckpoint(form,checkpoint) {
 if(!checkpoint)return;
 for(const [name,value] of Object.entries(checkpoint.editor.values)) {
  const input=form.elements.namedItem(name);if(!input)continue;
  if(input.type==='checkbox'){input.checked=value;continue;}
  // Discovery choices must be revalidated, never treat saved metadata as current.
  if(input.tagName==='SELECT' && value && ![...input.options].some(o=>o.value===value)) {
   const option=document.createElement('option');option.value=value;option.textContent=value+'（需重新核对）';input.append(option);
  }
  input.value=value;
 }
 if(checkpoint.editor.columns.length)form.querySelector('.collection-schema tbody').innerHTML=checkpoint.editor.columns.map(fieldRow).join('');
 form.dispatchEvent(new Event('change',{bubbles:true}));
 form.querySelector('.collection-schema')?.dispatchEvent(new Event('change'));
}

export function attachDraftWorkflow({form,dialog,setBusy,data,item,checkpoint,kind,onSaved,source,sourceColumns=()=>[],targetNames,confirmationCopy=null}) {
 restoreCheckpoint(form,checkpoint);
 const footer=form.querySelector('footer'),output=form.querySelector('output'),submit=footer.querySelector('[type=submit]');
 const targets=new Set(targetNames.map(name=>form.elements.namedItem(name)?.closest('label')).filter(Boolean));
 const schema=form.querySelector('.collection-schema');if(schema)targets.add(schema);
 const sourceSection=document.createElement('section'),targetSection=document.createElement('section');
 sourceSection.className=targetSection.className='wide collection-form-stage';
 for(const child of [...form.children]){if(child===footer||child===output)continue;(targets.has(child)?targetSection:sourceSection).append(child);}
 const map=sourceSection.querySelector('[data-map]');if(map)targetSection.prepend(map);
 dialog.dataset.dialogKind='wizard';
 const nav=document.createElement('nav');nav.className='wide collection-stage-nav';nav.setAttribute('aria-label','采集配置步骤');
 nav.innerHTML='<span data-stage-source>1 · 来源与结构</span><span data-stage-target>2 · 目标与字段</span>';
 form.prepend(nav,sourceSection,targetSection);
 const back=document.createElement('button');back.type='button';back.className='button secondary';back.textContent='返回来源';
 const next=document.createElement('button');next.type='button';next.className='button primary';next.textContent='确认来源，配置目标';
 const stash=document.createElement('button');stash.type='button';stash.className='button secondary';stash.textContent='暂存未完成配置';
 footer.prepend(stash,back);footer.append(next);
 const previews=[...footer.querySelectorAll('[data-dingtalk-preview],[data-row-preview]')];
 const evidence=sourceEvidence(),copy=confirmationCopy||sourceConfirmationText[kind];
 const acknowledgement=document.createElement('label');acknowledgement.className='wide source-acknowledgement';
 const checkbox=document.createElement('input');checkbox.type='checkbox';checkbox.dataset.sourceAcknowledge='true';
 const explanation=document.createElement('span');explanation.textContent='我已了解：'+copy.notice;acknowledgement.append(checkbox,explanation);sourceSection.append(acknowledgement);
 next.textContent=copy.label+'，配置目标';
 sourceSection.addEventListener('input',()=>evidence.clear());sourceSection.addEventListener('change',()=>evidence.clear());
 dialog.addEventListener('close',()=>evidence.clear(),{once:true});
 let stage='source',busy=false;
 const show=value=>{stage=value;const first=value==='source';sourceSection.hidden=!first;targetSection.hidden=first;back.hidden=first;next.hidden=!first;submit.hidden=first;previews.forEach(b=>{b.hidden=!first;});nav.querySelector('[data-stage-source]').setAttribute('aria-current',first?'step':'false');nav.querySelector('[data-stage-target]').setAttribute('aria-current',first?'false':'step');};
 back.onclick=()=>{evidence.clear();checkbox.checked=false;show('source');output.dataset.tone='neutral';output.textContent='修改来源后请重新确认；暂存不会发布或执行。';};
 next.onclick=async()=>{
  if(busy)return;
  try {evidence.clear();for(const input of sourceSection.querySelectorAll('input,select,textarea')){if(input.type!=='checkbox'&&!input.disabled&&!input.closest('[hidden]')&&!input.reportValidity())return;}if(!checkbox.checked){checkbox.focus();throw new Error('请勾选来源步骤底部的“我已了解”确认项。'+copy.notice);};const spec=source(),ticket=evidence.begin(spec);busy=true;setBusy(true);output.dataset.tone='neutral';output.textContent='正在核对来源结构…';const result=await request('/v1/collection/source-contract',{method:'POST',body:JSON.stringify({expected_revision:data.tasks.revision,source:spec,confirm:true})});
   if(!dialog.isConnected)return;setBusy(false);evidence.accept(ticket,source(),result);show('target');output.dataset.tone='neutral';output.textContent=result.message+' 保存后仍须单独发布。';
  }catch(error){output.dataset.tone='error';output.textContent=error.message;}finally{busy=false;setBusy(false);form.dispatchEvent(new Event('change'));schema?.dispatchEvent(new Event('change'));}
 };
 stash.onclick=async()=>{
  if(busy)return;
  const editor=editorSnapshot(form,kind,item,checkpoint,sourceColumns());busy=true;setBusy(true);
  try {await request('/v1/collection/checkpoints'+(checkpoint?.id?'/item?identifier='+encodeURIComponent(checkpoint.id):''),{method:checkpoint?.id?'PUT':'POST',body:JSON.stringify({expected_revision:data.tasks.revision,editor})});dialog.dataset.dirty='false';dialog.close();onSaved();}
  catch(error){output.dataset.tone='error';output.textContent=error.message;}finally{busy=false;setBusy(false);form.dispatchEvent(new Event('change'));schema?.dispatchEvent(new Event('change'));}
 };
 // A source-stage Enter must not validate hidden target controls or save a task.
 form.addEventListener('keydown',event=>{if(stage==='source'&&event.key==='Enter'&&event.target.tagName!=='TEXTAREA'&&event.target.tagName!=='BUTTON'&&!event.target.closest('.cm-editor')){event.preventDefault();next.click();}});
 form.addEventListener('pointerdown',()=>{output.dataset.tone='error';});
 show('source');dialog.dataset.dirty='false';
 return async definition=>{
  if(stage!=='target')throw new Error('请先确认来源配置。');
  const sourceConfirmation=evidence.require(definition.source);
  return request('/v1/collection/tasks'+(item?.id?'/item?identifier='+encodeURIComponent(item.id):''),{method:item?.id?'PUT':'POST',body:JSON.stringify({expected_revision:data.tasks.revision,definition,source_confirmation:sourceConfirmation,checkpoint_id:checkpoint?.id??null})});
 };
}
