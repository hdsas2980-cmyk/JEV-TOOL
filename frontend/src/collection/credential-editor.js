import {request} from '../api.js';
import {confirmAction} from '../component-library.js';
import {dialogShell} from './dialog.js';
import {credentialOverview,credentialHistory,rotationReasons} from './credential-model.js';

export async function openCredentialManagement(kind,id,onSaved,historyOnly=false){
 const {dialog,setBusy}=dialogShell(historyOnly?'凭据轮换记录':'轮换采集凭据','<form class="collection-form"><div class="wide" data-overview></div><div class="wide" data-edit></div><output class="wide" role="status">正在读取当前修订…</output><div class="wide" data-history></div><footer class="wide"><button class="button secondary" type="button" data-newer hidden>较新记录</button><button class="button secondary" type="button" data-older hidden>较早记录</button><button class="button primary" type="submit" hidden>确认轮换</button></footer></form>');
 dialog.classList.add('collection-credential-dialog');
 const form=dialog.querySelector('form'),output=form.querySelector('output'),submit=form.querySelector('[type=submit]'),edit=form.querySelector('[data-edit]');
 const endpoint='/v1/collection/resources/credentials?kind='+encodeURIComponent(kind)+'&identifier='+encodeURIComponent(id);
 const controller=new AbortController();let current=null,pending=false,sequence=0;
 dialog.addEventListener('close',()=>{controller.abort();form.querySelectorAll('input[type=password],input[data-secret]').forEach(n=>{n.value='';});},{once:true});
 const load=async(offset=0)=>{
  const epoch=++sequence;form.querySelectorAll('[data-newer],[data-older]').forEach(n=>{n.disabled=true;});
  output.dataset.tone='neutral';output.textContent='正在读取当前修订…';
  try {const value=await request(endpoint+'&history_offset='+offset,{signal:controller.signal});if(!dialog.isConnected||epoch!==sequence)return;current=value;
   form.querySelector('[data-overview]').innerHTML=credentialOverview(value);form.querySelector('[data-history]').innerHTML=credentialHistory(value);
   submit.hidden=historyOnly||!value.can_rotate;
   if(!historyOnly&&value.can_rotate){
    edit.innerHTML='<p class="collection-hint">仅替换此配置的密钥或密码，不更改连接身份、历史发布、采集进度；不会自动连接、重启任务或恢复计划。</p><div class="collection-form-stage">'+['新凭据','再次输入新凭据'].map((label,i)=>'<label>'+label+'<span class="collection-secret"><input name="'+(i?'secret_confirmation':'secret')+'" data-secret type="password" required maxlength="2048" autocomplete="new-password"><button type="button" class="button secondary" data-eye="'+i+'" aria-label="显示'+label+'">显示</button></span></label>').join('')+'<label>轮换原因<select name="reason">'+Object.entries(rotationReasons).map(([key,title])=>'<option value="'+key+'">'+title+'</option>').join('')+'</select></label></div>';
    if(value.interrupted_runs.length){const section=document.createElement('section');section.className='collection-credential-interrupted';const text=document.createElement('p');text.textContent='以下执行曾中断：'+value.interrupted_runs.map(r=>r.id).join('、');section.append(text);const label=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.name='acknowledge';label.append(check,document.createTextNode('已核对这些执行及目标记录；此次仅更换凭据，不重投。'));section.append(label);edit.append(section);}
    for(const button of edit.querySelectorAll('[data-eye]'))button.onclick=()=>{const input=button.previousElementSibling,show=input.type==='password';input.type=show?'text':'password';button.textContent=show?'隐藏':'显示';button.setAttribute('aria-label',(show?'隐藏':'显示')+(button.dataset.eye==='0'?'新凭据':'再次输入新凭据'));};
   }else edit.replaceChildren();
   form.querySelector('[data-newer]').hidden=!historyOnly||offset===0;form.querySelector('[data-older]').hidden=!historyOnly||value.next_offset===null;
   output.textContent=historyOnly?'不保存旧密码或密文；历史运行记录保留当时使用的修订。':value.can_rotate?'新凭据不会显示在任务或审计中。':'先处理上述限制，再关闭并重新打开。';dialog.dataset.dirty='false';
  }catch(error){if(dialog.isConnected&&epoch===sequence){output.dataset.tone='error';output.textContent=error.message;}}finally{if(dialog.isConnected&&epoch===sequence)form.querySelectorAll('[data-newer],[data-older]').forEach(n=>{n.disabled=false;});}
 };
 form.querySelector('[data-newer]').onclick=()=>load(Math.max(0,current.history_offset-50));
 form.querySelector('[data-older]').onclick=()=>load(current.next_offset);
 form.onsubmit=async e=>{
  e.preventDefault();if(pending||!current||historyOnly||!current.can_rotate)return;
  if(form.elements.secret.value!==form.elements.secret_confirmation.value){output.dataset.tone='error';output.textContent='两次输入的新凭据不一致。';return;}
  if(current.interrupted_runs.length&&!form.elements.acknowledge.checked){output.dataset.tone='error';output.textContent='请先核对中断执行和目标记录。';return;}
  if(!await confirmAction({title:'替换已保存凭据',message:current.name+'：引用此配置的后续执行将使用新凭据。不会验证连通性，不会自动恢复计划。',confirmText:'替换凭据',cancelText:'继续检查',tone:'warning'}))return;
  pending=true;const body={expected_revision:current.revision,resource_revision:current.resource_revision,secret:form.elements.secret.value,secret_confirmation:form.elements.secret_confirmation.value,reason:form.elements.reason.value,confirm:true,acknowledged_run_ids:current.interrupted_runs.map(r=>r.id)};
  setBusy(true);output.dataset.tone='neutral';output.textContent='正在保存凭据修订…';
  try {await request(endpoint.replace('/credentials?', '/credentials/rotate?'),{method:'POST',body:JSON.stringify(body)});historyOnly=true;dialog.querySelector('h2').textContent='凭据轮换记录';dialog.dataset.dirty='false';await load();output.dataset.tone='success';output.textContent='凭据已替换，未验证网络、未恢复计划。请返回列表单独进行连接或授权测试。';onSaved();}
  catch(error){output.dataset.tone='error';output.textContent=error.message+' 新凭据输入已清空；配置冲突时请关闭后重新打开。';}
  finally{body.secret='';body.secret_confirmation='';form.querySelectorAll('[data-secret]').forEach(n=>{n.value='';});pending=false;setBusy(false);}
 };
 await load();
}

