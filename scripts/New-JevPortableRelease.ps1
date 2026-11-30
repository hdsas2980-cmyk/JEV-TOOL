[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][string]$Bundle,
 [Parameter(Mandatory=$true)][string]$OutputZip,
 [ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$Bundle=(Resolve-Path -LiteralPath $Bundle).Path
foreach($required in @('Runtime\jev-runtime.exe','Jev.Launcher.exe','frontend\index.html','BUILD-IDENTITY.json')){if(-not(Test-Path -LiteralPath (Join-Path $Bundle $required))){throw "完整包缺少 $required"}}
$OutputZip=[IO.Path]::GetFullPath($OutputZip);New-Item -ItemType Directory -Force -Path ([IO.Path]::GetDirectoryName($OutputZip))|Out-Null
if(Test-Path -LiteralPath $OutputZip){throw '发布文件已存在，拒绝覆盖。'}
$Stage=Join-Path ([IO.Path]::GetDirectoryName($OutputZip)) ('.portable-'+[guid]::NewGuid().ToString('N'))
$Root=Join-Path $Stage 'jev-workspace';New-Item -ItemType Directory -Force -Path $Root|Out-Null
$Excluded=@('.auth','backups','JEV_SC.db','JEV_SC.db-wal','JEV_SC.db-shm','.logs','.jev-service.lock','.jev-desktop.lock','jev.env.lock','sqlite.db','sqlite.db-wal','sqlite.db-shm','cache.db','cache.db-wal','cache.db-shm','SHA256SUMS.json')
try{
 Get-ChildItem -LiteralPath $Bundle -Force | Where-Object {$_.Name -notin $Excluded} | ForEach-Object {Copy-Item -LiteralPath $_.FullName -Destination $Root -Recurse -Force}
 @'
# JEV在线/便携发布模板。首次使用在本机控制台设置用户名和密码。
JEV_CONFIG_VERSION=1
JEV_DEPLOYMENT_PROFILE=production
JEV_HOST=127.0.0.1
JEV_PORT=8766
JEV_COOKIE_SECURE=false
JEV_JWT_TTL_SECONDS=1800
JEV_COLLECTION_ENGINE=sqlite
JEV_OCR_WARMUP=false
JEV_ATTENDANCE_SCHEDULER_ENABLED=false
JEV_ATTENDANCE_SCHEDULER_RUN_ON_STARTUP=false
JEV_ATTENDANCE_PEOPLE_INTERVAL_SECONDS=86400
JEV_ATTENDANCE_RECORD_INTERVAL_SECONDS=3600
JEV_ATTENDANCE_RECORD_LOOKBACK_DAYS=2
JEV_DINGTALK_APP_KEY=
JEV_DINGTALK_APP_SECRET=
JEV_GATEWAY_ENABLED=true
JEV_GATEWAY_ALLOW_WRITES=false
'@ | Set-Content -LiteralPath (Join-Path $Root 'jev.env') -Encoding utf8
 if($Version){
  $PublicState=[ordered]@{product='JEV';version=$Version;distribution_scope='public_clean_install';history_database_included=$false;account_setup='GUI_local_password_reset';upgrade_policy='preserve_existing_data_root';real_business_acceptance='not_performed';build_identity='BUILD-IDENTITY.json'}
  $PublicState|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $Root 'DELIVERY-STATE.json') -Encoding utf8
 }
 $Rows=Get-ChildItem -LiteralPath $Root -File -Recurse -Force | Sort-Object FullName | ForEach-Object {[pscustomobject]@{path=$_.FullName.Substring($Root.Length+1).Replace('\','/');bytes=$_.Length;sha256=(Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()}}
 $Rows|ConvertTo-Json -Depth 3|Set-Content -LiteralPath (Join-Path $Root 'SHA256SUMS.json') -Encoding utf8
 foreach($name in ($Excluded|Where-Object{$_ -ne 'SHA256SUMS.json'})){if(Test-Path -LiteralPath (Join-Path $Root $name)){throw "便携包仍包含运行数据：$name"}}
 Compress-Archive -LiteralPath $Root -DestinationPath $OutputZip -CompressionLevel Optimal
 $Hash=(Get-FileHash -LiteralPath $OutputZip -Algorithm SHA256).Hash.ToLowerInvariant();Set-Content -LiteralPath ($OutputZip+'.sha256') -Value "$Hash  $([IO.Path]::GetFileName($OutputZip))" -Encoding ascii
 [pscustomobject]@{Path=$OutputZip;Bytes=(Get-Item $OutputZip).Length;Sha256=$Hash;Files=$Rows.Count}
}finally{
 if(Test-Path -LiteralPath $Stage){
  $ResolvedStage=(Resolve-Path -LiteralPath $Stage).Path
  $ExpectedParent=(Resolve-Path -LiteralPath ([IO.Path]::GetDirectoryName($OutputZip))).Path
  if([IO.Path]::GetDirectoryName($ResolvedStage) -ne $ExpectedParent -or [IO.Path]::GetFileName($ResolvedStage) -notmatch '^\.portable-[a-f0-9]{32}$'){throw '临时目录超出发布范围，拒绝清理。'}
  if((Get-Item -LiteralPath $ResolvedStage).Attributes -band [IO.FileAttributes]::ReparsePoint){throw '临时目录是重解析点，拒绝清理。'}
  if(Get-ChildItem -LiteralPath $ResolvedStage -Force -Recurse | Where-Object {($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0} | Select-Object -First 1){throw '临时目录含重解析点，拒绝清理。'}
  Remove-Item -LiteralPath $ResolvedStage -Recurse -Force
 }
}
