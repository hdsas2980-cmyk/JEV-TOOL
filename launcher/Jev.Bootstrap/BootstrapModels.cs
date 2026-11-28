using System.Text.Json;
using System.Text.RegularExpressions;

namespace Jev.Bootstrap;

public sealed record BootstrapOptions(bool Startup, string? ConfigFile)
{
 public static BootstrapOptions Parse(string[] args)
 {
  var startup=false;string? config=null;
  for(var i=0;i<args.Length;i++)
  {
   if(args[i]=="--startup")startup=true;
   else if(args[i]=="--config"&&i+1<args.Length&&config==null)config=Path.GetFullPath(args[++i]);
   else throw new InvalidOperationException("仅支持 --startup 与 --config <配置文件>。");
  }
  return new BootstrapOptions(startup,config);
 }
 public string[] ForwardArguments()=>ConfigFile==null?(Startup?["--startup"]:[]):Startup?["--startup","--config",ConfigFile]:["--config",ConfigFile];
}

public sealed record OnlineAsset(string Name,Uri Url,long Bytes,string Sha256,string? Component=null)
{
 public static OnlineAsset Parse(JsonElement value,string? component=null)
 {
  var name=value.GetProperty("name").GetString()??"";
  var urlText=value.GetProperty("url").GetString()??"";
  var sha=value.GetProperty("sha256").GetString()?.ToLowerInvariant()??"";
  var bytes=value.GetProperty("bytes").GetInt64();
  if(!Regex.IsMatch(name,@"^[A-Za-z0-9][A-Za-z0-9._-]{0,159}$")||!name.EndsWith(".zip",StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("发布资产名称无效。");
  if(!Uri.TryCreate(urlText,UriKind.Absolute,out var url)||url.Scheme!="https"||url.Host is not ("github.com" or "objects.githubusercontent.com"))throw new InvalidOperationException("发布资产必须来自GitHub HTTPS。");
  if(bytes<=0||!Regex.IsMatch(sha,"^[0-9a-f]{64}$"))throw new InvalidOperationException("发布资产大小或SHA-256无效。");
  return new OnlineAsset(name,url,bytes,sha,component);
 }
}

public sealed record OnlineManifest(string Version,string ReleaseId,string Profile,int Port,string MinimumBootstrapVersion,OnlineAsset FullPackage,IReadOnlyList<OnlineAsset> Components)
{
 public static OnlineManifest Parse(string json)
 {
  using var doc=JsonDocument.Parse(json,new JsonDocumentOptions{MaxDepth=16});var root=doc.RootElement;
  if(root.GetProperty("format").GetString()!="jev-online-channel-v1"||root.GetProperty("channel").GetString()!="stable")throw new InvalidOperationException("在线发布清单格式无效。");
  var version=root.GetProperty("version").GetString()??"";var release=root.GetProperty("release_id").GetString()??"";
  var profile=root.GetProperty("profile").GetString()??"";var port=root.GetProperty("port").GetInt32();
  var minimum=root.GetProperty("minimum_bootstrap_version").GetString()??"";
  if(!Regex.IsMatch(version,@"^\d+\.\d+\.\d+$")||!Regex.IsMatch(minimum,@"^\d+\.\d+\.\d+$"))throw new InvalidOperationException("在线版本号无效。");
  if(!Regex.IsMatch(release,@"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")||release.Contains(".."))throw new InvalidOperationException("发布版本标识无效。");
  if(!Regex.IsMatch(profile,@"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")||profile.Contains("..")||port<1024||port>65535)throw new InvalidOperationException("安装配置无效。");
  var full=OnlineAsset.Parse(root.GetProperty("full_package"));var components=new List<OnlineAsset>();var names=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
  if(root.TryGetProperty("components",out var rows))foreach(var row in rows.EnumerateArray())
  {
   var component=row.GetProperty("component").GetString()??"";
   if(!Regex.IsMatch(component,@"^[a-z][a-z0-9-]{0,39}$")||!names.Add(component)||row.TryGetProperty("required",out var required)&&!required.GetBoolean())throw new InvalidOperationException("组件清单无效。");
   components.Add(OnlineAsset.Parse(row,component));
  }
  if(components.Count>16)throw new InvalidOperationException("组件数量超出限制。");
  return new OnlineManifest(version,release,profile,port,minimum,full,components);
 }
}

public sealed record BootstrapState(string CurrentReleaseId,string? PreviousReleaseId,string Profile,string ConfigFile)
{
 public static BootstrapState? Load(string path)
 {
  if(!File.Exists(path))return null;
  using var doc=JsonDocument.Parse(File.ReadAllText(path));var root=doc.RootElement;
  if(root.GetProperty("format").GetString()!="jev-bootstrap-state-v1")throw new InvalidOperationException("本机安装状态格式无效。");
  return new BootstrapState(root.GetProperty("current_release_id").GetString()!,root.TryGetProperty("previous_release_id",out var p)&&p.ValueKind!=JsonValueKind.Null?p.GetString():null,root.GetProperty("profile").GetString()!,Path.GetFullPath(root.GetProperty("config_file").GetString()!));
 }
 public void Save(string path)
 {
  Directory.CreateDirectory(Path.GetDirectoryName(path)!);var temp=path+".tmp";
  File.WriteAllText(temp,$$"""{"format":"jev-bootstrap-state-v1","current_release_id":{{Json(CurrentReleaseId)}},"previous_release_id":{{(PreviousReleaseId==null?"null":Json(PreviousReleaseId))}},"profile":{{Json(Profile)}},"config_file":{{Json(ConfigFile)}}}""");
  File.Move(temp,path,true);
 }
 internal static string Json(string value)=>'"'+JsonEncodedText.Encode(value).ToString()+'"';
}

public sealed record ManagedProfile(string Name,string ReleaseId,string ContentHash,string DataRoot,string Host,int Port,bool TestOnly,int Revision,string? PreviousReleaseId)
{
 public static ManagedProfile Parse(JsonElement value)=>new(value.GetProperty("name").GetString()!,value.GetProperty("release_id").GetString()!,value.GetProperty("content_hash").GetString()!,value.TryGetProperty("data_root",out var d)?d.GetString()??"":"",value.GetProperty("host").GetString()!,value.GetProperty("port").GetInt32(),value.GetProperty("test_only").GetBoolean(),value.GetProperty("revision").GetInt32(),value.TryGetProperty("previous_release_id",out var p)&&p.ValueKind!=JsonValueKind.Null?p.GetString():null);
}
