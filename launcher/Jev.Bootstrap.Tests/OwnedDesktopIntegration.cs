using Jev.Bootstrap;
using System.Text.Json.Nodes;
using System.Security.Cryptography;

static class OwnedDesktopIntegration
{
 public static async Task Run(string package)
 {
  var root=Path.Combine(Path.GetTempPath(),"jev-owned-install-"+Guid.NewGuid().ToString("N"));Directory.CreateDirectory(root);
  var layout=InstallLayout.ForExecutable(Path.Combine(root,"Jev.Launcher.exe"));
  var listener=new System.Net.Sockets.TcpListener(System.Net.IPAddress.Loopback,0);listener.Start();var port=((System.Net.IPEndPoint)listener.LocalEndpoint).Port;listener.Stop();
  var handler=new ReleaseHandler(package);handler.Manifest=handler.BuildManifest("owned-r1",port);
  using var http=new HttpClient(handler){Timeout=TimeSpan.FromMinutes(10)};using var progress=new NullProgress();
  var launches=0;var automaticStarts=0;var completed=false;
  void Gui(string release,BootstrapOptions options){
   launches++;var controller=new ManagedController(layout,layout.Controller(release));var status=controller.Status("production");
   if(!DesktopProbe.Stopped(status))throw new Exception("installer left detached Runtime before GUI handoff");
   if(!options.StartService)return;
   using var owned=DesktopProbe.Open(layout.Controller(release),layout.DataRoot("production"));
   if(owned.Call("start").GetProperty("status").GetString()!="running")throw new Exception("GUI cannot acquire new owned Runtime");
   owned.StopAndClose();automaticStarts++;
  }
  var app=new BootstrapApplication(layout,http,progress,new Uri("https://github.com/hdsas2980-cmyk/JEV-TOOL/releases/latest/download/jev-release-manifest.json"),Gui,TimeSpan.FromSeconds(2));
  try{
   handler.FailHealth=true;var rejected=false;try{await app.RunAsync(new BootstrapOptions(false,null));}catch(InvalidOperationException){rejected=true;}
   if(!rejected||BootstrapState.Load(layout.StateFile)!=null||launches!=0)throw new Exception("failed first install committed or launched");
   var controller=new ManagedController(layout,layout.Controller("owned-r1"));if(!DesktopProbe.Stopped(controller.Status("production")))throw new Exception("failed probe left Runtime");
   Console.WriteLine("PASS owned-install-health-failure-stops-probe-without-GUI");
   handler.FailHealth=false;await app.RunAsync(new BootstrapOptions(false,null));
   if(launches!=1||automaticStarts!=1||BootstrapState.Load(layout.StateFile)?.CurrentReleaseId!="owned-r1")throw new Exception("first install did not hand off owned start");
   Console.WriteLine("PASS owned-install-health-stop-GUI-reacquire");
   // Durable marker survives failed update and rollback; never touches user data.
   var marker=Path.Combine(layout.DataRoot("production"),"integration-acceptance-marker.txt");File.WriteAllText(marker,"isolated durable marker");var digest=Hash(marker);
   handler.Manifest=handler.BuildManifest("owned-r2",port);handler.FailHealth=true;rejected=false;
   try{await app.RunAsync(new BootstrapOptions(false,null,UpdateRequested:true));}catch(InvalidOperationException){rejected=true;}
   if(!rejected||BootstrapState.Load(layout.StateFile)?.CurrentReleaseId!="owned-r1"||launches!=2||automaticStarts!=2||Hash(marker)!=digest)throw new Exception("failed upgrade did not restore old owned GUI/data");
   Console.WriteLine("PASS owned-failed-update-rolls-back-without-detached-Runtime");
   handler.FailHealth=false;await app.RunAsync(new BootstrapOptions(false,null,UpdateRequested:true));
   if(BootstrapState.Load(layout.StateFile)?.CurrentReleaseId!="owned-r2"||launches!=3||automaticStarts!=3||Hash(marker)!=digest)throw new Exception("owned update handoff/data mismatch");
   Console.WriteLine("PASS owned-update-health-stop-GUI-start-preserves-data");
   handler.FailHealth=true;await app.RunAsync(new BootstrapOptions(false,null));
   if(launches!=4||automaticStarts!=3)throw new Exception("normal local open unexpectedly starts service");
   Console.WriteLine("PASS owned-normal-open-remains-local-no-auto-start");completed=true;
  }catch(Exception error){Console.Error.WriteLine("Owned install failure (fixture retained): "+root+"\n"+error);throw;}
  finally{if(completed){
   var state=BootstrapState.Load(layout.StateFile);
   if(state!=null){var controller=new ManagedController(layout,layout.Controller(state.CurrentReleaseId));if(!DesktopProbe.Stopped(controller.Status(state.Profile)))throw new Exception("owned integration did not stop; preserving evidence at "+root);}
   // Delete only the newly created fixture tree after verifying it is stopped.
   var canonical=Path.GetFullPath(root);if(Path.GetDirectoryName(canonical)!=Path.GetFullPath(Path.GetTempPath()).TrimEnd(Path.DirectorySeparatorChar)||!Path.GetFileName(canonical).StartsWith("jev-owned-install-"))throw new Exception("fixture path mismatch");
   if(Directory.EnumerateFileSystemEntries(root,"*",SearchOption.AllDirectories).Any(p=>(File.GetAttributes(p)&FileAttributes.ReparsePoint)!=0))throw new Exception("fixture contains reparse points");
   foreach(var file in Directory.EnumerateFiles(root,"*",SearchOption.AllDirectories))File.SetAttributes(file,FileAttributes.Normal);Directory.Delete(root,true);
  }}
 }
 static string Hash(string path)=>Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path)));
}
