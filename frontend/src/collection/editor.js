import {selectDingTalkPeople} from './people-picker.js';
import {scheduleFields,bindSchedule,scheduleEnableMessage} from './schedule.js';
import {requestPolicyMarkup,requestPolicyFromValues,fillRequestPolicy} from './dingtalk-policy.js';
import {tlsFields,tlsDefinition,bindTlsFields,localTlsConfirmation} from './tls-fields.js';
import {allows} from './permissions.js';
import {attachDraftWorkflow} from './draft-workflow.js';
import {request} from '../api.js';
import {dialogShell} from './dialog.js';
export {dialogShell} from './dialog.js';
import {confirmAction} from '../component-library.js';
import {draftFromValues,formatArchiveTime,collectionRunMessage} from './model.js';
import {previewRequest,renderDingTalkPreview} from './dingtalk-preview-model.js';
import {attachSchemaEditor,schemaEditorMarkup} from './schema-editor.js';


const field=(title,name,extra='')=>'<label>'+title+'<input name="'+name+'" '+extra+'></label>';
export function openCollectionDraft(data,item,onSaved,checkpoint=null) {
  const {dialog,setBusy}=dialogShell(item?'编辑采集草稿':'新建钉钉采集草稿','<form class="collection-form">'+
    field('任务名称','name','required maxlength="100"')+field('应用引用','application_ref','required pattern="[a-zA-Z0-9][a-zA-Z0-9_.-]*"')+
    '<p data-help-description="采集任务">选择已保存的钉钉应用与目标存储。保存仅保留草稿；发布、执行与初始化分别操作。</p>'+
    '<label>人员范围<select name="people_scope"><option value="all">全部授权范围人员</option><option value="selected">指定人员</option></select></label><label data-users hidden>指定人员（可从通讯录选择，也可填写ID）<textarea name="user_ids"></textarea><button type="button" class="button secondary" data-select-users>从授权范围选择人员</button></label>'+
    '<label>时间窗口<select name="window"><option value="previous_day">前一天</option><option value="lookback">最近若干天</option><option value="fixed">固定日期补采</option></select></label>'+field('回看天数','lookback_days','type="number" min="1" max="7" value="2"')+
    '<label data-date hidden>开始日期<input type="date" name="date_from"></label><label data-date hidden>结束日期<input type="date" name="date_to"></label>'+
    scheduleFields+
    field('目标存储引用','connection_ref','required pattern="[a-zA-Z0-9][a-zA-Z0-9_.-]*"')+field('目标表','target_table','readonly value="DingDingAttendanceRecordTable"')+
    '<p data-help-description="采集时间">使用北京时间（UTC+8）。鉴权、人员获取与分页由JEV处理。</p><output class="wide" role="status"></output><footer class="wide"><button class="button secondary" type="button" data-dingtalk-preview>预览来源记录</button><button class="button primary" type="submit">保存草稿</button></footer></form>');
  const form=dialog.querySelector('form'), output=form.querySelector('output');
  for(const [name,kind] of [['application_ref','applications'],['connection_ref','targets']]){
    const input=form.elements.namedItem(name),select=document.createElement('select');select.name=name;select.required=true;
    const empty=document.createElement('option');empty.value='';empty.textContent=kind==='applications'?'请选择应用（先在钉钉应用中新增）':'请选择目标（先在目标存储中新增）';select.append(empty);
    const resources=data.resources?.[kind]||[];for(const resource of resources){const option=document.createElement('option');option.value=resource.id;option.textContent=resource.name+' · '+resource.id;select.append(option);}
    const current=item?(name==='application_ref'?item.draft.source.application_ref:item.draft.sink.connection_ref):null;
    if(current&&!resources.some(r=>r.id===current)){const option=document.createElement('option');option.value=current;option.textContent=current+'（配置缺失）';select.append(option);}
    input.replaceWith(select);
  }
  if(item){const d=item.draft;for(const [key,value] of Object.entries({...d.source,...d.execution,name:d.name,connection_ref:d.sink.connection_ref,user_ids:d.source.user_ids.join('\n')})){if(form.elements.namedItem(key))form.elements.namedItem(key).value=value??'';}}
  form.querySelector('[data-select-users]').onclick=()=>{const applicationRef=form.elements.application_ref.value;if(!applicationRef){output.textContent='请先选择钉钉应用。';return;}selectDingTalkPeople({revision:data.resources.revision,applicationRef,multiple:true,onSelect:people=>{if(!dialog.isConnected||form.elements.application_ref.value!==applicationRef)return;form.elements.user_ids.value=people.map(p=>p.id).join('\n');form.elements.user_ids.dispatchEvent(new Event('input',{bubbles:true}));}});};
  const sync=()=>{form.querySelector('[data-users]').hidden=form.elements.people_scope.value!=='selected';form.querySelectorAll('[data-date]').forEach(n=>{n.hidden=form.elements.window.value!=='fixed';});form.elements.lookback_days.closest('label').hidden=form.elements.window.value!=='lookback';};
  form.addEventListener('change',sync);sync();bindSchedule(form,item?.draft.execution);
  form.querySelector('[data-dingtalk-preview]').onclick=()=>{const application=form.elements.application_ref.value;if(!application){output.textContent='请先选择已保存的钉钉应用。';return;}output.textContent='';openDingTalkPreview(data.resources.revision,application);};
  const saveDraft=attachDraftWorkflow({form,dialog,setBusy,data,item,checkpoint,kind:'dingtalk.attendance',onSaved,targetNames:['connection_ref','target_table'],source:()=>draftFromValues(Object.fromEntries(new FormData(form))).source});
  form.onsubmit=async event=>{event.preventDefault();const definition=draftFromValues(Object.fromEntries(new FormData(form)));setBusy(true);output.textContent='';try{await saveDraft(definition);dialog.dataset.dirty='false';dialog.close();onSaved();}catch(error){output.textContent=error.message;}finally{setBusy(false);}};
}
export function openDingTalkPreview(revision,applicationRef) {
 const {dialog}=dialogShell('钉钉来源记录预览','<form class="collection-form">'+field('预览人员ID（仅一人）','user_id','required maxlength="128" autocomplete="off"')+'<button type="button" class="button secondary" data-select-person>从授权范围选择人员</button>'+field('预览日期（UTC+8）','work_date','type="date" required')+'<p class="wide collection-hint">确认后使用当前应用读取指定人员一天的首批记录，最多5条。考勤预览不读取通讯录、不翻页、不写入采集库；人员选择单独读取部门、姓名和ID。考勤样例全部脱敏显示，不验证目标库或完整数据权限。</p><output class="wide" role="status"></output><div class="wide" data-preview-result></div><footer class="wide"><button class="button primary" type="submit">确认读取样例</button></footer></form>');
 dialog.classList.add('collection-preview-dialog');
 dialog.querySelector('[data-select-person]').onclick=()=>selectDingTalkPeople({revision,applicationRef,onSelect:people=>{if(!dialog.isConnected)return;const input=dialog.querySelector('[name=user_id]');input.value=people[0].id;input.dispatchEvent(new Event('input',{bubbles:true}));}});
 const form=dialog.querySelector('form'),output=form.querySelector('output'),result=form.querySelector('[data-preview-result]');
 const status=(message,tone='error')=>{output.textContent=message;output.dataset.tone=tone;};
 const controller=new AbortController();let pending=false;
 dialog.addEventListener('close',()=>controller.abort(),{once:true});
 // These inputs are temporary probes, not unsaved task edits. Closing remains
 // available while reading; late results cannot reopen or alter the parent form.
 form.addEventListener('input',event=>{event.stopPropagation();dialog.dataset.dirty='false';result.replaceChildren();status('','neutral');});
 form.addEventListener('change',event=>{event.stopPropagation();dialog.dataset.dirty='false';result.replaceChildren();status('','neutral');});
 form.onsubmit=async event=>{event.preventDefault();if(pending)return;let body;try{body=previewRequest(Object.fromEntries(new FormData(form)),revision,applicationRef);}catch(error){status(error.message);return;}
 pending=true;dialog.dataset.dirty='false';form.querySelectorAll('input,button').forEach(n=>{n.disabled=true;});result.replaceChildren();status('正在读取首批样例…','neutral');
 try{const value=await request('/v1/collection/preview/dingtalk',{method:'POST',signal:controller.signal,body:JSON.stringify(body)});if(!dialog.isConnected)return;status('读取完成，未保存记录。','success');result.innerHTML=renderDingTalkPreview(value);}
 catch(error){if(dialog.isConnected)status(error.message);}
 finally{pending=false;if(dialog.isConnected)form.querySelectorAll('input,button').forEach(n=>{n.disabled=false;});}
 };
}
export async function archiveCollectionDraft(data,id,onSaved) {
  const item=data.tasks.items.find(t=>t.id===id);if(!item)return;
  if(item.schedule_enabled)throw new Error('请先停用计划，再归档任务。');
  if(!await confirmAction({title:'归档任务',message:'请确认任务已停止。归档后不能直接编辑或执行；历史发布、进度、采集数据和旧考勤接管状态均保留。',confirmText:'确认归档',tone:'warning'}))return;
  await request('/v1/collection/tasks/archive?identifier='+encodeURIComponent(id),{method:'POST',body:JSON.stringify({expected_revision:data.tasks.revision,confirm:true})});onSaved();
}

