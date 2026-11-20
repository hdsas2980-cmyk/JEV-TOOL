param(
    [string]$Python = (Join-Path $PSScriptRoot ".venv\Scripts\python.exe"),
    [int]$Port = 8766,
    [string]$BindAddress = "127.0.0.1"
)
$ErrorActionPreference = "Stop"
$Backend = $PSScriptRoot
$Runtime = Join-Path $Backend ".runtime"
$Frontend = Join-Path (Split-Path $Backend -Parent) "frontend"
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "找不到Python，请指定-Python。" }
$env:PYTHONPATH = Join-Path $Backend "src"
# Browser package imports must be bundled; never serve raw ES module sources.
Push-Location $Frontend
try {
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw "前端构建失败，未启动服务。" }
} finally { Pop-Location }
$env:JEV_FRONTEND_DIR = Join-Path $Frontend "dist"
# This entry point is only for local source testing. Passwordless development
# must stay on loopback so it neither exposes the workspace nor requests a
# Windows Firewall exception. Packaged/production authentication remains under
# the deployment's jev.env.
$env:JEV_DEPLOYMENT_PROFILE = "development"
$env:JEV_DEV_AUTO_LOGIN = "true"
$env:JEV_COOKIE_SECURE = "false"
& $Python -m jev_workspace --root $Runtime --host $BindAddress --port $Port
exit $LASTEXITCODE
