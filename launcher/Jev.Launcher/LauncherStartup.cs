using System;
using System.IO;
using Microsoft.Win32;

namespace Jev.Launcher;

public static class LauncherLocation
{
 // AppContext.BaseDirectory is GUI (the managed payload); ProcessPath is the root entry EXE.
 public static string EntryDirectory(string? executable)
 {
  if(string.IsNullOrWhiteSpace(executable)||!Path.IsPathFullyQualified(executable))
   throw new InvalidOperationException("无法确定启动器安装目录；请从安装根目录启动 Jev.Launcher.exe。");
  return Path.GetDirectoryName(Path.GetFullPath(executable))??throw new InvalidOperationException("启动器路径无效。");
 }
}

public sealed record LauncherArguments(string ConfigFile,bool ConfigExplicit,bool StartHidden)
{
 public static LauncherArguments Parse(string[] args,string baseDirectory)
 {
  var config=Path.GetFullPath(Path.Combine(baseDirectory,"launcher.settings.json"));
  var explicitConfig=false;var startHidden=false;
  for(var i=0;i<args.Length;i++)
  {
   switch(args[i])
   {
    case "--startup":
     startHidden=true;
     break;
    case "--config":
     if(explicitConfig||i+1>=args.Length)throw new InvalidOperationException("--config必须且只能指定一个配置文件。");
     config=Path.GetFullPath(args[++i]);explicitConfig=true;
     break;
    default:
     throw new InvalidOperationException("仅支持 --startup 与 --config <配置文件>。");
   }
  }
  if(explicitConfig&&!File.Exists(config))throw new InvalidOperationException("指定配置文件不存在。");
  return new LauncherArguments(config,explicitConfig,startHidden);
 }
}

public static class StartupRegistration
{
 private const string RegistryPath=@"Software\Microsoft\Windows\CurrentVersion\Run";
 private const string ValueName="JEV Launcher";

 public static string BuildCommand(string executable,string? configFile)
 {
  if(string.IsNullOrWhiteSpace(executable))throw new ArgumentException("缺少Launcher程序路径。",nameof(executable));
  var command=Quote(Path.GetFullPath(executable))+" --startup";
  if(!string.IsNullOrWhiteSpace(configFile))command+=" --config "+Quote(Path.GetFullPath(configFile));
  return command;
 }

 public static string? UpgradeLegacyCommand(string? current,string executable,string? configFile)
 {
  if(configFile!=null||!Path.GetFileName(executable).Equals("Jev.Launcher.exe",StringComparison.OrdinalIgnoreCase))return null;
  var legacy=Path.Combine(LauncherLocation.EntryDirectory(executable),"GUI","Jev.Launcher.exe");
  return string.Equals(current,BuildCommand(legacy,null),StringComparison.OrdinalIgnoreCase)?BuildCommand(executable,null):null;
 }

 public static bool MigrateLegacyEntry(string executable,string? configFile)
 {
  using var read=Registry.CurrentUser.OpenSubKey(RegistryPath,false);
  var before=read?.GetValue(ValueName) as string;
  var upgraded=UpgradeLegacyCommand(before,executable,configFile);
  if(upgraded==null)return false;
  using var write=Registry.CurrentUser.OpenSubKey(RegistryPath,true)??throw new InvalidOperationException("无法更新旧版开机启动入口。");
  if(!string.Equals(write.GetValue(ValueName) as string,before,StringComparison.Ordinal))
   throw new InvalidOperationException("开机启动配置已变化，未覆盖。");
  write.SetValue(ValueName,upgraded,RegistryValueKind.String);return true;
 }

 public static bool IsEnabled(string executable,string? configFile)
 {
  using var key=Registry.CurrentUser.OpenSubKey(RegistryPath,false);
  return string.Equals(key?.GetValue(ValueName) as string,BuildCommand(executable,configFile),StringComparison.OrdinalIgnoreCase);
 }

 public static void SetEnabled(bool enabled,string executable,string? configFile)
 {
  using var key=Registry.CurrentUser.CreateSubKey(RegistryPath,true)??throw new InvalidOperationException("无法打开当前用户开机启动配置。");
  if(enabled)key.SetValue(ValueName,BuildCommand(executable,configFile),RegistryValueKind.String);
  else key.DeleteValue(ValueName,false);
 }

 private static string Quote(string value)
 {
  if(value.Contains('"'))throw new InvalidOperationException("启动路径包含不支持的引号字符。");
  return '"'+value+'"';
 }
}
