[CmdletBinding()]
param(
    [string]$DistPath = (Join-Path $PSScriptRoot '..\backend\dist'),
    [Parameter(Mandatory=$true)][ValidatePattern('^release-\d{8}-\d{6}$')][string]$ReleaseId,
    [Parameter(Mandatory=$true)][ValidatePattern('^v\d+\.\d+\.\d+$')][string]$Version,
    [Parameter(Mandatory=$true)][ValidatePattern('^[A-Za-z0-9][A-Za-z0-9._-]+$')][string]$RemoteDirectory,
    [Parameter(Mandatory=$true)][string]$PlanFile,
    [switch]$Apply
)
# Move-only organization. Private databases and historical evidence are never deleted.
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$Dist=[IO.Path]::GetFullPath($DistPath).TrimEnd([IO.Path]::DirectorySeparatorChar)
$PlanFile=[IO.Path]::GetFullPath($PlanFile)
if($PlanFile.StartsWith($Dist+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'PlanFile must be outside dist to preserve inventories'}
function SafePath([string]$Relative) {
    if([IO.Path]::IsPathRooted($Relative) -or ($Relative -split '[/\\]') -contains '..'){throw 'Relative path escapes dist'}
    $Path=[IO.Path]::GetFullPath((Join-Path $Dist $Relative))
    if(-not $Path.StartsWith($Dist+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)){throw 'Path escapes dist'}
    $Cursor=$Path
    while($Cursor){
        if(Test-Path -LiteralPath $Cursor){if(((Get-Item -LiteralPath $Cursor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0){throw "Reparse point refused: $Cursor"}}
        $Cursor=[IO.Path]::GetDirectoryName($Cursor)
    }
    return $Path
}
function Inventory([string]$Path) {
    $Item=Get-Item -LiteralPath $Path -Force
    $All=if($Item.PSIsContainer){@(Get-ChildItem -LiteralPath $Path -Recurse -Force)}else{@($Item)}
    if($All|Where-Object {($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0}){throw "Reparse tree refused: $Path"}
    $Rows=@(foreach($Entry in $All|Sort-Object FullName){
        $Name=if($Item.PSIsContainer){$Entry.FullName.Substring($Path.Length+1).Replace('\','/')}else{'.'}
        if($Entry.PSIsContainer){[pscustomobject]@{path=$Name;kind='directory'}}else{
            [pscustomobject]@{path=$Name;kind='file';bytes=$Entry.Length;sha256=(Get-FileHash -LiteralPath $Entry.FullName -Algorithm SHA256).Hash.ToLowerInvariant()}
        }
    })
    return ,$Rows
}
function SameInventory($A,$B) { return (ConvertTo-Json -InputObject @($A) -Compress -Depth 5) -ceq (ConvertTo-Json -InputObject @($B) -Compress -Depth 5) }
function AssertIdle {
    $Live=@(Get-CimInstance Win32_Process | Where-Object {
        ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($Dist+'\',[StringComparison]::OrdinalIgnoreCase)) -or
        ($_.Name -match '^(python(w)?|dotnet|jev-runtime|Jev.Launcher|jev-workspace)\.exe$' -and $_.CommandLine -and $_.CommandLine.IndexOf($Dist,[StringComparison]::OrdinalIgnoreCase) -ge 0)
    })
    if($Live){throw ('Running dist process; refuse relocation: '+(($Live|ForEach-Object {"$($_.Name)[$($_.ProcessId)]"}) -join ', '))}
}
if(-not(Test-Path -LiteralPath $Dist -PathType Container)){throw 'Dist root missing'}
[void](SafePath '.layout-check')
AssertIdle
if(-not(Test-Path -LiteralPath (SafePath "$ReleaseId/jev-workspace/BUILD-IDENTITY.json"))){throw 'Current frozen bundle missing'}
$Identity=Get-Content -LiteralPath (SafePath "$ReleaseId/jev-workspace/BUILD-IDENTITY.json") -Raw|ConvertFrom-Json
if($Identity.release_id -ne $ReleaseId){throw 'Current bundle identity mismatch'}
$RemoteTarget="$ReleaseId-remote"
if($Apply){
    $Plan=Get-Content -LiteralPath $PlanFile -Raw|ConvertFrom-Json
    if($Plan.format -ne 'jev-dist-relocation-v1' -or $Plan.dist -ne $Dist -or $Plan.release_id -ne $ReleaseId -or $Plan.version -ne $Version -or $Plan.remote_source -ne $RemoteDirectory){throw 'Plan identity mismatch'}
    if(Test-Path -LiteralPath ($PlanFile+'.applied.json')){throw 'Plan already applied'}
    if(-not(SameInventory (Inventory (SafePath $ReleaseId)) $Plan.frozen_inventory)){throw 'Frozen bundle changed since dry run'}
    # Validate every path and snapshot before the first move. Never blindly retry a partial plan.
    foreach($Move in $Plan.moves){
        $Source=SafePath $Move.source;$Destination=SafePath $Move.destination
        if(Test-Path -LiteralPath $Destination){throw "Destination exists; inspect partial plan: $Destination"}
        if(-not(SameInventory (Inventory $Source) $Move.inventory)){throw "Source changed since dry run: $Source"}
    }
    AssertIdle
    $Completed=[Collections.Generic.List[object]]::new()
    foreach($Move in $Plan.moves){
        $Source=SafePath $Move.source;$Destination=SafePath $Move.destination
        New-Item -ItemType Directory -Path ([IO.Path]::GetDirectoryName($Destination)) -Force|Out-Null
        [void](SafePath $Move.destination)
        Move-Item -LiteralPath $Source -Destination $Destination
        if((Test-Path -LiteralPath $Source) -or -not(SameInventory (Inventory $Destination) $Move.inventory)){throw "Move verification failed; inspect journal: $Destination"}
        $Completed.Add([pscustomobject]@{source=$Move.source;destination=$Move.destination;verified=$true})
        ConvertTo-Json -InputObject $Completed.ToArray() -Depth 5|Set-Content -LiteralPath ($PlanFile+'.progress.json') -Encoding utf8
    }
    $Summary=[ordered]@{applied=$true;dist=$Dist;version=$Version;release_id=$ReleaseId;moved=$Completed.Count;deleted=0;content_hashes_verified=$true;remaining_root_logs=@(Get-ChildItem -LiteralPath $Dist -File -Filter '*.log').Count}
    $Summary|ConvertTo-Json|Set-Content -LiteralPath ($PlanFile+'.applied.json') -Encoding utf8
    $Summary|ConvertTo-Json
    return
}
if(Test-Path -LiteralPath $PlanFile){throw 'Plan exists; choose a new file instead of overwriting evidence'}
$RemoteSource=SafePath $RemoteDirectory
if(-not(Test-Path -LiteralPath $RemoteSource -PathType Container)){throw 'Remote asset source missing'}
$Manifest=Get-Content -LiteralPath (Join-Path $RemoteSource 'jev-release-manifest.json') -Raw|ConvertFrom-Json
if($Manifest.release_id -ne $ReleaseId -or ('v'+$Manifest.version) -ne $Version){throw 'Remote manifest identity mismatch'}
$Moves=@(foreach($Item in Get-ChildItem -LiteralPath $Dist -Force|Sort-Object Name){
    $Name=$Item.Name;$Destination=$null
    if($Name -in @($ReleaseId,'candidates','archive','evidence','staging','README.md','RELEASES.json')){continue}
    if($Name -eq $RemoteDirectory){$Destination=$RemoteTarget}
    elseif($Item.PSIsContainer -and $Name -match '^release-\d{8}-\d{6}$'){$Destination="candidates/$Name"}
    elseif(-not $Item.PSIsContainer -and $Item.Extension -eq '.log'){$Destination="evidence/$Version/logs/$Name"}
    elseif(-not $Item.PSIsContainer -and $Item.Extension -in @('.json','.md','.py')){$Destination="evidence/$Version/reports/$Name"}
    elseif($Item.PSIsContainer -and ($Name -match '^remote-smoke-(v\d+\.\d+\.\d+)-')){$Destination="evidence/$($Matches[1])/fixtures/$Name"}
    elseif($Item.PSIsContainer -and $Name -match '^(ownership-.*(modern|migration|chain)|managed-repair-(final-verification|smoke))'){$Destination="evidence/$Version/fixtures/$Name"}
    elseif($Item.PSIsContainer -and $Name -match '^(online-v|ownership-.*(online|public)|managed-repair-public)'){$Destination="archive/legacy-packaging/$Name"}
    else{throw "Unclassified item; no changes made: $Name"}
    $Source=SafePath $Name;[void](SafePath $Destination)
    if(Test-Path -LiteralPath (SafePath $Destination)){throw "Destination already exists: $Destination"}
    [pscustomobject]@{source=$Name;destination=$Destination;inventory=(Inventory $Source)}
})
New-Item -ItemType Directory -Path ([IO.Path]::GetDirectoryName($PlanFile)) -Force|Out-Null
[ordered]@{format='jev-dist-relocation-v1';dist=$Dist;version=$Version;release_id=$ReleaseId;remote_source=$RemoteDirectory;frozen_inventory=(Inventory (SafePath $ReleaseId));created_at=(Get-Date -Format o);moves=$Moves}|ConvertTo-Json -Depth 8|Set-Content -LiteralPath $PlanFile -Encoding utf8
[pscustomobject]@{applied=$false;plan=$PlanFile;move_count=$Moves.Count;delete_count=0;moves=@($Moves|Select-Object source,destination)}|ConvertTo-Json -Depth 5