export async function openCredentialAudit(kind){
 const {dialog}=dialogShell('凭据审计','<div class="collection-form"><p class="wide collection-hint">保留已删除配置的轮换记录，不包含旧密码或密文。</p><output class="wide" role="status"></output><div class="wide" data-history></div><footer class="wide"><button class="button secondary" data-newer hidden>较新记录</button><button class="button secondary" data-older hidden>较早记录</button></footer></div>');
 dialog.classList.add('collection-credential-dialog');const controller=new AbortController();let sequence=0,current=null;
 dialog.addEventListener('close',()=>controller.abort(),{once:true});
 const output=dialog.querySelector('output');
 const load=async(offset=0)=>{const epoch=++sequence;output.dataset.tone='neutral';output.textContent='正在读取审计…';dialog.querySelectorAll('[data-newer],[data-older]').forEach(n=>{n.disabled=true;});
  try{const value=await request('/v1/collection/credential-audit?kind='+encodeURIComponent(kind)+'&offset='+offset,{signal:controller.signal});if(!dialog.isConnected||epoch!==sequence)return;current=value;dialog.querySelector('[data-history]').innerHTML=credentialHistory(value);dialog.querySelector('[data-newer]').hidden=offset===0;dialog.querySelector('[data-older]').hidden=value.next_offset===null;output.textContent='';}
  catch(error){if(dialog.isConnected&&epoch===sequence){output.dataset.tone='error';output.textContent=error.message;}}
  finally{if(dialog.isConnected&&epoch===sequence)dialog.querySelectorAll('[data-newer],[data-older]').forEach(n=>{n.disabled=false;});}
 };
 dialog.querySelector('[data-newer]').onclick=()=>load(Math.max(0,current.history_offset-50));dialog.querySelector('[data-older]').onclick=()=>load(current.next_offset);
 await load();
}