export async function openCollectionArchives(domain) {
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const {dialog}=dialogShell('已归档任务','<div class="collection-form"><p class="wide collection-hint">归档记录只读，不恢复旧计划或订阅。发布历史仍保护连接引用；采集数据和进度未删除。</p><div class="wide" data-archive-list>正在读取…</div></div>');
  try {
    const data=await request('/v1/collection/tasks?archived=true&domain='+encodeURIComponent(domain));if(!dialog.isConnected)return;
    const host=dialog.querySelector('[data-archive-list]');
    host.innerHTML=data.items.length?'<div class="table-wrap"><table class="data-table collection-archive-table"><thead><tr><th>任务</th><th>发布版本</th><th>归档时间（UTC+8）</th><th>操作</th></tr></thead><tbody>'+data.items.map(t=>'<tr><td>'+esc(t.draft.name)+'</td><td>'+esc(t.releases.length?'v'+t.releases.at(-1).version:'未发布')+'</td><td>'+esc(formatArchiveTime(t.archived_at))+'</td><td><button class="button text" data-archive-view="'+esc(t.id)+'">查看配置</button></td></tr>').join('')+'</tbody></table></div>':'尚无归档任务。';
    host.querySelectorAll('[data-archive-view]').forEach(button=>{button.onclick=()=>{const item=data.items.find(t=>t.id===button.dataset.archiveView);if(!item)return;const detail=dialogShell('归档任务配置','<div class="collection-form"><p class="wide">只读记录；关闭后返回归档列表。</p><pre class="wide" data-archive-json></pre></div>');detail.dialog.querySelector('[data-archive-json]').textContent=JSON.stringify(item,null,2);};});
  }catch(error){if(dialog.isConnected)dialog.querySelector('[data-archive-list]').textContent=error.message;}
}

