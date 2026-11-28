[CmdletBinding()]
param([string]$Output=(Join-Path $PSScriptRoot 'dist\bootstrap'),[string]$DotNet='')
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$env:DOTNET_CLI_TELEMETRY_OPTOUT='1'
if(-not $DotNet){$DotNet=(Get-Command dotnet -ErrorAction Stop).Source}
& $DotNet run --project (Join-Path $PSScriptRoot 'Jev.Bootstrap.Tests\Jev.Bootstrap.Tests.csproj') -c Release --nologo
if($LASTEXITCODE -ne 0){throw '在线引导程序测试失败。'}
New-Item -ItemType Directory -Force -Path $Output|Out-Null
& $DotNet publish (Join-Path $PSScriptRoot 'Jev.Bootstrap\Jev.Bootstrap.csproj') -c Release -o $Output -p:BootstrapNativeAot=true --nologo
if($LASTEXITCODE -ne 0){throw '在线引导程序NativeAOT发布失败。'}
$Exe=Join-Path $Output 'Jev.Launcher.exe'
if(-not(Test-Path -LiteralPath $Exe)){throw '在线引导程序不存在。'}
$Size=(Get-Item -LiteralPath $Exe).Length
if($Size -gt 15MB){throw "在线引导程序超过15MiB：$Size"}
Get-ChildItem -LiteralPath $Output -File | Where-Object Name -ne 'Jev.Launcher.exe' | Remove-Item -Force
Write-Output ([pscustomobject]@{Path=$Exe;Bytes=$Size;Sha256=(Get-FileHash $Exe -Algorithm SHA256).Hash.ToLowerInvariant()})
