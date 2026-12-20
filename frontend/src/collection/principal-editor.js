import {request} from '../api.js';
import {confirmAction} from '../component-library.js';
import {dialogShell} from './dialog.js';
import {definitionFromForm,esc,kindNames,permissionRows,scopeValues} from './principal-model.js';

export async function openPrincipalEditor(data,item,onSaved) {
 const rows=permissionRows.map((row,i)=>{
  const grant=item?.grants?.find(g=>g.permission===row.permission&&g.kind===row.kind),ids=grant?.ids||[],mode=ids.includes('*')?'all':ids.length?'selected':'none';
  return '<div class="collection-grant-row"><label for="principal-mode-'+i+'">'+esc(row.title)+'<small>'+esc(kindNames[row.kind])+'</small></label><div><select id="principal-mode-'+i+'" name="mode-'+i+'" data-mode="'+i+'">'+[['none','不授权'],['selected','指定对象'],['all','全部对象（含未来新建）']].map(([v,t])=>'<option value="'+v+'"'+(v===mode?' selected':'')+'>'+t+'</option>').join('')+'</select><select name="scope-'+i+'" aria-label="'+esc(row.title)+'对象" multiple size="3"'+(mode!=='selected'?' hidden':'')+'>'+scopeValues(data,row.kind,ids).map(v=>'<option value="'+esc(v.id)+'"'+(ids.includes(v.id)?' selected':'')+'>'+esc(v.name)+' · '+esc(v.id)+'</option>').join('')+'</select></div></div>';
 });
 const groups=[['查看权限',0,4],['来源维护与使用',4,8],['任务操作',8,11],['目标存储',11,14],['钉钉网关（还需使用对应应用）',14,16]].map(([title,start,end],index)=>'<details class="collection-grant-group"'+(index===0?' open':'')+'><summary>'+title+'<small>'+String((item?.grants||[]).filter(g=>permissionRows.slice(start,end).some(r=>r.permission===g.permission&&r.kind===g.kind)).length)+' 项已授权</small></summary>'+rows.slice(start,end).join('')+'</details>').join('');
 const {dialog,setBusy}=dialogShell(item?'编辑业务账户':'新增业务账户','<form class="collection-form"><label>账户标识<input name="id" required maxlength="64" pattern="[a-zA-Z0-9][a-zA-Z0-9_.-]*" value="'+esc(item?.id||'')+'"'+(item?' readonly':'')+'><small>登录用户名：collection:账户标识</small></label><label>名称<input name="name" required maxlength="100" value="'+esc(item?.name||'')+'"></label>'+['密码','再次输入密码'].map((title,i)=>'<label>'+title+'<span class="collection-secret"><input name="'+(i?'password_confirmation':'password')+'" data-secret type="password" maxlength="256" autocomplete="new-password" '+(item?'placeholder="留空保持原密码"':'required')+'><button type="button" class="button secondary" data-eye aria-label="显示'+title+'">显示</button></span></label>').join('')+'<label class="wide collection-account-enabled"><input type="checkbox" name="enabled" '+(item?.enabled?'checked':'')+'>启用账户</label><p class="wide collection-hint">密码至少8位，含大小写字母、数字和符号。查看、编辑、发布、执行独立授权；使用来源/目标须另行授权。仅勾选执行不会显示任务列表。新建任务需要全部任务编辑权限。</p><section class="wide collection-grants" aria-label="对象权限">'+groups+'</section><p class="wide collection-hint">全部任务包含数据同步和钉钉两个模块的未来任务；仅授权单一模块请指定任务。保存修改会使该账户已有令牌失效；计划按最新权限核验，已提交记录不回滚。</p><output class="wide" role="status"></output><footer class="wide"><button class="button primary" type="submit">保存账户</button></footer></form>');
 dialog.classList.add('collection-principal-dialog');
 const form=dialog.querySelector('form'),output=form.querySelector('output');let pending=false;
 const updateGrantCounts=()=>{for(const group of form.querySelectorAll('.collection-grant-group')){const modes=[...group.querySelectorAll('[data-mode]')];group.querySelector('summary small').textContent=modes.filter(mode=>mode.value!=='none').length+' 项已选择';}};
 for(const mode of form.querySelectorAll('[data-mode]'))mode.onchange=()=>{form.elements.namedItem('scope-'+mode.dataset.mode).hidden=mode.value!=='selected';updateGrantCounts();};
 updateGrantCounts();
 for(const eye of form.querySelectorAll('[data-eye]'))eye.onclick=()=>{const input=eye.previousElementSibling;input.type=input.type==='password'?'text':'password';eye.textContent=input.type==='password'?'显示':'隐藏';eye.setAttribute('aria-label',(input.type==='password'?'显示':'隐藏')+(input.name==='password'?'密码':'再次输入密码'));};
 const clearSecrets=()=>form.querySelectorAll('[data-secret]').forEach(n=>{n.value='';n.type='password';});
 dialog.addEventListener('close',clearSecrets,{once:true});
 form.onsubmit=async event=>{
  event.preventDefault();if(pending)return;let definition;
  try{definition=definitionFromForm(form);}catch(error){output.textContent=error.message;output.dataset.tone='error';return;}
  pending=true;
  try {
   if(!await confirmAction({title:item?'更新账户授权':'创建业务账户',message:(definition.enabled?'账户将启用。':'账户保持停用。')+' 请核对对象范围；保存后旧令牌立即失效。',confirmText:'确认保存',cancelText:'继续检查',tone:'warning'}))return;
   setBusy(true);output.textContent='正在保存…';output.dataset.tone='neutral';
   const body={expected_revision:data.principals.revision,definition,...(!item?{id:form.elements.id.value}:{})};
   await request('/v1/collection/principals'+(item?'/item?identifier='+encodeURIComponent(item.id):''),{method:item?'PUT':'POST',body:JSON.stringify(body)});
   dialog.dataset.dirty='false';dialog.close();onSaved();
  }catch(error){output.dataset.tone='error';output.textContent=error.message+' 修改已保留，密码已清空；修订冲突时请关闭并刷新后重新编辑。';}
  finally{if(definition){delete definition.password;delete definition.password_confirmation;}clearSecrets();pending=false;if(dialog.isConnected)setBusy(false);}
 };
}
export async function archivePrincipal(data,id,onSaved) {
 const item=data?.principals?.items?.find(v=>v.id===id);if(!item||item.archived)return;
 if(!await confirmAction({title:'归档业务账户',message:item.username+'：撤销登录与授权，账户标识不可复用。已有数据和任务不会删除，计划下次检查时拒绝该身份。',confirmText:'归档账户',cancelText:'返回',tone:'warning'}))return;
 await request('/v1/collection/principals/archive?identifier='+encodeURIComponent(id),{method:'POST',body:JSON.stringify({expected_revision:data.principals.revision,confirm:true})});onSaved();
}