export function openCollectionResource(data,kind,item,onSaved) {
 const target=kind==='targets', secretName=target?'password':'app_secret';
 const {dialog,setBusy}=dialogShell((item?'编辑':'新增')+(target?'目标存储':'钉钉应用'),'<form class="collection-form">'+field('名称','name','required maxlength="100"')+field('配置标识','id','required maxlength="80" pattern="[a-zA-Z0-9][a-zA-Z0-9_.-]*" '+(item?'readonly':''))+
 (target?'<label>数据库类型<select name="engine"><option value="sqlite">SQLite</option><option value="mssql">SQL Server</option><option value="mysql">MySQL</option></select></label>'+field('目标数据库','database','required pattern="[A-Za-z][A-Za-z0-9_]*" maxlength="64" value="JEV_SC"')+'<div class="wide collection-form" data-external>'+field('主机','host')+field('端口（0为默认）','port','type="number" min="0" max="65535" value="0"')+field('账号','username')+tlsFields()+'</div>':field('AppKey','app_key','required')+field('根部门ID','root_department_id','required value="1" pattern="[0-9]+"')+requestPolicyMarkup())+
 '<label class="wide" data-secret>'+(target?'数据库密码':'AppSecret')+'<span style="display:flex;gap:8px"><input name="'+secretName+'" type="password" autocomplete="new-password" '+(item?.secret_configured?'placeholder="已保存，留空保持原值"':'')+'><button type="button" class="button secondary" data-eye aria-label="显示密码">显示</button></span></label><p data-help-description="连接保存">保存仅更新当前连接；修改连接主机或账号后须重新填写凭据。不发起采集。</p><output class="wide" role="status"></output><footer class="wide"><button type="submit" class="button primary">保存配置</button></footer></form>');
 const form=dialog.querySelector('form');if(item)for(const [k,v]of Object.entries(item)){if(form.elements.namedItem(k))form.elements.namedItem(k).value=v??'';}
 if(!target)fillRequestPolicy(form,item?.request_policy);
 const sync=()=>{if(target){const local=form.elements.engine.value==='sqlite';form.querySelector('[data-external]').hidden=local;form.querySelector('[data-secret]').hidden=local;}};form.addEventListener('change',sync);sync();if(target)bindTlsFields(form);
 form.querySelector('[data-eye]').onclick=event=>{const input=form.elements.namedItem(secretName);input.type=input.type==='password'?'text':'password';event.target.textContent=input.type==='password'?'显示':'隐藏';event.target.setAttribute('aria-label',input.type==='password'?'显示密码':'隐藏密码');};
 form.onsubmit=async event=>{event.preventDefault();const v=Object.fromEntries(new FormData(form));let definition;try{
 if(target){definition={name:v.name,engine:v.engine,database:v.database};if(v.engine!=='sqlite')Object.assign(definition,{host:v.host,port:Number(v.port||0),username:v.username,...tlsDefinition(v),...(v.password?{password:v.password}:{})});}
 else definition={name:v.name,app_key:v.app_key,root_department_id:v.root_department_id,request_policy:requestPolicyFromValues(v),...(v.app_secret?{app_secret:v.app_secret}:{})};
 }catch(error){form.querySelector('output').textContent=error.message;return;}
 setBusy(true);try{if(definition.tls_mode==='local-encrypted'&&!await confirmAction(localTlsConfirmation))return;await request('/v1/collection/'+kind+'/item?identifier='+encodeURIComponent(v.id),{method:'PUT',body:JSON.stringify({expected_revision:data.resources.revision,definition})});dialog.dataset.dirty='false';dialog.close();onSaved();}catch(error){form.querySelector('output').textContent=error.message;}finally{setBusy(false);}};
}
export async function deleteCollectionResource(data,kind,id,onSaved) {
 if(!await confirmAction({title:'删除采集配置',message:'被草稿或发布版本引用时不能删除。仅移除配置，不删除来源或目标数据库。',confirmText:'删除配置',tone:'warning'}))return;
 await request('/v1/collection/resources/item?kind='+encodeURIComponent(kind)+'&identifier='+encodeURIComponent(id),{method:'DELETE',body:JSON.stringify({expected_revision:data.resources.revision})});onSaved();
}
export async function previewTargetDDL(id,permissions) {
 const {dialog,setBusy}=dialogShell('采集存储初始化','<div class="collection-form"><p class="wide collection-hint">先预览目标与表结构。初始化仅创建缺失的库表，不覆盖原表，不切换旧考勤存储。</p><pre class="wide" style="white-space:pre-wrap;overflow-wrap:anywhere" role="status">正在读取…</pre><footer class="wide"><button class="button primary" data-initialize disabled>确认初始化</button></footer></div>');
 const output=dialog.querySelector('pre'),button=dialog.querySelector('[data-initialize]');button.hidden=!allows(permissions,'target.ddl','targets',id);
 // Read-only loading must never prevent closing this dialog or navigating back.
 try{const result=await request('/v1/collection/targets/ddl?identifier='+encodeURIComponent(id));if(!dialog.isConnected||!dialog.open)return;
 output.textContent=result.target+'\n\n'+result.table_sql+'\n\n'+result.effect;button.disabled=false;
 button.onclick=async()=>{if(!await confirmAction({title:'确认初始化采集库表',message:result.target+'。仅创建缺失结构，不覆盖已有数据；旧计划或采集执行中会拒绝操作。',confirmText:'初始化'}))return;
 setBusy(true);try{const done=await request('/v1/collection/targets/initialize?identifier='+encodeURIComponent(id),{method:'POST',body:JSON.stringify({expected_revision:result.revision,confirm:true})});output.textContent='初始化完成。'+done.target+'；现有 '+done.rows+' 条记录。旧存储配置未改变。';button.hidden=true;}catch(error){output.textContent=error.message;}finally{setBusy(false);}};
 }catch(error){if(dialog.isConnected)output.textContent=error.message;}
}

