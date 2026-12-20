using System.Diagnostics;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Security.Cryptography;

namespace Jev.Bootstrap;

public sealed class BootstrapApplication(InstallLayout layout,HttpClient http,IProgressSink progress,Uri manifestUri,Action<string,BootstrapOptions>? launch=null,TimeSpan? healthTimeout=null,Uri? updateServer=null,Func<string,bool>? confirmConfiguration=null)
{
 public async Task RunAsync(BootstrapOptions options,CancellationToken token=default)
 {
  Directory.CreateDirectory(layout.Root);var state=BootstrapState.Load(layout.StateFile);OnlineManifest? manifest=null;var startOwnedDesktop=false;
  var prepared=layout.Modern?PreparedInstallation.Load(layout):null;
  if(prepared?.Scope=="candidate"&&options.UpdateRequested)
   throw new InvalidOperationException("本地联调候选不连接稳定渠道，请使用新候选目录验收。");
  if(state==null&&prepared!=null){
   var firstRun=Stopwatch.StartNew();
   progress.Report("正在检查本地安装…",12);
   var controllerPath=layout.Controller(prepared.ReleaseId);PreparedInstallation.RequireLocal(controllerPath);
   DesktopLifecycle.RequireSame(true,layout.ReleasePayload(prepared.ReleaseId));
   var controller=new ManagedController(layout,controllerPath);
   progress.Report("正在校验程序文件…",35);
   var verified=controller.Call(new JsonObject{{"action","verify"},{"release_id",prepared.ReleaseId},{"with_status",true},{"profile","production"}},180);
   if(!verified.GetProperty("verified").GetBoolean()||verified.GetProperty("release_id").GetString()!=prepared.ReleaseId)
    throw new InvalidOperationException("安装文件校验未通过。");
   var verifyMs=firstRun.ElapsedMilliseconds;
   progress.Report("正在核对数据目录…",80);
   // Older prepared payloads ignore with_status. Never skip the profile check.
   var profile=verified.TryGetProperty("installation",out var status)?ManagedController.ReadProfile(status):controller.ProfileFromStatus("production");
   if(profile.ReleaseId!=prepared.ReleaseId||!string.Equals(profile.DataRoot,layout.DataRoot(profile.Name),StringComparison.OrdinalIgnoreCase))
    throw new InvalidOperationException("本地程序与数据目录绑定不一致，未启动服务。");
   progress.Report("正在生成本机配置…",92);
   controller.WriteLauncherConfig(profile);
   try{File.WriteAllText(Path.Combine(layout.Store,"first-start-timing.json"),new JsonObject{{"verify_and_status_ms",verifyMs},{"total_before_launch_ms",firstRun.ElapsedMilliseconds},{"combined",verified.TryGetProperty("installation",out _)}}.ToJsonString());}
   catch(Exception e) when(e is IOException or UnauthorizedAccessException){} // Optional diagnostics must not block launch.
   state=new BootstrapState(profile.ReleaseId,profile.PreviousReleaseId,profile.Name,layout.ConfigFile,options.UpdateServer,2);
   state.Save(layout.StateFile);
   if(!options.UpdateRequested){LaunchGui(state.CurrentReleaseId,options with {StartService=options.StartService||prepared.Scope=="public"});return;}
  }
  // Normal installed startup never queries the release channel. A moved prepared
  // folder regenerates its path-bound launcher config from its local profile.
  if(state!=null&&prepared!=null&&(!File.Exists(layout.ConfigFile)||!string.Equals(state.ConfigFile,layout.ConfigFile,StringComparison.OrdinalIgnoreCase))){
   var controllerPath=layout.Controller(state.CurrentReleaseId);PreparedInstallation.RequireLocal(controllerPath);
   var controller=new ManagedController(layout,controllerPath);var profile=controller.ProfileFromStatus(state.Profile);
   if(profile.ReleaseId!=state.CurrentReleaseId)throw new InvalidOperationException("本地程序与当前版本记录不一致。");
   controller.WriteLauncherConfig(profile);state=state with {ConfigFile=layout.ConfigFile};state.Save(layout.StateFile);
  }
  if(state!=null&&!options.UpdateRequested){
   if(options.UpdateServerExplicit){state=state with {UpdateServer=options.UpdateServer};state.Save(layout.StateFile);}
   LaunchGui(state.CurrentReleaseId,options);return;
  }

  try{progress.Report("正在检查稳定渠道…",2);manifest=OnlineManifest.Parse(await HttpRedirects.GetStringAsync(http,manifestUri,token),updateServer);}
  catch(Exception error) when(state!=null){throw new InvalidOperationException("无法检查更新；当前安装未改动，可正常重新启动。",error);}
  if(manifest==null)throw new InvalidOperationException("无法读取在线发布清单，且本机尚无可启动版本。");
  if(state!=null&&options.UpdateServerExplicit&&!string.Equals(state.UpdateServer,options.UpdateServer,StringComparison.OrdinalIgnoreCase)){state=state with {UpdateServer=options.UpdateServer};state.Save(layout.StateFile);}
  if(Version.Parse(manifest.MinimumBootstrapVersion)>Version.Parse(DesktopLifecycle.MinimumBootstrapVersion))throw new InvalidOperationException("在线版本需要更新的JEV引导程序。");
  if(manifest.LayoutVersion!=2)throw new InvalidOperationException("稳定渠道尚未提供新版安装布局，请使用配套发布版本；当前安装未改动。");
  if(state!=null&&IsRunning(state))throw new InvalidOperationException("服务仍在运行或状态未确认，未更新。请在控制台停止服务后重试。");
  if(state==null||state.CurrentReleaseId!=manifest.ReleaseId||!layout.Modern)
  {
   var previous=state?.CurrentReleaseId;ManagedProfile? selected=null;var originalLayout=layout;var originalConfig=File.Exists(layout.ConfigFile)?File.ReadAllBytes(layout.ConfigFile):null;var migrated=false;var committed=false;string? migrationRuntime=null;
   try
   {
    var bundle=await AcquireBundle(manifest,token,state==null);var sourceOwnsRuntime=DesktopLifecycle.OwnsRuntime(bundle);var controllerPath=Path.Combine(bundle,"Runtime","jev-runtime.exe");var controller=new ManagedController(layout,controllerPath);
    if(state!=null&&!layout.Modern){
     var old=PrepareProfile(controller,state.Profile);
     controller.Call(new JsonObject{{"action","migrate-installation"},{"profile",state.Profile},{"revision",old.Revision}},600);
     layout=layout.ModernLayout();migrated=true;migrationRuntime=controllerPath;controller=new ManagedController(layout,controllerPath);
    }
    progress.Report("正在登记不可变程序版本…",82);
    try{controller.Call(new JsonObject{{"action","register"},{"bundle",bundle},{"release_id",manifest.ReleaseId},{"label","JEV "+manifest.Version}},600);}catch(InvalidOperationException ex)when(ex.Message.Contains("已存在")){controller.Call(new JsonObject{{"action","verify"},{"release_id",manifest.ReleaseId}},600);}
    DesktopLifecycle.RequireSame(sourceOwnsRuntime,layout.ReleasePayload(manifest.ReleaseId));
    controller=new ManagedController(layout,layout.Controller(manifest.ReleaseId));
    if(state==null)
    {
     if(Directory.Exists(Path.Combine(layout.Store,"profiles",manifest.Profile)))
     {
      selected=PrepareProfile(controller,manifest.Profile);
      if(selected.ReleaseId!=manifest.ReleaseId){var result=controller.Call(new JsonObject{{"action","select"},{"profile",manifest.Profile},{"release_id",manifest.ReleaseId},{"revision",selected.Revision}},600);selected=ManagedProfile.Parse(result.GetProperty("profile")) with {DataRoot=layout.DataRoot(manifest.Profile)};}
     }
     else
     {
      var profileResult=controller.Call(new JsonObject{{"action","create-profile"},{"profile",manifest.Profile},{"release_id",manifest.ReleaseId},{"port",manifest.Port},{"test_only",false},{"adopt_adjacent_databases",true}},120);
      selected=ManagedProfile.Parse(profileResult) with {DataRoot=layout.DataRoot(manifest.Profile)};
     }
    }
    else
    {
     var current=PrepareProfile(controller,state.Profile);
     var result=controller.Call(new JsonObject{{"action","select"},{"profile",state.Profile},{"release_id",manifest.ReleaseId},{"revision",current.Revision}},600);
     selected=ManagedProfile.Parse(result.GetProperty("profile")) with {DataRoot=layout.DataRoot(state.Profile)};
    }
    controller.WriteLauncherConfig(selected);progress.Report("正在启动并执行健康检查…",90);
    if(DesktopLifecycle.OwnsRuntime(layout.ReleasePayload(selected.ReleaseId))){
     // Probe and final GUI must each create their own Runtime. Never transfer an
     // existing process between owners or leave a detached installer service.
     using(var probe=DesktopProbe.Open(layout.Controller(selected.ReleaseId),selected.DataRoot)){
      var running=probe.Call("start");
      if(running.GetProperty("status").GetString()!="running")throw new InvalidOperationException("安装探测服务未就绪。");
      await WaitHealthy(selected.Host,selected.Port,token);probe.StopAndClose();
     }
     startOwnedDesktop=true;
    }else{
     controller.Call(new JsonObject{{"action","start"},{"profile",selected.Name},{"revision",selected.Revision}},180);
     await WaitHealthy(selected.Host,selected.Port,token);
    }
    var healthy=controller.ProfileFromStatus(selected.Name);controller.WriteLauncherConfig(healthy);
    new BootstrapState(healthy.ReleaseId,healthy.PreviousReleaseId,healthy.Name,layout.ConfigFile,options.UpdateServer,layout.Modern?2:1).Save(layout.StateFile);committed=true;
    var keep=new JsonArray((JsonNode?)JsonValue.Create(healthy.ReleaseId));if(healthy.PreviousReleaseId!=null)keep.Add((JsonNode?)JsonValue.Create(healthy.PreviousReleaseId));
    // Cleanup is after commit and may be retried; it must never roll back healthy data.
    try{controller.Call(new JsonObject{{"action","prune"},{"keep",keep}},300);if(layout.Modern)controller.Call(new JsonObject{{"action","finalize-installation"}},300);}
    catch(Exception cleanup){progress.Report("更新已完成；旧程序清理待重试："+cleanup.Message,98);}
    progress.Report("JEV 已就绪，正在打开主界面…",100);CleanupStaging();
   }
   catch(Exception failure)
   {
    if(failure is DesktopProbeCleanupException)throw;
    try{if(!committed){
     if(migrated){
      // The legacy data/program were never changed. Keep failed new data as recovery evidence.
      var recovery=new ManagedController(layout,migrationRuntime!);var p=recovery.ProfileFromStatus(state!.Profile);
      if(recovery.Status(p.Name).GetProperty("status").GetString()!="stopped")recovery.Call(new JsonObject{{"action","stop"},{"profile",p.Name},{"revision",p.Revision}},90);
      recovery.Call(new JsonObject{{"action","abandon-installation"}},300);
      layout=originalLayout;if(originalConfig!=null)File.WriteAllBytes(layout.ConfigFile,originalConfig);
     }else if(previous!=null&&selected!=null)TryRollback(previous,selected.Name,options.UpdateServer);else if(selected!=null)TryStopFailed(selected);
    }}catch(Exception recovery){throw new InvalidOperationException("安装未完成，自动恢复也未完成；未宣称回退成功，请保留现场核对。",new AggregateException(failure,recovery));}
    throw;
   }
  }
  state=BootstrapState.Load(layout.StateFile)??throw new InvalidOperationException("安装状态未写入。");LaunchGui(state.CurrentReleaseId,options with {StartService=options.StartService||startOwnedDesktop});
 }
 private bool IsRunning(BootstrapState state)
 {
  try{var result=new ManagedController(layout,layout.Controller(state.CurrentReleaseId)).Status(state.Profile);return !CanPrepareStopped(result);}catch{return true;}
 }
 public static bool CanPrepareStopped(JsonElement status)=>status.GetProperty("status").GetString()=="stopped"||(status.GetProperty("status").GetString()=="drifted"&&status.GetProperty("pid").ValueKind==JsonValueKind.Null&&(!status.TryGetProperty("stopped_confirmed",out var stopped)||stopped.GetBoolean()));
 private ManagedProfile PrepareProfile(ManagedController controller,string profile){
  var status=controller.Status(profile);
  if(status.GetProperty("status").GetString()=="drifted"){
   var path=Path.Combine(layout.DataRoot(profile),"jev.env");
   var expectedConfigHash=Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))).ToLowerInvariant();
   if(!CanPrepareStopped(status)||confirmConfiguration?.Invoke("当前安装的配置文件已被修改：\n"+Path.Combine(layout.DataRoot(profile),"jev.env")+"\n\n是否按当前文件重新核对并接纳配置？仅在服务已停止且配置安全校验通过后继续更新；数据库和凭据不会被重置。\n若无法确认修改来源，请取消并先检查该文件。")!=true)throw new InvalidOperationException("配置尚未核对接纳，未切换版本或启动服务。");
   var p=ManagedProfile.Parse(status.GetProperty("profile"));
   controller.Call(new JsonObject{{"action","acknowledge-config"},{"profile",profile},{"revision",p.Revision},{"expected_config_hash",expectedConfigHash}},300);
  }
  return controller.ProfileFromStatus(profile);
 }
 private async Task<string> AcquireBundle(OnlineManifest manifest,CancellationToken token,bool initialInstall)
 {
  var assembly=Path.Combine(layout.Staging,manifest.ReleaseId+"-"+Guid.NewGuid().ToString("N"));Directory.CreateDirectory(assembly);var written=new HashSet<string>(StringComparer.OrdinalIgnoreCase);var downloader=new AssetDownloader(http);
  var assets=manifest.AssetsForInstall(initialInstall);long total=assets.Sum(a=>a.Bytes),doneBase=0;
  foreach(var asset in assets)
  {
   progress.Report("正在下载 "+(asset.Component??"完整程序")+"…",5+(int)(doneBase*65/total));
   var report=new Progress<(long Done,long Total)>(p=>progress.Report("正在下载 "+(asset.Component??"完整程序")+"…",5+(int)((doneBase+p.Done)*65/total)));
   var archive=await downloader.DownloadAsync(asset,layout.Downloads,report,token);SafeArchive.Extract(archive,assembly,written);doneBase+=asset.Bytes;
  }
  var legacy=Path.Combine(assembly,"jev-workspace");
  var unified=Path.Combine(legacy,"app",manifest.ReleaseId,"payload");
  // Component transport remains compatible with historical downloaders. Full
  // archives can instead be the same user-install tree as the offline ZIP.
  var bundle=Directory.Exists(unified)?unified:legacy;
  if(!File.Exists(Path.Combine(bundle,"Runtime","jev-runtime.exe"))||!File.Exists(Path.Combine(bundle,"Jev.Launcher.exe"))||!File.Exists(Path.Combine(bundle,"frontend","index.html"))||!File.Exists(Path.Combine(bundle,"SHA256SUMS.json")))throw new InvalidOperationException("下载组件未组成完整JEV发布包。");
  return bundle;
 }
 private async Task WaitHealthy(string host,int port,CancellationToken token)
 {
  host=host=="0.0.0.0"?"127.0.0.1":host=="::"?"::1":host;var url=new UriBuilder("http",host,port,"/v1/workspace/status").Uri;var deadline=DateTime.UtcNow.Add(healthTimeout??TimeSpan.FromSeconds(45));
  while(DateTime.UtcNow<deadline){try{using var response=await http.GetAsync(url,token);if(response.IsSuccessStatusCode){using var json=JsonDocument.Parse(await response.Content.ReadAsStringAsync(token));if(json.RootElement.TryGetProperty("product",out var product)&&product.GetString()=="JEV工作台"&&json.RootElement.TryGetProperty("ready",out var ready)&&ready.GetBoolean())return;}}catch(HttpRequestException){}await Task.Delay(500,token);}throw new InvalidOperationException("新版本服务未通过HTTP健康检查。");
 }
 private void TryRollback(string previous,string profile,string? updateServer)
 {
  try
  {
   var controller=new ManagedController(layout,layout.Controller(previous));var current=controller.ProfileFromStatus(profile);
   if(!DesktopProbe.Stopped(controller.Status(profile)))controller.Call(new JsonObject{{"action","stop"},{"profile",profile},{"revision",current.Revision}},90);
   if(!DesktopProbe.Stopped(controller.Status(profile)))throw new InvalidOperationException("未确认失败版本停止，未执行回退。");
   current=controller.ProfileFromStatus(profile);var rolled=controller.Call(new JsonObject{{"action","rollback"},{"profile",profile},{"revision",current.Revision}},300);var selected=ManagedProfile.Parse(rolled.GetProperty("profile")) with {DataRoot=layout.DataRoot(profile)};
   controller=new ManagedController(layout,layout.Controller(selected.ReleaseId));controller.WriteLauncherConfig(selected);
   var owned=DesktopLifecycle.OwnsRuntime(layout.ReleasePayload(selected.ReleaseId));
   if(!owned)controller.Call(new JsonObject{{"action","start"},{"profile",profile},{"revision",selected.Revision}},180);
   new BootstrapState(selected.ReleaseId,selected.PreviousReleaseId,profile,layout.ConfigFile,updateServer,layout.Modern?2:1).Save(layout.StateFile);
   LaunchGui(selected.ReleaseId,new BootstrapOptions(false,layout.ConfigFile,StartService:owned));
  }catch(Exception error){throw new InvalidOperationException("自动回退未完成。",error);}
 }
 private void TryStopFailed(ManagedProfile selected)
 {
  try{var controller=new ManagedController(layout,layout.Controller(selected.ReleaseId));var current=controller.ProfileFromStatus(selected.Name);if(!DesktopProbe.Stopped(controller.Status(selected.Name)))controller.Call(new JsonObject{{"action","stop"},{"profile",selected.Name},{"revision",current.Revision}},90);if(!DesktopProbe.Stopped(controller.Status(selected.Name)))throw new InvalidOperationException("失败安装未确认停止。");}catch(Exception error){throw new InvalidOperationException("失败安装停服核对未完成。",error);}
 }
 private void LaunchGui(string releaseId,BootstrapOptions options)
 {
  if(launch!=null){launch(releaseId,options);return;}
  var gui=layout.Gui(releaseId);if(!File.Exists(gui))throw new InvalidOperationException("已安装JEV主界面缺失。");var info=new ProcessStartInfo(gui){UseShellExecute=false,WorkingDirectory=Path.GetDirectoryName(gui)!};if(options.Startup)info.ArgumentList.Add("--startup");else if(options.StartService)info.ArgumentList.Add("--start-service");info.ArgumentList.Add("--config");info.ArgumentList.Add(layout.ConfigFile);Process.Start(info);
 }
 private void CleanupStaging(){foreach(var path in new[]{layout.Staging,layout.Downloads})try{if(Directory.Exists(path)&&Path.GetFullPath(path).StartsWith(Path.GetFullPath(layout.Root)+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)&&!Directory.EnumerateFileSystemEntries(path,"*",SearchOption.AllDirectories).Any(p=>(File.GetAttributes(p)&FileAttributes.ReparsePoint)!=0)&&(File.GetAttributes(path)&FileAttributes.ReparsePoint)==0)Directory.Delete(path,true);}catch{}}
}
