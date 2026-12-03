[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Bundle,[Parameter(Mandatory=$true)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$ProductVersion)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$Bundle=(Resolve-Path -LiteralPath $Bundle).Path
if(-not(Test-Path -LiteralPath (Join-Path $Bundle 'Runtime\jev-runtime.exe'))){throw '缺少内部Python运行时，不能生成完整Electron候选。'}
foreach($name in @('Jev.Launcher.exe','GUI','resources','JEV-DESKTOP.json')){if(Test-Path -LiteralPath (Join-Path $Bundle $name)){throw "拒绝覆盖已有桌面组件：$name"}}
$Source=Join-Path $PSScriptRoot 'Jev.Desktop'
& npm.cmd test --prefix $Source
if($LASTEXITCODE -ne 0){throw 'Electron桌面协议回归未通过。'}
$Parent=Split-Path $Bundle -Parent
$Scratch=Join-Path $Parent ('.electron-'+[guid]::NewGuid().ToString('N'))
try {
 & node (Join-Path $Source 'scripts\package.mjs') $Scratch $ProductVersion
 if($LASTEXITCODE -ne 0){throw 'Electron编译及图标/安全fuse验证失败。'}
 $Artifact=Join-Path $Scratch 'JEV-win32-x64'
 $Items=@(Get-ChildItem -LiteralPath $Artifact -Force)
 foreach($Item in $Items){if(Test-Path -LiteralPath (Join-Path $Bundle $Item.Name)){throw "桌面文件与核心文件冲突：$($Item.Name)"}}
 $ResolvedArtifact=(Resolve-Path -LiteralPath $Artifact).Path
 if(-not $ResolvedArtifact.StartsWith([IO.Path]::GetFullPath($Scratch)+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)){throw '桌面构建目录越界。'}
 if(Get-ChildItem -LiteralPath $Artifact -Force -Recurse | Where-Object {($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0} | Select-Object -First 1){throw '桌面构建内容含重解析点。'}
 foreach($Item in $Items){Move-Item -LiteralPath $Item.FullName -Destination (Join-Path $Bundle $Item.Name)}
 Copy-Item -LiteralPath (Join-Path $Scratch 'artifact-verification.json') -Destination (Join-Path $Parent 'ELECTRON-VERIFICATION.json')
 $Guide=@(
 'JEV', '',
 '唯一用户入口：Jev.Launcher.exe。Python服务位于Runtime，业务前端位于frontend；resources和相邻DLL是Electron桌面依赖，请勿拆分移动。',
 '服务状态、系统设置、数据管理由本机主程序提供；采集、集成、OCR和网关业务在Web管理。',
 '普通打开不自动启动服务；当前用户登录自启会启动服务。关闭窗口收至托盘；退出JEV须先确认所属服务停止。',
 '主机配置保存在数据目录jev.env，账户密码采用本地.auth身份存储；业务参数由Python写入核心数据库。',
 '新密码至少8位且包含大小写、数字和符号。数据库导入先预览、后确认，迁移/回退需停服。',
 '本机只允许一个JEV实例。不会接管未知进程或因另一个版本占用端口而强杀其他程序。')
 Set-Content -LiteralPath (Join-Path $Bundle 'JEV-GUI.txt') -Value $Guide -Encoding utf8
} finally {
 if(Test-Path -LiteralPath $Scratch){
  $Resolved=(Resolve-Path -LiteralPath $Scratch).Path
  if([IO.Path]::GetDirectoryName($Resolved) -ne [IO.Path]::GetFullPath($Parent) -or [IO.Path]::GetFileName($Resolved) -notmatch '^\.electron-[a-f0-9]{32}$'){throw '桌面临时目录越界，拒绝删除。'}
  if((Get-Item -LiteralPath $Resolved).Attributes -band [IO.FileAttributes]::ReparsePoint){throw '桌面临时目录为重解析点。'}
  if(Get-ChildItem -LiteralPath $Resolved -Recurse -Force | Where-Object {($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0} | Select-Object -First 1){throw '桌面临时目录包含重解析点。'}
  Remove-Item -LiteralPath $Resolved -Recurse -Force
 }
}
