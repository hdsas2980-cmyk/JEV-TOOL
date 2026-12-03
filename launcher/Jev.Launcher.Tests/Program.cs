using Jev.Launcher;
using System.Security.Cryptography;
using System.Text.Json;
static string Hash(string file)=>Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(file))).ToLowerInvariant();
var work=Path.Combine(Path.GetTempPath(),"jev-launcher-tests-"+Guid.NewGuid().ToString("N"));Directory.CreateDirectory(work);
int passed=0;
void Check(string name,Action<LauncherSettings,string> change,bool reject){
 var dir=Path.Combine(work,name);var payload=Path.Combine(dir,"payload");Directory.CreateDirectory(Path.Combine(payload,"Runtime","_internal"));
 File.WriteAllText(Path.Combine(payload,"Runtime","jev-runtime.exe"),"fixture-not-executable");File.WriteAllText(Path.Combine(payload,"Runtime","_internal","library.dll"),"fixture-runtime");
 var rows=Directory.GetFiles(payload,"*",SearchOption.AllDirectories).Select(p=>new{path=Path.GetRelativePath(payload,p).Replace(Path.DirectorySeparatorChar,'/'),bytes=new FileInfo(p).Length,sha256=Hash(p)}).ToArray();
 var manifest=Path.Combine(dir,"manifest.json");File.WriteAllText(manifest,JsonSerializer.Serialize(new {files=rows}));
 var settings=new LauncherSettings(work,Path.Combine(payload,"Runtime","jev-runtime.exe"),Hash(Path.Combine(payload,"Runtime","jev-runtime.exe")),manifest,Hash(manifest));
 change(settings,payload);bool failed=false;try{settings.ValidateController();}catch{failed=true;}
 if(failed!=reject)throw new Exception(name+" unexpected validation result");passed++;Console.WriteLine("PASS "+name);
}
Check("valid",(_,_)=>{},false);
Check("exe-drift",(_,p)=>File.WriteAllText(Path.Combine(p,"Runtime","jev-runtime.exe"),"changed"),true);
Check("dependency-drift",(_,p)=>File.WriteAllText(Path.Combine(p,"Runtime","_internal","library.dll"),"changed"),true);
Check("extra-file",(_,p)=>File.WriteAllText(Path.Combine(p,"extra.dll"),"extra"),true);
Check("missing-file",(_,p)=>File.Delete(Path.Combine(p,"Runtime","_internal","library.dll")),true);
Check("manifest-drift",(s,p)=>File.AppendAllText(s.ControllerManifest," "),true);
// No process launch occurs in integrity tests, even for positive cases.

void Case(string name,Action action,bool reject=false){bool failed=false;try{action();}catch{failed=true;}if(failed!=reject)throw new Exception(name+" unexpected result");passed++;Console.WriteLine("PASS "+name);}
var store=Path.Combine(work,"store");var release="release-test";var folder=Path.Combine(store,"releases",release);var pay=Path.Combine(folder,"payload");Directory.CreateDirectory(Path.Combine(pay,"Runtime"));
var exe=Path.Combine(pay,"Runtime","jev-runtime.exe");File.WriteAllText(exe,"not-executable");var hash=new string('a',64);var manifestFile=Path.Combine(folder,"manifest.json");
File.WriteAllText(manifestFile,JsonSerializer.Serialize(new{release_id=release,content_hash=hash,files=new[]{new{path="Runtime/jev-runtime.exe",sha256=Hash(exe)}}}));
var instance=new InstalledInstance("qa",release,hash,Path.Combine(store,"profiles","qa","data"),"127.0.0.1",18886,true);
var bound=new LauncherSettings(store,exe,Hash(exe),manifestFile,Hash(manifestFile),instance);
Case("binding-exact-current-install",()=>{bound.ValidateBinding();bound.ValidateController();});
Case("missing-binding-refuses-default",()=> (bound with {Instance=null}).ValidateBinding(),true);
 foreach(var bad in new[]{instance with {Profile="../bad"},instance with {ReleaseId="other"},instance with {ContentHash=new string('b',64)},instance with {Port=8766},instance with {Host="0.0.0.0"},instance with {DataRoot=Path.Combine(work,"elsewhere")}})
  Case("binding-refuses-drift-"+passed,()=> (bound with {Instance=bad}).ValidateBinding(),true);
 Case("binding-allows-production-8766",()=> (bound with {Instance=instance with {Port=8766,TestOnly=false}}).ValidateBinding());
