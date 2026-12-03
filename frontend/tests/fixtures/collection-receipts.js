import '../../src/styles.css';
import '../../src/collection/styles.css';
import {openCollectionReceipts} from '../../src/collection/receipt-editor.js';
const prefix='/v1/collection/public-receipts',retention='永久保留；归档仅作整理标记，不删除回执、不释放防重键，也不自动重新执行。';
const items=[1,2,3].map(n=>({run:{id:String(n).padStart(32,'0'),task_id:'isolated-task',version:1,status:n===2?'interrupted':'completed',created_at:'2026-12-03T04:00:00Z',result:{collected:5,stored:5}},task_id:'isolated-task',version:1,caller:{username:'admin',role:'admin'},archive:null,can_archive:true,target_review_required:n===2,fingerprint:String(n).repeat(64),retention}));
const writes=[];
window.fetch=async(path,options={})=>{
 const url=new URL(path,location.origin),parts=url.pathname.slice(prefix.length).split('/').filter(Boolean);let value,status=200;
 if(!url.pathname.startsWith(prefix))throw Error('Unexpected test request');
 if(parts.length){const item=items.find(i=>i.run.id===parts[0]);if(!item){status=404;value={detail:'接口回执不存在。'};}
 else if(options.method==='POST'){const body=JSON.parse(options.body);writes.push({path,payload:body});item.archive={note:body.note,actor:'admin',at:'2026-12-03T04:10:00Z',target_reviewed:body.target_reviewed};item.can_archive=false;value={...item,history_deleted:false,new_dispatch_started:false};document.querySelector('#result').textContent=JSON.stringify(writes);}
 else value=item;}
 else if(url.searchParams.has('run_id')){const item=items.find(i=>i.run.id===url.searchParams.get('run_id'));if(!item){status=404;value={detail:'接口回执不存在。'};}else value={items:[item],retention,next_after:null};}
 else value={items:url.searchParams.has('after')?[items[2]]:items.slice(0,2),next_after:url.searchParams.has('after')?null:items[1].run.id,retention};
 return {ok:status===200,status,text:async()=>JSON.stringify(value)};
};
document.querySelector('#open').onclick=openCollectionReceipts;
