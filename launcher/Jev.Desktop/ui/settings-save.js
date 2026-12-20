// UI orchestration only. Python remains authoritative for ownership, validation and CAS.
export function displayError(error){return String(error?.message||'操作失败，请核对服务状态。').replace(/^Error invoking remote method '[^']+': (?:Error: )?/, '');}
export function reviewSettings(settings,values={}){
 const value=key=>values[key]??settings.items.find(item=>item.key===key)?.value??'未设置';
 const mode=({production:'生产',development:'开发'})[value('JEV_DEPLOYMENT_PROFILE')]||'未知';
 return `配置文件：${settings.config_file}\n部署模式：${mode}　监听：${value('JEV_HOST')}:${value('JEV_PORT')}\n确认来自原安装后继续。不会启动服务、迁移数据库或重置密码。`;
}
export async function saveHostSettings({api,payload,settings,confirm,onSaved=()=>{}}){
 if(settings?.needs_review){
  if(!await confirm('沿用原配置并保存修改？',reviewSettings(settings,payload.values),'核对并保存'))return {cancelled:true};
  payload={...payload,accept_external:true};
 }
 const needsRestart=Object.hasOwn(payload.values,'JEV_HOST')||Object.hasOwn(payload.values,'JEV_PORT')||Object.hasOwn(payload.values,'JEV_DEPLOYMENT_PROFILE');
 let restart=false;
 if(needsRestart&&!settings?.needs_review){
  await api.refresh();
  const status=await api.status();
  if(status.status==='running'){
   if(!await confirm('保存部署设置并重启服务？','修改监听地址、端口或部署模式需要短暂中断服务。确认后将停止当前服务、保存设置并重新启动；不会强制结束其他进程。','停止、保存并启动'))return {cancelled:true};
   restart=true;
   const stopped=await api.stop();
   if(stopped?.pid!=null||!(stopped?.status==='stopped'||stopped?.stopped_confirmed===true))throw Error('服务尚未确认停止，设置未保存。请到服务状态核对；不会强制结束进程。');
  }else if(status.pid!=null||!(status.status==='stopped'||status.stopped_confirmed===true)){
   throw Error('当前服务状态异常或被其他实例占用，设置未保存。请到服务状态核对并正常停止旧实例。');
  }
 }
 let saved;
 try{saved=await api.saveSettings(payload);if(saved?.blocked)throw Error(saved.message||'设置未保存。');}catch(error){throw Error((restart?'服务已停止，但设置未保存；请修正后重试，或按原配置启动服务。\n':'')+displayError(error));}
 onSaved(saved);
 if(restart){
  try{const started=await api.start();if(started?.status!=='running'||started?.ready===false)throw Error('启动结果未确认，请到服务状态核对。');}
  catch(error){throw Error('设置已保存，但服务未确认启动；无需重复保存，请到服务状态检查并启动。\n'+displayError(error));}
 }
 return {saved:true,message:restart?'设置已保存，服务已重新启动。':'设置已保存，启动或重启服务后生效。'};
}
