# RegWiki 热重启后台服务脚本（通过 .run\restart.flag 通知守护进程重启 uvicorn 加载新代码）
$ErrorActionPreference = "Stop"

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir
. (Join-Path $OpsDir "common.ps1")
Initialize-Utf8Console

$BackendDir = Join-Path $RootDir "backend"
$BackendEnvPath = Join-Path $BackendDir ".env"
$RunDir = Join-Path $RootDir ".run"
$SupPidFile = Join-Path $RunDir "service_supervisor.pid"
$ChildPidFile = Join-Path $RunDir "service_child.pid"
$RestartFlag = Join-Path $RunDir "restart.flag"

function Read-PidFile {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return 0 }
    $raw = (Get-Content -LiteralPath $Path -ErrorAction SilentlyContinue | Select-Object -First 1)
    $n = 0
    if ($raw -and [int]::TryParse($raw.Trim(), [ref]$n) -and $n -gt 0) {
        return $n
    }
    return 0
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host (T "  RegWiki 后台服务热重启（加载新版本代码 / .env 配置）" "  RegWiki Background Service Hot-Restart (Apply Code/.env)") -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

if (-not (Test-Path -LiteralPath $RunDir)) {
    Write-Host (T "[错误] 未找到 .run 目录：后台自启服务似乎尚未安装或未运行。" "[Error] .run folder not found: background service is not installed or not running.") -ForegroundColor Red
    Write-Host (T "  提示：如果是手动双击 start.bat 运行，请直接重新双击 start.bat 即可。" "  Hint: If started via start.bat, simply run start.bat again.") -ForegroundColor Yellow
    exit 1
}

$supPid = Read-PidFile -Path $SupPidFile
$supAlive = $false
if ($supPid -gt 0) {
    $supProc = Get-Process -Id $supPid -ErrorAction SilentlyContinue
    if ($supProc) { $supAlive = $true }
}
if (-not $supAlive) {
    Write-Host (T "[错误] 未检测到正在运行的后台守护进程 (service_supervisor.pid=$supPid)。" "[Error] Background supervisor process is not running (service_supervisor.pid=$supPid).") -ForegroundColor Red
    Write-Host (T "  请确认已通过 ops\manage.bat 选 [2] 安装并启动后台服务，或改用 start.bat 启动。" "  Hint: Run ops\manage.bat -> [2] to install/start the service, or use start.bat.") -ForegroundColor Yellow
    exit 1
}

$oldChildPid = Read-PidFile -Path $ChildPidFile
$BackendPort = Read-BackendPort -EnvPath $BackendEnvPath
$BindHost = Read-BackendBindHost -EnvPath $BackendEnvPath -DefaultHost "0.0.0.0"
$ProbeHost = Resolve-ProbeHost -BindHost $BindHost
$SslCfg = Read-BackendSslConfig -EnvPath $BackendEnvPath -BackendDir $BackendDir
if (-not $SslCfg.Valid) {
    Write-Host "[ERROR] $($SslCfg.Error)" -ForegroundColor Red
    Write-Host (T "  热重启已中止，原正在运行的后台服务实例保持不变。" "  Hot-restart aborted; existing running service instance was kept untouched.") -ForegroundColor Yellow
    exit 1
}
$Scheme = $SslCfg.Scheme

Write-Host (T "[1/3] 检测到守护进程存活 (SupervisorPID=$supPid, 当前 uvicorn PID=$oldChildPid)" "[1/3] Supervisor alive (SupervisorPID=$supPid, current uvicorn PID=$oldChildPid)") -ForegroundColor Gray
try {
    $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Set-Content -LiteralPath $RestartFlag -Value "restart_requested_at=$stamp by=$env:USERNAME" -Encoding UTF8
} catch {
    Write-Host (T "[错误] 无法写入重启触发文件 $RestartFlag ：$($_.Exception.Message)" "[Error] Failed to write restart flag ${RestartFlag}: $($_.Exception.Message)") -ForegroundColor Red
    exit 1
}
Write-Host (T "[2/3] 已发送热重启信号 (.run\restart.flag)，等待后台守护进程重启 uvicorn..." "[2/3] Restart signal sent (.run\restart.flag); waiting for supervisor to restart uvicorn...") -ForegroundColor Cyan

$newChildPid = 0
$flagConsumed = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    if (-not (Test-Path -LiteralPath $RestartFlag)) {
        $flagConsumed = $true
    }
    $curPid = Read-PidFile -Path $ChildPidFile
    if ($flagConsumed -and $curPid -gt 0 -and $curPid -ne $oldChildPid) {
        $newChildPid = $curPid
        break
    }
}

if (-not $flagConsumed) {
    Write-Host (T "[警告] 15 秒内守护进程未消费重启信号，请通过 ops\manage.bat 选 [2] 重装服务。" "[Warn] Restart flag not consumed within 15s. Please run ops\manage.bat -> [2] to reinstall.") -ForegroundColor Red
    exit 1
}

if ($SslCfg.Warning) {
    Write-Host "[WARN] $($SslCfg.Warning)" -ForegroundColor Yellow
}

Write-Host (T "[3/3] 守护进程已拉起新 uvicorn (PID: $oldChildPid -> $newChildPid)，正在探活 ${Scheme}://${ProbeHost}:${BackendPort}（最长 30 秒）..." "[3/3] New uvicorn started (PID: $oldChildPid -> $newChildPid); probing ${Scheme}://${ProbeHost}:${BackendPort} (up to 30s)...") -ForegroundColor Cyan

$ready = $false
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Milliseconds 500
    if (Test-RegWikiEndpointReady -Url "${Scheme}://${ProbeHost}:${BackendPort}/api/status") {
        $ready = $true
        break
    }
}

Write-Host ""
if ($ready) {
    Write-Host (T "RegWiki 后台服务热重启成功！新版本代码与配置已生效。" "RegWiki background service hot-restarted successfully!") -ForegroundColor Green
    Write-Host ((T "  进程切换：" "  PID Switch: ") + "PID $oldChildPid -> PID $newChildPid") -ForegroundColor DarkCyan
    Write-Host ((T "  访问地址：" "  Bind URL  : ") + "${Scheme}://${ProbeHost}:${BackendPort} (BIND_HOST=$BindHost)") -ForegroundColor Cyan
} else {
    Write-Host (T "[警告] ${Scheme}://${ProbeHost}:${BackendPort} 在 30 秒内未返回 200，请检查日志目录：$(Join-Path $RootDir 'logs')" "[Warn] ${Scheme}://${ProbeHost}:${BackendPort} did not return HTTP 200 within 30s. Check logs: $(Join-Path $RootDir 'logs')") -ForegroundColor Red
    exit 1
}
