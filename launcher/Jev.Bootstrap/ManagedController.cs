using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Jev.Bootstrap;

public sealed class ManagedController(InstallLayout layout,string executable)
{
 public JsonElement Call(JsonObject request,int timeoutSeconds=180)
 {
  if(layout.Modern){Directory.CreateDirectory(layout.Store);var marker=Path.Combine(layout.Store,"installation.json");if(!File.Exists(marker))File.WriteAllText(marker,"{\"format\":\"jev-installation-v2\"}");}
  if(!File.Exists(executable))throw new InvalidOperationException("JEV内部运行时缺失。");
  var info=new ProcessStartInfo(executable){UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8,WorkingDirectory=Path.GetDirectoryName(executable)!};
  info.ArgumentList.Add("--release-store");info.ArgumentList.Add(layout.Store);info.ArgumentList.Add("--release-control");info.ArgumentList.Add(request.ToJsonString());
  foreach(var key in new List<string>(info.Environment.Keys))if(key.StartsWith("JEV_",StringComparison.OrdinalIgnoreCase)||key.StartsWith("NX_",StringComparison.OrdinalIgnoreCase)||key.StartsWith("DINGTALK_",StringComparison.OrdinalIgnoreCase)||key.StartsWith("PYTHON",StringComparison.OrdinalIgnoreCase))info.Environment.Remove(key);
  info.Environment["PYTHONUTF8"]="1";
  using var process=Process.Start(info)??throw new InvalidOperationException("无法启动JEV版本控制器。");var output=process.StandardOutput.ReadToEndAsync();var error=process.StandardError.ReadToEndAsync();
  if(!process.WaitForExit(timeoutSeconds*1000)){try{process.Kill(true);}catch{}throw new InvalidOperationException("JEV版本控制操作超时。");}
  var text=output.GetAwaiter().GetResult();_ = error.GetAwaiter().GetResult();
  using var doc=JsonDocument.Parse(text);var root=doc.RootElement;if(!root.GetProperty("ok").GetBoolean())throw new InvalidOperationException(root.GetProperty("error").GetString());return root.GetProperty("result").Clone();
 }
 public JsonElement Status(string profile)=>Call(new JsonObject{{"action","status"},{"profile",profile}},30);
 public ManagedProfile ProfileFromStatus(string profile)
 {
  return ReadProfile(Status(profile));
 }
 public static ManagedProfile ReadProfile(JsonElement status)
 {
  var p=ManagedProfile.Parse(status.GetProperty("profile"));return p with {DataRoot=status.GetProperty("data_root").GetString()!};
 }
 public void WriteLauncherConfig(ManagedProfile profile)
 {
  var controller=layout.Controller(profile.ReleaseId);var manifest=layout.Manifest(profile.ReleaseId);
  var root=new JsonObject{
   ["format"]="jev-service-console-v1",["store"]=layout.Store,["controller"]=controller,["controller_sha256"]=Hash(controller),["controller_manifest"]=manifest,["controller_manifest_sha256"]=Hash(manifest),["user_launcher"]=layout.BootstrapExecutable,
   ["installed_instance"]=new JsonObject{{"profile",profile.Name},{"release_id",profile.ReleaseId},{"content_hash",profile.ContentHash},{"data_root",profile.DataRoot},{"host",profile.Host},{"port",profile.Port},{"test_only",profile.TestOnly}}
  };
  Directory.CreateDirectory(Path.GetDirectoryName(layout.ConfigFile)!);var temp=layout.ConfigFile+".tmp";File.WriteAllText(temp,root.ToJsonString(new JsonSerializerOptions{WriteIndented=true}),new UTF8Encoding(false));File.Move(temp,layout.ConfigFile,true);
 }
 private static string Hash(string path){using var stream=File.OpenRead(path);return Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();}
}
