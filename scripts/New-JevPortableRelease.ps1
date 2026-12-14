[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][string]$Bundle,
 [Parameter(Mandatory=$true)][string]$OutputZip,
 [Parameter(Mandatory=$true)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version,
 [string]$BootstrapExe,
 [string]$Python = (Join-Path $PSScriptRoot '..\backend\.venv\Scripts\python.exe')
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$Bundle=(Resolve-Path -LiteralPath $Bundle).Path
$SourceDatabase=Join-Path $Bundle 'sqlite.db'
$Prepared=Join-Path $Bundle '.installation\prepared.json'
if(Test-Path -LiteralPath $Prepared -PathType Leaf){
 $Descriptor=Get-Content -LiteralPath $Prepared -Raw|ConvertFrom-Json
 if($Descriptor.format -ne 'jev-prepared-install-v1' -or $Descriptor.release_id -notmatch '^release-\d{8}-\d{6}$'){throw '预装候选身份不正确。'}
 $SourceDatabase=Join-Path $Bundle 'data\sqlite.db'
 $Bundle=Join-Path $Bundle "app\$($Descriptor.release_id)\payload"
}
foreach($required in @('Runtime\jev-runtime.exe','Jev.Launcher.exe','frontend\index.html','BUILD-IDENTITY.json')){if(-not(Test-Path -LiteralPath (Join-Path $Bundle $required) -PathType Leaf)){throw "完整包缺少 $required"}}
if(-not(Test-Path -LiteralPath $SourceDatabase -PathType Leaf)){throw '完整包缺少配置数据库。'}
$Build=Get-Content -LiteralPath (Join-Path $Bundle 'BUILD-IDENTITY.json') -Raw|ConvertFrom-Json
if($Build.release_id -notmatch '^release-\d{8}-\d{6}$' -or $Build.product_version -ne $Version){throw '公开包必须使用匹配的构建和产品版本。'}
$env:PYTHONPATH=Join-Path $PSScriptRoot '..\backend\src'
$OutputZip=[IO.Path]::GetFullPath($OutputZip);New-Item -ItemType Directory -Force -Path ([IO.Path]::GetDirectoryName($OutputZip))|Out-Null
if(Test-Path -LiteralPath $OutputZip){throw '发布文件已存在，拒绝覆盖。'}
$Stage=Join-Path ([IO.Path]::GetDirectoryName($OutputZip)) ('.portable-'+[guid]::NewGuid().ToString('N'))
$Root=Join-Path $Stage 'sanitized-payload';New-Item -ItemType Directory -Force -Path $Root|Out-Null
$InstallRoot=Join-Path $Stage 'jev-workspace'
$Excluded=@('initial-data','PUBLIC-DATABASE.json','.auth','backups','JEV_SC.db','JEV_SC.db-wal','JEV_SC.db-shm','.logs','.jev-service.lock','.jev-desktop.lock','jev.env.lock','sqlite.db','sqlite.db-wal','sqlite.db-shm','cache.db','cache.db-wal','cache.db-shm','SHA256SUMS.json')
$PublicFiles=@('Jev.Launcher.exe','BUILD-IDENTITY.json','SOURCE-STATE.json','JEV-DESKTOP.json','JEV-GUI.txt','DELIVERY-STATE.json','SIGNING-STATUS.json','SBOM.cyclonedx.json','RUNTIME-CONTENTS.json','requirements-production.lock','README.md','LICENSE','LICENSES.chromium.html','gateway-editor-third-party-notices.txt','Set-JevProductionAcl.ps1','chrome_100_percent.pak','chrome_200_percent.pak','d3dcompiler_47.dll','dxcompiler.dll','electron_wer.dll','ffmpeg.dll','icudtl.dat','resources.pak','snapshot_blob.bin','v8_context_snapshot.bin','version','vk_swiftshader.dll','vk_swiftshader_icd.json','vulkan-1.dll')
$PublicDirectories=@('Runtime','frontend','locales','resources')
try{
 Get-ChildItem -LiteralPath $Bundle -Force | Where-Object {$_.Name -notin $Excluded -and (($_.PSIsContainer -and $_.Name -in $PublicDirectories) -or (-not $_.PSIsContainer -and $_.Name -in $PublicFiles))} | ForEach-Object {Copy-Item -LiteralPath $_.FullName -Destination $Root -Recurse -Force}
 & $Python (Join-Path $PSScriptRoot '..\backend\packaging\public_database.py') --source $SourceDatabase --bundle $Root
 if($LASTEXITCODE -ne 0){throw '公开配置库脱敏或一致性校验失败；禁止发布。'}
 @'
# JEV在线/便携发布模板。首次使用在本机控制台设置用户名和密码。
JEV_CONFIG_VERSION=1
JEV_DEPLOYMENT_PROFILE=production
JEV_HOST=127.0.0.1
JEV_PORT=8766
JEV_COOKIE_SECURE=false
JEV_JWT_TTL_SECONDS=28800
JEV_OCR_WARMUP=false
JEV_GATEWAY_ENABLED=true
JEV_GATEWAY_ALLOW_WRITES=false
'@ | Set-Content -LiteralPath (Join-Path $Root 'jev.env') -Encoding utf8
 if($Version){
  $PublicState=[ordered]@{product='JEV';version=$Version;distribution_scope='public_sanitized_configuration';configuration_database_included=$true;history_database_included=$false;account_setup='GUI_local_password_reset';upgrade_policy='preserve_existing_data_root';real_business_acceptance='not_performed';build_identity='BUILD-IDENTITY.json'}
  $PublicState|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $Root 'DELIVERY-STATE.json') -Encoding utf8
 }
 $Rows=Get-ChildItem -LiteralPath $Root -File -Recurse -Force | Sort-Object FullName | ForEach-Object {[pscustomobject]@{path=$_.FullName.Substring($Root.Length+1).Replace('\','/');bytes=$_.Length;sha256=(Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()}}
 $Rows|ConvertTo-Json -Depth 3|Set-Content -LiteralPath (Join-Path $Root 'SHA256SUMS.json') -Encoding utf8
 foreach($name in ($Excluded|Where-Object{$_ -notin @('SHA256SUMS.json','sqlite.db','initial-data','PUBLIC-DATABASE.json')})){if(Test-Path -LiteralPath (Join-Path $Root $name)){throw "便携包仍包含运行数据：$name"}}
 if(-not $BootstrapExe){$BootstrapExe=& (Join-Path $PSScriptRoot '..\launcher\package-bootstrap.ps1') -OutputDirectory (Join-Path $Stage 'bootstrap-publish')}
 & $Python (Join-Path $PSScriptRoot '..\backend\packaging\prepare_installation.py') --bundle $Root --root $InstallRoot --bootstrap $BootstrapExe --port 8766 --public
 if($LASTEXITCODE -ne 0){throw '公开独立安装结构装配失败；禁止发布。'}
 # Zip the exact root including .installation; the app does not consult the network on first run.
 Add-Type -AssemblyName System.IO.Compression.FileSystem
 [IO.Compression.ZipFile]::CreateFromDirectory($InstallRoot,$OutputZip,[IO.Compression.CompressionLevel]::Optimal,$true)
 $FileCount = @(Get-ChildItem -LiteralPath $InstallRoot -File -Force -Recurse).Count
 $Hash=(Get-FileHash -LiteralPath $OutputZip -Algorithm SHA256).Hash.ToLowerInvariant();Set-Content -LiteralPath ($OutputZip+'.sha256') -Value "$Hash  $([IO.Path]::GetFileName($OutputZip))" -Encoding ascii
 [pscustomobject]@{Path=$OutputZip;Bytes=(Get-Item $OutputZip).Length;Sha256=$Hash;Files=$FileCount}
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
