using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
namespace Jev.Launcher;
public sealed record LauncherSettings(string Store,string Controller,string ControllerSha256,string ControllerManifest,string ManifestSha256, InstalledInstance? Instance=null, string? PackageRoot=null, string? UserLauncher=null)
{
 public static string RuntimeController(string root)=>Path.Combine(Path.GetFullPath(root),"Runtime","jev-runtime.exe");
 public static LauncherSettings Local(string root){
  root=Path.GetFullPath(root);var exe=RuntimeController(root);
  if(!File.Exists(exe)||!File.Exists(Path.Combine(root,"jev.env")))throw new InvalidOperationException("请从完整安装目录启动 JEV。");
  var i=new InstalledInstance("installed","本机安装",new string('0',64),root,"127.0.0.1",8766,false);
  return new LauncherSettings("",exe,"","","",i,root);
 }
 public static LauncherSettings Load(string file){
  using var json=JsonDocument.Parse(File.ReadAllText(file,Encoding.UTF8));var value=json.RootElement;
  if(value.GetProperty("format").GetString()!="jev-service-console-v1")throw new InvalidOperationException("这不是单实例安装绑定；请由发布维护流程生成，不再支持候选管理配置。");
  var i=value.GetProperty("installed_instance");
  var instance=new InstalledInstance(i.GetProperty("profile").GetString()!,i.GetProperty("release_id").GetString()!,i.GetProperty("content_hash").GetString()!,Path.GetFullPath(i.GetProperty("data_root").GetString()!),i.GetProperty("host").GetString()!,i.GetProperty("port").GetInt32(),i.GetProperty("test_only").GetBoolean());
  var userLauncher=value.TryGetProperty("user_launcher",out var entry)&&!string.IsNullOrWhiteSpace(entry.GetString())?Path.GetFullPath(entry.GetString()!):null;
  var settings=new LauncherSettings(Path.GetFullPath(value.GetProperty("store").GetString()!),Path.GetFullPath(value.GetProperty("controller").GetString()!),value.GetProperty("controller_sha256").GetString()!,Path.GetFullPath(value.GetProperty("controller_manifest").GetString()!),value.GetProperty("controller_manifest_sha256").GetString()!,instance,null,userLauncher);
  settings.ValidateBinding();settings.ValidateController();return settings;
 }
 public void ValidateBinding(){
  if(PackageRoot!=null){if(!SamePath(Controller,RuntimeController(PackageRoot))||!File.Exists(Controller))throw new InvalidOperationException("内部Python运行时缺失。");return;}
  var i=Instance??throw new InvalidOperationException("尚未绑定当前安装；不会搜索或挑选其他版本。");
  if(!System.Text.RegularExpressions.Regex.IsMatch(i.Profile,@"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")||i.Profile.Contains("..")||!System.Text.RegularExpressions.Regex.IsMatch(i.ReleaseId,@"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")||i.ReleaseId.Contains(".."))throw new InvalidOperationException("安装身份格式无效。");
  if((i.Host!="localhost"&&!System.Net.IPAddress.TryParse(i.Host,out _))||i.Port<1024||i.Port>65535||(i.TestOnly&&(i.Host!="127.0.0.1"||i.Port==8766)))throw new InvalidOperationException("本机安装绑定无效。");
  if(!System.Text.RegularExpressions.Regex.IsMatch(i.ContentHash,@"^[0-9a-f]{64}$")||ControllerSha256.Length!=64)throw new InvalidOperationException("安装指纹无效。");
  var modern=Path.GetFileName(Store)==".installation"&&File.Exists(Path.Combine(Store,"installation.json"));
  if(modern){using var marker=JsonDocument.Parse(File.ReadAllText(Path.Combine(Store,"installation.json")));if(marker.RootElement.GetProperty("format").GetString()!="jev-installation-v2")throw new InvalidOperationException("安装布局标识无效。");}
  var root=Path.GetDirectoryName(Store)!;
  if(!SamePath(i.DataRoot,modern?Path.Combine(root,"data"):Path.Combine(Store,"profiles",i.Profile,"data"))||!SamePath(ControllerManifest,modern?Path.Combine(root,"app",i.ReleaseId,"manifest.json"):Path.Combine(Store,"releases",i.ReleaseId,"manifest.json")))throw new InvalidOperationException("安装绑定路径不一致。");
  using var manifest=JsonDocument.Parse(File.ReadAllText(ControllerManifest,Encoding.UTF8));
  if(manifest.RootElement.GetProperty("release_id").GetString()!=i.ReleaseId||manifest.RootElement.GetProperty("content_hash").GetString()!=i.ContentHash)throw new InvalidOperationException("当前程序与安装绑定不一致；不会自动切换。");
 }
 public void ValidateStatus(JsonElement state){
  if(PackageRoot!=null){if(!SamePath(state.GetProperty("data_root").GetString()!,PackageRoot)||!SamePath(state.GetProperty("executable").GetString()!,Controller))throw new InvalidOperationException("服务目录不匹配。");return;}
  var i=Instance??throw new InvalidOperationException("未绑定安装。");var p=state.GetProperty("profile");
  if(p.GetProperty("name").GetString()!=i.Profile||p.GetProperty("release_id").GetString()!=i.ReleaseId||p.GetProperty("content_hash").GetString()!=i.ContentHash||p.GetProperty("test_only").GetBoolean()!=i.TestOnly||!SamePath(state.GetProperty("data_root").GetString()!,i.DataRoot)||!SamePath(state.GetProperty("executable").GetString()!,Controller))throw new InvalidOperationException("当前实例身份已变化，拒绝操作；请通过发布维护流程核对安装，不会改控其他版本或目录。");
  var host=p.GetProperty("host").GetString();var port=p.GetProperty("port").GetInt32();
  if((host!="localhost"&&!System.Net.IPAddress.TryParse(host,out _))||port<1024||port>65535||(i.TestOnly&&(host!="127.0.0.1"||port==8766)))throw new InvalidOperationException("服务地址无效。");
  if(p.GetProperty("revision").GetInt32()<1)throw new InvalidOperationException("安装修订号无效。");
 }
 public Dictionary<string,object?> ServiceRequest(string action,int? revision=null){
  if(action is not ("status" or "start" or "stop"))throw new InvalidOperationException("GUI仅支持当前实例状态、启动和正常停止；不支持版本或配置管理。");
  if(Instance==null)throw new InvalidOperationException("未绑定安装。");
  if(action!="status"&&revision is not >0)throw new InvalidOperationException("操作前必须取得当前修订号。");
  var request=new Dictionary<string,object?>{{"action",action},{"profile",Instance.Profile}};
  if(action!="status")request["revision"]=revision;return request;
 }
 public string LogDirectory(){
  var i=Instance??throw new InvalidOperationException("未绑定安装。");var path=Path.GetFullPath(Path.Combine(i.DataRoot,".logs"));
  if(!Directory.Exists(path))throw new InvalidOperationException("当前安装尚未产生日志目录；没有打开其他目录。");
  for(var d=new DirectoryInfo(path);d!=null;d=d.Parent)if((d.Attributes&FileAttributes.ReparsePoint)!=0)throw new InvalidOperationException("日志目录包含重解析点，拒绝跳转。");return path;
 }
 public string InstallDirectory()=>PackageRoot??Path.GetDirectoryName(Store)??throw new InvalidOperationException("无法确定安装目录。");
 public string DataDirectory()=>Instance?.DataRoot??throw new InvalidOperationException("无法确定数据目录。");
 internal static bool SamePath(string a,string b)=>Path.GetFullPath(a).TrimEnd(Path.DirectorySeparatorChar).Equals(Path.GetFullPath(b).TrimEnd(Path.DirectorySeparatorChar),StringComparison.OrdinalIgnoreCase);
 public void ValidateController(){
  if(PackageRoot!=null){ValidateBinding();return;}
 if(!File.Exists(ControllerManifest)||ManifestSha256.Length!=64)throw new InvalidOperationException("控制器清单缺失。");
 if(!Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(ControllerManifest))).Equals(ManifestSha256,StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("控制器清单漂移，拒绝执行。");
 using var manifest=JsonDocument.Parse(File.ReadAllText(ControllerManifest,Encoding.UTF8));
 var payload=Path.GetFullPath(Path.Combine(Path.GetDirectoryName(ControllerManifest)!,"payload"));
 var controller=Path.GetFullPath(Controller);
 var newRuntime=Path.Combine(payload,"Runtime","jev-runtime.exe");
 var legacyRuntime=Path.Combine(payload,"jev-workspace.exe");
 if(!SamePath(controller,newRuntime)&&!SamePath(controller,legacyRuntime))throw new InvalidOperationException("控制器不属于锁定版本。");
 var expected=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
 foreach(var row in manifest.RootElement.GetProperty("files").EnumerateArray()){
  var relative=row.GetProperty("path").GetString()!;
  if(relative.Contains("..")||relative.Contains(':')||relative.Contains('\\')||relative.StartsWith('/'))throw new InvalidOperationException("控制器清单路径无效。");
  var path=Path.GetFullPath(Path.Combine(payload,relative));
  if(!path.StartsWith(payload+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)||!expected.Add(path))throw new InvalidOperationException("控制器路径越界或重复。");
  var fi=new FileInfo(path);if(!fi.Exists||(fi.Attributes&FileAttributes.ReparsePoint)!=0)throw new InvalidOperationException("控制器文件缺失或是重解析点。");
  for(var parent=fi.Directory;parent!=null;parent=parent.Parent)if((parent.Attributes&FileAttributes.ReparsePoint)!=0)throw new InvalidOperationException("控制器目录含重解析点。");
  using var content=File.OpenRead(path);if(!Convert.ToHexString(SHA256.HashData(content)).Equals(row.GetProperty("sha256").GetString(),StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("控制器运行依赖漂移，拒绝执行。");
 }
 foreach(var entry in Directory.EnumerateFileSystemEntries(payload,"*",SearchOption.AllDirectories)){
  var attrs=File.GetAttributes(entry);if((attrs&FileAttributes.ReparsePoint)!=0)throw new InvalidOperationException("控制器存在重解析点。");
  if((attrs&FileAttributes.Directory)==0&&!expected.Contains(Path.GetFullPath(entry)))throw new InvalidOperationException("控制器出现清单外文件。");
 }

 if(!File.Exists(Controller)||Path.GetFileName(Controller) is not ("jev-runtime.exe" or "jev-workspace.exe"))throw new InvalidOperationException("找不到已登记的Python运行时。");
 for(var path=new FileInfo(Controller).Directory;path!=null;path=path.Parent)if((path.Attributes&FileAttributes.ReparsePoint)!=0)throw new InvalidOperationException("控制器路径包含重解析点。");
 if((File.GetAttributes(Controller)&FileAttributes.ReparsePoint)!=0)throw new InvalidOperationException("控制器不能是符号链接。");
 using var stream=File.OpenRead(Controller);if(!Convert.ToHexString(SHA256.HashData(stream)).Equals(ControllerSha256,StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("控制器文件已漂移，已阻止执行。请重新验收并登记控制器。");}
}
public sealed record InstalledInstance(string Profile,string ReleaseId,string ContentHash,string DataRoot,string Host,int Port,bool TestOnly);
public sealed class LauncherClient
{
 private static readonly System.Collections.Concurrent.ConcurrentDictionary<int,long> Helpers=new();
 public static bool IsControlHelper(int pid,long created)=>Helpers.TryGetValue(pid,out var known)&&known==created;
 private sealed class HelperRegistration : IDisposable {
  private readonly int _pid;
  public HelperRegistration(Process process){_pid=process.Id;Helpers[_pid]=process.StartTime.ToUniversalTime().Ticks;}
  public void Dispose()=>Helpers.TryRemove(_pid,out _);
 }

 public LauncherSettings Settings{get;} public LauncherClient(LauncherSettings settings)=>Settings=settings;
 public async Task<JsonElement> StatusAsync(){var result=await CallAsync(Settings.ServiceRequest("status"));Settings.ValidateStatus(result);return result;}
 public async Task ControlAsync(string action,int revision){await CallAsync(Settings.ServiceRequest(action,revision));}
 private readonly NavigationReadCache<JsonElement> _settingsCache=new(TimeSpan.FromSeconds(30));
 private readonly NavigationReadCache<JsonElement> _dataCache=new(TimeSpan.FromSeconds(15));
 public bool TrySettingsSnapshot(out JsonElement value)=>_settingsCache.TryGet(out value);
 public bool TryDataSnapshot(out JsonElement value)=>_dataCache.TryGet(out value);
 public Task<JsonElement> ReadSettingsAsync(bool force=true)=>_settingsCache.ReadAsync(()=>DesktopAsync("settings"),force);
 public Task<JsonElement> ReadDataStatusAsync(bool force=true)=>_dataCache.ReadAsync(()=>DesktopAsync("data-status"),force);
 private long _navigationRevision;
 public long NavigationRevision=>Interlocked.Read(ref _navigationRevision);
 private void InvalidateNavigation(){Interlocked.Increment(ref _navigationRevision);_settingsCache.Invalidate();_dataCache.Invalidate();}
 public Task<JsonElement> SaveSettingsAsync(string revision,Dictionary<string,string> values)=>DesktopAsync("save-settings",new{expected_revision=revision,values});
 public Task<JsonElement> AcceptSettingsAsync(string revision)=>DesktopAsync("accept-settings",new{expected_revision=revision});
 public Task<JsonElement> DataAsync(string action,object? payload=null)=>action=="data-status"?ReadDataStatusAsync():DesktopAsync(action,payload);
 public Task<JsonElement> RevealSecretAsync(string key,string revision)=>DesktopAsync("reveal-secret",new{key,expected_revision=revision});
 private async Task<JsonElement> DesktopAsync(string action,object? payload=null){
  var changesState=action is not ("settings" or "data-status" or "reveal-secret");
  if(changesState)InvalidateNavigation();
  try{return await RunDesktopAsync(action,payload);}finally{if(changesState)InvalidateNavigation();}
 }
 private async Task<JsonElement> RunDesktopAsync(string action,object? payload=null){
  var root=Settings.PackageRoot??Settings.Instance?.DataRoot??throw new InvalidOperationException("未绑定当前安装数据目录。");
  if(Settings.PackageRoot==null)await Task.Run(()=>{Settings.ValidateBinding();Settings.ValidateController();});
  if(!Directory.Exists(root))throw new InvalidOperationException("当前安装数据目录不存在。");
  var info=new ProcessStartInfo(Settings.Controller){UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true,RedirectStandardInput=payload!=null,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8,WorkingDirectory=root};
  info.ArgumentList.Add("--root");info.ArgumentList.Add(root);info.ArgumentList.Add("--desktop-control");info.ArgumentList.Add(action);
  foreach(var key in new List<string>(info.Environment.Keys))if(key.StartsWith("JEV_",StringComparison.OrdinalIgnoreCase)||key.StartsWith("NX_",StringComparison.OrdinalIgnoreCase)||key.StartsWith("DINGTALK_",StringComparison.OrdinalIgnoreCase)||key.StartsWith("PYTHON",StringComparison.OrdinalIgnoreCase))info.Environment.Remove(key);
  using var process=Process.Start(info)??throw new InvalidOperationException("无法启动配置服务。");
  using var registration=new HelperRegistration(process);
  var stdout=process.StandardOutput.ReadToEndAsync();var stderr=process.StandardError.ReadToEndAsync();
  if(payload!=null){await process.StandardInput.WriteAsync(JsonSerializer.Serialize(payload));process.StandardInput.Close();}
  using var deadline=new CancellationTokenSource(TimeSpan.FromSeconds(action.StartsWith("data-",StringComparison.Ordinal)?360:90));
  try{await process.WaitForExitAsync(deadline.Token);}catch(OperationCanceledException){throw new InvalidOperationException("操作超时，请刷新状态。");}
  var output=await stdout;await stderr;using var doc=JsonDocument.Parse(output);
  if(!doc.RootElement.GetProperty("ok").GetBoolean())throw new InvalidOperationException(doc.RootElement.GetProperty("error").GetString());
  return doc.RootElement.GetProperty("result").Clone();
 }
 private async Task<JsonElement> CallAsync(Dictionary<string,object?> request){
 if(Settings.PackageRoot!=null)return await DesktopAsync((string)request["action"]!);
 await Task.Run(()=>{Settings.ValidateBinding();Settings.ValidateController();});
 var info=new ProcessStartInfo(Settings.Controller){UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8,WorkingDirectory=Path.GetDirectoryName(Settings.Controller)!};
 info.ArgumentList.Add("--release-store");info.ArgumentList.Add(Settings.Store);info.ArgumentList.Add("--release-control");info.ArgumentList.Add(JsonSerializer.Serialize(request));
 foreach(var key in new List<string>(info.Environment.Keys))if(key.StartsWith("JEV_",StringComparison.OrdinalIgnoreCase)||key.StartsWith("NX_",StringComparison.OrdinalIgnoreCase)||key.StartsWith("DINGTALK_",StringComparison.OrdinalIgnoreCase)||key.StartsWith("PYTHON",StringComparison.OrdinalIgnoreCase))info.Environment.Remove(key);
 info.Environment["PYTHONUTF8"]="1";
 using var process=Process.Start(info)??throw new InvalidOperationException("控制器未启动。");
 using var registration=new HelperRegistration(process);
  var stdout=process.StandardOutput.ReadToEndAsync();var stderr=process.StandardError.ReadToEndAsync();
 using var deadline=new CancellationTokenSource(TimeSpan.FromSeconds(90));
 try{await process.WaitForExitAsync(deadline.Token);}catch(OperationCanceledException){throw new InvalidOperationException("控制操作超过90秒，状态未知。未强杀服务；请等待后刷新，不要重复点击。");}
 var output=await stdout;await stderr;using var doc=JsonDocument.Parse(output);
 if(!doc.RootElement.GetProperty("ok").GetBoolean())throw new InvalidOperationException(doc.RootElement.GetProperty("error").GetString());
 if(process.ExitCode!=0)throw new InvalidOperationException("控制器异常退出；请刷新实际状态。");return doc.RootElement.GetProperty("result").Clone();
 }
}
