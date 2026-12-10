# RegWiki 普通用户免管理员热重启后台服务脚本（通过 .run\restart.flag 通知守护进程重启 uvicorn 加载新代码）
# 说明：无需 UAC 管理员权限，适合管理员首次安装完后台服务后，普通用户日常更新代码后一键重启生效
$ErrorActionPreference = "Stop"

try {
    [Console]::InputEncoding  = New-Object System.Text.UTF8Encoding($false)
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $OutputEncoding           = New-Object System.Text.UTF8Encoding($false)
} catch {}

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir
$BackendDir = Join-Path $RootDir "backend"
$BackendEnvPath = Join-Path $BackendDir ".env"
$RunDir = Join-Path $RootDir ".run"
$SupPidFile = Join-Path $RunDir "service_supervisor.pid"
$ChildPidFile = Join-Path $RunDir "service_child.pid"
$RestartFlag = Join-Path $RunDir "restart.flag"

function Read-BackendPort {
    param([string]$EnvPath)
    $osVal = [Environment]::GetEnvironmentVariable("BACKEND_PORT")
    $p = 0
    if ($osVal -and [int]::TryParse($osVal.Trim(), [ref]$p) -and $p -gt 0 -and $p -le 65535) {
        return $p
    }
    if (Test-Path -LiteralPath $EnvPath) {
        foreach ($line in Get-Content -LiteralPath $EnvPath -Encoding UTF8 -ErrorAction SilentlyContinue) {
            $t = $line.Trim()
            if (-not $t -or $t.StartsWith("#")) { continue }
            $eq = $t.IndexOf("=")
            if ($eq -le 0) { continue }
            if ($t.Substring(0, $eq).Trim() -eq "BACKEND_PORT") {
                $v = $t.Substring($eq + 1).Trim().Trim('"').Trim("'")
                if ([int]::TryParse($v, [ref]$p) -and $p -gt 0 -and $p -le 65535) {
                    return $p
                }
            }
        }
    }
    return 18801
}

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
Write-Host "  RegWiki 后台服务免管理员热重启（加载新版本代码）" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

if (-not (Test-Path -LiteralPath $RunDir)) {
    Write-Host "[错误] 未找到 .run 目录：后台自启服务似乎尚未安装或未运行。" -ForegroundColor Red
    Write-Host "  提示：如果是手动双击 start.bat 运行，请直接重新双击 start.bat 即可。" -ForegroundColor Yellow
    exit 1
}

$supPid = Read-PidFile -Path $SupPidFile
$supAlive = $false
if ($supPid -gt 0) {
    $supProc = Get-Process -Id $supPid -ErrorAction SilentlyContinue
    if ($supProc) { $supAlive = $true }
}
if (-not $supAlive) {
    Write-Host "[错误] 未检测到正在运行的后台守护进程 (service_supervisor.pid=$supPid)。" -ForegroundColor Red
    Write-Host "  请确认管理员已通过 ops\manage.bat 安装并启动后台服务，或改用 start.bat 启动。" -ForegroundColor Yellow
    exit 1
}

$oldChildPid = Read-PidFile -Path $ChildPidFile
$BackendPort = Read-BackendPort -EnvPath $BackendEnvPath

Write-Host "[1/3] 检测到守护进程存活 (SupervisorPID=$supPid, 当前 uvicorn PID=$oldChildPid)" -ForegroundColor Gray
try {
    $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Set-Content -LiteralPath $RestartFlag -Value "restart_requested_at=$stamp by=$env:USERNAME" -Encoding UTF8
} catch {
    Write-Host "[错误] 无法写入重启触发文件 $RestartFlag ：$($_.Exception.Message)" -ForegroundColor Red
    Write-Host "  请确认当前账号对部署目录及 .run 目录具有写入权限。" -ForegroundColor Yellow
    exit 1
}
Write-Host "[2/3] 已发送热重启信号 (.run\restart.flag)，等待后台守护进程重启 uvicorn..." -ForegroundColor Cyan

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
    Write-Host "[警告] 15 秒内守护进程未消费重启信号。" -ForegroundColor Red
    Write-Host "  可能原因：后台正在运行旧版 ops\service_runner.ps1（尚未支持热重启信号），请让管理员重跑一次 ops\manage.bat 更新守护进程。" -ForegroundColor Yellow
    exit 1
}

Write-Host "[3/3] 守护进程已拉起新 uvicorn (PID: $oldChildPid -> $newChildPid)，正在探活端口 $BackendPort..." -ForegroundColor Cyan

$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        $req = [System.Net.HttpWebRequest]::Create("http://127.0.0.1:$BackendPort/api/status")
        $req.Timeout = 1500
        $req.Proxy = [System.Net.GlobalProxySelection]::GetEmptyWebProxy()
        $resp = $req.GetResponse()
        $code = [int]$resp.StatusCode
        $resp.Close()
        if ($code -eq 200) { $ready = $true; break }
    } catch {}
}

Write-Host ""
if ($ready) {
    Write-Host "RegWiki 后台服务热重启成功！新版本代码已生效。" -ForegroundColor Green
    Write-Host "  进程切换：PID $oldChildPid -> PID $newChildPid" -ForegroundColor DarkCyan
    Write-Host "  本机地址：http://127.0.0.1:$BackendPort" -ForegroundColor Cyan
} else {
    Write-Host "[警告] 服务在 15 秒内未返回 200，请检查日志目录：$(Join-Path $RootDir 'logs')" -ForegroundColor Red
    exit 1
}
