import {operationError} from './operation-errors.mjs';
import {spawn} from 'node:child_process';
import {isAbsolute,resolve} from 'node:path';
import {helperEnvironment} from './read-session.mjs';
const actions=new Set(['status','settings','module-settings','data-status','start','stop','save-module-settings','save-settings','accept-settings','reveal-secret','auth-reset','data-test','data-backup','data-verify','data-preflight','data-legacy-preview','data-migrate','data-external-migrate','data-external-rollback','data-import-preview','data-import','data-legacy-retire','data-legacy-restore','data-legacy-restore-preview','data-legacy-resume','data-legacy-align-preview','data-legacy-align','data-legacy-unalign-preview','data-legacy-unalign','close']);
const payloadActions=new Set(['save-module-settings','save-settings','accept-settings','reveal-secret','auth-reset','data-test','data-verify','data-import-preview','data-import','data-legacy-retire','data-legacy-restore','data-legacy-restore-preview','data-legacy-resume','data-legacy-align-preview','data-legacy-align','data-legacy-unalign-preview','data-legacy-unalign']);
export class DesktopHostSession {
 #child;#pending=null;#buffer=Buffer.alloc(0);#next=1;#ready=false;#closed=false;#resolveReady;#rejectReady;#poisoned=false;#terminated=false;
 constructor({executable,root,prefixArgs=[],env=process.env,spawnProcess=spawn,onSettled=()=>{},onExit=()=>{},timeoutMs=360000}){
  if(!isAbsolute(executable)||!isAbsolute(root))throw new Error('主机控制路径必须为绝对路径。');
  this.root=root;this.onSettled=onSettled;this.onExit=onExit;this.timeoutMs=timeoutMs;
  this.ready=new Promise((resolve,reject)=>{this.#resolveReady=resolve;this.#rejectReady=reject;});
  this.#child=spawnProcess(executable,[...prefixArgs,'--root',root,'--desktop-host-session'],{cwd:root,env:helperEnvironment(env),shell:false,windowsHide:true,stdio:['pipe','pipe','pipe']});
  const child=this.#child;
  this.startupTimer=setTimeout(()=>this.#failed(),30000);
  child.stdout.on('data',data=>this.#receive(data));child.stderr.on('data',()=>{});
  child.stdout.on('error',()=>this.#failed());child.stdin.on('error',()=>this.#failed());child.stderr.on('error',()=>{});
  child.once('error',()=>this.#failed());
  child.once('close',()=>{this.#terminated=true;clearTimeout(this.startupTimer);this.#failed();this.onExit({expected:this.#closed});});
 }
 get busy(){return this.#pending!==null;}
 assertCanExit(){if(!this.#ready&&!this.#terminated)throw new Error('主机控制状态未确认，请等待连接结束并核对服务。');if(this.busy)throw new Error('本机操作尚未结束，请等待并核对结果。');}
 #failed(){
  if(!this.#poisoned){this.#poisoned=true;this.#child.stdin.end();}
  this.#ready=false;clearTimeout(this.startupTimer);this.#rejectReady(new Error('无法取得主机控制权，请先停止并退出旧JEV，核对安装目录。'));
  if(this.#pending){clearTimeout(this.#pending.timer);this.#pending.reject(new Error('主机控制连接中断，服务结果需重新核对。'));this.#pending=null;}
 }
 #receive(data){
  if(this.#poisoned||this.#terminated)return;
  this.#buffer=Buffer.concat([this.#buffer,data]);
  while(true){
   const end=this.#buffer.indexOf(10);
   if(end<0){if(this.#buffer.length>2*1024*1024)this.#failed();return;}
   const raw=this.#buffer.subarray(0,end);this.#buffer=this.#buffer.subarray(end+1);
   let value;try{if(raw.length>2*1024*1024)throw Error();value=JSON.parse(raw.toString('utf8'));}catch{this.#failed();return;}
   if(!this.#ready&&value.id===0){
    clearTimeout(this.startupTimer);
    if(value.ok!==true||!sameRoot(value.result?.root,this.root)||value.result?.host_protocol!==1){this.#failed();return;}
    this.#ready=true;this.#resolveReady(value.result);continue;
   }
   const pending=this.#pending;
   if(!pending||value.id!==pending.id||typeof value.ok!=='boolean'){this.#failed();return;}
   this.#pending=null;clearTimeout(pending.timer);
   if(value.ok&&Object.hasOwn(value,'result')){if(pending.action==='close')this.#closed=true;pending.resolve(value.result);}
   else pending.reject(operationError(value));
   this.onSettled();
  }
 }
 execute(action,payload){
  if(!this.#ready||this.#closed)return Promise.reject(new Error('主机控制尚未就绪或已关闭。'));
  if(this.busy)return Promise.reject(new Error('上一项本机操作尚未结束。'));
  if(!actions.has(action))return Promise.reject(new Error('不允许的本机操作。'));
  if(payloadActions.has(action)?(!payload||typeof payload!=='object'||Array.isArray(payload)):payload!==undefined)
   return Promise.reject(new Error('本机请求格式不正确。'));
  const id=this.#next++;let raw;
  try{raw=JSON.stringify({id,action,...(payload===undefined?{}:{payload})})+'\n';if(Buffer.byteLength(raw)>65536)throw Error();}
  catch{return Promise.reject(new Error('本机请求格式不正确或超出大小限制。'));}
  return new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>reject(new Error('操作等待超时；后台尚未确认结束，不会自动重试。')),this.timeoutMs);
   this.#pending={id,action,resolve,reject,timer};
   this.#child.stdin.write(raw,error=>{if(error)this.#failed();});
  });
 }
 async finish(){this.assertCanExit();if(this.#terminated)return;await this.execute('close');this.#child.stdin.end();}
}

function sameRoot(value,root){if(typeof value!=='string'||!isAbsolute(value))return false;const normalize=path=>process.platform==='win32'?resolve(path).toLowerCase():resolve(path);return normalize(value)===normalize(root);}
