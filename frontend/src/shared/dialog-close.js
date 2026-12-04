import {confirmAction,notify} from '../component-library.js';

// One discard/busy decision for reusable ordinary and step windows.
export function createDialogClose(dialog,{isBusy=()=>dialog.getAttribute('aria-busy')==='true',isDirty=()=>dialog.dataset.dirty==='true',finish=()=>dialog.close()}={}) {
 let confirming=false;
 return async()=>{
  if(isBusy()){notify('正在提交，请等待结果后再关闭。','warning');return false;}
  if(confirming)return false;
  confirming=true;
  try{
   if(isDirty()&&!await confirmAction({title:'放弃未保存修改',message:'当前编辑内容尚未保存。关闭后将丢弃这些修改。',confirmText:'放弃修改',cancelText:'继续编辑',tone:'warning'}))return false;
   if(isBusy()||!dialog.isConnected)return false;
   finish();return true;
  }finally{confirming=false;}
 };
}
