using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Net.NetworkInformation;
using System.Threading;
using System.Threading.Tasks;
namespace Jev.Launcher;

public sealed record HostProcess(int Pid,string Image,long Created,bool Verified,string Kind)
{
 public string Root=>Kind=="runtime"&&string.Equals(Path.GetFileName(Path.GetDirectoryName(Image)),"Runtime",StringComparison.OrdinalIgnoreCase)?Path.GetDirectoryName(Path.GetDirectoryName(Image))!:Path.GetDirectoryName(Image)!;
}
public static class HostInstancePolicy
{
 public const string MutexName="Global\\JEV.Launcher.SingleHost.v1";
 public static bool IsProgramLayout(string image,string kind,Func<string,bool> exists){
  if(string.IsNullOrWhiteSpace(image))return false;
  var folder=Path.GetDirectoryName(image)!;
  var root=kind=="runtime"&&string.Equals(Path.GetFileName(folder),"Runtime",StringComparison.OrdinalIgnoreCase)?Path.GetDirectoryName(folder)!:folder;
  return exists(Path.Combine(root,"BUILD-IDENTITY.json"))&&exists(Path.Combine(root,"frontend","index.html"))&&(kind=="runtime"||exists(Path.Combine(root,"GUI","Jev.Launcher.dll")));
 }
 public static bool SameIdentity(HostProcess a,HostProcess b)=>a.Pid==b.Pid&&a.Created==b.Created&&string.Equals(a.Image,b.Image,StringComparison.OrdinalIgnoreCase)&&a.Verified&&b.Verified;
 public static IReadOnlyList<HostProcess> Discover(){
  var found=new List<HostProcess>();
  foreach(var name in new[]{"Jev.Launcher","jev-runtime","jev-workspace"})foreach(var process in Process.GetProcessesByName(name))using(process){
   if(process.Id==Environment.ProcessId)continue;
   try{
    var image=process.MainModule?.FileName??"";var kind=name=="Jev.Launcher"?"launcher":"runtime";
    var created=process.StartTime.ToUniversalTime().Ticks;
    if(LauncherClient.IsControlHelper(process.Id,created))continue;
    var verified=IsProgramLayout(image,kind,File.Exists);
    // Download bootstrap shares the name but has no installed GUI payload.
    if(kind=="launcher"&&!verified)continue;
    found.Add(new(process.Id,image,created,verified,kind));
   }catch(System.ComponentModel.Win32Exception){found.Add(new(process.Id,"路径无法读取",0,false,name));}
   catch(InvalidOperationException){/* Process exited while enumerating. */}
  }
  return found;
 }
 public static void CheckPort(int port){
  if(IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners().Any(e=>e.Port==port))throw new InvalidOperationException($"端口 {port} 已被占用。请先停止占用程序或在系统设置修改端口；不会强杀未核验的程序。");
 }
 public static void RequireNoOtherProcesses(){var others=Discover();if(others.Count>0)throw new InvalidOperationException("检测到其他JEV进程，请先退出旧版本，再启动本服务。\n"+string.Join("\n",others.Select(p=>$"PID {p.Pid} · {p.Image}")));}
 public static async Task ForceExactAsync(HostProcess target){
  if(!target.Verified)throw new InvalidOperationException("无法核验进程归属，拒绝强制结束。");
  Process process;try{process=Process.GetProcessById(target.Pid);}catch(ArgumentException){return;}
  using(process){
   // Open/cache the process handle before checking identity; Kill uses that handle, not a name-wide kill.
   _=process.SafeHandle;
   if(process.HasExited)return;
   var actual=new HostProcess(process.Id,process.MainModule?.FileName??"",process.StartTime.ToUniversalTime().Ticks,true,target.Kind);
   if(!SameIdentity(target,actual)||!IsProgramLayout(actual.Image,actual.Kind,File.Exists))throw new InvalidOperationException("进程身份已变化，未结束进程，请重新检查。");
   process.Kill(false);using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(15));await process.WaitForExitAsync(timeout.Token);
  }
 }

}