export async function publishCollectionTask(data,id,onSaved) {
 const task=data.tasks.items.find(t=>t.id===id);if(!task)return;
 if(!await confirmAction({title:'发布采集任务',message:task.draft.name+'：生成独立发布版本，不自动执行。已发布版本绑定的应用和目标不能原地更换。',confirmText:'发布'}))return;
 await request('/v1/collection/tasks/publish?identifier='+encodeURIComponent(id),{method:'POST',body:JSON.stringify({expected_revision:data.tasks.revision})});onSaved();
}
export async function runCollectionTask(data,id,onSaved) {
 const task=data.tasks.items.find(t=>t.id===id),release=task?.releases.at(-1);if(!release)return;
 if(!await confirmAction({title:data.domain==='sync'?'开始同步':'开始考勤采集',message:collectionRunMessage(release,data.resources),confirmText:'执行已发布版本'}))return;
 await request('/v1/collection/tasks/run?identifier='+encodeURIComponent(id),{method:'POST',body:JSON.stringify({version:release.version})});onSaved();
}
export async function cancelCollectionRun(id,onSaved) {
 if(!await confirmAction({title:'停止采集',message:'等待当前网络请求结束后停止，不删除已经写入的采集记录。',confirmText:'停止'}))return;
 await request('/v1/collection/runs/cancel?identifier='+encodeURIComponent(id),{method:'POST'});onSaved();
}

