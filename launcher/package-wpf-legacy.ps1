[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Bundle,[string]$DotNet="",[switch]$HistoricalRollback)
# Frozen historical WPF tooling. Not a supported current release path.
if (-not $HistoricalRollback) { throw 'WPF已退役；仅历史回滚维护可显式指定-HistoricalRollback。正式构建使用Electron。' }
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$env:DOTNET_CLI_TELEMETRY_OPTOUT='1'
if (-not $DotNet) {
 $Pinned=Join-Path $env:LOCALAPPDATA 'JEV-BuildTools\dotnet-10.0.100\dotnet.exe'
 $DotNet=if(Test-Path -LiteralPath $Pinned){$Pinned}else{(Get-Command dotnet -ErrorAction Stop).Source}
}
$Bundle=(Resolve-Path -LiteralPath $Bundle).Path
if(-not (Test-Path -LiteralPath (Join-Path $Bundle 'Runtime\jev-runtime.exe'))){throw '必须指定包含内部Python运行时的完整后端包。'}
$Output=Join-Path $Bundle 'GUI'
$RootLauncher=Join-Path $Bundle 'Jev.Launcher.exe'
if(Test-Path -LiteralPath $RootLauncher){throw '根目录启动器已存在，拒绝覆盖已交付版本。'}
if(Test-Path -LiteralPath $Output){throw 'GUI目录已存在，拒绝覆盖已交付版本。'}
& $DotNet run --project (Join-Path $PSScriptRoot 'Jev.Launcher.Tests\Jev.Launcher.Tests.csproj') -c Release --nologo
if($LASTEXITCODE -ne 0){throw 'GUI测试失败。'}
& $DotNet publish (Join-Path $PSScriptRoot 'Jev.Launcher\Jev.Launcher.csproj') -c Release -r win-x64 --self-contained true -o $Output "-p:JevRootLauncherPath=$RootLauncher" --nologo
if($LASTEXITCODE -ne 0){throw 'GUI发布失败。'}
if(-not (Test-Path -LiteralPath $RootLauncher) -or (Test-Path -LiteralPath (Join-Path $Output 'Jev.Launcher.exe'))){throw '唯一启动入口布局不正确。'}
@'
JEV

唯一用户启动入口：双击根目录 Jev.Launcher.exe 打开控制台。普通打开不自动启动服务。
GUI目录仅保存.NET运行时和程序依赖；Runtime目录保存内部Python服务组件。两者都由主程序管理，请勿单独移动或直接启动。
主机地址、端口、部署选项、JWT有效期、数据库连接与备份由GUI管理，保存在数据目录 jev.env。账户与密码重置由GUI管理，身份哈希位于.auth，不再使用API Key或开发免登录。
Web模块参数保存在统一业务数据库；旧模块环境值仅首次导入，后续以数据库为准。
左侧导航为服务状态、系统设置、数据管理。系统设置合并账户与部署，包含外部访问开关；启用后保存并重启生效，不自动修改防火墙。新设密码至少8位，须含大小写字母、数字和符号。
GUI只管理所在安装目录，不提供候选切换。关闭窗口仅收起托盘并明确提示服务仍在运行。
可在服务页启用当前用户登录自启动；登录后自动启动当前JEV。托盘或界面的“退出JEV”会先正常停止服务；服务未确认停止时主程序拒绝退出。
敏感参数在原输入框内显示/隐藏；默认遮盖，显示30秒后或窗口失焦自动隐藏。
数据管理支持核心库/缓存整理、手动/自动备份与核验；独立JEV_SC.db属于持久数据，始终纳入备份。GUI不再提供采集存储参数或初始化入口；既有采集配置与数据保留，未来由Web统一管理。
MSSQL/MySQL支持连接测试、停服迁移切换、按当前引擎原生备份和安全回退到SQLite；所有高风险操作均要求显式确认并逐表核验。
Windows x64；GUI已包含.NET桌面运行时，不需要另外安装.NET。
'@ | Set-Content -LiteralPath (Join-Path $Bundle 'JEV-GUI.txt') -Encoding utf8
