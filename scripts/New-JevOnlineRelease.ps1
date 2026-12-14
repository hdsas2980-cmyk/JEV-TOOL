[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][string]$PortableZip,
 [Parameter(Mandatory=$true)][string]$BootstrapExe,
 [Parameter(Mandatory=$true)][string]$OutputDirectory,
 [Parameter(Mandatory=$true)][ValidatePattern('^release-\d{8}-\d{6}$')][string]$ReleaseId,
 [ValidatePattern('^release-\d{8}-\d{6}$')][string]$PackageBaseName,
 [Parameter(Mandatory=$true)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version,
 [string]$Tag
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if(-not $Tag){$Tag="v$Version"}
if($Tag -ne "v$Version"){throw 'Tag must match Version'}
if(-not $PackageBaseName){$PackageBaseName=$ReleaseId}
if($PackageBaseName -ne $ReleaseId){throw 'PackageBaseName must match ReleaseId; never reuse an older build timestamp'}
$OutputDirectory=[IO.Path]::GetFullPath($OutputDirectory)
if([IO.Path]::GetFileName($OutputDirectory.TrimEnd('\','/')) -ne "$ReleaseId-remote"){throw 'OutputDirectory must be named <ReleaseId>-remote'}
if(Test-Path -LiteralPath $OutputDirectory){throw 'OutputDirectory already exists; never overwrite published assets'}
$PortableZip=(Resolve-Path -LiteralPath $PortableZip).Path;$BootstrapExe=(Resolve-Path -LiteralPath $BootstrapExe).Path
$BootstrapBytes=(Get-Item -LiteralPath $BootstrapExe).Length
if($BootstrapBytes -le 0 -or $BootstrapBytes -gt 15MB){throw "Jev.Launcher.exe 必须是在线引导下载器（不超过 15 MiB）；当前文件 $([math]::Round($BootstrapBytes/1MB,2)) MiB，疑似误用了完整桌面主程序。"}
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
function Asset([string]$Path,[string]$Name,[string]$Component=''){
 $hash=(Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant();$item=[ordered]@{name=$Name;url="https://github.com/hdsas2980-cmyk/JEV-TOOL/releases/download/$Tag/$Name";bytes=(Get-Item $Path).Length;sha256=$hash};if($Component){$item.component=$Component;$item.required=$true};return $item
}
function Component([string]$p){
 if($p -in $DesktopFiles -or $p -eq 'Jev.Launcher.exe' -or $p.StartsWith('GUI/')){return 'gui'}
 if($p.StartsWith('frontend/')){return 'frontend'}
 if(-not $p.StartsWith('Runtime/')){return 'core'}
 $db=@('Runtime/_internal/pymssql','Runtime/_internal/pymysql');if($db|Where-Object{$p.StartsWith($_)}){return 'runtime-database'}
 $vision=@('Runtime/_internal/cv2','Runtime/_internal/onnxruntime','Runtime/_internal/rapidocr_onnxruntime','Runtime/_internal/numpy','Runtime/_internal/PIL','Runtime/_internal/Shapely','Runtime/_internal/shapely','Runtime/_internal/pyclipper');if($vision|Where-Object{$p.StartsWith($_)}){return 'runtime-vision'}
 return 'runtime-core'
}
$LegacyRoot='jev-workspace/'
$ManagedRoot="${LegacyRoot}app/$ReleaseId/payload/"
$FullName="$PackageBaseName-portable.zip"
$Archive=[IO.Compression.ZipFile]::OpenRead($PortableZip)
$Writers=@{};$Files=@{}
try {
 # A filename must never relabel a different frozen build. Use only the identity
 # inside the selected payload, never an identity from the installation wrapper.
 $PayloadRoot=$ManagedRoot
 $IdentityEntry=$Archive.GetEntry($PayloadRoot+'BUILD-IDENTITY.json')
 if(-not $IdentityEntry){
  $PayloadRoot=$LegacyRoot
  $IdentityEntry=$Archive.GetEntry($PayloadRoot+'BUILD-IDENTITY.json')
  if(-not $IdentityEntry){throw 'Portable bundle BUILD-IDENTITY.json missing for the requested ReleaseId'}
  foreach($Entry in $Archive.Entries){
   if($Entry.FullName -match '^jev-workspace/(app|data|\.installation)(/|$)'){
    throw 'Managed portable bundle BUILD-IDENTITY.json missing for the requested ReleaseId; refusing legacy fallback'
   }
  }
 }
 $Reader=[IO.StreamReader]::new($IdentityEntry.Open())
 try {$BuildIdentity=$Reader.ReadToEnd()|ConvertFrom-Json} finally {$Reader.Dispose()}
 if($BuildIdentity.release_id -ne $ReleaseId){throw 'Portable bundle release_id does not match ReleaseId'}

 # Keep the old bootstrap's component tree regardless of the full ZIP layout.
 # Do not copy siblings of the managed payload (including its outer launcher).
 $PayloadFiles=[Collections.Generic.Dictionary[string,IO.Compression.ZipArchiveEntry]]::new([StringComparer]::OrdinalIgnoreCase)
 foreach($Entry in $Archive.Entries){
  if(-not $Entry.FullName.StartsWith($PayloadRoot,[StringComparison]::Ordinal) -or $Entry.FullName.EndsWith('/')){continue}
  $Relative=$Entry.FullName.Substring($PayloadRoot.Length)
  if(-not $Relative -or $Relative -match '[\\:]|(^|/)/|[. ](/|$)' -or (($Entry.ExternalAttributes -shr 16) -band 0xF000) -eq 0xA000){
   throw "Invalid portable payload ZIP entry: $($Entry.FullName)"
  }
  if($PayloadFiles.ContainsKey($Relative)){throw "Duplicate portable payload ZIP entry: $Relative"}
  $PayloadFiles.Add($Relative,$Entry)
 }

 $DesktopFiles=@();$MinimumBootstrap='0.2.0'
 $DesktopEntry=$Archive.GetEntry($PayloadRoot+'JEV-DESKTOP.json')
 if($DesktopEntry){
  $DesktopReader=[IO.StreamReader]::new($DesktopEntry.Open())
  try {$Desktop=$DesktopReader.ReadToEnd()|ConvertFrom-Json} finally {$DesktopReader.Dispose()}
  if($Desktop.format -ne 'jev-desktop-v1' -or $Desktop.host_protocol -ne 1 -or $Desktop.runtime_lifecycle -ne 'owned-runtime'){throw 'Invalid desktop lifecycle contract'}
  $MinimumBootstrap='0.3.0';$DesktopFiles=@($Desktop.files)
  foreach($File in $DesktopFiles){if($File -isnot [string] -or $File.Contains('..') -or -not $PayloadFiles.ContainsKey($File) -or -not $Archive.GetEntry($PayloadRoot+$File)){throw 'Desktop component inventory invalid'}}
  foreach($Required in @('Jev.Launcher.exe','resources/app.asar','JEV-DESKTOP.json')){if($Required -notin $DesktopFiles){throw 'Desktop inventory missing required component'}}
 } elseif($BuildIdentity.PSObject.Properties.Name -contains 'launcher_layout' -and $BuildIdentity.launcher_layout -eq 'electron-owned-runtime-v1'){throw 'Electron bundle missing lifecycle contract'}

 New-Item -ItemType Directory -Path $OutputDirectory|Out-Null;$OutputDirectory=(Resolve-Path $OutputDirectory).Path
 $Full=Join-Path $OutputDirectory $FullName;Copy-Item -LiteralPath $PortableZip -Destination $Full
 foreach($Relative in $PayloadFiles.Keys){
  $component=Component $Relative
  if(-not $Writers.ContainsKey($component)){
   $name="$ReleaseId-component-$component.zip";$path=Join-Path $OutputDirectory $name
   $Writers[$component]=[IO.Compression.ZipFile]::Open($path,[IO.Compression.ZipArchiveMode]::Create)
   $Files[$component]=[pscustomobject]@{Name=$name;Path=$path}
  }
  $target=$Writers[$component].CreateEntry($LegacyRoot+$Relative,[IO.Compression.CompressionLevel]::Optimal)
  $source=$PayloadFiles[$Relative].Open()
  try {
   $dest=$target.Open()
   try {$source.CopyTo($dest)} finally {$dest.Dispose()}
  } finally {$source.Dispose()}
 }
} finally {
 try {foreach($writer in $Writers.Values){$writer.Dispose()}} finally {$Archive.Dispose()}
}
$Components=@();foreach($component in @('core','frontend','gui','runtime-core','runtime-database','runtime-vision')){if(-not $Files.ContainsKey($component)){throw "缺少组件：$component"};$item=$Files[$component];$Components+=Asset $item.Path $item.Name $component}
$BootstrapName='Jev.Launcher.exe';$Bootstrap=Join-Path $OutputDirectory $BootstrapName;Copy-Item -LiteralPath $BootstrapExe -Destination $Bootstrap
$Manifest=[ordered]@{format='jev-online-channel-v1';channel='stable';version=$Version;release_id=$ReleaseId;profile='production';port=8766;minimum_bootstrap_version=$MinimumBootstrap;installation_layout=2;bootstrap=Asset $Bootstrap $BootstrapName;full_package=Asset $Full $FullName;components=$Components}
$ManifestPath=Join-Path $OutputDirectory 'jev-release-manifest.json';$Manifest|ConvertTo-Json -Depth 8|Set-Content -LiteralPath $ManifestPath -Encoding utf8
$ManifestHash=(Get-FileHash $ManifestPath -Algorithm SHA256).Hash.ToLowerInvariant();Set-Content -LiteralPath ($ManifestPath+'.sha256') -Value "$ManifestHash  jev-release-manifest.json" -Encoding ascii
$FullHash=(Get-FileHash $Full -Algorithm SHA256).Hash.ToLowerInvariant();Set-Content -LiteralPath (Join-Path $OutputDirectory ($FullName+'.sha256')) -Value "$FullHash  $FullName" -Encoding ascii
[pscustomobject]@{Output=$OutputDirectory;Manifest=$ManifestPath;Assets=(Get-ChildItem $OutputDirectory -File).Count;FullPackage=$FullName;BootstrapBytes=(Get-Item $Bootstrap).Length}
