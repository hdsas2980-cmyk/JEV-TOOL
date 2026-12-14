using Jev.Bootstrap;
using System.Text.Json;
using System.IO.Compression;
using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;

if(args.Length==2&&args[0]=="--prepared-integration"){
 var local=InstallLayout.ForExecutable(Path.Combine(Path.GetFullPath(args[1]),"Jev.Launcher.exe"));
 if(BootstrapState.Load(local.StateFile)!=null)throw new Exception("requires a fresh isolated prepared root");
 var prepared=PreparedInstallation.Load(local)??throw new Exception("prepared layout missing");
 var data=Path.Combine(local.DataRoot("production"),"sqlite.db");
 var before=SHA256.HashData(File.ReadAllBytes(data));
 var launches=0;
 using var noNetwork=new HttpClient(new RejectNetworkHandler());using var quiet=new NullProgress();
 var app=new BootstrapApplication(local,noNetwork,quiet,new Uri("https://invalid.example/"),(id,opts)=>{
  if(id!=prepared.ReleaseId||opts.StartService!=(launches==0&&prepared.Scope=="public"))throw new Exception("wrong offline launch intent");
  launches++;
 });
 await app.RunAsync(new BootstrapOptions(false,null));
 if(!File.Exists(local.ConfigFile)||BootstrapState.Load(local.StateFile)?.CurrentReleaseId!=prepared.ReleaseId||!before.SequenceEqual(SHA256.HashData(File.ReadAllBytes(data))))throw new Exception("offline first launch changed data or did not create local binding");
 await app.RunAsync(new BootstrapOptions(false,null));
 if(launches!=2)throw new Exception("normal local launch failed");
 Console.WriteLine("PASS prepared-first-launch-local-files-without-network-and-preserves-data");
 Console.WriteLine("PASS prepared-repeat-launch-without-network");
 return;
}
if(args.Length==2&&args[0]=="--owned-integration"){await OwnedDesktopIntegration.Run(Path.GetFullPath(args[1]));return;}
if(args.Length==3&&args[0]=="--desktop-probe")
{
 using(var probe=DesktopProbe.Open(Path.GetFullPath(args[1]),Path.GetFullPath(args[2]))){
  if(!DesktopProbe.Stopped(probe.Call("status")))throw new Exception("probe starts only stopped installation");
  if(probe.Call("start").GetProperty("status").GetString()!="running")throw new Exception("probe Runtime not running");
  probe.StopAndClose();
 }
 Console.WriteLine("PASS frozen-desktop-probe-owned-start-stop-close");return;
}
if(args.Length==2&&args[0]=="--integration")
{
 await Integration(Path.GetFullPath(args[1]));return;
}
if(args.Length==3&&args[0]=="--integration-components")
{
 await ComponentIntegration(Path.GetFullPath(args[1]),Path.GetFullPath(args[2]));return;
}
if(args.Length==4&&args[0]=="--integration-adopt")
{
 await AdjacentDatabaseIntegration(Path.GetFullPath(args[1]),Path.GetFullPath(args[2]),Path.GetFullPath(args[3]));return;
}

