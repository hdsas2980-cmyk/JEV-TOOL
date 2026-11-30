using System;
using System.Threading.Tasks;
namespace Jev.Launcher;
public sealed record ServiceSnapshot(string Status,int Revision,bool HasProcess=false,bool StoppedConfirmed=false);
public static class ServiceLifecycle
{
 public static async Task RunAsync(string action,Func<Task<ServiceSnapshot>> read,Func<string,int,Task> send){
  if(action is not ("start" or "stop" or "restart"))throw new InvalidOperationException("不支持的服务操作。");
  var state=await read();
  if(action=="start"){
   if(state.Status!="stopped")throw new InvalidOperationException("当前服务不是已确认停止状态，拒绝启动。");
   await send("start",state.Revision);var after=await read();
   if(after.Status!="running")throw new InvalidOperationException("启动后未确认就绪；不会自动重试。");return;
  }
  if(state.Status=="stopped"){
   if(action=="stop")return;
   throw new InvalidOperationException("服务已停止；请使用启动服务。");
  }
  if(state.Status is not ("running" or "starting" or "stopping")&&!(action=="stop"&&state.Status=="drifted"&&state.HasProcess))throw new InvalidOperationException("服务身份或状态异常，拒绝操作其他进程。");
  if(action=="restart"&&state.Status!="running")throw new InvalidOperationException("只有已确认运行的当前实例可以重启。");
  await send("stop",state.Revision);state=await read();
  if(state.Status!="stopped")throw new InvalidOperationException("尚未确认停止；不会启动第二个实例。");
  if(action=="restart"){
   await send("start",state.Revision);var after=await read();
   if(after.Status!="running")throw new InvalidOperationException("重启后未确认就绪；请查看诊断，不会自动重试。");
  }
 }
}
