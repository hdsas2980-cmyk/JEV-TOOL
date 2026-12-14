[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'Medium')]
param(
    [Parameter(Mandatory = $true)][ValidatePattern('^release-\d{8}-\d{6}$')][string]$ReleaseId,
    [Parameter(Mandatory = $true)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version,
    [Parameter(Mandatory = $true)][string]$NotesFile
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$Project = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$Repository = 'hdsas2980-cmyk/JEV-TOOL'
$Tag = "v$Version"
$Dist = Join-Path $Project 'backend\dist'
$Candidate = Join-Path $Dist "candidates\$ReleaseId"
$Final = Join-Path $Dist "$ReleaseId-remote"
$Staging = Join-Path $Dist 'staging'
$NotesFile = (Resolve-Path -LiteralPath $NotesFile).Path
if (!(Test-Path -LiteralPath $NotesFile -PathType Leaf)) { throw 'Release notes must be a file.' }
if (Test-Path -LiteralPath $Final) { throw "Online assets already exist: $Final" }
$Prepared = Get-Content -LiteralPath (Join-Path $Candidate '.installation\prepared.json') -Raw | ConvertFrom-Json
if ($Prepared.format -ne 'jev-prepared-install-v1' -or $Prepared.scope -ne 'candidate' -or $Prepared.release_id -ne $ReleaseId) {
    throw 'Only the selected managed candidate may be published.'
}
$Identity = Get-Content -LiteralPath (Join-Path $Candidate "app\$ReleaseId\payload\BUILD-IDENTITY.json") -Raw | ConvertFrom-Json
if ($Identity.release_id -ne $ReleaseId -or $Identity.product_version -ne $Version) {
    throw 'Candidate build or product version does not match.'
}
$Bootstrap = Join-Path $Candidate 'Jev.Launcher.exe'
if (!(Test-Path -LiteralPath $Bootstrap -PathType Leaf) -or (Get-Item -LiteralPath $Bootstrap).Length -le 0 -or (Get-Item -LiteralPath $Bootstrap).Length -gt 15MB) {
    throw 'Candidate root must carry the small NativeAOT bootstrap, not the desktop program.'
}
if (!$PSCmdlet.ShouldProcess("$Repository $Tag", "Package and publish $ReleaseId")) { return }
if ($Identity.source.dirty -ne $false -or $Identity.source.git_head -notmatch '^[a-f0-9]{40}$') {
    throw 'Rebuild the accepted candidate from the clean tagged commit before publishing.'
}
# Compare the dereferenced commit for annotated tags; do not create or move tags here.
$TagRef = "refs/tags/$Tag"
$Local = & git -C $Project rev-parse --verify "$TagRef^{commit}"
if ($LASTEXITCODE -ne 0 -or $Local -cne $Identity.source.git_head) { throw 'Local Git tag does not match the candidate commit.' }
$Remote = @(& git -C $Project ls-remote --exit-code --tags "https://github.com/$Repository.git" $TagRef "$TagRef^{}")
if ($LASTEXITCODE -ne 0) { throw 'Push the matching Git tag before publishing.' }
$Refs = @{}
foreach ($Line in $Remote) { $Fields = $Line -split "`t", 2; if ($Fields.Count -eq 2) { $Refs[$Fields[1]] = $Fields[0] } }
$PeeledRef = "$TagRef^{}"
$RemoteCommit = if ($Refs.ContainsKey($PeeledRef)) { $Refs[$PeeledRef] } else { $Refs[$TagRef] }
if ($RemoteCommit -cne $Local) { throw 'Remote Git tag does not match the candidate commit.' }
foreach ($Directory in @((Join-Path $Project 'backend'), $Dist, $Staging)) {
    if (!(Test-Path -LiteralPath $Directory)) { New-Item -ItemType Directory -Path $Directory | Out-Null }
    $Item = Get-Item -LiteralPath $Directory -Force
    if (!$Item.PSIsContainer -or ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Unsafe release path: $Directory" }
}
$Stage = Join-Path $Staging ('.publish-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $Stage | Out-Null
try {
    $Zip = Join-Path $Stage "$ReleaseId-portable.zip"
    $Output = Join-Path $Stage "$ReleaseId-remote"
    & (Join-Path $PSScriptRoot 'New-JevPortableRelease.ps1') -Bundle $Candidate -OutputZip $Zip -Version $Version -BootstrapExe $Bootstrap | Out-Null
    & (Join-Path $PSScriptRoot 'New-JevOnlineRelease.ps1') -PortableZip $Zip -BootstrapExe $Bootstrap -OutputDirectory $Output -ReleaseId $ReleaseId -Version $Version | Out-Null
    $Assets = @('Jev.Launcher.exe', 'jev-release-manifest.json', 'jev-release-manifest.json.sha256', "$ReleaseId-portable.zip", "$ReleaseId-portable.zip.sha256")
    $Assets += @('core','frontend','gui','runtime-core','runtime-database','runtime-vision') | ForEach-Object { "$ReleaseId-component-$_.zip" }
    $Files = @(Get-ChildItem -LiteralPath $Output -Force)
    if ($Files.Count -ne $Assets.Count -or @($Files | Where-Object { $_.PSIsContainer -or $_.Name -cnotin $Assets -or $_.Length -le 0 }).Count) { throw 'Online asset inventory is incomplete.' }
    $AssetPaths = @($Assets | ForEach-Object { Join-Path $Output $_ })
    & gh release create $Tag @AssetPaths --repo $Repository --verify-tag --title "JEV $Version" --notes-file $NotesFile
    if ($LASTEXITCODE -ne 0) { throw 'GitHub publication failed. Check for an incomplete remote draft before retrying; no local online release was kept.' }
    Move-Item -LiteralPath $Output -Destination $Dist -ErrorAction Stop
    [pscustomobject]@{ ReleaseId = $ReleaseId; Tag = $Tag; Assets = $Assets.Count; Directory = $Final }
} finally {
    if (Test-Path -LiteralPath $Stage) {
        $StagePath = (Resolve-Path -LiteralPath $Stage).Path
        $StageItems = Get-Item -LiteralPath @($Staging, $StagePath) -Force
        if ($StagePath -ne $Stage -or (Split-Path $StagePath -Parent) -ne (Resolve-Path -LiteralPath $Staging).Path -or (Split-Path $StagePath -Leaf) -notmatch '^\.publish-[a-f0-9]{32}$' -or
            @($StageItems | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }).Count -or
            (Get-ChildItem -LiteralPath $StagePath -Recurse -Force | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint } | Select-Object -First 1)) {
            throw "Unsafe staging path; refusing to remove it: $Stage"
        }
        Remove-Item -LiteralPath $StagePath -Recurse -Force
    }
}