var passed=0;var root=Path.Combine(Path.GetTempPath(),"jev-bootstrap-tests-"+Guid.NewGuid().ToString("N"));Directory.CreateDirectory(root);
void Case(string name,Action test,bool reject=false){var failed=false;try{test();}catch{failed=true;}if(failed!=reject)throw new Exception(name+" unexpected result");passed++;Console.WriteLine("PASS "+name);}
Case("desktop-lines-buffered",()=>{var reader=new DesktopProtocolReader(new StringReader("one\r\ntwo\n"),32);if(reader.ReadAsync(TimeSpan.FromSeconds(1)).Result!="one"||reader.ReadAsync(TimeSpan.FromSeconds(1)).Result!="two")throw new Exception();});
Case("desktop-lines-no-newline-bounded",()=>new DesktopProtocolReader(new StringReader(new string('a',8192)),64).ReadAsync(TimeSpan.FromSeconds(1)).GetAwaiter().GetResult(),true);
Case("desktop-lines-utf8-byte-bound",()=>new DesktopProtocolReader(new StringReader("中中中\n"),8).ReadAsync(TimeSpan.FromSeconds(1)).GetAwaiter().GetResult(),true);
Case("desktop-lines-incomplete-rejected",()=>new DesktopProtocolReader(new StringReader("{}"),64).ReadAsync(TimeSpan.FromSeconds(1)).GetAwaiter().GetResult(),true);
Case("desktop-lines-timeout",()=>new DesktopProtocolReader(new StalledReader()).ReadAsync(TimeSpan.FromMilliseconds(20)).GetAwaiter().GetResult(),true);
var entryDirectory=Path.Combine(root,"entry");Directory.CreateDirectory(entryDirectory);var remoteEntry=Path.Combine(entryDirectory,"remote-Jev.Launcher.exe");File.WriteAllText(remoteEntry,"fixture");var entryLayout=InstallLayout.ForExecutable(remoteEntry);
Case("layout-installs-beside-remote-entry",()=>{if(entryLayout.Root!=entryDirectory||entryLayout.BootstrapExecutable!=Path.Combine(entryDirectory,"Jev.Launcher.exe")||entryLayout.Store!=Path.Combine(entryDirectory,".installation")||entryLayout.Downloads!=Path.Combine(entryDirectory,"downloads"))throw new Exception();});
Case("desktop-installed-layout-cannot-lose-protocol",()=>DesktopLifecycle.RequireSame(true,root),true);
Case("layout-rejects-relative-entry",()=>InstallLayout.ForExecutable("remote-Jev.Launcher.exe"),true);
Case("arguments",()=>{var value=BootstrapOptions.Parse(["--startup","--config",Path.Combine(root,"x.json")]);if(!value.Startup||value.ConfigFile==null)throw new Exception();});
Case("arguments-update-server",()=>{var value=BootstrapOptions.Parse(["--update-server","https://downloads.example.com/jev"]);if(!value.UpdateServerExplicit||value.UpdateServer!="https://downloads.example.com/jev/")throw new Exception(value.UpdateServer);});
Case("arguments-reset-update-server",()=>{var value=BootstrapOptions.Parse(["--update-server","default"]);if(!value.UpdateServerExplicit||value.UpdateServer!=null)throw new Exception();});
Case("arguments-reject-insecure-remote",()=>BootstrapOptions.Parse(["--update-server","http://downloads.example.com/jev/"]),true);
Case("arguments-allow-loopback-http",()=>BootstrapOptions.Parse(["--update-server","http://127.0.0.1:18080/jev/"]));
Case("arguments-reject-unknown",()=>BootstrapOptions.Parse(["--candidate"]),true);
Case("state-persists-update-server",()=>{var path=Path.Combine(root,"state.json");new BootstrapState("r1",null,"production",Path.Combine(root,"config.json"),"https://downloads.example.com/jev/").Save(path);var value=BootstrapState.Load(path);if(value?.UpdateServer!="https://downloads.example.com/jev/")throw new Exception(value?.UpdateServer);});
Case("proxy-prefers-https",()=>{var values=new Dictionary<string,string>{{"HTTPS_PROXY","http://127.0.0.1:7897"},{"HTTP_PROXY","http://fallback.invalid:8080"}};if(BootstrapHttp.ResolveExplicitProxy(name=>values.GetValueOrDefault(name))?.AbsoluteUri!="http://127.0.0.1:7897/")throw new Exception();});
Case("proxy-falls-back-to-http-for-https-downloads",()=>{var values=new Dictionary<string,string>{{"HTTP_PROXY","http://127.0.0.1:7897"}};if(BootstrapHttp.ResolveExplicitProxy(name=>values.GetValueOrDefault(name))?.AbsoluteUri!="http://127.0.0.1:7897/")throw new Exception();});
Case("proxy-ignores-invalid-schemes",()=>{var values=new Dictionary<string,string>{{"HTTPS_PROXY","file:///tmp/proxy"}};if(BootstrapHttp.ResolveExplicitProxy(name=>values.GetValueOrDefault(name))!=null)throw new Exception();});
var assetBytes=System.Text.Encoding.UTF8.GetBytes("asset");var sha=Convert.ToHexString(SHA256.HashData(assetBytes)).ToLowerInvariant();
var manifest=$$"""{"format":"jev-online-channel-v1","channel":"stable","version":"0.3.0","release_id":"release-20261128-143214","profile":"production","port":8766,"minimum_bootstrap_version":"0.2.0","installation_layout":2,"full_package":{"name":"release-20261128-143214-portable.zip","url":"https://github.com/hdsas2980-cmyk/JEV-TOOL/releases/download/v0.3.0/release-20261128-143214-portable.zip","bytes":5,"sha256":"{{sha}}"},"components":[]}""";
Case("manifest-valid",()=>{var value=OnlineManifest.Parse(manifest);if(value.ReleaseId!="release-20261128-143214"||value.FullPackage.Name!="release-20261128-143214-portable.zip")throw new Exception();});
Case("first-install-uses-full-package-to-include-sanitized-data",()=>{var withComponents=manifest.Replace("\"components\":[]", "\"components\":[{\"name\":\"ui.zip\",\"url\":\"https://github.com/hdsas2980-cmyk/JEV-TOOL/releases/download/v0.3.0/ui.zip\",\"bytes\":5,\"sha256\":\""+sha+"\",\"component\":\"frontend\",\"required\":true}]");var value=OnlineManifest.Parse(withComponents);if(value.AssetsForInstall(true).Single().Name!=value.FullPackage.Name||value.AssetsForInstall(false).Single().Component!="frontend")throw new Exception();});
Case("manifest-custom-server-overrides-assets",()=>{var server=UpdateSource.Normalize("https://downloads.example.com/jev/");var value=OnlineManifest.Parse(manifest,server);if(value.FullPackage.Url.AbsoluteUri!="https://downloads.example.com/jev/release-20261128-143214-portable.zip")throw new Exception(value.FullPackage.Url.AbsoluteUri);});
Case("manifest-reject-http",()=>OnlineManifest.Parse(manifest.Replace("https://","http://")),true);
Case("manifest-reject-path-name",()=>OnlineManifest.Parse(manifest.Replace("release-20261128-143214-portable.zip","../bad.zip")),true);
string Zip(string name,Dictionary<string,string> files){var path=Path.Combine(root,name);using var zip=ZipFile.Open(path,ZipArchiveMode.Create);foreach(var row in files){var e=zip.CreateEntry(row.Key);using var w=new StreamWriter(e.Open());w.Write(row.Value);}return path;}
Case("archive-safe",()=>{var dest=Path.Combine(root,"safe");SafeArchive.Extract(Zip("safe.zip",new(){{"jev-workspace/a.txt","ok"}}),dest);if(File.ReadAllText(Path.Combine(dest,"jev-workspace/a.txt"))!="ok")throw new Exception();});
Case("archive-reject-traversal",()=>SafeArchive.Extract(Zip("bad.zip",new(){{"../escape.txt","bad"}}),Path.Combine(root,"bad")),true);
Case("archive-reject-duplicates",()=>{var written=new HashSet<string>();SafeArchive.Extract(Zip("one.zip",new(){{"jev-workspace/a.txt","one"}}),Path.Combine(root,"merge"),written);SafeArchive.Extract(Zip("two.zip",new(){{"jev-workspace/a.txt","two"}}),Path.Combine(root,"merge"),written);},true);
var handler=new RangeHandler(assetBytes);using var http=new HttpClient(handler);var downloader=new AssetDownloader(http);var online=new OnlineAsset("asset.zip",new Uri("https://github.com/a/b/releases/download/v/asset.zip"),assetBytes.Length,sha);
File.WriteAllBytes(Path.Combine(root,sha+".zip.partial"),assetBytes[..2]);var downloaded=await downloader.DownloadAsync(online,root);if(File.ReadAllBytes(downloaded).SequenceEqual(assetBytes)&&handler.SawRange)passed++;else throw new Exception("resume");Console.WriteLine("PASS download-resume");
var redirectHandler=new RedirectRangeHandler(assetBytes);using(var redirectHttp=new HttpClient(redirectHandler)){var redirectAsset=online with {Sha256=sha,Url=new Uri("https://github.com/a/b/releases/download/v/redirect.zip")};var redirectFolder=Path.Combine(root,"redirect");var redirectDownloaded=await new AssetDownloader(redirectHttp).DownloadAsync(redirectAsset,redirectFolder);if(File.ReadAllBytes(redirectDownloaded).SequenceEqual(assetBytes)&&redirectHandler.SawRangeAfterRedirect)passed++;else throw new Exception("redirect range");Console.WriteLine("PASS download-redirect-preserves-range");}
var wrong=online with {Sha256=new string('0',64)};try{await downloader.DownloadAsync(wrong,Path.Combine(root,"wrong"));throw new Exception("hash accepted");}catch(InvalidOperationException){passed++;Console.WriteLine("PASS download-hash-reject");}
Case("stopped-install-can-update",()=>{if(!BootstrapApplication.CanPrepareStopped(JsonSerializer.SerializeToElement(new{status="stopped",pid=(int?)null})))throw new Exception();});
Case("drifted-stopped-install-can-offer-recovery",()=>{if(!BootstrapApplication.CanPrepareStopped(JsonSerializer.SerializeToElement(new{status="drifted",pid=(int?)null})))throw new Exception();});
Case("drifted-live-install-never-updates",()=>{if(BootstrapApplication.CanPrepareStopped(JsonSerializer.SerializeToElement(new{status="drifted",pid=123})))throw new Exception();});
Case("unmanaged-install-never-updates",()=>{if(BootstrapApplication.CanPrepareStopped(JsonSerializer.SerializeToElement(new{status="unmanaged",pid=(int?)null})))throw new Exception();});
Case("arguments-explicit-update",()=>{if(!BootstrapOptions.Parse(["--update"]).UpdateRequested)throw new Exception();});
Case("wait-requires-update",()=>BootstrapOptions.Parse(["--wait-for-pid","1"]),true);
new BootstrapState("installed-r1",null,"production",entryLayout.ConfigFile,LayoutVersion:2).Save(entryLayout.StateFile);
var launched=0;using(var offlineHttp=new HttpClient(new RejectNetworkHandler()))using(var sink=new NullProgress()){
 await new BootstrapApplication(entryLayout,offlineHttp,sink,new Uri("https://invalid.example/"),(_,_)=>launched++).RunAsync(new BootstrapOptions(false,null));
 Case("installed-startup-no-network-no-controller",()=>{if(launched!=1)throw new Exception();});
 var failedUpdate=false;try{await new BootstrapApplication(entryLayout,offlineHttp,sink,new Uri("https://invalid.example/"),(_,_)=>launched++).RunAsync(new BootstrapOptions(false,null,UpdateRequested:true));}catch(InvalidOperationException){failedUpdate=true;}
 Case("explicit-update-network-failure-visible",()=>{if(!failedUpdate||launched!=1)throw new Exception();});
}
Case("layout-state-persists-modern",()=>{if(!InstallLayout.ForExecutable(remoteEntry).Modern)throw new Exception();});
new BootstrapState("legacy",null,"production",entryLayout.ConfigFile).Save(entryLayout.StateFile);
Case("legacy-state-keeps-old-layout-until-commit",()=>{if(InstallLayout.ForExecutable(remoteEntry).Modern)throw new Exception();});
var desktopPayload=Path.Combine(root,"desktop-contract");Directory.CreateDirectory(desktopPayload);
Case("old-desktop-has-no-owned-contract",()=>{if(DesktopLifecycle.OwnsRuntime(desktopPayload))throw new Exception();});
Directory.CreateDirectory(Path.Combine(desktopPayload,"resources"));File.WriteAllText(Path.Combine(desktopPayload,"resources","app.asar"),"fixture");
Case("electron-cannot-fallback-to-unowned-runtime",()=>DesktopLifecycle.OwnsRuntime(desktopPayload),true);
var lifecycleFile=Path.Combine(desktopPayload,"JEV-DESKTOP.json");
File.WriteAllText(lifecycleFile,"{\"format\":\"jev-desktop-v1\",\"ui\":\"electron\",\"host_protocol\":1,\"runtime_lifecycle\":\"owned-runtime\",\"minimum_bootstrap_version\":\"0.3.0\"}");
Case("owned-desktop-explicit-protocol",()=>{if(!DesktopLifecycle.OwnsRuntime(desktopPayload))throw new Exception();});
File.WriteAllText(lifecycleFile,File.ReadAllText(lifecycleFile).Replace("owned-runtime","unknown"));
Case("unsupported-desktop-lifecycle-refused",()=>DesktopLifecycle.OwnsRuntime(desktopPayload),true);
Case("probe-does-not-confirm-stopped-with-live-pid",()=>{if(DesktopProbe.Stopped(JsonSerializer.SerializeToElement(new{status="stopped",pid=123})))throw new Exception();});
Directory.Delete(root,true);Console.WriteLine($"{passed} bootstrap cases passed");

