[CmdletBinding()]
param(
 [string]$Tag = 'v0.3.15',
 [string]$Repository = 'hdsas2980-cmyk/JEV-TOOL',
 [string]$BootstrapExe = '',
 [string]$UpdateServer = '',
 [int]$Port = 8766,
 [int]$InstallTimeoutSeconds = 720,
 [switch]$Keep
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$Root = Join-Path $env:TEMP ('jev-online-current-dir-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $Root | Out-Null
$Remote = Join-Path $Root 'remote-Jev.Launcher.exe'
$SettingsFile = Join-Path $Root 'launcher.settings.json'
try {
 if ($BootstrapExe) { Copy-Item -LiteralPath (Resolve-Path -LiteralPath $BootstrapExe).Path -Destination $Remote }
 else {
  gh release download $Tag --repo $Repository --pattern Jev.Launcher.exe --dir $Root
  if ($LASTEXITCODE -ne 0) { throw '无法下载在线启动器。' }
  Rename-Item -LiteralPath (Join-Path $Root 'Jev.Launcher.exe') -NewName (Split-Path $Remote -Leaf)
 }
 $BootstrapBytes=(Get-Item -LiteralPath $Remote).Length
 if($BootstrapBytes -le 0 -or $BootstrapBytes -gt 15MB){throw "下载的 Jev.Launcher.exe 不是小体积在线引导程序：$([math]::Round($BootstrapBytes/1MB,2)) MiB。拒绝启动。"}
 $Occupied=Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object -First 1
 if($Occupied){throw "测试端口 $Port 已被占用（PID=$($Occupied.OwningProcess)），为避免把已有服务误判为下载成功，已停止测试。"}
 $Arguments = @();if($UpdateServer){$Arguments += '--update-server';$Arguments += $UpdateServer}
 $Launch = @{ FilePath = $Remote; WorkingDirectory = $Root; WindowStyle = 'Hidden' }
 if ($Arguments.Count) { $Launch.ArgumentList = $Arguments }
 Start-Process @Launch | Out-Null
 $Deadline = (Get-Date).AddSeconds($InstallTimeoutSeconds)
 do {
  Start-Sleep -Seconds 2
  $Ready = (Test-Path -LiteralPath (Join-Path $Root 'bootstrap-state.json')) -and (Test-Path -LiteralPath $SettingsFile)
  if ($Ready) {
   try {
    $Response = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/v1/workspace/status" -TimeoutSec 3
    $Ready = $Response.ready -eq $true
   } catch { $Ready = $false }
  }
 } while (-not $Ready -and (Get-Date) -lt $Deadline)
 if (-not $Ready) { throw '在线当前目录首次安装未在超时内就绪。' }

 $Config = Get-Content -LiteralPath $SettingsFile -Raw | ConvertFrom-Json
 $DesktopRaw = & $Config.controller --root $Config.installed_instance.data_root --desktop-control settings
 if ($LASTEXITCODE -ne 0) { throw '受管参数读取进程失败。' }
 $Desktop = $DesktopRaw | ConvertFrom-Json
 if (-not $Desktop.ok) { throw "受管参数读取返回失败：$($Desktop.error)" }
 $Entries = @(Get-ChildItem -LiteralPath $Root -Force | Select-Object Name,Mode,Length)

 $StatusRaw = & $Config.controller --release-store $Config.store --release-control (@{action='status';profile=$Config.installed_instance.profile} | ConvertTo-Json -Compress)
 $Status = $StatusRaw | ConvertFrom-Json
 $SavedMode = ($Desktop.result.items | Where-Object key -eq 'JEV_DEPLOYMENT_PROFILE').value
 if (!$Status.ok -or $Status.result.status -ne 'running' -or $SavedMode -notin @('production','development') -or
    $SavedMode -ne $Status.result.profile.deployment_profile -or $SavedMode -ne $Response.deployment_profile) {
  throw '系统设置、桌面状态和服务实际部署模式不一致。'
 }
 $Revision = $Status.result.profile.revision
 & $Config.controller --release-store $Config.store --release-control (@{action='stop';profile=$Config.installed_instance.profile;revision=$Revision} | ConvertTo-Json -Compress) | Out-Null
 Start-Sleep -Seconds 2
 Get-CimInstance Win32_Process | Where-Object {
  $_.Name -eq 'Jev.Launcher.exe' -and $_.ExecutablePath -and $_.ExecutablePath.StartsWith($Root,[StringComparison]::OrdinalIgnoreCase)
 } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
 $Listening = [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
 [pscustomobject]@{
  root = $Root
  remote_sha256 = (Get-FileHash -LiteralPath $Remote -Algorithm SHA256).Hash.ToLowerInvariant()
  entries = $Entries
  release_id = $Config.installed_instance.release_id
  install_root = Split-Path $Config.store -Parent
  data_root = $Config.installed_instance.data_root
  deployment_profile = $SavedMode
  settings_ok = $Desktop.ok
  settings_items = @($Desktop.result.items).Count
  update_server = $UpdateServer
  port_listening_after_stop = $Listening
 }
} finally {
 Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
  $_.Name -eq 'Jev.Launcher.exe' -and $_.ExecutablePath -and $_.ExecutablePath.StartsWith($Root,[StringComparison]::OrdinalIgnoreCase)
 } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
 if (-not $Keep -and (Test-Path -LiteralPath $Root)) {
  Start-Sleep -Milliseconds 500
  Remove-Item -LiteralPath $Root -Recurse -Force -ErrorAction SilentlyContinue
 }
}
