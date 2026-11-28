namespace Jev.Bootstrap;

public sealed record InstallLayout(string Root,string BootstrapExecutable,string Store,string Downloads,string Staging,string ConfigFile,string StateFile)
{
 public static InstallLayout ForExecutable(string executable)
 {
  if(string.IsNullOrWhiteSpace(executable)||!Path.IsPathFullyQualified(executable))throw new InvalidOperationException("无法确定JEV引导程序所在目录。");
  var root=Path.GetDirectoryName(Path.GetFullPath(executable))??throw new InvalidOperationException("JEV引导程序路径无效。");
  return new InstallLayout(root,Path.Combine(root,"Jev.Launcher.exe"),Path.Combine(root,"store"),Path.Combine(root,"downloads"),Path.Combine(root,"staging"),Path.Combine(root,"launcher.settings.json"),Path.Combine(root,"bootstrap-state.json"));
 }
 public InstallLayout WithConfig(string? config)=>config==null?this:this with {ConfigFile=Path.GetFullPath(config)};
 public bool IsStableExecutable(string path)=>Path.GetFullPath(path).Equals(Path.GetFullPath(BootstrapExecutable),StringComparison.OrdinalIgnoreCase);
 public string ReleasePayload(string releaseId)=>Path.Combine(Store,"releases",releaseId,"payload");
 public string Controller(string releaseId)=>Path.Combine(ReleasePayload(releaseId),"Runtime","jev-runtime.exe");
 public string Gui(string releaseId)=>Path.Combine(ReleasePayload(releaseId),"Jev.Launcher.exe");
 public string Manifest(string releaseId)=>Path.Combine(Store,"releases",releaseId,"manifest.json");
}