static async Task Integration(string package)
{
 var root=Path.Combine(Path.GetTempPath(),"jev-bootstrap-integration-"+Guid.NewGuid().ToString("N"));Directory.CreateDirectory(root);
 var layout=InstallLayout.ForExecutable(Path.Combine(root,"Jev.Launcher.exe"));
 var port=FreePort();var handler=new ReleaseHandler(package);using var http=new HttpClient(handler){Timeout=TimeSpan.FromMinutes(10)};using var progress=new NullProgress();
 try
 {
  handler.Manifest=handler.BuildManifest("integration-r1",port);var app=new BootstrapApplication(layout,http,progress,new Uri("https://github.com/hdsas2980-cmyk/JEV-TOOL/releases/latest/download/jev-release-manifest.json"),(_,_)=>{},TimeSpan.FromSeconds(2));
  handler.FailHealth=true;var firstFailed=false;try{await app.RunAsync(new BootstrapOptions(false,null));}catch(InvalidOperationException){firstFailed=true;}if(!firstFailed||BootstrapState.Load(layout.StateFile)!=null)throw new Exception("failed first install was marked current");var failedController=new ManagedController(layout,layout.Controller("integration-r1"));if(failedController.Status("production").GetProperty("status").GetString()!="stopped")throw new Exception("failed first install still running");
  handler.FailHealth=false;await app.RunAsync(new BootstrapOptions(false,null));var state=BootstrapState.Load(layout.StateFile)??throw new Exception("missing state");if(state.CurrentReleaseId!="integration-r1")throw new Exception("wrong first release");
  var controller=new ManagedController(layout,layout.Controller("integration-r1"));var status=controller.Status("production");if(status.GetProperty("status").GetString()!="running")throw new Exception("first install not running");var data=status.GetProperty("data_root").GetString()!;if(!File.Exists(Path.Combine(data,"sqlite.db"))||!File.Exists(Path.Combine(data,"cache.db")))throw new Exception("databases missing");
  var profile=ManagedProfile.Parse(status.GetProperty("profile"));controller.Call(new System.Text.Json.Nodes.JsonObject{{"action","stop"},{"profile","production"},{"revision",profile.Revision}},90);
  handler.Manifest=handler.BuildManifest("integration-r2",port);handler.FailHealth=true;var failed=false;try{await app.RunAsync(new BootstrapOptions(false,null,UpdateRequested:true));}catch(InvalidOperationException){failed=true;}if(!failed)throw new Exception("failed health accepted");
  state=BootstrapState.Load(layout.StateFile)??throw new Exception("missing rollback state");if(state.CurrentReleaseId!="integration-r1")throw new Exception("rollback did not restore r1");
  controller=new ManagedController(layout,layout.Controller("integration-r1"));status=controller.Status("production");if(status.GetProperty("status").GetString()!="running")throw new Exception("rollback service not running");profile=ManagedProfile.Parse(status.GetProperty("profile"));controller.Call(new System.Text.Json.Nodes.JsonObject{{"action","stop"},{"profile","production"},{"revision",profile.Revision}},90);
  Console.WriteLine("PASS integration-first-install-health-rollback");
  var envFile=Path.Combine(data,"jev.env");File.AppendAllText(envFile,"\n# external change recovery check\n");var configHash=Hash(envFile);
  handler.FailHealth=false;var rejected=false;try{await app.RunAsync(new BootstrapOptions(false,null,UpdateRequested:true));}catch(InvalidOperationException ex){rejected=ex.Message.Contains("配置尚未核对接纳");}
  if(!rejected||BootstrapState.Load(layout.StateFile)?.CurrentReleaseId!="integration-r1"||Hash(envFile)!=configHash||controller.Status("production").GetProperty("status").GetString()!="drifted")throw new Exception("unconfirmed drift was not preserved and refused");
  var confirmations=0;var repairApp=new BootstrapApplication(layout,http,progress,new Uri("https://github.com/hdsas2980-cmyk/JEV-TOOL/releases/latest/download/jev-release-manifest.json"),(_,_)=>{},TimeSpan.FromSeconds(3),confirmConfiguration:message=>{if(!message.Contains(envFile))throw new Exception("missing config path");confirmations++;return true;});
  await repairApp.RunAsync(new BootstrapOptions(false,null,UpdateRequested:true));controller=new ManagedController(layout,layout.Controller("integration-r2"));status=controller.Status("production");
  if(confirmations!=1||BootstrapState.Load(layout.StateFile)?.CurrentReleaseId!="integration-r2"||Hash(envFile)!=configHash||status.GetProperty("status").GetString()!="running")throw new Exception("confirmed drift upgrade failed or rewrote settings");
  profile=ManagedProfile.Parse(status.GetProperty("profile"));controller.Call(new System.Text.Json.Nodes.JsonObject{{"action","stop"},{"profile","production"},{"revision",profile.Revision}},90);
  Console.WriteLine("PASS integration-drift-refusal-explicit-recovery-upgrade");
 }
 finally
 {
  try
  {
   var profileFile=Path.Combine(layout.Store,"profiles","production","profile.json");
   if(File.Exists(profileFile)){using var doc=System.Text.Json.JsonDocument.Parse(File.ReadAllText(profileFile));var release=doc.RootElement.GetProperty("release_id").GetString()!;var controller=new ManagedController(layout,layout.Controller(release));var status=controller.Status("production");if(status.GetProperty("status").GetString()!="stopped"){var profile=ManagedProfile.Parse(status.GetProperty("profile"));controller.Call(new System.Text.Json.Nodes.JsonObject{{"action","stop"},{"profile","production"},{"revision",profile.Revision}},90);}}
   foreach(var file in Directory.EnumerateFiles(root,"*",SearchOption.AllDirectories))File.SetAttributes(file,FileAttributes.Normal);Directory.Delete(root,true);
  }catch{}
 }
}