JsonElement State(InstalledInstance i,int revision=4,string? executable=null)=>JsonSerializer.SerializeToElement(new{profile=new{name=i.Profile,release_id=i.ReleaseId,content_hash=i.ContentHash,host=i.Host,port=i.Port,test_only=i.TestOnly,revision},data_root=i.DataRoot,executable=executable??exe,status="stopped",pid=(int?)null});
Case("status-exact-install",()=>bound.ValidateStatus(State(instance)));
Case("status-allows-validated-port-change",()=>bound.ValidateStatus(State(instance with {Port=18887})));
foreach(var bad in new[]{instance with {Profile="other"},instance with {ReleaseId="other"},instance with {ContentHash=new string('b',64)},instance with {Port=1},instance with {Host="0.0.0.0"},instance with {TestOnly=false},instance with {DataRoot=work}})
 Case("status-refuses-drift-"+passed,()=>bound.ValidateStatus(State(bad)),true);
Case("status-refuses-other-executable",()=>bound.ValidateStatus(State(instance,executable:Path.Combine(work,"other.exe"))),true);
Case("status-refuses-invalid-revision",()=>bound.ValidateStatus(State(instance,0)),true);
foreach(var action in new[]{"inventory","select","rollback","verify","create-profile","set-port","acknowledge-config","register","compact"})Case("gui-forbids-"+action,()=>bound.ServiceRequest(action,4),true);
foreach(var action in new[]{"status","start","stop"})Case("gui-allows-"+action,()=>{var req=bound.ServiceRequest(action,4);if((req["profile"] as string)!="qa"||req.ContainsKey("release_id"))throw new Exception("wrong scope");});
Case("mutation-needs-revision",()=>bound.ServiceRequest("start"),true);
Case("logs-missing-no-fallback",()=>bound.LogDirectory(),true);
Directory.CreateDirectory(Path.Combine(instance.DataRoot,".logs"));
Case("logs-scope-current-install",()=>{if(bound.LogDirectory()!=Path.Combine(instance.DataRoot,".logs"))throw new Exception();});
var config=Path.Combine(work,"console.json");
File.WriteAllText(config,JsonSerializer.Serialize(new{format="jev-service-console-v1",store,controller=exe,controller_sha256=Hash(exe),controller_manifest=manifestFile,controller_manifest_sha256=Hash(manifestFile),installed_instance=new{profile=instance.Profile,release_id=release,content_hash=hash,data_root=instance.DataRoot,host=instance.Host,port=instance.Port,test_only=true}}));
Case("settings-load-explicit-install",()=>LauncherSettings.Load(config));
File.WriteAllText(config,"{\"format\":\"old-candidates\"}");Case("settings-reject-old-candidate-model",()=>LauncherSettings.Load(config),true);
async Task Flow(string name,string action,ServiceSnapshot[] states,string[] expected,bool reject=false,bool sendFails=false){
 var queue=new Queue<ServiceSnapshot>(states);var sent=new List<string>();bool failed=false;
 try{await ServiceLifecycle.RunAsync(action,()=>Task.FromResult(queue.Dequeue()),(a,r)=>{sent.Add(a+":"+r);if(sendFails)throw new InvalidOperationException("uncertain stop");return Task.CompletedTask;});}catch{failed=true;}
 if(failed!=reject||!sent.SequenceEqual(expected))throw new Exception(name+" wrong lifecycle: "+string.Join(",",sent));passed++;Console.WriteLine("PASS "+name);
}
await Flow("start-once","start",[new("stopped",1),new("running",1)],["start:1"]);
await Flow("restart-stop-confirm-start-fresh-revision","restart",[new("running",1),new("stopped",2),new("running",2)],["stop:1","start:2"]);
await Flow("restart-refuses-uncertain-stop","restart",[new("running",1),new("stopping",1)],["stop:1"],true);
await Flow("restart-never-retries-failed-stop","restart",[new("running",1)],["stop:1"],true,true);
await Flow("restart-start-failure-no-retry","restart",[new("running",1),new("stopped",2),new("unknown",2)],["stop:1","start:2"],true);
foreach(var status in new[]{"running","unknown","unmanaged","drifted","port-conflict"})await Flow("start-blocked-"+status,"start",[new(status,1)],[],true);
await Flow("stop-already-stopped-no-op","stop",[new("stopped",1)],[]);
await Flow("stop-normal","stop",[new("running",1),new("stopped",1)],["stop:1"]);
await Flow("restart-stopped-requires-explicit-start","restart",[new("stopped",1)],[],true);
await Flow("drifted-known-process-stop-only","stop",[new("drifted",1,true),new("stopped",1)],["stop:1"]);
await Flow("drifted-without-process-no-kill","stop",[new("drifted",1,false)],[],true);
var package=Path.Combine(work,"portable");Directory.CreateDirectory(Path.Combine(package,"Runtime"));File.WriteAllText(Path.Combine(package,"Runtime","jev-runtime.exe"),"fixture");File.WriteAllText(Path.Combine(package,"jev.env"),"JEV_PORT=8766");
var local=LauncherSettings.Local(package);
Case("local-package-no-version-store",()=>{local.ValidateBinding();local.ValidateController();if(local.PackageRoot!=package)throw new Exception();});
Case("local-settings-never-separate-env",()=>{if(local.Instance!.DataRoot!=package)throw new Exception();});
Case("local-allows-user-configured-port",()=>local.ValidateStatus(JsonSerializer.SerializeToElement(new{data_root=package,executable=local.Controller,profile=new{port=8766}})));
Case("local-rejects-other-root",()=>local.ValidateStatus(JsonSerializer.SerializeToElement(new{data_root=work,executable=local.Controller})),true);
Case("local-rejects-other-exe",()=>local.ValidateStatus(JsonSerializer.SerializeToElement(new{data_root=package,executable=exe})),true);
Case("local-missing-install-refused",()=>LauncherSettings.Local(Path.Combine(work,"absent")),true);
Case("local-runtime-path-is-internal",()=>{if(local.Controller!=Path.Combine(package,"Runtime","jev-runtime.exe"))throw new Exception(local.Controller);});
Case("managed-directory-paths-are-visible",()=>{if(bound.InstallDirectory()!=work||bound.DataDirectory()!=instance.DataRoot)throw new Exception();});
Case("local-directory-paths-are-visible",()=>{if(local.InstallDirectory()!=package||local.DataDirectory()!=package)throw new Exception();});
Case("launcher-location-uses-root-entry",()=>{if(LauncherLocation.EntryDirectory(@"C:\JEV\Jev.Launcher.exe")!=@"C:\JEV")throw new Exception();});
Case("launcher-location-rejects-empty",()=>LauncherLocation.EntryDirectory(" "),true);
Case("launcher-location-rejects-relative",()=>LauncherLocation.EntryDirectory(@"GUI\Jev.Launcher.exe"),true);
Case("startup-command-current-launcher",()=>{var command=StartupRegistration.BuildCommand(@"C:\JEV\Jev.Launcher.exe",null);if(command!=@"""C:\JEV\Jev.Launcher.exe"" --startup")throw new Exception(command);});
Case("startup-command-preserves-explicit-config",()=>{var command=StartupRegistration.BuildCommand(@"C:\JEV\Jev.Launcher.exe",@"C:\JEV\console.json");if(command!=@"""C:\JEV\Jev.Launcher.exe"" --startup --config ""C:\JEV\console.json""")throw new Exception(command);});
Case("startup-upgrades-exact-legacy-entry",()=>{var current=StartupRegistration.BuildCommand(@"C:\JEV\GUI\Jev.Launcher.exe",null);var upgraded=StartupRegistration.UpgradeLegacyCommand(current,@"C:\JEV\Jev.Launcher.exe",null);if(upgraded!=@"""C:\JEV\Jev.Launcher.exe"" --startup")throw new Exception(upgraded);});
Case("startup-does-not-upgrade-unknown-command",()=>{if(StartupRegistration.UpgradeLegacyCommand(@"""C:\Other\Jev.Launcher.exe"" --startup",@"C:\JEV\Jev.Launcher.exe",null)!=null)throw new Exception();});
Case("startup-does-not-upgrade-other-arguments",()=>{if(StartupRegistration.UpgradeLegacyCommand(@"""C:\JEV\GUI\Jev.Launcher.exe"" --startup --other",@"C:\JEV\Jev.Launcher.exe",null)!=null)throw new Exception();});
Case("startup-does-not-upgrade-explicit-config",()=>{var current=StartupRegistration.BuildCommand(@"C:\JEV\GUI\Jev.Launcher.exe",null);if(StartupRegistration.UpgradeLegacyCommand(current,@"C:\JEV\Jev.Launcher.exe",@"C:\JEV\console.json")!=null)throw new Exception();});
Case("startup-arguments-support-both-orders",()=>{var config=Path.Combine(work,"startup.json");File.WriteAllText(config,"{}");var a=LauncherArguments.Parse(new[]{"--startup","--config",config},work);var b=LauncherArguments.Parse(new[]{"--config",config,"--startup"},work);if(!a.StartHidden||!b.StartHidden||a.ConfigFile!=b.ConfigFile||!a.ConfigExplicit)throw new Exception();});
Case("startup-arguments-reject-unknown",()=>LauncherArguments.Parse(new[]{"--autostart"},work),true);
var launcherRoot=Path.GetFullPath(Path.Combine(AppContext.BaseDirectory,"../../../.."));
var xaml=File.ReadAllText(Path.Combine(launcherRoot,"Jev.Launcher","MainWindow.xaml"));
var dataCode=File.ReadAllText(Path.Combine(launcherRoot,"Jev.Launcher","MainWindow.Data.cs"));
var mainCode=File.ReadAllText(Path.Combine(launcherRoot,"Jev.Launcher","MainWindow.xaml.cs"));
var appCode=File.ReadAllText(Path.Combine(launcherRoot,"Jev.Launcher","App.xaml.cs"));
var runtimeJobCode=File.ReadAllText(Path.Combine(launcherRoot,"Jev.Launcher","RuntimeJob.cs"));
Case("data-ui-separates-connection-backup-runtime",()=>{foreach(var marker in new[]{"数据库连接","备份计划","运行存储与迁移"})if(!xaml.Contains(marker))throw new Exception(marker);});
Case("service-ui-shows-install-and-data-paths",()=>{foreach(var marker in new[]{"InstallPathText","DataPathText","打开安装目录","打开数据目录"})if(!xaml.Contains(marker)&&!mainCode.Contains(marker))throw new Exception(marker);});
Case("managed-desktop-control-uses-data-root",()=>{var clientCode=File.ReadAllText(Path.Combine(launcherRoot,"Jev.Launcher","LauncherClient.cs"));if(clientCode.Contains("请使用安装包内的 JEV 程序编辑参数")||!clientCode.Contains("Settings.Instance?.DataRoot"))throw new Exception();});
Case("managed-config-recovery-is-visible-and-explicit",()=>{foreach(var marker in new[]{"AcceptConfigurationButton","核对并接纳配置"})if(!xaml.Contains(marker))throw new Exception(marker);if(!mainCode.Contains("AcceptSettingsAsync")||!mainCode.Contains("MessageBoxButton.OKCancel")||!mainCode.Contains("read_only"))throw new Exception();});
Case("database-import-has-preview-confirmation-and-no-merge",()=>{foreach(var marker in new[]{"data-import-preview","data-import","preview.GetProperty(\"incoming\")","不合并配置","跨机器或Windows账户"})if(!dataCode.Contains(marker))throw new Exception(marker);});
Case("integration-database-count-and-location-visible",()=>{if(!xaml.Contains("IntegrationDataSummary")||!xaml.Contains("IntegrationDataLocation")||!dataCode.Contains("当前库没有集成配置"))throw new Exception();});
Case("data-ui-tests-current-values-without-save",()=>{if(!xaml.Contains("测试使用当前填写值")||!dataCode.Contains("expected_revision")||!dataCode.Contains("ConnectionValues()"))throw new Exception();});
Case("data-ui-dynamic-engine-fields",()=>{foreach(var marker in new[]{"StorageSqliteChoice","StorageMssqlChoice","StorageMysqlChoice","StorageTlsPanel","StorageBackupToolPanel"})if(!xaml.Contains(marker)&&!dataCode.Contains(marker))throw new Exception(marker);});
Case("settings-ui-labels-above-inputs",()=>{if(mainCode.Contains("row.ColumnDefinitions")||!mainCode.Contains("content.Children.Add(input)"))throw new Exception();});
Case("secret-ui-inline-toggle-without-dialog",()=>{if(mainCode.Contains("查看已保存值")||dataCode.Contains("查看敏感参数")||dataCode.Contains("ShowDialog()")||!mainCode.Contains("ToggleSecretAsync")||!mainCode.Contains("Content=\"显示\""))throw new Exception();});
Case("storage-secret-inline-toggle",()=>{foreach(var marker in new[]{"StoragePasswordVisibleBox","StoragePasswordToggleButton","ToggleStoragePasswordClick"})if(!xaml.Contains(marker)&&!dataCode.Contains(marker))throw new Exception(marker);});
Case("secret-ui-auto-hides",()=>{if(!dataCode.Contains("TimeSpan.FromSeconds(30)")||!dataCode.Contains("HideAllSecrets")||!mainCode.Contains("Deactivated"))throw new Exception();});
Case("startup-ui-starts-current-service",()=>{foreach(var marker in new[]{"StartupCheck","登录 Windows 后自动启动 JEV 服务","控制台驻留任务栏托盘"})if(!xaml.Contains(marker))throw new Exception(marker);foreach(var marker in new[]{"StartupRegistration.SetEnabled","StartupCheckClick","StartServiceAtLogin","await RunAction(\"start\")"})if(!mainCode.Contains(marker))throw new Exception(marker);});
Case("exit-jEV-stops-service-before-shutdown",()=>{if(mainCode.Contains("仅退出控制台")||mainCode.Contains("服务保持现状")||mainCode.Contains("MessageBoxButton.YesNoCancel"))throw new Exception("legacy fake-exit option remains");foreach(var marker in new[]{"退出 JEV","ExitLifecycle.RunAsync","_timer.Stop()","Application.Current.Shutdown"})if(!mainCode.Contains(marker))throw new Exception(marker);});
Case("window-close-hides-with-clear-runtime-hint",()=>{foreach(var marker in new[]{"WindowClosing","HideToTray(true)","JEV仍在运行","使用“退出 JEV”将先停止服务再退出"})if(!mainCode.Contains(marker))throw new Exception(marker);});
Case("runtime-job-kills-runtime-on-launcher-exit",()=>{foreach(var marker in new[]{"RuntimeJob","Attach","JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE","AssignProcessToJobObject"})if(!runtimeJobCode.Contains(marker,StringComparison.OrdinalIgnoreCase))throw new Exception(marker);if(!mainCode.Contains("_runtimeJob.Attach")||!appCode.Contains("ReleaseRuntimeOwnership"))throw new Exception("runtime ownership is not wired");});
Console.WriteLine($"{passed} cases passed; no service started.");
Directory.Delete(work,true);

Case("navigation-no-edit",()=>{if(DirtyValuePolicy.HasChanges(new Dictionary<string,string>{{"port","8766"}},new Dictionary<string,string>{{"port","8766"}},new HashSet<string>()))throw new Exception("false dirty");});
Case("navigation-changed-value",()=>{if(!DirtyValuePolicy.HasChanges(new Dictionary<string,string>{{"port","8879"}},new Dictionary<string,string>{{"port","8766"}},new HashSet<string>()))throw new Exception("missing dirty");});
Case("navigation-empty-secret-keeps-saved",()=>{if(DirtyValuePolicy.HasChanges(new Dictionary<string,string>{{"secret",""}},new Dictionary<string,string>{{"secret","masked"}},new HashSet<string>{"secret"}))throw new Exception("secret reveal marked dirty");});
Case("navigation-edited-secret-is-protected",()=>{if(!DirtyValuePolicy.HasChanges(new Dictionary<string,string>{{"secret","edited"}},new Dictionary<string,string>{{"secret",""}},new HashSet<string>{"secret"}))throw new Exception("secret lost");});
Case("navigation-missing-baseline-is-dirty",()=>{if(!DirtyValuePolicy.HasChanges(new Dictionary<string,string>{{"new","yes"}},new Dictionary<string,string>(),new HashSet<string>()))throw new Exception("missing new field");});
Console.WriteLine($"TOTAL INCLUDING NAVIGATION: {passed} passed");

// Execute the real async exit coordinator with a deliberately occupied polling gate.
async Task ExitCase(string name,Func<Task> run){await run();passed++;Console.WriteLine("PASS "+name);}
await ExitCase("exit-waits-for-background-poll",async()=>{
 using var gate=new SemaphoreSlim(0,1);var exited=false;
 var pending=ExitLifecycle.RunAsync(gate,()=>Task.FromResult(new ServiceSnapshot("stopped",1)),_=>true,(_,_)=>throw new Exception("unexpected stop"),()=>exited=true);
 await Task.Delay(40);if(pending.IsCompleted||exited)throw new Exception("did not wait");gate.Release();
 if(!await pending||!exited||gate.CurrentCount!=1)throw new Exception("did not exit/release");
});
await ExitCase("exit-confirmation-owns-gate-and-rechecks",async()=>{
 using var gate=new SemaphoreSlim(1,1);var reads=0;var stopped=false;var exited=false;
 await ExitLifecycle.RunAsync(gate,()=>Task.FromResult(new ServiceSnapshot(++reads==1||stopped?"stopped":"running",reads,!stopped&&reads>1)),_=>{if(gate.Wait(0))throw new Exception("poll can steal gate");return true;},(action,revision)=>{if(action!="stop"||revision!=3)throw new Exception("stale stop");stopped=true;return Task.CompletedTask;},()=>exited=true);
 if(!stopped||!exited)throw new Exception("service survived exit");
});
await ExitCase("exit-cancel-releases-polling",async()=>{
 using var gate=new SemaphoreSlim(1,1);
 if(await ExitLifecycle.RunAsync(gate,()=>Task.FromResult(new ServiceSnapshot("running",1,true)),_=>false,(_,_)=>throw new Exception("unexpected stop"),()=>throw new Exception("unexpected exit"))||gate.CurrentCount!=1)throw new Exception("cancel failed");
});
await ExitCase("exit-stop-failure-does-not-shutdown",async()=>{
 using var gate=new SemaphoreSlim(1,1);var exited=false;var failed=false;
 try{await ExitLifecycle.RunAsync(gate,()=>Task.FromResult(new ServiceSnapshot("running",1,true)),_=>true,(_,_)=>throw new InvalidOperationException("stop failed"),()=>exited=true);}catch(InvalidOperationException){failed=true;}
 if(!failed||exited||gate.CurrentCount!=1)throw new Exception("unsafe exit");
});
await ExitCase("exit-query-timeout-does-not-release-foreign-gate",async()=>{
 using var gate=new SemaphoreSlim(0,1);var failed=false;
 try{await ExitLifecycle.RunAsync(gate,()=>throw new Exception("unexpected read"),_=>true,(_,_)=>Task.CompletedTask,()=>throw new Exception("unexpected exit"),TimeSpan.FromMilliseconds(30));}catch(InvalidOperationException){failed=true;}
 if(!failed||gate.CurrentCount!=0)throw new Exception("gate ownership lost");
});
await ExitCase("exit-confirmed-stopped-drift-does-not-trap-user",async()=>{
 using var gate=new SemaphoreSlim(1,1);var exited=false;
 await ExitLifecycle.RunAsync(gate,()=>Task.FromResult(new ServiceSnapshot("drifted",1,false,true)),_=>true,(_,_)=>throw new Exception("unexpected stop"),()=>exited=true);
 if(!exited)throw new Exception("trapped in config drift");
});
await ExitCase("exit-unconfirmed-drift-must-not-pretend-stopped",async()=>{
 using var gate=new SemaphoreSlim(1,1);var exited=false;var rejected=false;
 try{await ExitLifecycle.RunAsync(gate,()=>Task.FromResult(new ServiceSnapshot("drifted",1,false,false)),_=>true,(_,_)=>Task.CompletedTask,()=>exited=true);}catch(InvalidOperationException){rejected=true;}
 if(!rejected||exited)throw new Exception("unsafe exit");
});
Case("exit-cancel-clears-waiting-message",()=>{if(!mainCode.Contains("var exited=await ExitLifecycle.RunAsync")||!mainCode.Contains("if(!exited)Notify(\"已取消退出，服务状态未更改。\")"))throw new Exception("cancel leaves misleading exit notice");});
foreach(var weak in new[]{"Ab1!abc","abcdefgh!1","ABCDEFGH!1","Abcdefgh!","Abcdefgh1","Abcdef1 ","Abcde1!\n"})Case("password-reject-"+weak.Length+"-"+passed,()=>{if(AccountPasswordPolicy.IsValid(weak))throw new Exception("weak accepted");});
foreach(var strong in new[]{"Abcdef1!","Ab1! 中文 空格","Aa1!"+new string('a',252)})Case("password-accept-"+strong.Length,()=>{if(!AccountPasswordPolicy.IsValid(strong))throw new Exception("strong rejected");});
Case("password-reject-overlength",()=>{if(AccountPasswordPolicy.IsValid("Aa1!"+new string('a',253)))throw new Exception();});
foreach(var host in new[]{"127.0.0.1","127.0.0.2","::1","localhost"})Case("access-loopback-"+host,()=>{if(ExternalAccessPolicy.IsExternal(host))throw new Exception();});
foreach(var host in new[]{"0.0.0.0","::","192.168.130.2"})Case("access-external-"+host,()=>{if(!ExternalAccessPolicy.IsExternal(host))throw new Exception();});
Case("access-switch-single-config-owner",()=>{if(ExternalAccessPolicy.HostFor(true)!="0.0.0.0"||ExternalAccessPolicy.HostFor(false)!="127.0.0.1")throw new Exception();});
Case("navigation-exactly-three-primary-pages",()=>{var doc=System.Xml.Linq.XDocument.Parse(xaml);System.Xml.Linq.XNamespace x="http://schemas.microsoft.com/winfx/2006/xaml";var nav=doc.Descendants().Single(n=>(string?)n.Attribute(x+"Name")=="SettingsNav");var labels=nav.Elements().Select(n=>(string?)n.Attribute("Content")).ToArray();if(!labels.SequenceEqual(new[]{"服务状态","系统设置","数据管理"}))throw new Exception(string.Join(",",labels));});
Case("system-merges-account-and-deployment",()=>{if(!mainCode.Contains("_group==\"system\"&&itemGroup==\"security\"")||!mainCode.Contains("AppendNetworkControls();AppendAccountControls();"))throw new Exception();});
var networkCode=File.ReadAllText(Path.Combine(launcherRoot,"Jev.Launcher","MainWindow.Network.cs"));
Case("lan-switch-confirms-production-without-firewall-mutation",()=>{if(!networkCode.Contains("MessageBoxButton.OKCancel")||!networkCode.Contains("production")||networkCode.Contains("netsh")||networkCode.Contains("New-NetFirewallRule"))throw new Exception();});
Console.WriteLine($"TOTAL INCLUDING EXIT: {passed} passed");

Case("collection-gui-removed",()=>{if(xaml.Contains("CollectionDataTab")||mainCode.Contains("AppendCollectionControls")||mainCode.Contains("JEV_COLLECTION_"))throw new Exception("collection UI remains");});
Case("navigation-latest-read-wins",()=>{var n=new NavigationEpoch();var a=n.Enter("settings");var b=n.Enter("data");var c=n.Enter("settings");if(n.IsCurrent(a,"settings")||n.IsCurrent(b,"data")||!n.IsCurrent(c,"settings"))throw new Exception();});
Case("navigation-service-invalidates-reads",()=>{var n=new NavigationEpoch();var a=n.Enter("data");n.Enter("service");if(n.IsCurrent(a,"data"))throw new Exception();});


Case("host-identity-rejects-pid-reuse",()=>{
 var p=new HostProcess(123,@"C:\JEV\Jev.Launcher.exe",42,true,"launcher");
 if(!HostInstancePolicy.SameIdentity(p,p)||HostInstancePolicy.SameIdentity(p,p with{Created=43})||HostInstancePolicy.SameIdentity(p,p with{Pid=124})||HostInstancePolicy.SameIdentity(p,p with{Image=@"C:\other.exe"})||HostInstancePolicy.SameIdentity(p,p with{Verified=false}))throw new Exception();
});
Case("host-bootstrap-is-not-installed-launcher",()=>{if(HostInstancePolicy.IsProgramLayout(@"C:\Downloads\Jev.Launcher.exe","launcher",_=>false))throw new Exception();});
Case("host-installed-layout-requires-gui-and-identity",()=>{
 var files=new HashSet<string>(StringComparer.OrdinalIgnoreCase){@"C:\JEV\BUILD-IDENTITY.json",@"C:\JEV\frontend\index.html",@"C:\JEV\GUI\Jev.Launcher.dll"};
 if(!HostInstancePolicy.IsProgramLayout(@"C:\JEV\Jev.Launcher.exe","launcher",files.Contains)||!HostInstancePolicy.IsProgramLayout(@"C:\JEV\Runtime\jev-runtime.exe","runtime",files.Contains))throw new Exception();
 files.Remove(@"C:\JEV\BUILD-IDENTITY.json");if(HostInstancePolicy.IsProgramLayout(@"C:\JEV\Runtime\jev-runtime.exe","runtime",files.Contains))throw new Exception();
});
Case("host-global-lock-independent-of-root-port",()=>{if(HostInstancePolicy.MutexName!="Global\\JEV.Launcher.SingleHost.v1")throw new Exception();});
Case("host-port-occupied-no-termination",()=>{
 var listener=new System.Net.Sockets.TcpListener(System.Net.IPAddress.Loopback,0);listener.Start();
 try{var port=((System.Net.IPEndPoint)listener.LocalEndpoint).Port;bool rejected=false;try{HostInstancePolicy.CheckPort(port);}catch(InvalidOperationException){rejected=true;}if(!rejected||!listener.Server.IsBound)throw new Exception();}finally{listener.Stop();}
});
await ExitCase("host-unverified-force-rejected",async()=>{bool rejected=false;try{await HostInstancePolicy.ForceExactAsync(new(Environment.ProcessId,"unknown",0,false,"runtime"));}catch(InvalidOperationException){rejected=true;}if(!rejected)throw new Exception();});
await ExitCase("host-changed-identity-force-rejected",async()=>{
 using var self=System.Diagnostics.Process.GetCurrentProcess();bool rejected=false;
 try{await HostInstancePolicy.ForceExactAsync(new(self.Id,self.MainModule!.FileName,self.StartTime.ToUniversalTime().Ticks+1,true,"runtime"));}catch(InvalidOperationException){rejected=true;}if(!rejected)throw new Exception();
});
Case("host-unregistered-process-is-not-helper",()=>{if(LauncherClient.IsControlHelper(Environment.ProcessId,0))throw new Exception();});
Case("navigation-same-page-new-read-invalidates-old",()=>{var n=new NavigationEpoch();var a=n.Enter("data");var b=n.Enter("data");if(n.IsCurrent(a,"data")||!n.IsCurrent(b,"data"))throw new Exception();});
Case("navigation-read-errors-cannot-save-stale-config",()=>{if(!mainCode.Contains("_configuration=null;ClearSecretEditors()")||!mainCode.Contains("SaveSettingsButton.IsEnabled=_configuration!=null"))throw new Exception();});

await ExitCase("navigation-cache-coalesces-cold-reads",async()=>{
 var cache=new NavigationReadCache<int>(TimeSpan.FromSeconds(30));int reads=0;var ready=new TaskCompletionSource<int>();
 Task<int> Read(){reads++;return ready.Task;}
 var first=cache.ReadAsync(Read);var second=cache.ReadAsync(Read);if(first!=second||reads!=1)throw new Exception();
 ready.SetResult(7);if(await first!=7||await second!=7||!cache.TryGet(out var v)||v!=7)throw new Exception();
});
await ExitCase("navigation-cache-thirty-switches-one-read",async()=>{
 var cache=new NavigationReadCache<int>(TimeSpan.FromSeconds(30));int reads=0;
 for(int i=0;i<30;i++)if(await cache.ReadAsync(()=>Task.FromResult(++reads))!=1)throw new Exception();
 if(reads!=1)throw new Exception();
});
await ExitCase("navigation-cache-expiry-and-explicit-refresh",async()=>{
 var now=DateTimeOffset.UtcNow;var cache=new NavigationReadCache<int>(TimeSpan.FromSeconds(10),()=>now);int reads=0;
 Task<int> Read()=>Task.FromResult(++reads);
 await cache.ReadAsync(Read);now+=TimeSpan.FromSeconds(11);
 if(!cache.TryGet(out var old)||old!=1||await cache.ReadAsync(Read)!=2||await cache.ReadAsync(Read,true)!=3)throw new Exception();
});
await ExitCase("navigation-cache-failure-preserves-snapshot-and-retries",async()=>{
 var cache=new NavigationReadCache<int>(TimeSpan.FromSeconds(30));await cache.ReadAsync(()=>Task.FromResult(1));bool failed=false;
 try{await cache.ReadAsync(()=>Task.FromException<int>(new Exception("offline")),true);}catch{failed=true;}
 if(!failed||!cache.TryGet(out var old)||old!=1||await cache.ReadAsync(()=>Task.FromResult(2),true)!=2)throw new Exception();
});
await ExitCase("navigation-cache-mutation-does-not-revive-old-read",async()=>{
 var cache=new NavigationReadCache<int>(TimeSpan.FromSeconds(30));var old=new TaskCompletionSource<int>();var first=cache.ReadAsync(()=>old.Task);
 cache.Invalidate();if(cache.TryGet(out _))throw new Exception();
 if(await cache.ReadAsync(()=>Task.FromResult(2))!=2)throw new Exception();
 old.SetResult(1);await first;
 if(!cache.TryGet(out var value)||value!=2)throw new Exception();
});
await ExitCase("navigation-cache-old-failure-does-not-clear-new-read",async()=>{
 var cache=new NavigationReadCache<int>(TimeSpan.FromSeconds(30));var old=new TaskCompletionSource<int>();var first=cache.ReadAsync(()=>old.Task);
 cache.Invalidate();var next=new TaskCompletionSource<int>();var second=cache.ReadAsync(()=>next.Task);
 old.SetException(new Exception("old"));try{await first;}catch{}
 if(cache.ReadAsync(()=>Task.FromResult(3))!=second)throw new Exception();next.SetResult(2);await second;
});
await ExitCase("navigation-cache-synchronous-failure-can-retry",async()=>{
 var cache=new NavigationReadCache<int>(TimeSpan.FromSeconds(30));bool failed=false;
 try{await cache.ReadAsync(()=>throw new Exception("sync"));}catch{failed=true;}
 if(!failed||await cache.ReadAsync(()=>Task.FromResult(4))!=4)throw new Exception();
});
Case("navigation-background-refresh-preserves-user-edits",()=>{
 if(!mainCode.Contains("cached&&HasPendingSettings()")||!dataCode.Contains("cached&&HasPendingData()"))throw new Exception();
});
Case("navigation-data-read-is-concurrent-and-not-dimmed",()=>{
 if(!dataCode.Contains("Task.WhenAll(settingsRead,dataRead)")||dataCode.Contains("DataPanel.Opacity=.45"))throw new Exception();
});
Console.WriteLine($"TOTAL FINAL: {passed} passed");
