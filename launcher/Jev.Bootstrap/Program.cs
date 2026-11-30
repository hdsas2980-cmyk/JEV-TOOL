using System.Diagnostics;
using System.Runtime.InteropServices;

namespace Jev.Bootstrap;

public static class Program
{
 private static readonly Uri StableManifest=new("https://github.com/hdsas2980-cmyk/JEV-TOOL/releases/latest/download/jev-release-manifest.json");
 [STAThread]
 public static async Task<int> Main(string[] args)
 {
  try
  {
   var options=BootstrapOptions.Parse(args);var current=Environment.ProcessPath??throw new InvalidOperationException("无法确定JEV引导程序路径。");var layout=InstallLayout.ForExecutable(current).WithConfig(options.ConfigFile);
   if(!layout.IsStableExecutable(current)){InstallStableEntry(current,layout.BootstrapExecutable,args);return 0;}
   if(options.WaitForPid is int parentPid){
    try{
     using var parent=Process.GetProcessById(parentPid);
     var installed=BootstrapState.Load(layout.StateFile)??throw new InvalidOperationException("缺少安装身份，未等待其他进程。");
     if(!string.Equals(parent.MainModule?.FileName,layout.Gui(installed.CurrentReleaseId),StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("更新请求不属于当前JEV主程序。");
     using var deadline=new CancellationTokenSource(TimeSpan.FromSeconds(120));await parent.WaitForExitAsync(deadline.Token);
    }catch(ArgumentException){ /* The requesting GUI already exited. */ }
   }
   using var installationLock=new FileStream(Path.Combine(layout.Root,".bootstrap.lock"),FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None);
   var saved=BootstrapState.Load(layout.StateFile);var effectiveServer=options.UpdateServerExplicit?options.UpdateServer:saved?.UpdateServer;options=options with {UpdateServer=effectiveServer};var server=effectiveServer==null?null:UpdateSource.Normalize(effectiveServer);var manifest=server==null?StableManifest:UpdateSource.Manifest(server);
    using IProgressSink progress=saved!=null&&!options.UpdateRequested?new SilentProgress():new BootstrapProgress();using var http=BootstrapHttp.CreateClient();await new BootstrapApplication(layout,http,progress,manifest,updateServer:server,confirmConfiguration:text=>MessageBoxW(IntPtr.Zero,text,"JEV · 核对配置",0x134)==6).RunAsync(options);return 0;
  }
  catch(Exception error){MessageBoxW(IntPtr.Zero,error.Message,"JEV 启动失败",0x10);return 1;}
 }
 private static void InstallStableEntry(string source,string target,string[] args)
 {
  Directory.CreateDirectory(Path.GetDirectoryName(target)!);var temp=target+".new";File.Copy(source,temp,true);File.Move(temp,target,true);
  var info=new ProcessStartInfo(target){UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=Path.GetDirectoryName(target)!};foreach(var arg in args)info.ArgumentList.Add(arg);Process.Start(info);
 }
 [DllImport("user32.dll",CharSet=CharSet.Unicode)]private static extern int MessageBoxW(IntPtr owner,string text,string caption,uint type);
}