static int FreePort(){var listener=new System.Net.Sockets.TcpListener(IPAddress.Loopback,0);listener.Start();var port=((System.Net.IPEndPoint)listener.LocalEndpoint).Port;listener.Stop();return port;}

static async Task AdjacentDatabaseIntegration(string package,string sourceDatabase,string sourceCacheDatabase)
{
 var root=Path.Combine(Path.GetTempPath(),"jev-bootstrap-adopt-"+Guid.NewGuid().ToString("N"));Directory.CreateDirectory(root);var layout=InstallLayout.ForExecutable(Path.Combine(root,"Jev.Launcher.exe"));
 var adjacentDatabase=Path.Combine(root,"sqlite.db");var adjacentCacheDatabase=Path.Combine(root,"cache.db");File.Copy(sourceDatabase,adjacentDatabase);File.Copy(sourceCacheDatabase,adjacentCacheDatabase);var databaseHash=Hash(adjacentDatabase);var cacheHash=Hash(adjacentCacheDatabase);
 var port=FreePort();var handler=new ReleaseHandler(package);handler.Manifest=handler.BuildManifest("integration-adopt",port);using var http=new HttpClient(handler){Timeout=TimeSpan.FromMinutes(10)};using var progress=new NullProgress();
 try
 {
  var app=new BootstrapApplication(layout,http,progress,new Uri("https://github.com/hdsas2980-cmyk/JEV-TOOL/releases/latest/download/jev-release-manifest.json"),(_,_)=>{},TimeSpan.FromSeconds(3));await app.RunAsync(new BootstrapOptions(false,null));
  var controller=new ManagedController(layout,layout.Controller("integration-adopt"));var status=controller.Status("production");if(status.GetProperty("status").GetString()!="running")throw new Exception("adopted install not running");var data=status.GetProperty("data_root").GetString()!;
  var profile=ManagedProfile.Parse(status.GetProperty("profile"));controller.Call(new System.Text.Json.Nodes.JsonObject{{"action","stop"},{"profile","production"},{"revision",profile.Revision}},90);
  if(Hash(adjacentDatabase)!=databaseHash||Hash(adjacentCacheDatabase)!=cacheHash)throw new Exception("adjacent databases changed");
  if(Hash(Path.Combine(data,"sqlite.db"))!=databaseHash||Hash(Path.Combine(data,"cache.db"))!=cacheHash)throw new Exception("profile databases differ from adjacent sources");
  Console.WriteLine("PASS integration-adjacent-databases-adopted");
 }
 finally
 {
  try
  {
   var profileFile=Path.Combine(layout.Store,"profiles","production","profile.json");if(File.Exists(profileFile)){using var doc=System.Text.Json.JsonDocument.Parse(File.ReadAllText(profileFile));var release=doc.RootElement.GetProperty("release_id").GetString()!;var controller=new ManagedController(layout,layout.Controller(release));var status=controller.Status("production");if(status.GetProperty("status").GetString()!="stopped"){var profile=ManagedProfile.Parse(status.GetProperty("profile"));controller.Call(new System.Text.Json.Nodes.JsonObject{{"action","stop"},{"profile","production"},{"revision",profile.Revision}},90);}}
   foreach(var file in Directory.EnumerateFiles(root,"*",SearchOption.AllDirectories))File.SetAttributes(file,FileAttributes.Normal);Directory.Delete(root,true);
  }catch{}
 }
}

