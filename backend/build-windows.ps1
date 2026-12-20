[CmdletBinding()]
param(
    [string]$Python = (Join-Path $PSScriptRoot ".venv\Scripts\python.exe"),
    [Parameter(Mandatory = $true)]
    [string]$SourceDatabase,
    [string]$SourceAttendanceDatabase = "",
    [string]$SourceCacheDatabase = "",
    [string]$SourceGatewayDatabase = "",
    [switch]$EnableGateway,
    [switch]$GatewayAllowWrites,
    [string]$RealTargetWriteTest = "not_performed",
    [switch]$ActivateVerifiedYPTasks,
    [switch]$PreserveTaskConfiguration,
    [switch]$ProductionAuth,
    [switch]$DevAutoLogin,
    [string]$CodeSigningThumbprint = "",
    [string]$TimestampUrl = "",
    [switch]$RequireSignature,
    [string]$ReleaseStore = (Join-Path $PSScriptRoot "release-store"),
    [switch]$SkipReleaseStore,
    [ValidateSet("Electron")][string]$DesktopShell = "Electron",
    [ValidateRange(1024,65535)][int]$CandidatePort = 8766,
    [switch]$KeepBuildScratch
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PreserveTaskConfiguration -and $ActivateVerifiedYPTasks) {
    throw "保留任务配置不能与任务迁移激活同时使用。"
}
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$Backend = $PSScriptRoot
$Project = Split-Path $Backend -Parent
$env:PYTHONPATH = Join-Path $Backend "src"
$UseDevelopmentProfile = -not $ProductionAuth
if ($DevAutoLogin) {
    throw "开发免登录已废除。所有候选均使用用户名/密码和JWT。"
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
$Release = Join-Path $Backend "dist\candidates\release-$Stamp"
$Work = Join-Path $Backend "build\release-$Stamp"
if ((Test-Path -LiteralPath $Release) -or (Test-Path -LiteralPath $Work)) { throw "输出目录已存在，拒绝覆盖。" }
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "找不到Jev-workspace独立Python环境，请先安装 backend[build,dev]。" }
if (-not (Test-Path -LiteralPath $SourceDatabase -PathType Leaf)) { throw "缺少明确选择的既有任务数据库。" }
$SourceDatabase = (Resolve-Path -LiteralPath $SourceDatabase).Path
$SourceLayout = (& $Python (Join-Path $Backend "packaging\storage_inputs.py") --database $SourceDatabase).Trim()
if ($LASTEXITCODE -ne 0) { throw "来源存储布局核验失败。" }
if ($SourceLayout -eq "unified") {
    if ($SourceAttendanceDatabase -or $SourceGatewayDatabase) { throw "双库来源不得混入遗留分模块数据库。" }
    if (-not $SourceCacheDatabase) { $SourceCacheDatabase = Join-Path (Split-Path $SourceDatabase -Parent) "cache.db" }
    if (-not (Test-Path -LiteralPath $SourceCacheDatabase -PathType Leaf)) { throw "双库来源缺少明确的cache.db。" }
}
if ($SourceCacheDatabase) { $SourceCacheDatabase = (Resolve-Path -LiteralPath $SourceCacheDatabase).Path }
if (-not $SourceAttendanceDatabase -and $SourceLayout -ne "unified") {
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
if (-not $SourceGatewayDatabase -and $SourceLayout -ne "unified") {
    $GatewayCandidate = Join-Path (Split-Path $SourceDatabase -Parent) "gateway\gateway.sqlite3"
    if (Test-Path -LiteralPath $GatewayCandidate -PathType Leaf) { $SourceGatewayDatabase = $GatewayCandidate }
}
if ($SourceGatewayDatabase) {
    if (-not (Test-Path -LiteralPath $SourceGatewayDatabase -PathType Leaf)) { throw "指定网关数据库不存在，拒绝静默丢失配置。" }
    $SourceGatewayDatabase = (Resolve-Path -LiteralPath $SourceGatewayDatabase).Path
}
# Pin inputs before tests/build; a changed working tree cannot silently become a named release.
& $Python (Join-Path $Backend "packaging\release_identity.py") --project $Project --snapshot (Join-Path $Work "SOURCE-INPUT.json")
if ($LASTEXITCODE -ne 0) { throw "构建来源快照失败。" }
$Evidence = Join-Path $Backend "dist\evidence\builds\release-$Stamp"
New-Item -ItemType Directory -Path $Evidence -Force | Out-Null
$null = Start-Transcript -LiteralPath (Join-Path $Evidence 'build.log') -ErrorAction Stop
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
    $RuntimeBuild = Join-Path $Release "jev-runtime"
    $Bundle = Join-Path $Release "jev-workspace"
    $Runtime = Join-Path $Bundle "Runtime"
    New-Item -ItemType Directory -Path $Runtime -Force | Out-Null
    Move-Item -LiteralPath (Join-Path $RuntimeBuild "jev-runtime.exe") -Destination (Join-Path $Runtime "jev-runtime.exe")
    Move-Item -LiteralPath (Join-Path $RuntimeBuild "_internal") -Destination (Join-Path $Runtime "_internal")
    if (Get-ChildItem -LiteralPath $RuntimeBuild -Force | Select-Object -First 1) { throw "Python运行时整理后仍有未知文件。" }
    Remove-Item -LiteralPath $RuntimeBuild -Force
    $RuntimeExe = Join-Path $Runtime "jev-runtime.exe"

    Copy-Item -LiteralPath (Join-Path $Backend "README.md") -Destination (Join-Path $Bundle "README.md")
    # Optional NX writeback is explicitly installed by the source DB administrator.
    # Ship audited SQL, never execute it while packaging or starting JEV.
    $NxMaintenance = Join-Path $Bundle "maintenance\nx-writeback"
    New-Item -ItemType Directory -Path $NxMaintenance -Force | Out-Null
    foreach ($NxFile in @("nx_master_writeback.sql", "nx_document_writeback.sql", "NX-WRITEBACK-README.md")) {
        $NxDestination = if ($NxFile -eq "NX-WRITEBACK-README.md") { "NX-WRITEBACK.txt" } else { $NxFile }
        Copy-Item -LiteralPath (Join-Path $Project "scripts\sql\$NxFile") -Destination (Join-Path $NxMaintenance $NxDestination)
    }

    # GUI owns all end-user start/stop actions. Retain only the administrator ACL tool.
    Get-ChildItem -LiteralPath (Join-Path $Backend "packaging\control") -File | Where-Object { $_.Name -eq 'Set-JevProductionAcl.ps1' } | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $Bundle $_.Name)
    }
    # Candidates default to loopback development mode, always password/JWT authenticated.
    $Config = Join-Path $Bundle "jev.env"
    Remove-Item -LiteralPath $Config -Force -ErrorAction SilentlyContinue
    $ConfigTemplate = if ($UseDevelopmentProfile) { "jev.env.development.example" } else { "jev.env.production.example" }
    Copy-Item -LiteralPath (Join-Path $Backend $ConfigTemplate) -Destination $Config
    # Candidate media never inherit long-term keys or login credentials.
    # Existing installed credentials migrate in place, not through distribution assets.
    $SourceRuntimeConfig = Join-Path (Split-Path $SourceDatabase -Parent) "jev.env"
    $ConfigLines = @(Get-Content -LiteralPath $Config -ErrorAction Stop)
    # Preserve existing gateway enablement unless explicitly overridden; writes require opt-in.
    if (-not $PSBoundParameters.ContainsKey("EnableGateway") -and (Test-Path -LiteralPath $SourceRuntimeConfig)) {
        $EnableGateway = [bool]((Get-Content -LiteralPath $SourceRuntimeConfig) -match '^\s*JEV_GATEWAY_ENABLED\s*=\s*true\s*$')
    }
    $ConfigLines = @($ConfigLines | Where-Object { $_ -notmatch '^\s*JEV_GATEWAY_(ENABLED|ALLOW_WRITES)\s*=' })
    $ConfigLines += "JEV_GATEWAY_ENABLED=$($EnableGateway.ToString().ToLowerInvariant())"
    $ConfigLines += "JEV_GATEWAY_ALLOW_WRITES=$($GatewayAllowWrites.ToString().ToLowerInvariant())"
    Set-Content -LiteralPath $Config -Value $ConfigLines -Encoding utf8
    if ($UseDevelopmentProfile) {
        Write-Warning "正在生成本机开发候选；首次使用请在目标主机的系统设置中设置密码。已有账户保持不变。"
    }
    Remove-Item -LiteralPath (Join-Path $Bundle "admin-first-login.txt") -Force -ErrorAction SilentlyContinue
    $Front = Join-Path $Bundle "frontend"
    New-Item -Path $Front -ItemType Directory | Out-Null
    Get-ChildItem -LiteralPath (Join-Path $Project "frontend\dist") | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $Front -Recurse
    }
    Copy-Item -LiteralPath (Join-Path $Project "docs\gateway-editor-third-party-notices.txt") -Destination (Join-Path $Bundle "gateway-editor-third-party-notices.txt")
    # PyInstaller names the work subdirectory after the .spec file, while the
    # collected runtime directory and executable use the product runtime name.
    & $Python (Join-Path $Backend "packaging\audit_runtime.py") --bundle $Bundle --pyz (Join-Path $Work "jev-workspace\PYZ-00.pyz")
    if ($LASTEXITCODE -ne 0) { throw "运行依赖/旧GUI残留审计未通过。" }
    if ($SourceGatewayDatabase) {
        & $Python (Join-Path $Backend "packaging\gateway_snapshot.py") --source $SourceGatewayDatabase --destination (Join-Path $Bundle "gateway\gateway.sqlite3")
        if ($LASTEXITCODE -ne 0) { throw "网关配置快照失败；不允许丢失接口、授权或密码保护数据。" }
    }
    $ImportArguments = @("--root", $Bundle, "--import-database", $SourceDatabase)
    if ($SourceAttendanceDatabase) {
        $ImportArguments += @("--import-attendance-database", $SourceAttendanceDatabase)
    }
    if ($SourceCacheDatabase) { $ImportArguments += @("--import-cache-database", $SourceCacheDatabase) }
    & $RuntimeExe @ImportArguments
    if ($LASTEXITCODE -ne 0) { throw "实际任务快照备份导入失败。" }
    # Remove only the retired directory credential from the isolated bundle, never the input database.
    & $Python -c "import sqlite3,sys; db=sqlite3.connect(sys.argv[1]); db.execute('PRAGMA secure_delete=ON'); db.execute('DELETE FROM kingdee_settings WHERE name GLOB ?', ('integration-directory-admin:*',)); db.commit(); db.close()" (Join-Path $Bundle "sqlite.db")
    if ($LASTEXITCODE -ne 0) { throw "候选目录凭据清理失败。" }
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
    if ((Get-Content -LiteralPath $Config) -match '^JEV_(API_KEY|DEV_AUTO_LOGIN|TOKEN_TTL_SECONDS)=') {
        throw "候选包仍携带已废除的认证参数。"
    }
    $SourceCollection = Join-Path (Split-Path $SourceDatabase -Parent) "JEV_SC.db"
    if (Test-Path -LiteralPath $SourceCollection -PathType Leaf) {
        & $Python -c "from pathlib import Path; import sys; from jev_workspace.cli import import_database; import_database(Path(sys.argv[1]), Path(sys.argv[2]))" $SourceCollection (Join-Path $Bundle "JEV_SC.db")
        if ($LASTEXITCODE -ne 0) { throw "独立采集库快照导入失败。" }
    }
    & $RuntimeExe --help
    if ($LASTEXITCODE -ne 0) { throw "独立EXE命令入口检查失败。" }
    & $Python (Join-Path $Backend "packaging\finalize_databases.py") --bundle $Bundle
    if ($LASTEXITCODE -ne 0) { throw "候选数据库尚未完整落盘，禁止打包。" }
    # Database import uses the same instance guard as runtime. The guard is no
    # longer held after import, but its marker file must not enter an unstarted
    # delivery medium. Remove every runtime-only artifact and fail closed if a
    # future code path creates another one.
    foreach ($RuntimeOnly in @(
        ".logs", ".jev-service.json", ".jev-service.lock", ".jev-control.lock",
        "jev.env.lock"
    )) {
        $RuntimeArtifact = [IO.Path]::GetFullPath((Join-Path $Bundle $RuntimeOnly))
        $BundleBoundary = [IO.Path]::GetFullPath($Bundle) + [IO.Path]::DirectorySeparatorChar
        if (-not $RuntimeArtifact.StartsWith($BundleBoundary, [StringComparison]::OrdinalIgnoreCase)) { throw '候选运行痕迹路径越界，拒绝清理。' }
        if (Test-Path -LiteralPath $RuntimeArtifact) {
            $ArtifactItem = Get-Item -LiteralPath $RuntimeArtifact -Force
            if (($ArtifactItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw '候选运行痕迹为重解析点，拒绝清理。' }
            if ($ArtifactItem.PSIsContainer -and (Get-ChildItem -LiteralPath $RuntimeArtifact -Force -Recurse | Where-Object { ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0 } | Select-Object -First 1)) { throw '候选运行痕迹含重解析点，拒绝清理。' }
            Remove-Item -LiteralPath $RuntimeArtifact -Recurse -Force
        }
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
        $IsThirdPartyLicense = $RelativeMarkdownPath -match '^Runtime/_internal/[^/]+\.dist-info/licenses/.+\.md$'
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
        gateway_included=$true; gateway_enabled=[bool]$EnableGateway; gateway_allow_writes=[bool]$GatewayAllowWrites;
        storage_layout=$SourceLayout;
        cache_snapshot_preserved=[bool]$SourceCacheDatabase;
        gateway_snapshot_preserved=([bool]$SourceGatewayDatabase -or $SourceLayout -eq "unified");
        gateway_snapshot_sha256=$(if ($SourceGatewayDatabase) { (Get-FileHash -LiteralPath (Join-Path $Bundle "gateway\gateway.sqlite3") -Algorithm SHA256).Hash } else { $null });
        gateway_note="No sandbox or development fixtures copied. Enablement preserved/explicit; writes disabled unless explicitly opted in. Preserve existing runtime env on approved deployment; do not use candidate dev-auth as production authentication.";
        backend_tests="isolated_api_regression_passed"; real_target_write_test=$RealTargetWriteTest;
        distribution_scope="local_upgrade_snapshot_not_public";
        credential_note="SQLite retains existing encrypted connection configuration. Candidate media contain no login credentials; initialize the account in GUI. Different Windows user or machine may require database credential re-entry.";
        requires="verify inherited connections, business confirmation, visual and NX-to-Kingdee acceptance"
    } | ConvertTo-Json
    Set-Content -LiteralPath (Join-Path $Bundle "DELIVERY-STATE.json") -Value $Marker -Encoding utf8

    & (Join-Path $Project 'launcher\package.ps1') -Bundle $Bundle -ProductVersion $ProductVersion.Trim()
    if ($LASTEXITCODE -ne 0) { throw 'GUI交付构建失败。' }
    $BootstrapExe = & (Join-Path $Project "launcher\package-bootstrap.ps1") -OutputDirectory (Join-Path $Work "bootstrap-publish")
    $SigningStatus = [ordered]@{
        requested=[bool]$CodeSigningThumbprint; required=[bool]$RequireSignature; status="unsigned";
        thumbprint=""; timestamp_url=$TimestampUrl; timestamped=$false; files=@()
    }
    if ($CodeSigningThumbprint) {
        $SigningTargets = @("Runtime\jev-runtime.exe", "Jev.Launcher.exe", "Set-JevProductionAcl.ps1", "root/Jev.Launcher.exe")
        $SigningResults = @()
        foreach ($RelativeTarget in $SigningTargets) {
            $Target = if ($RelativeTarget -eq "root/Jev.Launcher.exe") { $BootstrapExe } else { Join-Path $Bundle $RelativeTarget }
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

    $ConfigurationCheck = @("--source", $SourceDatabase, "--candidate", (Join-Path $Bundle "sqlite.db"))
    if ($PreserveTaskConfiguration) { $ConfigurationCheck += "--preserve-task-configuration" }
    & $Python (Join-Path $Backend "packaging\check_configuration_delivery.py") @ConfigurationCheck
    if ($LASTEXITCODE -ne 0) { throw "候选配置数量核验失败，禁止交付丢失配置的数据库。" }
    & $Python -m jev_workspace.releases.seed --bundle $Bundle
    if ($LASTEXITCODE -ne 0) { throw "初装配置种子生成失败，禁止发布空配置。" }
    & $Python (Join-Path $Backend "packaging\release_identity.py") --project $Project --snapshot (Join-Path $Work "SOURCE-INPUT.json") --bundle $Bundle
    if ($LASTEXITCODE -ne 0) { throw "构建期间源码漂移，候选不予发布。" }
    if (Get-ChildItem -LiteralPath $Bundle -File -Recurse | Where-Object { $_.Name -match '\.(?:db|sqlite3)-(?:wal|shm)$' }) {
        throw "最终打包检查发现数据库运行侧文件，禁止交付。"
    }
    $HashRows = Get-ChildItem -LiteralPath $Bundle -File -Recurse | Where-Object { $_.Name -ne "SHA256SUMS.json" } |
        Sort-Object FullName | ForEach-Object {
            [ordered]@{ path=$_.FullName.Substring($Bundle.Length + 1).Replace('\', '/'); bytes=$_.Length;
                sha256=(Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
        }
    $HashRows | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath (Join-Path $Bundle "SHA256SUMS.json") -Encoding utf8
    # Move the temporary mixed bundle into this build's verified scratch boundary.
    # The candidate directory itself becomes the install root; no duplicate legacy bundle is delivered.
    $FrozenInput = Join-Path $Work "frozen-input"
    $ResolvedInput = (Resolve-Path -LiteralPath $Bundle).Path
    $ResolvedRelease = (Resolve-Path -LiteralPath $Release).Path
    $ResolvedWork = (Resolve-Path -LiteralPath $Work).Path
    if ($ResolvedInput -ne [IO.Path]::GetFullPath((Join-Path $ResolvedRelease 'jev-workspace')) -or
        $ResolvedRelease -ne [IO.Path]::GetFullPath((Join-Path $Backend "dist\candidates\release-$Stamp")) -or
        $ResolvedWork -ne [IO.Path]::GetFullPath((Join-Path $Backend "build\release-$Stamp")) -or
        (Test-Path -LiteralPath $FrozenInput)) { throw "候选布局装配路径不符合预期，拒绝移动。" }
    foreach ($Directory in @($ResolvedInput,$ResolvedRelease,$ResolvedWork)) {
        if ((Get-Item -LiteralPath $Directory).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "候选布局包含重解析点，拒绝移动。" }
    }
    Move-Item -LiteralPath $ResolvedInput -Destination $FrozenInput
    # Keep the Electron runtime audit under installation metadata, not beside the root launcher.
    $ElectronVerification = Join-Path $ResolvedRelease 'ELECTRON-VERIFICATION.json'
    if (Test-Path -LiteralPath $ElectronVerification -PathType Leaf) {
        $FrozenElectronVerification = Join-Path $ResolvedWork 'ELECTRON-VERIFICATION.json'
        Move-Item -LiteralPath $ElectronVerification -Destination $FrozenElectronVerification
    }
    $Prepare = @('--bundle', $FrozenInput, '--root', $ResolvedRelease, '--bootstrap', $BootstrapExe, '--port', "$CandidatePort")
    if ($ProductionAuth) { $Prepare += '--production' }
    & $Python (Join-Path $Backend 'packaging\prepare_installation.py') @Prepare
    if ($LASTEXITCODE -ne 0) { throw '候选安装布局装配失败，不得启动；原始构建输入留在本轮临时目录。' }
    $Bundle = Join-Path $Release "app\release-$Stamp\payload"
    foreach ($NxFile in @("nx_master_writeback.sql", "nx_document_writeback.sql", "NX-WRITEBACK.txt")) {
        $PackagedNxFile = Join-Path $Bundle "maintenance\nx-writeback\$NxFile"
        $SourceNxName = if ($NxFile -eq "NX-WRITEBACK.txt") { "NX-WRITEBACK-README.md" } else { $NxFile }
        $SourceNxFile = Join-Path $Project "scripts\sql\$SourceNxName"
        if (-not (Test-Path -LiteralPath $PackagedNxFile -PathType Leaf) -or
            (Get-FileHash -LiteralPath $PackagedNxFile -Algorithm SHA256).Hash -ne (Get-FileHash -LiteralPath $SourceNxFile -Algorithm SHA256).Hash) {
            throw "安装布局缺少或改变 NX 回填文件：$NxFile"
        }
    }

    # Local candidate data only. Never put private account reports in the program payload.
    $IndexRoot = Join-Path (Split-Path $SourceDatabase -Parent) 'kingdee-directory'
    if ($PreserveTaskConfiguration -and (Test-Path -LiteralPath $IndexRoot -PathType Container)) {
        $LocalDirectory = Join-Path $Release 'data\kingdee-directory'
        New-Item -Path $LocalDirectory -ItemType Directory -Force | Out-Null
        Get-ChildItem -LiteralPath $IndexRoot -File | Where-Object {
            $_.Name -cmatch '^((products|objects)\.json|[0-9a-f]{64}\.licenses\.json)$' -and -not $_.LinkType -and $_.Length -le 4194304
        } | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $LocalDirectory }
    }
    $ConfigurationCheck = @("--source", $SourceDatabase, "--candidate", (Join-Path $Release "data\sqlite.db"))
    if ($PreserveTaskConfiguration) { $ConfigurationCheck += "--preserve-task-configuration" }
    & $Python (Join-Path $Backend "packaging\check_configuration_delivery.py") @ConfigurationCheck
    if ($LASTEXITCODE -ne 0) { throw "独立数据目录与来源配置不一致，禁止交付。" }
    if (-not $SkipReleaseStore) {
        $Register = @{ action="register"; bundle=$Bundle; release_id="release-$Stamp" } | ConvertTo-Json -Compress
        & $Python -m jev_workspace --release-store $ReleaseStore --release-control $Register
        if ($LASTEXITCODE -ne 0) { throw "候选完整包已保留，但版本仓登记失败；不得宣称已纳管。" }
        $Compact = @{ action="compact"; release_id="release-$Stamp"; apply=$true } | ConvertTo-Json -Compress
        & $Python -m jev_workspace --release-store $ReleaseStore --release-control $Compact
        if ($LASTEXITCODE -ne 0) { throw "候选已登记，但源包去重失败；请核对后修复。" }
    }
    if (-not $KeepBuildScratch) {
        # Remove only this successful build's private scratch directory, never releases/data.
        $ResolvedWork = (Resolve-Path -LiteralPath $Work).Path
        $ExpectedWork = [IO.Path]::GetFullPath((Join-Path $Backend "build\release-$Stamp"))
        if ($ResolvedWork -ne $ExpectedWork -or -not $ResolvedWork.StartsWith([IO.Path]::GetFullPath((Join-Path $Backend 'build'))+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) { throw '构建临时路径越界，拒绝清理。' }
        $Scratch = Get-Item -LiteralPath $ResolvedWork
        if (($Scratch.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw '构建临时目录为重解析点，拒绝清理。' }
        if (Get-ChildItem -LiteralPath $ResolvedWork -Force -Recurse | Where-Object { ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0 } | Select-Object -First 1) { throw '构建临时目录内含重解析点，拒绝清理。' }
        Remove-Item -LiteralPath $ResolvedWork -Recurse -Force
        Write-Host '本次成功构建的临时文件已清理；SOURCE-STATE及发布清单仍随候选保留。'
    }
    Write-Host "联调候选包（签名状态：$($SigningStatus.status)，非生产验收完成）：$Release"
} finally { Pop-Location; Stop-Transcript | Out-Null }
