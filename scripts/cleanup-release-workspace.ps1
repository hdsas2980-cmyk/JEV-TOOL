[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [switch]$Apply,
    [string[]]$KeepRelease = @(
        'release-20261120-095403',
        'release-20261123-170344',
        'release-20261125-171947',
        'release-20261126-190045',
        'release-20261127-160441',
        'release-20261128-093001',
        'release-20261128-143214'
    )
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$Dist = [IO.Path]::GetFullPath((Join-Path $Root 'backend\dist'))
# This legacy deletion tool predates the classified layout. Never infer a deletion
# set from its historical KeepRelease default on a modern dist tree.
if ((Test-Path -LiteralPath (Join-Path $Dist 'candidates')) -or
    (Test-Path -LiteralPath (Join-Path $Dist 'RELEASES.json')) -or
    @(Get-ChildItem -LiteralPath $Dist -Directory -Filter '*-remote' -ErrorAction SilentlyContinue).Count) {
    throw 'Classified dist layout detected. Legacy cleanup is disabled; use Organize-JevDist.ps1 for move-only archival.'
}

$Keep = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
$KeepRelease | ForEach-Object { [void]$Keep.Add($_) }

function Assert-SafeTree {
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][string]$Parent)
    $Resolved = [IO.Path]::GetFullPath($Path)
    $ResolvedParent = [IO.Path]::GetFullPath($Parent).TrimEnd([IO.Path]::DirectorySeparatorChar)
    if (-not $Resolved.StartsWith($ResolvedParent + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw "清理路径越界：$Resolved"
    }
    $Item = Get-Item -LiteralPath $Resolved
    if (($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw "清理路径是重解析点：$Resolved"
    }
    $Unsafe = Get-ChildItem -LiteralPath $Resolved -Recurse -Force -ErrorAction Stop |
        Where-Object { ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0 } |
        Select-Object -First 1
    if ($Unsafe) { throw "清理路径内含重解析点：$($Unsafe.FullName)" }
    return $Resolved
}

function Measure-LogicalBytes {
    param([object[]]$Items)
    [int64]$Total = 0
    foreach ($Item in @($Items)) { $Total += [int64]$Item.logical_bytes }
    return $Total
}

$Live = Get-CimInstance Win32_Process | Where-Object {
    $_.ExecutablePath -and
    [IO.Path]::GetFullPath($_.ExecutablePath).StartsWith($Root + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)
}
if ($Live) {
    $Names = ($Live | ForEach-Object { "$($_.Name)[$($_.ProcessId)]" }) -join ', '
    throw "工作区内仍有运行进程，拒绝清理：$Names"
}

foreach ($Release in $Keep) {
    if (-not (Test-Path -LiteralPath (Join-Path $Dist $Release) -PathType Container)) {
        throw "关键候选不存在：$Release"
    }
}

$CandidateTargets = foreach ($Directory in Get-ChildItem -LiteralPath $Dist -Directory -Force) {
    if ($Directory.Name -notmatch '^release-\d{8}-\d{6}$') {
        throw "候选命名异常：$($Directory.FullName)"
    }
    if (-not $Keep.Contains($Directory.Name)) {
        $SafePath = Assert-SafeTree -Path $Directory.FullName -Parent $Dist
        $Files = Get-ChildItem -LiteralPath $SafePath -File -Recurse -Force
        [pscustomobject]@{
            kind = 'candidate'
            path = $SafePath
            name = $Directory.Name
            files = $Files.Count
            logical_bytes = [int64](($Files | Measure-Object Length -Sum).Sum)
        }
    }
}

$CacheRelativePaths = @(
    'backend\build',
    'launcher\dist',
    'launcher\Jev.Launcher\bin',
    'launcher\Jev.Launcher\obj',
    'launcher\Jev.Launcher.Tests\bin',
    'launcher\Jev.Launcher.Tests\obj',
    'frontend\dist',
    '.pytest_cache',
    '.ruff_cache',
    'backend\.pytest_cache',
    'backend\.ruff_cache'
)
$CacheTargets = foreach ($RelativePath in $CacheRelativePaths) {
    $Path = Join-Path $Root $RelativePath
    if (Test-Path -LiteralPath $Path -PathType Container) {
        $SafePath = Assert-SafeTree -Path $Path -Parent $Root
        $Files = Get-ChildItem -LiteralPath $SafePath -File -Recurse -Force
        [pscustomobject]@{
            kind = 'cache'
            path = $SafePath
            name = $RelativePath
            files = $Files.Count
            logical_bytes = [int64](($Files | Measure-Object Length -Sum).Sum)
        }
    }
}

$Targets = @($CandidateTargets) + @($CacheTargets)
# Protect data even in legacy layouts. This guard applies before any deletion.
foreach ($Target in $Targets) {
    $Protected = Get-ChildItem -LiteralPath $Target.path -File -Recurse -Force |
        Where-Object { $_.Name -eq 'jev.env' -or $_.Extension -in @('.db','.sqlite','.sqlite3') -or $_.Name -match '\.(db|sqlite|sqlite3)-(wal|shm)$' } |
        Select-Object -First 1
    if ($Protected) { throw "Protected data found; cleanup refused: $($Protected.FullName)" }
}

$DriveName = (Get-Item -LiteralPath $Root).PSDrive.Name
$FreeBefore = (Get-PSDrive -Name $DriveName).Free

if ($Apply) {
    foreach ($Target in $Targets) {
        if ($PSCmdlet.ShouldProcess($Target.path, 'Remove generated release/cache tree')) {
            Remove-Item -LiteralPath $Target.path -Recurse -Force
            if (Test-Path -LiteralPath $Target.path) {
                throw "清理后路径仍存在：$($Target.path)"
            }
        }
    }
}

$Remaining = @(Get-ChildItem -LiteralPath $Dist -Directory -Force | Sort-Object Name | Select-Object -ExpandProperty Name)
if ($Apply -and (Compare-Object @($Keep | Sort-Object) $Remaining)) {
    throw '候选保留集合与预期不一致。'
}
if ($Apply) {
    foreach ($RelativePath in $CacheRelativePaths) {
        if (Test-Path -LiteralPath (Join-Path $Root $RelativePath)) {
            throw "缓存目标仍存在：$RelativePath"
        }
    }
}

$FreeAfter = (Get-PSDrive -Name $DriveName).Free
[pscustomobject]@{
    applied = [bool]$Apply
    root = $Root
    removed_candidate_count = @($CandidateTargets).Count
    removed_candidate_logical_bytes = Measure-LogicalBytes @($CandidateTargets)
    cleared_cache_count = @($CacheTargets).Count
    cleared_cache_logical_bytes = Measure-LogicalBytes @($CacheTargets)
    free_space_delta_bytes = [int64]($FreeAfter - $FreeBefore)
    kept_releases = @($Keep | Sort-Object)
    remaining_releases = $Remaining
    release_store_retained = Test-Path -LiteralPath (Join-Path $Root 'backend\release-store')
    acceptance_artifacts_retained = (Test-Path -LiteralPath (Join-Path $Root 'backend\artifacts')) -and
        (Test-Path -LiteralPath (Join-Path $Root 'artifacts'))
} | ConvertTo-Json -Depth 5
