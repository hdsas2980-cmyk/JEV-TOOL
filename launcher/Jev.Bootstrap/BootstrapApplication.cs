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
  Directory.CreateDirectory(layout.Root);var state=BootstrapState.Load(layout.StateFile);OnlineManifest? manifest=null;
  try{progress.Report("正在检查稳定渠道…",2);manifest=OnlineManifest.Parse(await HttpRedirects.GetStringAsync(http,manifestUri,token),updateServer);}
  catch when(state!=null){LaunchGui(state.CurrentReleaseId,options);return;}
  if(manifest==null)throw new InvalidOperationException("无法读取在线发布清单，且本机尚无可启动版本。");
  if(state!=null&&options.UpdateServerExplicit&&!string.Equals(state.UpdateServer,options.UpdateServer,StringComparison.OrdinalIgnoreCase)){state=state with {UpdateServer=options.UpdateServer};state.Save(layout.StateFile);}
  if(Version.Parse(manifest.MinimumBootstrapVersion)>Version.Parse("0.1.0"))throw new InvalidOperationException("在线版本需要更新的JEV引导程序。");
  if(state!=null&&IsRunning(state)){LaunchGui(state.CurrentReleaseId,options);return;}
  if(state==null||state.CurrentReleaseId!=manifest.ReleaseId)
  {
   var previous=state?.CurrentReleaseId;ManagedProfile? selected=null;
   try
   {
    var bundle=await AcquireBundle(manifest,token);var controllerPath=Path.Combine(bundle,"Runtime","jev-runtime.exe");var controller=new ManagedController(layout,controllerPath);
    progress.Report("正在登记不可变程序版本…",82);
    try{controller.Call(new JsonObject{{"action","register"},{"bundle",bundle},{"release_id",manifest.ReleaseId},{"label","JEV "+manifest.Version}},600);}catch(InvalidOperationException ex)when(ex.Message.Contains("已存在")){controller.Call(new JsonObject{{"action","verify"},{"release_id",manifest.ReleaseId}},600);}
    controller=new ManagedController(layout,layout.Controller(manifest.ReleaseId));
    if(state==null)
    {
     if(Directory.Exists(Path.Combine(layout.Store,"profiles",manifest.Profile)))
     {
      selected=PrepareProfile(controller,manifest.Profile);
      if(selected.ReleaseId!=manifest.ReleaseId){var result=controller.Call(new JsonObject{{"action","select"},{"profile",manifest.Profile},{"release_id",manifest.ReleaseId},{"revision",selected.Revision}},600);selected=ManagedProfile.Parse(result.GetProperty("profile")) with {DataRoot=Path.Combine(layout.Store,"profiles",manifest.Profile,"data")};}
     }
     else
     {
      var profileResult=controller.Call(new JsonObject{{"action","create-profile"},{"profile",manifest.Profile},{"release_id",manifest.ReleaseId},{"port",manifest.Port},{"test_only",false},{"adopt_adjacent_databases",true}},120);
      selected=ManagedProfile.Parse(profileResult) with {DataRoot=Path.Combine(layout.Store,"profiles",manifest.Profile,"data")};
     }
    }
    else
    {
     var current=PrepareProfile(controller,state.Profile);
     var result=controller.Call(new JsonObject{{"action","select"},{"profile",state.Profile},{"release_id",manifest.ReleaseId},{"revision",current.Revision}},600);
     selected=ManagedProfile.Parse(result.GetProperty("profile")) with {DataRoot=Path.Combine(layout.Store,"profiles",state.Profile,"data")};
    }
    controller.WriteLauncherConfig(selected);progress.Report("正在启动并执行健康检查…",90);
    controller.Call(new JsonObject{{"action","start"},{"profile",selected.Name},{"revision",selected.Revision}},180);
    await WaitHealthy(selected.Port,token);
    var healthy=controller.ProfileFromStatus(selected.Name);controller.WriteLauncherConfig(healthy);
    new BootstrapState(healthy.ReleaseId,healthy.PreviousReleaseId,healthy.Name,layout.ConfigFile,options.UpdateServer).Save(layout.StateFile);
    var keep=new JsonArray((JsonNode?)JsonValue.Create(healthy.ReleaseId));if(healthy.PreviousReleaseId!=null)keep.Add((JsonNode?)JsonValue.Create(healthy.PreviousReleaseId));
    controller.Call(new JsonObject{{"action","prune"},{"keep",keep}},300);
    progress.Report("JEV 已就绪，正在打开主界面…",100);CleanupStaging();
   }
   catch
   {
    if(previous!=null&&selected!=null)TryRollback(previous,selected.Name,options.UpdateServer);else if(selected!=null)TryStopFailed(selected);
    throw;
   }
  }
  state=BootstrapState.Load(layout.StateFile)??throw new InvalidOperationException("安装状态未写入。");LaunchGui(state.CurrentReleaseId,options);
 }
 private bool IsRunning(BootstrapState state)
 {
  try{var result=new ManagedController(layout,layout.Controller(state.CurrentReleaseId)).Status(state.Profile);return !CanPrepareStopped(result);}catch{return true;}
 }
 public static bool CanPrepareStopped(JsonElement status)=>status.GetProperty("status").GetString()=="stopped"||(status.GetProperty("status").GetString()=="drifted"&&status.GetProperty("pid").ValueKind==JsonValueKind.Null);
 private ManagedProfile PrepareProfile(ManagedController controller,string profile){
  var status=controller.Status(profile);
  if(status.GetProperty("status").GetString()=="drifted"){
   var path=Path.Combine(layout.Store,"profiles",profile,"data","jev.env");
   var expectedConfigHash=Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))).ToLowerInvariant();
   if(!CanPrepareStopped(status)||confirmConfiguration?.Invoke("当前安装的配置文件已被修改：\n"+Path.Combine(layout.Store,"profiles",profile,"data","jev.env")+"\n\n是否按当前文件重新核对并接纳配置？仅在服务已停止且配置安全校验通过后继续更新；数据库和凭据不会被重置。\n若无法确认修改来源，请取消并先检查该文件。")!=true)throw new InvalidOperationException("配置尚未核对接纳，未切换版本或启动服务。");
   var p=ManagedProfile.Parse(status.GetProperty("profile"));
   controller.Call(new JsonObject{{"action","acknowledge-config"},{"profile",profile},{"revision",p.Revision},{"expected_config_hash",expectedConfigHash}},300);
  }
  return controller.ProfileFromStatus(profile);
 }
 private async Task<string> AcquireBundle(OnlineManifest manifest,CancellationToken token)
 {
  var assembly=Path.Combine(layout.Staging,manifest.ReleaseId+"-"+Guid.NewGuid().ToString("N"));Directory.CreateDirectory(assembly);var written=new HashSet<string>(StringComparer.OrdinalIgnoreCase);var downloader=new AssetDownloader(http);
  var assets=manifest.Components.Count>0?manifest.Components:[manifest.FullPackage];long total=assets.Sum(a=>a.Bytes),doneBase=0;
  foreach(var asset in assets)
  {
   progress.Report("正在下载 "+(asset.Component??"完整程序")+"…",5+(int)(doneBase*65/total));
   var report=new Progress<(long Done,long Total)>(p=>progress.Report("正在下载 "+(asset.Component??"完整程序")+"…",5+(int)((doneBase+p.Done)*65/total)));
   var archive=await downloader.DownloadAsync(asset,layout.Downloads,report,token);SafeArchive.Extract(archive,assembly,written);doneBase+=asset.Bytes;
  }
  var bundle=Path.Combine(assembly,"jev-workspace");
  if(!File.Exists(Path.Combine(bundle,"Runtime","jev-runtime.exe"))||!File.Exists(Path.Combine(bundle,"Jev.Launcher.exe"))||!File.Exists(Path.Combine(bundle,"frontend","index.html"))||!File.Exists(Path.Combine(bundle,"SHA256SUMS.json")))throw new InvalidOperationException("下载组件未组成完整JEV发布包。");
  return bundle;
 }
 private async Task WaitHealthy(int port,CancellationToken token)
 {
  var url=new Uri($"http://127.0.0.1:{port}/v1/workspace/status");var deadline=DateTime.UtcNow.Add(healthTimeout??TimeSpan.FromSeconds(45));
  while(DateTime.UtcNow<deadline){try{using var response=await http.GetAsync(url,token);if(response.IsSuccessStatusCode){using var json=JsonDocument.Parse(await response.Content.ReadAsStringAsync(token));if(json.RootElement.TryGetProperty("product",out var product)&&product.GetString()=="JEV工作台"&&json.RootElement.TryGetProperty("ready",out var ready)&&ready.GetBoolean())return;}}catch(HttpRequestException){}await Task.Delay(500,token);}throw new InvalidOperationException("新版本服务未通过HTTP健康检查。");
 }
 private void TryRollback(string previous,string profile,string? updateServer)
 {
  try
  {
   var controller=new ManagedController(layout,layout.Controller(previous));var current=controller.ProfileFromStatus(profile);
   try{if(controller.Status(profile).GetProperty("status").GetString()!="stopped")controller.Call(new JsonObject{{"action","stop"},{"profile",profile},{"revision",current.Revision}},90);}catch{}
   current=controller.ProfileFromStatus(profile);var rolled=controller.Call(new JsonObject{{"action","rollback"},{"profile",profile},{"revision",current.Revision}},300);var selected=ManagedProfile.Parse(rolled.GetProperty("profile")) with {DataRoot=Path.Combine(layout.Store,"profiles",profile,"data")};
   controller=new ManagedController(layout,layout.Controller(selected.ReleaseId));controller.WriteLauncherConfig(selected);controller.Call(new JsonObject{{"action","start"},{"profile",profile},{"revision",selected.Revision}},180);new BootstrapState(selected.ReleaseId,selected.PreviousReleaseId,profile,layout.ConfigFile,updateServer).Save(layout.StateFile);
  }catch{}
 }
 private void TryStopFailed(ManagedProfile selected)
 {
  try{var controller=new ManagedController(layout,layout.Controller(selected.ReleaseId));var current=controller.ProfileFromStatus(selected.Name);if(controller.Status(selected.Name).GetProperty("status").GetString()!="stopped")controller.Call(new JsonObject{{"action","stop"},{"profile",selected.Name},{"revision",current.Revision}},90);}catch{}
 }
 private void LaunchGui(string releaseId,BootstrapOptions options)
 {
  if(launch!=null){launch(releaseId,options);return;}
  var gui=layout.Gui(releaseId);if(!File.Exists(gui))throw new InvalidOperationException("已安装JEV主界面缺失。");var info=new ProcessStartInfo(gui){UseShellExecute=false,WorkingDirectory=Path.GetDirectoryName(gui)!};if(options.Startup)info.ArgumentList.Add("--startup");info.ArgumentList.Add("--config");info.ArgumentList.Add(layout.ConfigFile);Process.Start(info);
 }
 private void CleanupStaging(){try{if(Directory.Exists(layout.Staging))Directory.Delete(layout.Staging,true);}catch{}}
}