static string Hash(string path){using var stream=File.OpenRead(path);return Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();}

static async Task ComponentIntegration(string manifestPath,string assets)
{
 var root=Path.Combine(Path.GetTempPath(),"jev-bootstrap-components-"+Guid.NewGuid().ToString("N"));Directory.CreateDirectory(root);var layout=InstallLayout.ForExecutable(Path.Combine(root,"Jev.Launcher.exe"));
 var port=FreePort();var manifest=System.Text.RegularExpressions.Regex.Replace(File.ReadAllText(manifestPath),"\\\"port\\\"\\s*:\\s*8766","\"port\": "+port);manifest=System.Text.RegularExpressions.Regex.Replace(manifest,"\\\"components\\\"\\s*:\\s*\\[[^]]*\\]","\"components\": []");var handler=new DirectoryReleaseHandler(manifest,assets);using var http=new HttpClient(handler){Timeout=TimeSpan.FromMinutes(10)};using var progress=new NullProgress();
 try
 {
  var parsed=OnlineManifest.Parse(manifest);var app=new BootstrapApplication(layout,http,progress,new Uri("https://github.com/hdsas2980-cmyk/JEV-TOOL/releases/latest/download/jev-release-manifest.json"),(_,_)=>{},TimeSpan.FromSeconds(3));await app.RunAsync(new BootstrapOptions(false,null));var controller=new ManagedController(layout,layout.Controller(parsed.ReleaseId));var status=controller.Status(parsed.Profile);if(!DesktopProbe.Stopped(status))throw new Exception("installer left a detached Runtime");var data=status.GetProperty("data_root").GetString()!;if(!File.Exists(Path.Combine(data,"sqlite.db")))throw new Exception("first online install omitted sanitized configuration database");using(var owned=DesktopProbe.Open(layout.Controller(parsed.ReleaseId),layout.DataRoot(parsed.Profile))){if(owned.Call("start").GetProperty("status").GetString()!="running")throw new Exception("GUI could not start its owned Runtime after download");owned.StopAndClose();}Console.WriteLine("PASS integration-first-online-install-full-package-preserves-sanitized-database-and-GUI-owns-Runtime");
 }
 finally{try{foreach(var file in Directory.EnumerateFiles(root,"*",SearchOption.AllDirectories))File.SetAttributes(file,FileAttributes.Normal);Directory.Delete(root,true);}catch{}}
}

