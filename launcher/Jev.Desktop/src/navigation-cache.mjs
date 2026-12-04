// Main-process snapshots only. No credentials in browser persistence or logs.
const actions=new Set(['settings','module-settings','data-status','status']);
export class NavigationCache {
 #cache=new Map();#pending=new Map();#epoch=0;
 constructor(read,{ttlMs=3000,clock=Date.now}={}){this.read=read;this.ttlMs=ttlMs;this.clock=clock;}
 invalidate(){this.#epoch++;this.#cache.clear();this.#pending.clear();}
 load(action){
  if(!actions.has(action))return Promise.reject(new Error('不允许的导航读取。'));
  const cached=this.#cache.get(action);
  if(cached&&cached.expires>this.clock())return Promise.resolve(structuredClone(cached.value));
  const existing=this.#pending.get(action);if(existing)return existing.then(structuredClone);
  const epoch=this.#epoch;
  const work=Promise.resolve().then(()=>this.read(action)).then(value=>{
   if(epoch===this.#epoch)this.#cache.set(action,{value:structuredClone(value),expires:this.clock()+this.ttlMs});
   return value;
  }).finally(()=>{if(this.#pending.get(action)===work)this.#pending.delete(action);});
  this.#pending.set(action,work);return work.then(structuredClone);
 }
}
// Latest intent wins; loading is never a reason to block switching navigation.
export class NavigationEpoch {
 #epoch=0;
 enter(){const token=++this.#epoch;return ()=>token===this.#epoch;}
 cancel(){this.#epoch++;}
}
