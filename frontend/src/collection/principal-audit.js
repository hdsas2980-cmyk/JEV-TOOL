import {request} from '../api.js';
import {confirmAction,notify} from '../component-library.js';
import {dialogShell} from './dialog.js';
import {auditPage,auditArchiveMessage} from './principal-audit-model.js';
import {createAuditNavigator} from './principal-audit-navigation.js';

export async function archivePrincipalAudit(onSaved) {
 const preview=await request('/v1/collection/principal-audit/preview');
 if(!preview.can_archive){notify('当前没有新的授权变更需要归档。','info');return;}
 if(!await confirmAction({title:'归档授权审计',message:auditArchiveMessage(preview),confirmText:'保留历史并归档',cancelText:'返回检查',tone:'warning'}))return;
 const result=await request('/v1/collection/principal-audit/archive',{method:'POST',body:JSON.stringify({expected_revision:preview.revision,fingerprint:preview.fingerprint,confirm:true})});
 notify('已归档 '+result.count+' 条授权记录，账户与权限未改变。','success');onSaved();
}

export async function openPrincipalAudit() {
 const {dialog}=dialogShell('授权审计记录','<section data-audit-content></section><output role="status"></output>');
 dialog.classList.add('collection-audit-dialog');
 const content=dialog.querySelector('[data-audit-content]'),output=dialog.querySelector('output');
 const navigation=createAuditNavigator(async next=>{
  output.textContent='正在读取…';
  const query=new URLSearchParams({offset:String(next.offset)});if(next.archive)query.set('archive_id',next.archive);
  return request('/v1/collection/principal-audit?'+query);
 },(page,canReturn)=>{
  content.innerHTML=auditPage(page,canReturn);output.textContent='';
 },error=>{output.textContent=error.message;});
 dialog.addEventListener('close',()=>navigation.close(),{once:true});
 content.onclick=event=>{
  const button=event.target.closest('[data-audit-nav]');
  if(button&&!button.disabled)void navigation.go(button.dataset.auditNav);
 };
 await navigation.go('current');
}
