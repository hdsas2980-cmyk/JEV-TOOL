import {request} from '../api.js';
import {confirmAction} from '../component-library.js';
import {icon} from '../ui.js';
import {dialogShell} from './dialog.js';
import {backupDefinition,backupPlanForm,backupPlanStatus,backupPairDetails} from './backup-plan-model.js';

export async function openCollectionBackupPlan(onSaved=()=>{}){
 const {dialog,setBusy}=dialogShell('配对备份与计划','<section data-plan-form></section><section data-plan-status><button type="button" class="button secondary" data-backup-action="refresh">刷新</button></section><output role="status"></output>');
 dialog.classList.add('collection-audit-dialog','collection-backup-dialog');
 const editor=dialog.querySelector('[data-plan-form]'),status=dialog.querySelector('[data-plan-status]'),output=dialog.querySelector('output');
 let data=null,epoch=0,editEpoch=0,busy=false,closed=false,timer=null;
 dialog.addEventListener('input',()=>{editEpoch++;});dialog.addEventListener('change',()=>{editEpoch++;});
 const bind=()=>{const form=editor.querySelector('form');if(!form)return;const sync=()=>{const daily=form.elements.kind.value==='daily';form.querySelector('[data-hours]').hidden=daily;form.elements.interval_hours.disabled=daily;form.querySelector('[data-daily]').hidden=!daily;form.elements.daily_at.disabled=!daily;};form.addEventListener('change',sync);sync();
  form.onsubmit=event=>{event.preventDefault();if(!form.reportValidity())return;void write('save');};
 };
 const render=(replace)=>{if(replace){editor.innerHTML=backupPlanForm(data);bind();dialog.dataset.dirty='false';}const save=editor.querySelector('[type=submit]');if(save)save.disabled=data.running;status.innerHTML=backupPlanStatus(data);for(const b of status.querySelectorAll('[data-backup-action]'))b.insertAdjacentHTML('afterbegin',icon(b.dataset.backupAction==='refresh'?'refresh':b.dataset.backupAction==='verify'?'check':b.dataset.backupAction==='run'?'database':'clock',16));};
 const scheduleRefresh=()=>{clearTimeout(timer);if(!closed&&data?.running)timer=setTimeout(()=>void refresh(false),2000);};
 async function refresh(replace=false){if(closed||busy)return;const own=++epoch,edits=editEpoch;try{const fresh=await request('/v1/collection/backup-plan');if(closed||own!==epoch||busy)return;data=fresh;render((replace&&edits===editEpoch)||!editor.querySelector('form'));output.textContent='';scheduleRefresh();}catch(error){if(!closed&&own===epoch){output.textContent=error.message;scheduleRefresh();}}}
 async function write(action){
  if(closed||busy||!data)return;
  if(action!=='save'&&dialog.dataset.dirty==='true'){output.textContent='请先保存修改后的备份范围与时间，再启用或执行；保存会停用原计划。';return;}
  busy=true;epoch++;clearTimeout(timer);
  try{
   const form=editor.querySelector('form');let body={expected_revision:data.revision},url='/v1/collection/backup-plan',method='POST';
   if(action==='save'){body.definition=backupDefinition(Object.fromEntries(new FormData(form)),[...form.querySelectorAll('[name=target]:checked')].map(e=>e.value));method='PUT';}
   else {const enabled=!data.policy.enabled;const names=data.policy.definition.target_ids.map(id=>data.targets.find(t=>t.id===id)?.name||id).join('、');
    if(!await confirmAction({title:action==='run'?'确认配对备份':enabled?'启用自动备份':'停用自动备份',message:action==='run'||enabled?'范围：核心库 + '+names+' + 加密配置身份。'+data.scope:'仅停用后续计划，不中断已开始的备份。',confirmText:action==='run'?'开始备份':enabled?'启用计划':'停用计划',cancelText:'返回核对'}))return;
    if(closed)return;if(dialog.dataset.dirty==='true'){output.textContent='确认期间编辑内容已变化，请先保存再操作。';return;}url+=action==='run'?'/run':'/enable';body.confirm=true;if(action==='enable')body.enabled=enabled;
   }
   setBusy(true);output.textContent='正在提交…';await request(url,{method,body:JSON.stringify(body)});dialog.dataset.dirty='false';busy=false;setBusy(false);await refresh(true);onSaved();
  }catch(error){if(!closed)output.textContent=error.message;}
  finally{busy=false;if(!closed){setBusy(false);scheduleRefresh();}}
 }
 status.onclick=event=>{const b=event.target.closest('[data-backup-action]');if(!b||b.disabled||busy)return;const action=b.dataset.backupAction;
  if(action==='refresh'){if(dialog.dataset.dirty==='true'){output.textContent='将仅刷新状态，保留尚未保存的编辑。';void refresh(false);}else void refresh(true);}
  else if(action==='verify')void inspectPair(b.dataset.id);
  else void write(action);
 };
 async function inspectPair(id){
  const {dialog:details}=dialogShell('配对备份校验','<section data-pair-result>正在校验本组所有文件及配置身份…</section><output role="status"></output><footer><button type="button" class="button secondary" data-close>返回备份计划</button></footer>');details.classList.add('collection-audit-dialog');
  try{const value=await request('/v1/collection/backup-pairs/verify?identifier='+encodeURIComponent(id),{method:'POST'});if(details.isConnected)details.querySelector('[data-pair-result]').innerHTML=backupPairDetails(value);}catch(error){if(details.isConnected){details.querySelector('[data-pair-result]').textContent='本组未通过校验，不能据此恢复。';details.querySelector('output').textContent=error.message;}}
 }
 dialog.addEventListener('close',()=>{closed=true;epoch++;clearTimeout(timer);},{once:true});
 await refresh(true);
}
