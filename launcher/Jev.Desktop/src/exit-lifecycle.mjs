import {resolve,isAbsolute} from 'node:path';

// Graceful exit policy only. The Windows host lease/job remains a separate gate.
export class ExitLifecycle {
 #pending=null;
 constructor({root,readFresh,commands,confirm}){
  this.root=resolve(root);this.readFresh=readFresh;this.commands=commands;this.confirm=confirm;
 }
 #validate(state){
  const normalize=value=>process.platform==='win32'?value.toLowerCase():value;
  if(!state||typeof state.root!=='string'||!isAbsolute(state.root)||normalize(resolve(state.root))!==normalize(this.root))
   throw new Error('服务所属目录无法确认，未停止或退出。');
  if((state.status==='stopped'||state.stopped_confirmed===true)&&state.pid==null)return true;
  if(!['running','starting','stopping','unbound'].includes(state.status)||!Number.isSafeInteger(state.pid)||state.pid<=0)
   throw new Error('服务进程状态无法确认，未停止或退出。');
  return false;
 }
 prepare(){
  if(this.#pending)return this.#pending;
  this.#pending=this.#run().finally(()=>{this.#pending=null;});return this.#pending;
 }
 async #run(){
  this.commands.assertCanExit();
  const initial=await this.readFresh();this.#validate(initial);
  if(!await this.confirm(initial))return false;
  this.commands.assertCanExit();
  // Confirmation dialogs may outlive another local controller operation.
  const current=await this.readFresh();
  if(!this.#validate(current))await this.commands.execute('stop');
  this.commands.assertCanExit();
  if(!this.#validate(await this.readFresh()))throw new Error('服务尚未确认停止，未退出。');
  return true;
 }
}
