[CmdletBinding()]
param(
    [string]$Python = (Join-Path $PSScriptRoot ".venv\Scripts\python.exe"),
    [Parameter(Mandatory = $true)]
    [string]$SourceDatabase,
    [string]$SourceAttendanceDatabase = "",
    [string]$RealTargetWriteTest = "not_performed",
    [switch]$ActivateVerifiedYPTasks,
    [switch]$PreserveTaskConfiguration,
    [switch]$ProductionAuth,
    [switch]$DevAutoLogin,
    [string]$CodeSigningThumbprint = "",
    [string]$TimestampUrl = "",
    [switch]$RequireSignature
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PreserveTaskConfiguration -and $ActivateVerifiedYPTasks) {
    throw "保留任务配置不能与任务迁移激活同时使用。"
}
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$Backend = $PSScriptRoot
$Project = Split-Path $Backend -Parent
$env:PYTHONPATH = Join-Path $Backend "src"
$UseDevAutoLogin = -not $ProductionAuth
if ($ProductionAuth -and $DevAutoLogin) {
    throw "-ProductionAuth 与 -DevAutoLogin 不能同时使用。"
}
$CodeSigningThumbprint = ($CodeSigningThumbprint -replace '\s', '').ToUpperInvariant()
if ($TimestampUrl -and -not $CodeSigningThumbprint) {
    throw "提供-TimestampUrl时必须同时提供-CodeSigningThumbprint。"
}
if ($RequireSignature -and -not $CodeSigningThumbprint) {
    throw "当前构建要求签名，但未提供-CodeSigningThumbprint。"
}
if ($RequireSignature -and -not $TimestampUrl) {
    throw "正式签名构建必须提供-TimestampUrl，避免证书到期后签名失效。"
}
$SigningCertificate = $null
if ($CodeSigningThumbprint) {
    $SigningCertificate = Get-ChildItem Cert:\CurrentUser\My,Cert:\LocalMachine\My -CodeSigningCert -ErrorAction SilentlyContinue |
        Where-Object { $_.Thumbprint -eq $CodeSigningThumbprint } | Select-Object -First 1
    if (-not $SigningCertificate -or -not $SigningCertificate.HasPrivateKey) {
        throw "找不到带私钥的代码签名证书：$CodeSigningThumbprint"
    }
    $Now = Get-Date
    if ($Now -lt $SigningCertificate.NotBefore -or $Now -gt $SigningCertificate.NotAfter) {
        throw "代码签名证书不在有效期内：$($SigningCertificate.NotBefore) - $($SigningCertificate.NotAfter)"
    }
}
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$Release = Join-Path $Backend "dist\release-$Stamp"
$Work = Join-Path $Backend "build\release-$Stamp"
if ((Test-Path -LiteralPath $Release) -or (Test-Path -LiteralPath $Work)) { throw "输出目录已存在，拒绝覆盖。" }
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "找不到Jev-workspace独立Python环境，请先安装 backend[build,dev]。" }
if (-not (Test-Path -LiteralPath $SourceDatabase -PathType Leaf)) { throw "缺少明确选择的既有任务数据库。" }
$SourceDatabase = (Resolve-Path -LiteralPath $SourceDatabase).Path
if (-not $SourceAttendanceDatabase) {
    $AttendanceCandidate = Join-Path (Split-Path $SourceDatabase -Parent) "attendance.sqlite3"
    if (Test-Path -LiteralPath $AttendanceCandidate -PathType Leaf) {
        $SourceAttendanceDatabase = $AttendanceCandidate
    }
}
if ($SourceAttendanceDatabase -and -not (Test-Path -LiteralPath $SourceAttendanceDatabase -PathType Leaf)) {
    throw "指定的考勤缓存数据库不存在。"
}
if ($SourceAttendanceDatabase) {
    $SourceAttendanceDatabase = (Resolve-Path -LiteralPath $SourceAttendanceDatabase).Path
}
Push-Location $Backend
try {
    Push-Location (Join-Path $Project "frontend")
    try {
        Get-ChildItem -LiteralPath "src" -Filter "*.js" -File | ForEach-Object {
            & node --check $_.FullName
            if ($LASTEXITCODE -ne 0) { throw "前端脚本检查失败：$($_.Name)" }
        }
        & npm.cmd test
        if ($LASTEXITCODE -ne 0) { throw "前端交互模型回归失败，停止打包。" }
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw "前端编译失败，停止打包。" }
    } finally { Pop-Location }
    & $Python -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "后端接口回归未通过，停止构建。" }
    & $Python -m PyInstaller --noconfirm --distpath $Release --workpath $Work (Join-Path $Backend "packaging\jev-workspace.spec")
    if ($LASTEXITCODE -ne 0) { throw "便携服务构建失败。" }
    $Bundle = Join-Path $Release "jev-workspace"
    & $Python (Join-Path $Backend "packaging\audit_runtime.py") --bundle $Bundle --pyz (Join-Path $Work "jev-workspace\PYZ-00.pyz")
    if ($LASTEXITCODE -ne 0) { throw "运行依赖/旧GUI残留审计未通过。" }

    Copy-Item -LiteralPath (Join-Path $Backend "README.md") -Destination (Join-Path $Bundle "README.md")
    Get-ChildItem -LiteralPath (Join-Path $Backend "packaging\control") -File | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $Bundle $_.Name)
    }
    # Local candidates default to loopback auto-login. Production authentication
    # is opt-in through -ProductionAuth and must be configured before deployment.
    $Config = Join-Path $Bundle "jev.env"
    Remove-Item -LiteralPath $Config -Force -ErrorAction SilentlyContinue
    $ConfigTemplate = if ($UseDevAutoLogin) { "jev.env.development.example" } else { "jev.env.production.example" }
    Copy-Item -LiteralPath (Join-Path $Backend $ConfigTemplate) -Destination $Config
    # Preserve the operator's existing NX machine key when rebuilding a local
    # candidate. Never silently rotate JEV_API_KEY between test packages.
    $SourceRuntimeConfig = Join-Path (Split-Path $SourceDatabase -Parent) "jev.env"
    $ExistingApiKey = ""
    if (Test-Path -LiteralPath $SourceRuntimeConfig -PathType Leaf) {
        foreach ($Line in (Get-Content -LiteralPath $SourceRuntimeConfig -ErrorAction Stop)) {
            if ($Line -match '^\s*JEV_API_KEY\s*=\s*(.*)$') {
                $ExistingApiKey = $Matches[1].Trim().Trim('"').Trim("'")
                break
            }
        }
    }
    if (-not $ExistingApiKey) {
        throw "来源候选包 jev.env 未提供既有 JEV_API_KEY；请先手动导入或更新该 Key，避免测试凭据漂移。"
    }
    $ConfigLines = @(Get-Content -LiteralPath $Config -ErrorAction Stop | Where-Object { $_ -notmatch '^\s*JEV_API_KEY\s*=' })
    $ConfigLines += "JEV_API_KEY=$ExistingApiKey"
    if ($UseDevAutoLogin) {
        $ConfigLines = @($ConfigLines | Where-Object { $_ -notmatch '^\s*JEV_DEV_AUTO_LOGIN\s*=' })
        $ConfigLines += "JEV_DEV_AUTO_LOGIN=true"
    }
    Set-Content -LiteralPath $Config -Value $ConfigLines -Encoding utf8
    if ($UseDevAutoLogin) {
        Write-Warning "正在生成development本机免登录候选；如需生产认证介质，请显式使用-ProductionAuth。"
    }
    Remove-Item -LiteralPath (Join-Path $Bundle "admin-first-login.txt") -Force -ErrorAction SilentlyContinue
    $Front = Join-Path $Bundle "frontend"
    New-Item -Path $Front -ItemType Directory | Out-Null
    Get-ChildItem -LiteralPath (Join-Path $Project "frontend\dist") | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $Front -Recurse
    }
    $ImportArguments = @("--root", $Bundle, "--import-database", $SourceDatabase)
    if ($SourceAttendanceDatabase) {
        $ImportArguments += @("--import-attendance-database", $SourceAttendanceDatabase)
    }
    & $Python -m jev_workspace @ImportArguments
    if ($LASTEXITCODE -ne 0) { throw "实际任务快照备份导入失败。" }
    if (-not $PreserveTaskConfiguration) {
        $RecordIdBackup = Join-Path $Work "pre-nx-record-id-backfill.sqlite.db"
        & $Python (Join-Path $Project "scripts\backfill_nx_record_ids.py") `
            --database (Join-Path $Bundle "sqlite.db") --apply --backup $RecordIdBackup
        if ($LASTEXITCODE -ne 0) { throw "NX来源RecordID历史回填失败。" }
        $UnitConversionBackup = Join-Path $Work "pre-unit-conversion-backfill.sqlite.db"
        & $Python (Join-Path $Project "scripts\backfill_unit_conversion_contract.py") `
            --database (Join-Path $Bundle "sqlite.db") --apply --backup $UnitConversionBackup
        if ($LASTEXITCODE -ne 0) { throw "计量单位换算契约回填失败。" }
        $MaterialCategoryBackup = Join-Path $Work "pre-material-category-backfill.sqlite.db"
        & $Python (Join-Path $Project "scripts\backfill_material_category_contract.py") `
            --database (Join-Path $Bundle "sqlite.db") --apply --backup $MaterialCategoryBackup
        if ($LASTEXITCODE -ne 0) { throw "存货类别枚举变量回填失败。" }
        $SingleUnitBackup = Join-Path $Work "pre-single-unit-backfill.sqlite.db"
        & $Python (Join-Path $Project "scripts\backfill_single_unit_contract.py") `
            --database (Join-Path $Bundle "sqlite.db") --apply --backup $SingleUnitBackup
        if ($LASTEXITCODE -ne 0) { throw "单单位业务契约回填失败。" }
        if ($ActivateVerifiedYPTasks) {
            $NewDataTestingBackup = Join-Path $Work "pre-new-data-testing-activation.sqlite.db"
            & $Python (Join-Path $Project "scripts\activate_new_data_testing.py") `
                --database (Join-Path $Bundle "sqlite.db") --apply --backup $NewDataTestingBackup
            if ($LASTEXITCODE -ne 0) { throw "新数据逐项测试任务激活失败。" }
        }
    }
    if ((Get-Content -LiteralPath $Config -ErrorAction Stop) -match '^JEV_ADMIN_PASSWORD_HASH=') {
        throw "候选包配置意外携带管理员密码哈希，拒绝继续打包。"
    }
    foreach ($Line in (Get-Content -LiteralPath $Config -ErrorAction Stop)) {
        if ($Line -match '^\s*JEV_ADMIN_PASSWORD\s*=(.*)$') {
            if ($Matches[1].Trim() -notin @('', '""', "''")) {
                throw "候选包配置意外携带明文管理员口令，拒绝继续打包。"
            }
        }
    }
    $ConfigApiKey = ""
    foreach ($Line in (Get-Content -LiteralPath $Config -ErrorAction Stop)) {
        if ($Line -match '^\s*JEV_API_KEY\s*=\s*(.*)$') {
            $ConfigApiKey = $Matches[1].Trim().Trim('"').Trim("'")
            break
        }
    }
    if (-not $ConfigApiKey -or $ConfigApiKey -ne $ExistingApiKey) {
        throw "候选包 JEV_API_KEY 未按来源候选包原值保留，拒绝继续打包。"
    }
    & (Join-Path $Bundle "jev-workspace.exe") --help
    if ($LASTEXITCODE -ne 0) { throw "独立EXE命令入口检查失败。" }
    # Database import uses the same instance guard as runtime. The guard is no
    # longer held after import, but its marker file must not enter an unstarted
    # delivery medium. Remove every runtime-only artifact and fail closed if a
    # future code path creates another one.
    foreach ($RuntimeOnly in @(
        ".logs", ".jev-service.json", ".jev-service.lock", ".jev-control.lock",
        "jev.env.lock", "sqlite.db-wal", "sqlite.db-shm",
        "attendance.sqlite3-wal", "attendance.sqlite3-shm"
    )) {
        Remove-Item -LiteralPath (Join-Path $Bundle $RuntimeOnly) -Recurse -Force -ErrorAction SilentlyContinue
    }
    $UnexpectedRuntimeFiles = Get-ChildItem -LiteralPath $Bundle -Force -Recurse | Where-Object {
        $_.Name -in @(".logs", ".jev-service.json", ".jev-service.lock", ".jev-control.lock", "jev.env.lock") -or
        $_.Name -match '\.(?:db|sqlite3)-(?:wal|shm)$'
    }
    if ($UnexpectedRuntimeFiles) {
        throw "候选包仍含启动态文件，拒绝继续：$($UnexpectedRuntimeFiles.FullName -join ', ')"
    }
    $UnexpectedDocsDirectories = Get-ChildItem -LiteralPath $Bundle -Directory -Force -Recurse | Where-Object {
        $_.Name -ieq "docs"
    }
    if ($UnexpectedDocsDirectories) {
        throw "候选包不应包含docs目录，拒绝继续：$($UnexpectedDocsDirectories.FullName -join ', ')"
    }
    $AllowedReadme = Join-Path $Bundle "README.md"
    $UnexpectedMarkdownFiles = Get-ChildItem -LiteralPath $Bundle -File -Force -Recurse -Filter "*.md" | Where-Object {
        $RelativeMarkdownPath = $_.FullName.Substring($Bundle.Length + 1).Replace('\', '/')
        $IsThirdPartyLicense = $RelativeMarkdownPath -match '^_internal/[^/]+\.dist-info/licenses/.+\.md$'
        $_.FullName -ne $AllowedReadme -and -not $IsThirdPartyLicense
    }
    if ($UnexpectedMarkdownFiles) {
        throw "候选包仅允许根目录README.md和第三方许可Markdown，拒绝继续：$($UnexpectedMarkdownFiles.FullName -join ', ')"
    }
    & $Python (Join-Path $Backend "packaging\generate_release_metadata.py") --bundle $Bundle
    if ($LASTEXITCODE -ne 0) { throw "生产依赖锁或SBOM生成失败。" }
    $ProductVersion = & $Python -c "from jev_workspace.version import __version__; print(__version__)"
    if ($LASTEXITCODE -ne 0 -or -not $ProductVersion) { throw "无法读取产品版本。" }
    $Marker = @{
        product="JEV工作台"; version=$ProductVersion.Trim(); built_at=(Get-Date -Format o); delivery_state="candidate_not_production_accepted";
        task_snapshot_sha256=(Get-FileHash -LiteralPath (Join-Path $Bundle "sqlite.db") -Algorithm SHA256).Hash;
        yp_new_data_tasks_activated=[bool]$ActivateVerifiedYPTasks;
        task_configuration_preserved=[bool]$PreserveTaskConfiguration;
        backend_tests="isolated_api_regression_passed"; real_target_write_test=$RealTargetWriteTest;
        distribution_scope="local_upgrade_snapshot_not_public";
        credential_note="SQLite retains existing encrypted connection configuration; jev.env preserves the inherited JEV_API_KEY and contains no admin password. Different Windows user or machine may require re-entry.";
        requires="verify inherited connections, business confirmation, visual and NX-to-Kingdee acceptance"
    } | ConvertTo-Json
    Set-Content -LiteralPath (Join-Path $Bundle "DELIVERY-STATE.json") -Value $Marker -Encoding utf8

    $SigningStatus = [ordered]@{
        requested=[bool]$CodeSigningThumbprint; required=[bool]$RequireSignature; status="unsigned";
        thumbprint=""; timestamp_url=$TimestampUrl; timestamped=$false; files=@()
    }
    if ($CodeSigningThumbprint) {
        $SigningTargets = @("jev-workspace.exe", "JEV-Service.ps1", "Set-JevProductionAcl.ps1")
        $SigningResults = @()
        foreach ($RelativeTarget in $SigningTargets) {
            $Target = Join-Path $Bundle $RelativeTarget
            if (-not (Test-Path -LiteralPath $Target -PathType Leaf)) {
                throw "缺少必须签名的交付文件：$RelativeTarget"
            }
            $SigningArguments = @{
                FilePath=$Target; Certificate=$SigningCertificate; HashAlgorithm="SHA256"
            }
            if ($TimestampUrl) { $SigningArguments.TimestampServer = $TimestampUrl }
            $AppliedSignature = Set-AuthenticodeSignature @SigningArguments
            if ($AppliedSignature.Status -ne "Valid") {
                throw "交付文件签名失败：$RelativeTarget $($AppliedSignature.Status) $($AppliedSignature.StatusMessage)"
            }
            $VerifiedSignature = Get-AuthenticodeSignature -LiteralPath $Target
            if ($VerifiedSignature.Status -ne "Valid" -or
                $VerifiedSignature.SignerCertificate.Thumbprint -ne $SigningCertificate.Thumbprint) {
                throw "交付文件签名复核失败：$RelativeTarget $($VerifiedSignature.Status)"
            }
            if ($RequireSignature -and -not $VerifiedSignature.TimeStamperCertificate) {
                throw "正式签名缺少可信时间戳：$RelativeTarget"
            }
            $SigningResults += [ordered]@{
                path=$RelativeTarget; status=$VerifiedSignature.Status.ToString();
                signer_thumbprint=$VerifiedSignature.SignerCertificate.Thumbprint;
                timestamped=[bool]$VerifiedSignature.TimeStamperCertificate
            }
        }
        $SigningStatus.status = "valid"
        $SigningStatus.thumbprint = $SigningCertificate.Thumbprint
        $SigningStatus.subject = $SigningCertificate.Subject
        $SigningStatus.timestamped = -not ($SigningResults.timestamped -contains $false)
        $SigningStatus.files = $SigningResults
    }
    $SigningStatus | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $Bundle "SIGNING-STATUS.json") -Encoding utf8

    $HashRows = Get-ChildItem -LiteralPath $Bundle -File -Recurse | Where-Object { $_.Name -ne "SHA256SUMS.json" } |
        Sort-Object FullName | ForEach-Object {
            [ordered]@{ path=$_.FullName.Substring($Bundle.Length + 1).Replace('\', '/'); bytes=$_.Length;
                sha256=(Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
        }
    $HashRows | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath (Join-Path $Bundle "SHA256SUMS.json") -Encoding utf8
    Write-Host "联调候选包（签名状态：$($SigningStatus.status)，非生产验收完成）：$Bundle"
} finally { Pop-Location }

