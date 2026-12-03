// Main-process recovery policy. Never replays a host command or assumes a write failed.
export class RendererRecovery {
 #pending=null;#generation=0;
 constructor({prompt,reload,exit,assertIdle,onError}){Object.assign(this,{prompt,reload,exit,assertIdle,onError});}
 recovered(){this.#generation++;}
 failed(reason){
  if(this.#pending)return this.#pending;
  const generation=this.#generation;
  this.#pending=(async()=>{
   try{
    const choice=await this.prompt(reason);
    if(generation!==this.#generation)return {recovered:true};
    if(choice==='reload'){
     this.assertIdle();await this.reload();return {reloaded:true};
    }
    if(choice==='exit')return await this.exit();
    return {deferred:true};
   }catch(error){await this.onError(error);return {retained:true};}
  })().finally(()=>{this.#pending=null;});
  return this.#pending;
 }
}
