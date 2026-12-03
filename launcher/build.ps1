[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][string]$Bundle,
 [Parameter(Mandatory=$true)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$ProductVersion
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
# The only supported desktop build is Electron; Python remains the business runtime.
& (Join-Path $PSScriptRoot 'package-electron.ps1') -Bundle $Bundle -ProductVersion $ProductVersion
