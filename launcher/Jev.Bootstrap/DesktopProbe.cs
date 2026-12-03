using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Jev.Bootstrap;

// A protocol client only. Python owns the machine lease, Job and Runtime lifecycle.
public sealed class DesktopProbe : IDisposable
{
 private readonly Process process;
 private readonly string root;
 private int next=1;
 private bool failed,closed,disposed;
 private readonly DesktopProtocolReader reader;
 private DesktopProbe(Process owned,string dataRoot){process=owned;root=dataRoot;reader=new DesktopProtocolReader(process.StandardOutput);_ = DrainErrors();}
 public static DesktopProbe Open(string executable,string dataRoot)
 {
  if(!Path.IsPathFullyQualified(executable)||!Path.IsPathFullyQualified(dataRoot))throw new InvalidOperationException("安装探测路径必须为绝对路径。");
  var info=new ProcessStartInfo(executable){UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,StandardInputEncoding=new UTF8Encoding(false),StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8,WorkingDirectory=dataRoot};
  foreach(var key in info.Environment.Keys.ToArray())if(key.StartsWith("JEV_",StringComparison.OrdinalIgnoreCase)||key.StartsWith("NX_",StringComparison.OrdinalIgnoreCase)||key.StartsWith("DINGTALK_",StringComparison.OrdinalIgnoreCase)||key.StartsWith("PYTHON",StringComparison.OrdinalIgnoreCase))info.Environment.Remove(key);
  info.Environment["PYTHONUTF8"]="1";
  info.ArgumentList.Add("--root");info.ArgumentList.Add(dataRoot);info.ArgumentList.Add("--desktop-host-session");
  var probe=new DesktopProbe(Process.Start(info)??throw new InvalidOperationException("无法启动受管安装探测。"),Path.GetFullPath(dataRoot));
  try{var hello=probe.Read(0);if(hello.GetProperty("host_protocol").GetInt32()!=1||!Same(hello.GetProperty("root").GetString(),probe.root))throw new InvalidOperationException("安装探测根目录或协议不一致。");return probe;}
  catch{probe.Dispose();throw;}
 }
 private async Task DrainErrors(){try{var buffer=new char[4096];while(await process.StandardError.ReadAsync(buffer)>0){}}catch{}}
 private static bool Same(string? left,string right)=>left!=null&&Path.IsPathFullyQualified(left)&&Path.GetFullPath(left).Equals(Path.GetFullPath(right),StringComparison.OrdinalIgnoreCase);
 private JsonElement Read(int id)
 {
  try{
   var line=reader.ReadAsync(TimeSpan.FromSeconds(90)).GetAwaiter().GetResult();
   using var doc=JsonDocument.Parse(line);var message=doc.RootElement;
   if(message.GetProperty("id").GetInt32()!=id||!message.GetProperty("ok").GetBoolean())throw new InvalidOperationException();
   return message.GetProperty("result").Clone();
  }catch{failed=true;throw new InvalidOperationException("安装主机探测未完成；未接管已有服务，也不会重试未知结果操作。");}
 }
 public JsonElement Call(string action)
 {
  if(failed||closed||action is not ("status" or "start" or "stop" or "close"))throw new InvalidOperationException("不允许的安装主机探测操作。");
  try{var id=next++;process.StandardInput.WriteLine(new JsonObject{{"id",id},{"action",action}}.ToJsonString());process.StandardInput.Flush();return Read(id);}
  catch{failed=true;throw;}
 }
 public void StopAndClose()
 {
  var before=Call("status");RequireRoot(before);
  if(!Stopped(before))Call("stop");
  var after=Call("status");RequireRoot(after);
  if(!Stopped(after))throw new InvalidOperationException("安装健康探测服务未确认停止，未交给主程序。");
  if(!Call("close").GetProperty("closed").GetBoolean())throw new InvalidOperationException("安装主机会话未确认关闭。");
  process.StandardInput.Close();if(!process.WaitForExit(15000))throw new DesktopProbeCleanupException();closed=true;
 }
 private void RequireRoot(JsonElement state){if(!Same(state.GetProperty("root").GetString(),root))throw new InvalidOperationException("安装探测服务所属目录不一致。");}
 public static bool Stopped(JsonElement state)=>state.GetProperty("status").GetString()=="stopped"&&state.GetProperty("pid").ValueKind==JsonValueKind.Null;
 public void Dispose()
 {
  if(disposed)return;disposed=true;
  // EOF causes only this probe's Python Job to close; never kill by name or PID.
  try{process.StandardInput.Close();}catch{}
  try{if(!process.WaitForExit(65000))throw new DesktopProbeCleanupException();}
  finally{process.Dispose();}
 }
}

public static class DesktopLifecycle
{
 public const string MinimumBootstrapVersion="0.3.0";
 public static void RequireSame(bool expected,string installed){if(OwnsRuntime(installed)!=expected)throw new InvalidOperationException("安装前后桌面生命周期声明不一致；拒绝启动或静默降级。");}
 public static bool OwnsRuntime(string payload)
 {
  var file=Path.Combine(payload,"JEV-DESKTOP.json");
  if(!File.Exists(file)){
   if(File.Exists(Path.Combine(payload,"resources","app.asar")))throw new InvalidOperationException("Electron组件缺少生命周期声明，拒绝按旧启动方式运行。");
   return false;
  }
  if(new FileInfo(file).Length>65536||(File.GetAttributes(file)&FileAttributes.ReparsePoint)!=0)throw new InvalidOperationException("桌面生命周期声明无效。");
  using var doc=JsonDocument.Parse(File.ReadAllText(file));var value=doc.RootElement;
  if(value.GetProperty("format").GetString()!="jev-desktop-v1"||value.GetProperty("ui").GetString()!="electron"||value.GetProperty("host_protocol").GetInt32()!=1||value.GetProperty("runtime_lifecycle").GetString()!="owned-runtime"||value.GetProperty("minimum_bootstrap_version").GetString()!=MinimumBootstrapVersion)throw new InvalidOperationException("桌面生命周期协议不支持。");
  return true;
 }
}

// A cleanup failure is not an ordinary install failure: never start rollback
// while ownership of the previous probe is still unresolved.
public sealed class DesktopProbeCleanupException : InvalidOperationException
{
 public DesktopProbeCleanupException():base("安装探测进程尚未确认退出，已停止交接及回退，请保留现场核对。"){}
}

// Bound memory before accepting a complete line, including peers that never send LF.
public sealed class DesktopProtocolReader(TextReader input,int maxBytes=2*1024*1024)
{
 private readonly char[] buffer=new char[4096];
 private int offset,count;
 public async Task<string> ReadAsync(TimeSpan timeout)
 {
  using var cancellation=new CancellationTokenSource(timeout);
  var text=new StringBuilder();
  while(true){
   if(offset==count){count=await input.ReadAsync(buffer.AsMemory(),cancellation.Token).AsTask().WaitAsync(cancellation.Token);offset=0;if(count==0)throw new InvalidDataException("安装探测响应提前结束。");}
   var newline=Array.IndexOf(buffer,'\n',offset,count-offset);var end=newline<0?count:newline;
   if(text.Length+end-offset>maxBytes)throw new InvalidDataException("安装探测响应超限。");
   text.Append(buffer,offset,end-offset);offset=end;
   if(newline<0)continue;
   offset++;var result=text.ToString().TrimEnd('\r');
   if(Encoding.UTF8.GetByteCount(result)>maxBytes)throw new InvalidDataException("安装探测响应超限。");
   return result;
  }
 }
}
