[CmdletBinding()]
param(
 [switch]$HistoricalRollback,
 [string]$DotNet = "",
 [string]$ReleaseStore = "",
 [Parameter(Mandatory=$true)][string]$ControllerReleaseId,
 [Parameter(Mandatory=$true)][string]$InstalledProfile
)
# Frozen historical WPF tooling. Not a supported current release path.
if (-not $HistoricalRollback) { throw 'WPF已退役；仅历史回滚维护可显式指定-HistoricalRollback。正式构建使用Electron。' }
if (-not $ReleaseStore) { $ReleaseStore = Join-Path $PSScriptRoot "..\backend\release-store" }
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$env:DOTNET_CLI_TELEMETRY_OPTOUT = "1"
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE = "false"
if (-not $DotNet) {
 $Pinned = Join-Path $env:LOCALAPPDATA 'JEV-BuildTools\dotnet-10.0.100\dotnet.exe'
 $DotNet = if (Test-Path -LiteralPath $Pinned) { $Pinned } else { (Get-Command dotnet -ErrorAction Stop).Source }
}
$ReleaseStore = (Resolve-Path -LiteralPath $ReleaseStore).Path
if (-not $ControllerReleaseId -or $ControllerReleaseId -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$' -or $ControllerReleaseId.Contains('..')) { throw '没有有效受管控制器版本，请先构建Python候选。' }
$Manifest = Join-Path $ReleaseStore "releases\$ControllerReleaseId\manifest.json"
$Payload = Join-Path $ReleaseStore "releases\$ControllerReleaseId\payload"
$Controller = Join-Path $Payload "Runtime\jev-runtime.exe"
if (-not (Test-Path -LiteralPath $Controller)) { $Controller = Join-Path $Payload "jev-workspace.exe" }
if (-not (Test-Path -LiteralPath $Controller)) { throw '控制器EXE不存在。' }
if ($InstalledProfile -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$' -or $InstalledProfile.Contains('..')) { throw '必须显式提供唯一安装绑定，不能搜索或默认选取。' }
$StateJson = & $Controller --release-store $ReleaseStore --release-control (@{action='status';profile=$InstalledProfile}|ConvertTo-Json -Compress)
if ($LASTEXITCODE -ne 0) { throw '无法验证当前实例，停止生成绑定。' }
$StateEnvelope = $StateJson | ConvertFrom-Json
if (-not $StateEnvelope.ok) { throw '实例状态核验失败。' }
$State = $StateEnvelope.result
if ($State.profile.release_id -ne $ControllerReleaseId -or $State.status -ne 'stopped') { throw '绑定只允许明确已停止的当前安装；不会自动切换或停服。' }
$CurrentManifest = Get-Content -LiteralPath $Manifest -Raw | ConvertFrom-Json
if ($State.profile.content_hash -ne $CurrentManifest.content_hash) { throw '安装身份不一致。' }
$Output = Join-Path $PSScriptRoot 'dist\Jev.Launcher'
& $DotNet publish (Join-Path $PSScriptRoot 'Jev.Launcher\Jev.Launcher.csproj') -c Release -o $Output --self-contained false --nologo
if ($LASTEXITCODE -ne 0) { throw 'WPF启动壳构建失败。若已有GUI运行，请正常退出后再构建。' }
$Settings = @{
 format='jev-service-console-v1';
 installed_instance=@{profile=$InstalledProfile;release_id=$State.profile.release_id;content_hash=$State.profile.content_hash;data_root=$State.data_root;host=$State.profile.host;port=$State.profile.port;test_only=$State.profile.test_only};
 store=$ReleaseStore; controller=$Controller;
 controller_sha256=(Get-FileHash -LiteralPath $Controller -Algorithm SHA256).Hash.ToLowerInvariant();
 controller_manifest=$Manifest;
 controller_manifest_sha256=(Get-FileHash -LiteralPath $Manifest -Algorithm SHA256).Hash.ToLowerInvariant()
}
$Settings | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $Output 'launcher.settings.json') -Encoding utf8
Write-Output "WPF控制台：$(Join-Path $Output 'Jev.Launcher.exe')"
Write-Output '只绑定当前单一实例；无候选列表/切换能力，没有复制Python/.NET运行时或启动业务服务。'
