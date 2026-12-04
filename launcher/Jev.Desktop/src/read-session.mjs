import {spawn} from 'node:child_process';
import {isAbsolute} from 'node:path';

const actions=new Set(['settings','module-settings','data-status','status']);
const limit=2*1024*1024;
export function helperEnvironment(env) {
  return Object.fromEntries(Object.entries(env).filter(([name])=>!/^(JEV_|NX_|DINGTALK_|PYTHON)/i.test(name)));
}

// Main-process only. Renderer never provides an executable, root, args or action string.
export class DesktopReadSession {
  #child=null; #pending=new Map(); #buffer=Buffer.alloc(0); #next=1; #closed=false;
  constructor({executable,root,prefixArgs=[],spawnProcess=spawn,timeoutMs=30000,env=process.env}) {
    if(!isAbsolute(executable)||!isAbsolute(root))throw new Error('本机控制路径必须为绝对路径。');
    this.executable=executable;this.root=root;this.prefixArgs=[...prefixArgs];
    this.spawnProcess=spawnProcess;this.timeoutMs=timeoutMs;this.env=helperEnvironment(env);
  }
  read(action) {
    if(!actions.has(action))return Promise.reject(new Error('不允许的本机读取操作。'));
    if(this.#closed)return Promise.reject(new Error('本机读取通道已关闭。'));
    if(this.#pending.size>=16)return Promise.reject(new Error('本机读取繁忙，请稍后重试。'));
    if(!this.#child)this.#start();
    const child=this.#child,id=this.#next++;
    if(this.#next>2147483647)this.#next=1;
    return new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>this.#fail(child,'本机读取超时，请重试。'),this.timeoutMs);
      this.#pending.set(id,{resolve,reject,timer});
      child.stdin.write(JSON.stringify({id,action})+'\n',error=>{
        if(error)this.#fail(child,'本机读取通道不可用。');
      });
    });
  }
  #start() {
    const child=this.spawnProcess(this.executable,[...this.prefixArgs,'--root',this.root,'--desktop-read-session'],{
      cwd:this.root,env:this.env,windowsHide:true,shell:false,stdio:['pipe','pipe','pipe'],
    });
    this.#child=child;this.#buffer=Buffer.alloc(0);
    child.stdout.on('data',data=>this.#receive(child,data));
    child.stdout.on('error',()=>this.#fail(child,'本机读取输出中断。'));
    child.stdin.on('error',()=>this.#fail(child,'本机读取输入中断。'));
    child.stderr.on('data',()=>{}); // Drain without retaining potentially sensitive diagnostics.
    child.stderr.on('error',()=>{});
    child.once('error',()=>this.#fail(child,'无法启动本机读取组件。'));
    child.once('exit',()=>this.#fail(child,'本机读取组件已退出。',false));
  }
  #receive(child,data) {
    if(child!==this.#child)return;
    this.#buffer=Buffer.concat([this.#buffer,data]);
    while(true) {
      const end=this.#buffer.indexOf(10);
      if(end<0){if(this.#buffer.length>limit)this.#fail(child,'本机读取响应超出限制。');return;}
      if(end>limit){this.#fail(child,'本机读取响应超出限制。');return;}
      const line=this.#buffer.subarray(0,end);this.#buffer=this.#buffer.subarray(end+1);
      let response;
      try{response=JSON.parse(line.toString('utf8'));}catch{this.#fail(child,'本机读取响应无效。');return;}
      const pending=this.#pending.get(response?.id);
      if(!pending||typeof response.ok!=='boolean'){
        this.#fail(child,'本机读取响应不匹配。');return;
      }
      this.#pending.delete(response.id);clearTimeout(pending.timer);
      if(response.ok&&Object.hasOwn(response,'result'))pending.resolve(response.result);
      else pending.reject(new Error('本机读取失败，请检查配置或刷新重试。'));
    }
  }
  #fail(child,message,terminate=true) {
    if(child!==this.#child)return;
    this.#child=null;this.#buffer=Buffer.alloc(0);
    for(const pending of this.#pending.values()){clearTimeout(pending.timer);pending.reject(new Error(message));}
    this.#pending.clear();
    if(terminate&&child.exitCode===null&&!child.killed)child.kill(); // Only this exact owned read helper.
  }
  close() {
    this.#closed=true;
    const child=this.#child;
    if(child)this.#fail(child,'本机读取通道已关闭。');
  }
}
