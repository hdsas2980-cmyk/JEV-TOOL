[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][ValidateSet('inventory','status','verify','start','stop','select','rollback','set-port','acknowledge-config')][string]$Action,
 [string]$Profile = 'gateway-qa',
 [string]$ReleaseId = '',
 [int]$Revision = -1,
 [int]$Port = 0,
 [string]$SettingsFile = (Join-Path $PSScriptRoot '..\launcher\dist\Jev.Launcher\launcher.settings.json')
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$Settings=Get-Content -LiteralPath $SettingsFile -Raw|ConvertFrom-Json
if((Get-FileHash -LiteralPath $Settings.controller_manifest -Algorithm SHA256).Hash -ne $Settings.controller_manifest_sha256){throw '控制器清单漂移，拒绝执行。'}
$Manifest=Get-Content -LiteralPath $Settings.controller_manifest -Raw|ConvertFrom-Json
$Payload=[IO.Path]::GetFullPath((Split-Path $Settings.controller -Parent))
$ManifestPayload=[IO.Path]::GetFullPath((Join-Path (Split-Path $Settings.controller_manifest -Parent) 'payload'))
if($Payload -ne $ManifestPayload){throw '控制器不属于锁定版本。'}
$Expected=[Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
foreach($row in $Manifest.files){
 if($row.path.Contains('..') -or $row.path.Contains(':') -or $row.path.Contains('\') -or $row.path.StartsWith('/')){throw '控制器路径无效。'}
 $Path=[IO.Path]::GetFullPath((Join-Path $Payload $row.path))
 if(-not $Path.StartsWith($Payload+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)){throw '控制器路径越界。'}
 if(-not $Expected.Add($Path)){throw '清单含重复路径。'}
 $Item=Get-Item -LiteralPath $Path
 if($Item.Length -ne $row.bytes){throw '控制器文件大小漂移。'}
 for($Parent=$Item.Directory;$null -ne $Parent;$Parent=$Parent.Parent){if(($Parent.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0){throw '控制器目录含重解析点。'}}
 if(($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0){throw '控制器包含重解析点。'}
 if((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $row.sha256){throw '控制器依赖漂移，拒绝执行。'}
}
foreach($Item in Get-ChildItem -LiteralPath $Payload -Recurse -Force){
 if(($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0){throw '控制器存在重解析点。'}
 if(-not $Item.PSIsContainer -and -not $Expected.Contains($Item.FullName)){throw '控制器存在清单外文件。'}
}
if((Get-FileHash -LiteralPath $Settings.controller -Algorithm SHA256).Hash -ne $Settings.controller_sha256){throw '控制器EXE漂移，拒绝执行。'}
$Request=@{action=$Action}
if($Action -notin @('inventory','verify')){$Request.profile=$Profile}
if($Action -in @('start','stop','select','rollback','set-port','acknowledge-config')){if($Revision -lt 1){throw '变更操作必须先查看status，显式传入当前-Revision。'};$Request.revision=$Revision}
if($Action -in @('select','verify')){if(-not $ReleaseId){throw '需要-ReleaseId。'};$Request.release_id=$ReleaseId}
if($Action -eq 'set-port'){$Request.port=$Port}
& $Settings.controller --release-store $Settings.store --release-control ($Request|ConvertTo-Json -Compress)
exit $LASTEXITCODE
