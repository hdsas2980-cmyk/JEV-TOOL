import {operationError} from './operation-errors.mjs';
import {spawn} from 'node:child_process';
import {isAbsolute} from 'node:path';
import {helperEnvironment} from './read-session.mjs';

// Imported only by the Electron main process. No executable/root/action from IPC.
const payloadActions=new Set(['save-module-settings','save-settings','accept-settings','reveal-secret','data-verify','data-test','data-import-preview','data-import','data-legacy-retire','data-legacy-restore','data-legacy-restore-preview','data-legacy-resume','data-legacy-align-preview','data-legacy-align','data-legacy-unalign-preview','data-legacy-unalign','auth-reset']);
const plainActions=new Set(['start','stop','data-backup','data-migrate','data-preflight','data-legacy-preview','data-external-migrate','data-external-rollback']);
const outputLimit=2*1024*1024;
export class DesktopCommands {
 #child=null;
 constructor({executable,root,prefixArgs=[],spawnProcess=spawn,timeoutMs=90000,env=process.env,onSettled=()=>{}}){
  if(!isAbsolute(executable)||!isAbsolute(root))throw new Error('本机控制路径必须为绝对路径。');
  this.executable=executable;this.root=root;this.prefixArgs=[...prefixArgs];this.spawnProcess=spawnProcess;
  this.timeoutMs=timeoutMs;this.env=helperEnvironment(env);this.onSettled=onSettled;
 }
 get busy(){return this.#child!==null;}
 execute(action,payload){
  if(!plainActions.has(action)&&!payloadActions.has(action))return Promise.reject(new Error('不允许的本机操作。'));
  if(this.busy)return Promise.reject(new Error('上一项本机操作尚未结束，请查看状态。'));
  let input='';
  try{
   if(payloadActions.has(action)){
    if(!payload||typeof payload!=='object'||Array.isArray(payload))throw new Error();
    input=JSON.stringify(payload);
    if(Buffer.byteLength(input,'utf8')>65536)throw new Error();
   }else if(payload!==undefined)throw new Error();
  }catch{return Promise.reject(new Error('本机请求格式不正确或超出大小限制。'));}
  return new Promise((resolve,reject)=>{
   let child;
   try{child=this.spawnProcess(this.executable,[...this.prefixArgs,'--root',this.root,'--desktop-control',action],{
    cwd:this.root,env:this.env,windowsHide:true,shell:false,stdio:['pipe','pipe','pipe'],
   });}catch{reject(new Error('无法启动本机控制组件。'));return;}
   this.#child=child;
   let chunks=[],length=0,invalid=false,finished=false;
   const rejectUnknown=()=>{invalid=true;chunks=[];reject(new Error('操作结果尚未确认，请核对状态；不会自动重试或终止服务。'));};
   const timer=setTimeout(rejectUnknown,this.timeoutMs);
   const settle=()=>{if(finished)return;finished=true;clearTimeout(timer);if(this.#child===child)this.#child=null;try{this.onSettled();}catch{/* Cache invalidation cannot change operation result. */}};
   child.stdout.on('data',data=>{length+=data.length;if(length>outputLimit){rejectUnknown();return;}if(!invalid)chunks.push(data);});
   child.stderr.on('data',()=>{}); // Drain only; never retain driver output or secrets.
   child.stdout.on('error',rejectUnknown);child.stderr.on('error',rejectUnknown);child.stdin.on('error',rejectUnknown);
   child.once('error',()=>{settle();reject(new Error('本机控制组件启动失败。'));});
   child.once('close',code=>{
    settle();if(invalid)return;
    try{
     const response=JSON.parse(Buffer.concat(chunks).toString('utf8'));chunks=[];
     if(code===0&&response.ok===true&&Object.hasOwn(response,'result'))resolve(response.result);
     else reject(operationError(response));
    }catch{reject(new Error('本机控制响应无效，请核对状态后再操作。'));}
   });
   try{child.stdin.end(input,'utf8');}catch{rejectUnknown();}
  });
 }
 // No generic kill/close: an unknown write outcome must keep the shell alive.
 assertCanExit(){if(this.busy)throw new Error('本机操作仍在进行，不能退出；请等待并核对结果。');}
}
