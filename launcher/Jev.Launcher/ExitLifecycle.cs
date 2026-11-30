using System;
using System.Threading;
using System.Threading.Tasks;
namespace Jev.Launcher;
/// <summary>Own the status gate throughout confirmation, stop and shutdown.</summary>
public static class ExitLifecycle
{
 public static async Task<bool> RunAsync(SemaphoreSlim gate,Func<Task<ServiceSnapshot>> read,
  Func<ServiceSnapshot,bool> confirm,Func<string,int,Task> send,Action shutdown,TimeSpan? wait=null){
  if(!await gate.WaitAsync(wait??TimeSpan.FromSeconds(100)))throw new InvalidOperationException("等待状态核对超时；未退出或结束其他进程，请查看诊断后重试。");
  try{
   var state=await read();
   if(!confirm(state))return false;
   // Re-read after the modal: another local controller may have changed state.
   var latest=await read();
   if(!ConfirmedStopped(latest))await ServiceLifecycle.RunAsync("stop",read,send);
   var final=await read();
   if(!ConfirmedStopped(final))throw new InvalidOperationException("服务尚未确认停止，未退出。");
   shutdown();return true;
  }finally{gate.Release();}
 }
 private static bool ConfirmedStopped(ServiceSnapshot state)=>!state.HasProcess&&(state.Status=="stopped"||state.StoppedConfirmed);
}
