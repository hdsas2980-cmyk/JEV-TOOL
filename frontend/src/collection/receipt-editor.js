import {request} from '../api.js';
import {applyActionIcons,icon} from '../ui.js';
import {dialogShell} from './dialog.js';
import {receiptPage,receiptDetail} from './receipt-model.js';
import {createReceiptNavigator} from './receipt-navigation.js';

function archiveReceipt(value,onSaved){
 const {dialog,setBusy}=dialogShell('归档接口回执','<form class="collection-form"><p class="wide">仅添加整理标记，永久保留回执与防重键，不清除运行记录、不重新执行。</p><label class="wide">归档备注<textarea name="note" maxlength="200" required placeholder="填写核对结论，不要录入密码或业务明细"></textarea></label>'+(value.target_review_required?'<label class="wide"><input type="checkbox" name="target_reviewed" required>我已核对目标数据，理解中断状态不能证明未写入</label>':'')+'<label class="wide"><input type="checkbox" name="confirm" required>确认归档，不删除防重记录</label><output class="wide" role="status"></output><footer class="wide"><button type="button" class="button secondary" data-close>返回详情</button><button type="submit" class="button primary">确认归档</button></footer></form>');
 const form=dialog.querySelector('form'),output=form.querySelector('output');
 form.onsubmit=async event=>{event.preventDefault();if(!form.reportValidity())return;setBusy(true);try{await request('/v1/collection/public-receipts/archive?run_id='+encodeURIComponent(value.run.id),{method:'POST',body:JSON.stringify({fingerprint:value.fingerprint,confirm:form.elements.confirm.checked,note:form.elements.note.value,target_reviewed:!!form.elements.target_reviewed?.checked})});dialog.dataset.dirty='false';dialog.close();onSaved();}catch(error){output.textContent=error.message;}finally{setBusy(false);}};
}
export async function openCollectionReceipts(domain){
 const {dialog}=dialogShell('接口回执','<section data-receipt-content></section><output role="status"></output>');
 dialog.classList.add('collection-audit-dialog','collection-receipt-dialog');const content=dialog.querySelector('[data-receipt-content]'),output=dialog.querySelector('output');let detail=null;
 // Search text is not an unsaved business configuration.
 dialog.addEventListener('input',()=>{dialog.dataset.dirty='false';});dialog.addEventListener('change',()=>{dialog.dataset.dirty='false';});
 const navigation=createReceiptNavigator(async location=>{
  output.textContent='正在读取回执…';
  if(location.mode==='detail')return request('/v1/collection/public-receipts/item?run_id='+encodeURIComponent(location.id));
  const query=new URLSearchParams();if(domain)query.set('domain',domain);for(const key of ['after','run_id'])if(location[key])query.set(key,location[key]);
  return request('/v1/collection/public-receipts'+(query.size?'?'+query:''));
 },(value,location,back)=>{
  detail=location.mode==='detail'?value:null;content.innerHTML=detail?receiptDetail(value):receiptPage(value,back,location);output.textContent='';
  const icons={back:'back',refresh:'refresh',next:'arrow',detail:'list',archive:'folder',all:'list'};
  for(const button of content.querySelectorAll('[data-receipt-action]')){const name=icons[button.dataset.receiptAction];if(name)button.insertAdjacentHTML('afterbegin',icon(name,16));}
  applyActionIcons(content);
 },error=>{output.textContent=error.message+(content.textContent?' 仍显示上次已读取内容，请修改查询或刷新。':'');});
 dialog.addEventListener('close',()=>navigation.close(),{once:true});
 content.onsubmit=event=>{if(!event.target.matches('[data-receipt-search]'))return;event.preventDefault();const form=event.target;if(form.reportValidity())void navigation.search(form.elements.run_id.value.trim());};
 content.onclick=event=>{const button=event.target.closest('[data-receipt-action]');if(!button||button.disabled)return;const action=button.dataset.receiptAction;
  if(action==='detail')void navigation.detail(button.dataset.id);
  else if(action==='archive'&&detail)archiveReceipt(detail,()=>{if(dialog.isConnected)void navigation.refresh();});
  else if(['back','next','refresh','all'].includes(action))void navigation[action]();
 };
 await navigation.refresh();
}
