[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$OutputDirectory)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$Project=Join-Path $PSScriptRoot 'Jev.Bootstrap\Jev.Bootstrap.csproj'
$OutputDirectory=[IO.Path]::GetFullPath($OutputDirectory)
if(Test-Path -LiteralPath $OutputDirectory){throw '启动入口输出目录已存在，拒绝覆盖。'}
& dotnet publish $Project -c Release -p:BootstrapNativeAot=true -o $OutputDirectory | Out-Host
if($LASTEXITCODE -ne 0){throw 'JEV 启动入口编译失败。'}
$Exe=Join-Path $OutputDirectory 'Jev.Launcher.exe'
if(-not(Test-Path -LiteralPath $Exe -PathType Leaf) -or (Get-Item -LiteralPath $Exe).Length -gt 15MB){throw '缺少独立 JEV 启动入口。'}
$Exe
