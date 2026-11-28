[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'High')]
param(
    [string]$Root = $PSScriptRoot,
    [Parameter(Mandatory = $true)]
    [string]$ServiceAccount,
    [switch]$AuditOnly,
    [switch]$Force
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Resolve-Sid([System.Security.Principal.IdentityReference]$Identity) {
    return $Identity.Translate([System.Security.Principal.SecurityIdentifier]).Value
}

function Get-JevAcl([string]$Path) {
    if ([System.IO.Directory]::Exists($Path)) {
        return [System.IO.Directory]::GetAccessControl($Path)
    }
    return [System.IO.File]::GetAccessControl($Path)
}

function Set-JevAcl([string]$Path, [System.Security.AccessControl.FileSystemSecurity]$Acl) {
    if ([System.IO.Directory]::Exists($Path)) {
        [System.IO.Directory]::SetAccessControl($Path, $Acl)
    } else {
        [System.IO.File]::SetAccessControl($Path, $Acl)
    }
}

function New-JevRule(
    [System.Security.Principal.IdentityReference]$Identity,
    [System.Security.AccessControl.FileSystemRights]$Rights
) {
    return [System.Security.AccessControl.FileSystemAccessRule]::new(
        $Identity,
        $Rights,
        [System.Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit',
        [System.Security.AccessControl.PropagationFlags]::None,
        [System.Security.AccessControl.AccessControlType]::Allow
    )
}

$ResolvedRoot = (Resolve-Path -LiteralPath $Root -ErrorAction Stop).Path
$DriveRoot = [System.IO.Path]::GetPathRoot($ResolvedRoot).TrimEnd('\')
if ($ResolvedRoot.TrimEnd('\') -eq $DriveRoot) {
    throw 'Refusing to apply JEV ACLs to a drive root.'
}
foreach ($Marker in @('Runtime\jev-runtime.exe', 'jev.env')) {
    if (-not (Test-Path -LiteralPath (Join-Path $ResolvedRoot $Marker) -PathType Leaf)) {
        throw "Required deployment marker is missing: $Marker"
    }
}

$Administrators = [System.Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')
$System = [System.Security.Principal.SecurityIdentifier]::new('S-1-5-18')
try {
    $Service = ([System.Security.Principal.NTAccount]::new($ServiceAccount)).Translate(
        [System.Security.Principal.SecurityIdentifier]
    )
} catch {
    throw "Cannot resolve service account: $ServiceAccount"
}
$AllowedWriters = [System.Collections.Generic.HashSet[string]]::new(
    [string[]]@($Administrators.Value, $System.Value, $Service.Value)
)

if (-not $AuditOnly) {
    if (-not $Force -and -not $PSCmdlet.ShouldProcess($ResolvedRoot, "Allow writes only for Administrators, SYSTEM and $ServiceAccount")) {
        return
    }
    $RootAcl = Get-JevAcl $ResolvedRoot
    $RootAcl.SetAccessRuleProtection($true, $false)
    foreach ($Rule in @($RootAcl.Access)) {
        [void]$RootAcl.RemoveAccessRuleSpecific($Rule)
    }
    $RootAcl.SetOwner($Administrators)
    $RootAcl.AddAccessRule((New-JevRule $Administrators ([System.Security.AccessControl.FileSystemRights]::FullControl)))
    $RootAcl.AddAccessRule((New-JevRule $System ([System.Security.AccessControl.FileSystemRights]::FullControl)))
    $RootAcl.AddAccessRule((New-JevRule $Service ([System.Security.AccessControl.FileSystemRights]::Modify)))
    Set-JevAcl $ResolvedRoot $RootAcl

    Get-ChildItem -LiteralPath $ResolvedRoot -Force -Recurse | ForEach-Object {
        $Acl = Get-JevAcl $_.FullName
        foreach ($Rule in @($Acl.Access | Where-Object { -not $_.IsInherited })) {
            [void]$Acl.RemoveAccessRuleSpecific($Rule)
        }
        $Acl.SetAccessRuleProtection($false, $false)
        Set-JevAcl $_.FullName $Acl
    }
}

$Unexpected = [System.Collections.Generic.List[object]]::new()
$Sensitive = @(
    $ResolvedRoot,
    (Join-Path $ResolvedRoot 'Runtime\jev-runtime.exe'),
    (Join-Path $ResolvedRoot 'jev.env'),
    (Join-Path $ResolvedRoot 'sqlite.db'),
    (Join-Path $ResolvedRoot 'attendance.sqlite3')
) | Where-Object { Test-Path -LiteralPath $_ }
foreach ($Path in $Sensitive) {
    $Acl = Get-JevAcl $Path
    foreach ($Rule in $Acl.Access) {
        if ($Rule.AccessControlType -ne [System.Security.AccessControl.AccessControlType]::Allow) { continue }
        $Writes = ($Rule.FileSystemRights -band [System.Security.AccessControl.FileSystemRights]::Write) -ne 0
        if ($Writes) {
            $Sid = Resolve-Sid $Rule.IdentityReference
            if (-not $AllowedWriters.Contains($Sid)) {
                $Unexpected.Add([pscustomobject]@{ path=$Path; identity=$Rule.IdentityReference.Value; rights=[string]$Rule.FileSystemRights })
            }
        }
    }
}
if ($Unexpected.Count -gt 0) {
    $Unexpected | Format-Table -AutoSize | Out-String | Write-Host
    throw 'ACL audit failed: an unexpected identity can write sensitive files.'
}
$RootVerification = Get-JevAcl $ResolvedRoot
if (-not $RootVerification.AreAccessRulesProtected) {
    throw 'ACL audit failed: deployment root still inherits parent permissions.'
}
Write-Host "ACL audit passed: $ResolvedRoot"
Write-Host "Allowed writers: Administrators, SYSTEM, $ServiceAccount"