export async function scheduleCollectionTask(data,id,onSaved) {
 const task=data.tasks.items.find(t=>t.id===id),release=task?.releases.at(-1);if(!release)return;
 const enabled=!task.schedule_enabled;
 if(!await confirmAction({title:enabled?'启用采集计划':'停用采集计划',message:enabled?scheduleEnableMessage(release.definition.execution):'仅停止后续调度；正在执行的采集请在执行记录中单独停止。',confirmText:enabled?'启用计划':'停用计划'}))return;
 await request('/v1/collection/tasks/schedule?identifier='+encodeURIComponent(id),{method:'POST',body:JSON.stringify({expected_revision:data.tasks.revision,version:release.version,enabled})});onSaved();
}


export async function openLegacyCollectionImport(onSaved) {
 const {dialog,setBusy}=dialogShell('导入旧考勤配置','<div class="collection-form"><p class="wide" data-summary>正在读取预览…</p><ul class="wide collection-hint" data-notes></ul><output class="wide" role="status"></output><footer class="wide"><button class="button primary" data-import disabled>备份并导入草稿</button></footer></div>');
 const output=dialog.querySelector('output'),button=dialog.querySelector('[data-import]');
 try {
  const preview=await request('/v1/collection/legacy/preview');
  if(!dialog.isConnected)return;
  dialog.querySelector('[data-summary]').textContent=preview.can_import
   ?'钉钉应用 → '+preview.target.engine+' / JEV_SC / '+preview.target.table+'；回溯 '+preview.task.source.lookback_days+' 天，间隔 '+preview.task.execution.interval_seconds+' 秒。旧计划配置：'+(preview.legacy_schedule_configured?'启用（运行状态另行核对）':'停用')+'。'
   :'当前不能导入：'+preview.blockers.join('；');
  const notes=dialog.querySelector('[data-notes]');for(const text of preview.notes){const li=document.createElement('li');li.textContent=text;notes.append(li);}
  button.disabled=!preview.can_import;
  button.onclick=async()=>{
   if(!await confirmAction({title:'备份并复制旧配置',message:'创建数据库及加密配置、身份备份后导入未发布草稿。不会停止旧计划、切换数据库或自动采集。',confirmText:'备份并导入',tone:'warning'}))return;
   setBusy(true);output.textContent='正在备份并核验，请勿关闭服务…';
   try {
    const result=await request('/v1/collection/legacy/import',{method:'POST',body:JSON.stringify({expected_revision:preview.expected_revision,fingerprint:preview.fingerprint,confirm:true})});
    output.textContent='草稿已导入，尚未发布或接管旧计划。配对备份：'+result.item.backup.id+'。关闭后可在任务列表查看。';
    button.hidden=true;onSaved();
   }catch(error){output.textContent=error.message+' 请关闭后重新预览。';button.hidden=true;}
   finally{setBusy(false);}
  };
 }catch(error){if(dialog.isConnected)output.textContent=error.message;}
}