sealed class RangeHandler(byte[] bytes):HttpMessageHandler
{
 public bool SawRange{get;private set;}
 protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
 {
  var offset=request.Headers.Range?.Ranges.FirstOrDefault()?.From??0;SawRange|=offset>0;var body=bytes[(int)offset..];var response=new HttpResponseMessage(offset>0?HttpStatusCode.PartialContent:HttpStatusCode.OK){Content=new ByteArrayContent(body)};response.Content.Headers.ContentLength=body.Length;if(offset>0)response.Content.Headers.ContentRange=new ContentRangeHeaderValue(offset,bytes.Length-1,bytes.Length);return Task.FromResult(response);
 }
}

sealed class RedirectRangeHandler(byte[] bytes):HttpMessageHandler
{
 public bool SawRangeAfterRedirect{get;private set;}
 protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
 {
  if(request.RequestUri!.Host=="github.com")return Task.FromResult(new HttpResponseMessage(HttpStatusCode.Found){Headers={Location=new Uri("https://release-assets.githubusercontent.com/test/asset.zip")}});
  SawRangeAfterRedirect=request.Headers.Range?.Ranges.FirstOrDefault()?.From==0;var response=new HttpResponseMessage(HttpStatusCode.PartialContent){Content=new ByteArrayContent(bytes)};response.Content.Headers.ContentLength=bytes.Length;response.Content.Headers.ContentRange=new ContentRangeHeaderValue(0,bytes.Length-1,bytes.Length);return Task.FromResult(response);
 }
}

