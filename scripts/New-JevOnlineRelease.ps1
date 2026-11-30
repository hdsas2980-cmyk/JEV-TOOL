[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][string]$PortableZip,
 [Parameter(Mandatory=$true)][string]$BootstrapExe,
 [Parameter(Mandatory=$true)][string]$OutputDirectory,
 [string]$ReleaseId='release-20261128-155651',
 [string]$PackageBaseName='release-20261128-143214',
 [string]$Version='0.3.0',
 [string]$Tag='v0.3.0'
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$PortableZip=(Resolve-Path -LiteralPath $PortableZip).Path;$BootstrapExe=(Resolve-Path -LiteralPath $BootstrapExe).Path
New-Item -ItemType Directory -Force -Path $OutputDirectory|Out-Null;$OutputDirectory=(Resolve-Path $OutputDirectory).Path
Add-Type -AssemblyName System.IO.Compression
function Asset([string]$Path,[string]$Name,[string]$Component=''){
 $hash=(Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant();$item=[ordered]@{name=$Name;url="https://github.com/hdsas2980-cmyk/JEV-TOOL/releases/download/$Tag/$Name";bytes=(Get-Item $Path).Length;sha256=$hash};if($Component){$item.component=$Component;$item.required=$true};return $item
}
function Component([string]$relative){
 $p=$relative -replace '^jev-workspace/',''
 if($p -eq 'Jev.Launcher.exe' -or $p.StartsWith('GUI/')){return 'gui'}
 if($p.StartsWith('frontend/')){return 'frontend'}
 if(-not $p.StartsWith('Runtime/')){return 'core'}
 $db=@('Runtime/_internal/pymssql','Runtime/_internal/pymysql');if($db|Where-Object{$p.StartsWith($_)}){return 'runtime-database'}
 $vision=@('Runtime/_internal/cv2','Runtime/_internal/onnxruntime','Runtime/_internal/rapidocr_onnxruntime','Runtime/_internal/numpy','Runtime/_internal/PIL','Runtime/_internal/Shapely','Runtime/_internal/shapely','Runtime/_internal/pyclipper');if($vision|Where-Object{$p.StartsWith($_)}){return 'runtime-vision'}
 return 'runtime-core'
}
$FullName="$PackageBaseName-portable.zip";$Full=Join-Path $OutputDirectory $FullName;Copy-Item -LiteralPath $PortableZip -Destination $Full -Force
$Input=[IO.Compression.ZipFile]::OpenRead($PortableZip);$Writers=@{};$Files=@{}
try{
 foreach($entry in $Input.Entries){if(-not $entry.FullName -or $entry.FullName.EndsWith('/')){continue};$component=Component $entry.FullName;if(-not $Writers.ContainsKey($component)){$name="$ReleaseId-component-$component.zip";$path=Join-Path $OutputDirectory $name;if(Test-Path $path){Remove-Item -LiteralPath $path -Force};$Writers[$component]=[IO.Compression.ZipFile]::Open($path,[IO.Compression.ZipArchiveMode]::Create);$Files[$component]=[pscustomobject]@{Name=$name;Path=$path}};$target=$Writers[$component].CreateEntry($entry.FullName,[IO.Compression.CompressionLevel]::Optimal);$source=$entry.Open();$dest=$target.Open();try{$source.CopyTo($dest)}finally{$dest.Dispose();$source.Dispose()}
 }
}finally{foreach($writer in $Writers.Values){$writer.Dispose()};$Input.Dispose()}
$Components=@();foreach($component in @('core','frontend','gui','runtime-core','runtime-database','runtime-vision')){if(-not $Files.ContainsKey($component)){throw "缺少组件：$component"};$item=$Files[$component];$Components+=Asset $item.Path $item.Name $component}
$BootstrapName='Jev.Launcher.exe';$Bootstrap=Join-Path $OutputDirectory $BootstrapName;Copy-Item -LiteralPath $BootstrapExe -Destination $Bootstrap -Force
$Manifest=[ordered]@{format='jev-online-channel-v1';channel='stable';version=$Version;release_id=$ReleaseId;profile='production';port=8766;minimum_bootstrap_version='0.2.0';installation_layout=2;bootstrap=Asset $Bootstrap $BootstrapName;full_package=Asset $Full $FullName;components=$Components}
$ManifestPath=Join-Path $OutputDirectory 'jev-release-manifest.json';$Manifest|ConvertTo-Json -Depth 8|Set-Content -LiteralPath $ManifestPath -Encoding utf8
$ManifestHash=(Get-FileHash $ManifestPath -Algorithm SHA256).Hash.ToLowerInvariant();Set-Content -LiteralPath ($ManifestPath+'.sha256') -Value "$ManifestHash  jev-release-manifest.json" -Encoding ascii
$FullHash=(Get-FileHash $Full -Algorithm SHA256).Hash.ToLowerInvariant();Set-Content -LiteralPath (Join-Path $OutputDirectory ($FullName+'.sha256')) -Value "$FullHash  $FullName" -Encoding ascii
[pscustomobject]@{Output=$OutputDirectory;Manifest=$ManifestPath;Assets=(Get-ChildItem $OutputDirectory -File).Count;FullPackage=$FullName;BootstrapBytes=(Get-Item $Bootstrap).Length}
