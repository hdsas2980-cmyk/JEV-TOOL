[CmdletBinding()]
param(
    [Parameter(Position=0)]
    [ValidateSet('menu','start','stop','restart','status','force-stop','open','config','logs')]
    [string]$Action = 'menu'
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$Exe = Join-Path $Root 'jev-workspace.exe'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = [Console]::OutputEncoding
if (-not (Test-Path -LiteralPath $Exe -PathType Leaf)) { throw '请将管理脚本与jev-workspace.exe放在同一目录。' }

function Invoke-JevAction([string]$Operation) {
    switch ($Operation) {
        'force-stop' {
            $Raw = & $Exe --root $Root --control status --control-json
            if ($LASTEXITCODE -ne 0) { Write-Host '无法读取服务状态，未强制结束任何进程。'; return 1 }
            $State = $Raw | ConvertFrom-Json
            if (-not $State.pid) { Write-Host '没有可强制结束的JEV实例。'; return 1 }
            Write-Host ('实际运行目录：' + $State.root)
            Write-Host '警告：强制结束可能留下未确认的金蝶提交；不会自动重试任务。'
            $Confirm = Read-Host ('将强制结束PID ' + $State.pid + '，请输入相同进程号确认')
            if ($Confirm -ne [string]$State.pid) { Write-Host '进程号确认不一致，未强制结束。'; return 1 }
            & $Exe --root $Root --control force-stop --confirm-pid ([int]$State.pid) | Out-Host
            return $LASTEXITCODE
        }
        'open' {
            $Raw = & $Exe --root $Root --control status --control-json
            if ($LASTEXITCODE -ne 0) { Write-Host '无法读取服务状态，未打开网页。'; return 1 }
            $State = $Raw | ConvertFrom-Json
            if (-not $State.ready) { Write-Host '服务尚未就绪，请先启动并查看状态。'; return 1 }
            Start-Process -FilePath $State.url | Out-Null
            return 0
        }
        'config' {
            $Raw = & $Exe --root $Root --control status --control-json
            if ($LASTEXITCODE -ne 0) { Write-Host '无法核验实际目录，未打开配置。'; return 1 }
            $State = $Raw | ConvertFrom-Json
            $Config = Join-Path $State.root 'jev.env'
            Write-Host ('配置路径：' + $Config)
            if (-not (Test-Path -LiteralPath $Config)) { Write-Host '配置尚不存在，请先启动一次服务。'; return 1 }
            # User explicitly requested an interactive editor, not a background helper.
            Start-Process -FilePath 'notepad.exe' -ArgumentList ('"{0}"' -f $Config) | Out-Null
            Write-Host '修改配置后请通过菜单重启服务；不要公开文件中的密码和接口密钥。'
            return 0
        }
        'logs' {
            $Raw = & $Exe --root $Root --control status --control-json
            if ($LASTEXITCODE -ne 0) { Write-Host '无法核验实际目录，未打开日志。'; return 1 }
            $State = $Raw | ConvertFrom-Json
            $Logs = Join-Path $State.root '.logs'
            Write-Host ('日志目录：' + $Logs)
            if (-not (Test-Path -LiteralPath $Logs)) { Write-Host '尚未生成服务日志。'; return 1 }
            Start-Process -FilePath 'explorer.exe' -ArgumentList ('"{0}"' -f $Logs) | Out-Null
            return 0
        }
        default {
            & $Exe --root $Root --control $Operation | Out-Host
            return $LASTEXITCODE
        }
    }
}
try {
    if ($Action -ne 'menu') { exit (Invoke-JevAction $Action) }
    while ($true) {
        Write-Host ''
        Write-Host '========== JEV工作台 · 本机服务管理 =========='
        Write-Host ('管理器目录：' + $Root)
        Write-Host '1 启动服务（后台，无新增服务窗口）'
        Write-Host '2 停止服务（按实际端口发现实例，优先正常停止）'
        Write-Host '3 重启服务（停止完成后再启动，应用env修改）'
        Write-Host '4 查看状态、进程和访问地址'
        Write-Host '5 打开工作台网页'
        Write-Host '6 编辑jev.env配置'
        Write-Host '7 打开日志目录'
        Write-Host '8 强制结束服务（仅确认JEV进程号后执行）'
        Write-Host '0 退出管理菜单（不停止服务）'
        Write-Host '说明：可发现其他发布目录中的JEV实例；不会按端口结束无关程序。'
        $Choice = Read-Host '请选择'
        if ($Choice -eq '0') { exit 0 }
        $Operations = @{'1'='start';'2'='stop';'3'='restart';'4'='status';'5'='open';'6'='config';'7'='logs';'8'='force-stop'}
        if ($Operations.ContainsKey($Choice)) {
            $Result = Invoke-JevAction $Operations[$Choice]
            if ($Result -ne 0) { Write-Host '本次操作未完成，请按上述提示处理；不会强杀或重复启动。' }
        } else { Write-Host '请输入0～8。' }
    }
} catch {
    Write-Host ('管理操作失败：' + $_.Exception.Message)
    exit 1
}