sealed class NullProgress:IProgressSink{public void Report(string text,int percent){}public void Dispose(){}}

sealed class ReleaseHandler(string package):HttpMessageHandler
{
 private readonly HttpMessageInvoker _inner=new(new HttpClientHandler(),true);public string Manifest{get;set;}="";public bool FailHealth{get;set;}public bool IncludeComponents{get;set;}
 public string BuildManifest(string release,int port)
 {
  var bytes=new FileInfo(package).Length;using var stream=File.OpenRead(package);var sha=Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();var components=IncludeComponents?$"[{{\"name\":\"dummy.zip\",\"url\":\"https://github.com/hdsas2980-cmyk/JEV-TOOL/releases/download/test/dummy.zip\",\"bytes\":{bytes},\"sha256\":\"{sha}\",\"component\":\"core\",\"required\":true}}]":"[]";return $$"""{"format":"jev-online-channel-v1","channel":"stable","version":"0.3.0","release_id":"{{release}}","profile":"production","port":{{port}},"minimum_bootstrap_version":"0.2.0","installation_layout":2,"full_package":{"name":"release-20261128-143214-portable.zip","url":"https://github.com/hdsas2980-cmyk/JEV-TOOL/releases/download/test/release-20261128-143214-portable.zip","bytes":{{bytes}},"sha256":"{{sha}}"},"components":{{components}}}"""; }
 protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
 {
  if(request.RequestUri!.Host=="github.com"&&request.RequestUri.AbsolutePath.EndsWith("jev-release-manifest.json"))return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(Manifest)});
  if(request.RequestUri.Host=="github.com"&&request.RequestUri.AbsolutePath.EndsWith(".zip")){var content=new StreamContent(File.OpenRead(package));content.Headers.ContentLength=new FileInfo(package).Length;return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK){Content=content});}
  if(FailHealth&&request.RequestUri.Host=="127.0.0.1")return Task.FromResult(new HttpResponseMessage(HttpStatusCode.ServiceUnavailable));
  return _inner.SendAsync(request,token);
 }
 protected override void Dispose(bool disposing){if(disposing)_inner.Dispose();base.Dispose(disposing);}
}

sealed class DirectoryReleaseHandler(string manifest,string assets):HttpMessageHandler
{
 private readonly HttpMessageInvoker _inner=new(new HttpClientHandler(),true);
 protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
 {
  if(request.RequestUri!.Host=="github.com"&&request.RequestUri.AbsolutePath.EndsWith("jev-release-manifest.json"))return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK){Content=new StringContent(manifest)});
  if(request.RequestUri.Host=="github.com"&&request.RequestUri.AbsolutePath.EndsWith(".zip")){var path=Path.Combine(assets,Path.GetFileName(request.RequestUri.AbsolutePath));if(!File.Exists(path))return Task.FromResult(new HttpResponseMessage(HttpStatusCode.NotFound));var content=new StreamContent(File.OpenRead(path));content.Headers.ContentLength=new FileInfo(path).Length;return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK){Content=content});}
  return _inner.SendAsync(request,token);
 }
 protected override void Dispose(bool disposing){if(disposing)_inner.Dispose();base.Dispose(disposing);}
}

sealed class RejectNetworkHandler:HttpMessageHandler{protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)=>throw new HttpRequestException("offline fixture");}