export async function previewCollectionSchema(data,item) {
 const schema=item?.draft?.sink?.table_schema;if(!schema)return;
 const id=item.draft.sink.connection_ref;
 const {dialog,setBusy}=dialogShell('通用目标结构','<div class="collection-form"><p class="wide collection-hint">目标结构来自当前草稿。初始化不发布任务，不启动订阅；现有表不兼容时拒绝，不修改或覆盖原表。</p><pre class="wide collection-ddl" role="status">正在读取…</pre><footer class="wide"><button class="button primary" data-init disabled>确认初始化</button></footer></div>');
 const output=dialog.querySelector('pre'),button=dialog.querySelector('[data-init]');button.hidden=!allows(data.permissions,'target.ddl','targets',id);
 const body={expected_revision:data.tasks.revision,table_schema:schema};
 try{const preview=await request('/v1/collection/targets/table/preview?identifier='+encodeURIComponent(id),{method:'POST',body:JSON.stringify(body)});if(!dialog.isConnected)return;output.textContent=preview.engine+' / '+preview.database+' / '+preview.table+'\n\n'+preview.table_sql+'\n\n'+preview.effect;button.disabled=false;
 button.onclick=async()=>{if(!await confirmAction({title:'初始化通用目标表',message:'在所选目标中创建缺失结构；不覆盖已有表，不触发订阅。',confirmText:'初始化'}))return;setBusy(true);try{await request('/v1/collection/targets/table/initialize?identifier='+encodeURIComponent(id),{method:'POST',body:JSON.stringify({...body,confirm:true})});output.textContent='目标表已就绪，任务尚未启动。';button.hidden=true;}catch(error){output.textContent=error.message;}finally{setBusy(false);}};
 }catch(error){if(dialog.isConnected)output.textContent=error.message;}
}


export async function openLegacyCollectionHandover(onSaved) {
 const {dialog,setBusy}=dialogShell('旧考勤 → 钉钉集成','<div class="collection-form"><p class="wide" data-summary>正在核对配置与目标…</p><ul class="wide collection-hint" data-notes></ul><output class="wide" role="status"></output><footer class="wide"><button class="button primary" data-transfer disabled>备份并切换</button></footer></div>');
 const output=dialog.querySelector('output'),button=dialog.querySelector('[data-transfer]');
 try {
  const preview=await request('/v1/collection/legacy/handover');
  if(!dialog.isConnected)return;
  dialog.querySelector('[data-summary]').textContent=preview.ownership_transferred
   ?'已由钉钉集成接管。旧入口仅供查询历史；新计划需要单独启用。'
   :preview.can_transfer?'接管任务：'+preview.task_name+' · v'+preview.version+'。历史计划状态：'+(preview.legacy_schedule_running?'运行中，须先停止':'未运行')+'。'
   :'暂不能切换：'+preview.blockers.join('；');
  for(const text of preview.notes){const li=document.createElement('li');li.textContent=text;dialog.querySelector('[data-notes]').append(li);}
  if(preview.handover?.backup)output.textContent='切换前配对备份：'+preview.handover.backup.id;
  button.disabled=!preview.can_transfer;
  button.onclick=async()=>{
   if(!await confirmAction({title:'确认迁入与备份',message:'当前版本已移除旧考勤入口和调度。将创建配对备份并登记迁入，新计划保持停用。回退需要停服配对恢复，不是切换按钮。',confirmText:'备份并切换',tone:'warning'}))return;
   setBusy(true);output.textContent='正在备份并切换，请勿关闭服务…';
   try {
    const result=await request('/v1/collection/legacy/handover',{method:'POST',body:JSON.stringify({expected_revision:preview.expected_revision,fingerprint:preview.fingerprint,confirm:true})});
    output.textContent='已切换，尚未启用新计划。配对备份：'+result.item.handover.backup.id+(result.item.legacy_stop_confirmed?'。':'。迁入状态未确认，请核对后再启用计划。');
    onSaved();
   }catch(error){output.textContent=error.message+' 请关闭后重新预览。';}
   finally{button.hidden=true;setBusy(false);}
  };
 }catch(error){if(dialog.isConnected)output.textContent=error.message;}
}
