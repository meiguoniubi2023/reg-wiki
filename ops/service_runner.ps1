# RegWiki Windows 后台常驻守护进程（由任务计划程序 RegWiki-Server 静默拉起，无黑框防冻结、崩溃 5 秒自愈、日志自动轮转）
$ErrorActionPreference = "Continue"

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir
. (Join-Path $OpsDir "common.ps1")
$BackendDir = Join-Path $RootDir "backend"
$BackendEnvPath = Join-Path $BackendDir ".env"
$RunDir = Join-Path $RootDir ".run"
$LogDir = Join-Path $RootDir "logs"

New-Item -ItemType Directory -Path $RunDir -Force | Out-Null
New-Item -ItemType Directory -Path $LogDir -Force | Out-Null

$SupervisorLog = Join-Path $LogDir "service_supervisor.log"
$StdoutLog = Join-Path $LogDir "server_stdout.log"
$StderrLog = Join-Path $LogDir "server_stderr.log"

function Write-SupervisorLog {
    param([string]$Message)
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $SupervisorLog -Value "[$ts] $Message" -Encoding UTF8
}

function Rotate-LogIfNeeded {
    param(
        [string]$FilePath,
        [int]$MaxMB = 10,
        [int]$MaxKeep = 5
    )
    if (-not (Test-Path $FilePath)) { return }
    $info = Get-Item $FilePath -ErrorAction SilentlyContinue
    if (-not $info -or $info.Length -lt ($MaxMB * 1MB)) { return }
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $archived = "$FilePath.$stamp.bak"
    try {
        Move-Item -Path $FilePath -Destination $archived -Force
        $dir = Split-Path -Parent $FilePath
        $leaf = Split-Path -Leaf $FilePath
        Get-ChildItem -Path $dir -Filter "$leaf.*.bak" | Sort-Object LastWriteTime -Descending | Select-Object -Skip $MaxKeep | Remove-Item -Force -ErrorAction SilentlyContinue
    } catch {
        # 文件正被占用时跳过本次轮转
    }
}

function Get-RedactedProxyDisplay {
    param([string]$RawUrl)
    if ([string]::IsNullOrWhiteSpace($RawUrl)) { return "system/direct" }
    try {
        $s = $RawUrl.Trim()
        if ($s -notmatch "^[a-zA-Z][a-zA-Z0-9+.-]*://") { $s = "http://$s" }
        $u = [System.Uri]$s
        $portPart = if ($u.IsDefaultPort) { "" } else { ":$($u.Port)" }
        return "$($u.Scheme)://$($u.Host)$portPart"
    } catch {
        return "<configured>"
    }
}

# 记录守护进程 PID 与实际运行身份
$RunAsUser = try { (& whoami.exe 2>$null | Select-Object -First 1).Trim() } catch { $env:USERNAME }
Set-Content -Path (Join-Path $RunDir "service_supervisor.pid") -Value $PID -Encoding ASCII
Write-SupervisorLog "RegWiki 后台守护进程启动 (SupervisorPID=$PID, RunAs=$RunAsUser, RootDir=$RootDir)"

while ($true) {
    # 每次循环（含热重启）优先读取最新 backend\.env，绝不被上一轮写入进程环境的旧 BIND_HOST/BACKEND_PORT/SSL 覆盖
    Remove-Item -Path "Env:\BIND_HOST" -ErrorAction SilentlyContinue
    Remove-Item -Path "Env:\BACKEND_PORT" -ErrorAction SilentlyContinue
    Remove-Item -Path "Env:\SSL_CERTFILE" -ErrorAction SilentlyContinue
    Remove-Item -Path "Env:\SSL_KEYFILE" -ErrorAction SilentlyContinue
    $EnvMap = Read-BackendEnv -EnvPath $BackendEnvPath
    $BindHost = Read-BackendBindHost -EnvPath $BackendEnvPath -DefaultHost "0.0.0.0"
    $BackendPort = [string](Read-BackendPort -EnvPath $BackendEnvPath -DefaultPort 18801)
    $SslCfg = Read-BackendSslConfig -EnvPath $BackendEnvPath -BackendDir $BackendDir
    if (-not $SslCfg.Valid) {
        Write-SupervisorLog "[ERROR] $($SslCfg.Error) 15 秒后重试校验..."
        Start-Sleep -Seconds 15
        continue
    }
    if ($SslCfg.Warning) {
        Write-SupervisorLog "[WARN] $($SslCfg.Warning)"
    }

    $PortablePy = Join-Path $RootDir "runtime\python\python.exe"
    $VenvPy = Join-Path $BackendDir ".venv\Scripts\python.exe"
    $PyExe = if (Test-Path $PortablePy) { $PortablePy } else { $VenvPy }

    if (-not (Test-Path $PyExe)) {
        Write-SupervisorLog "[ERROR] 未找到 Python 运行时：$PyExe，15 秒后重试"
        Start-Sleep -Seconds 15
        continue
    }

    Rotate-LogIfNeeded -FilePath $SupervisorLog -MaxMB 10 -MaxKeep 5
    Rotate-LogIfNeeded -FilePath $StdoutLog -MaxMB 10 -MaxKeep 5
    Rotate-LogIfNeeded -FilePath $StderrLog -MaxMB 10 -MaxKeep 5

    $env:PYTHONUTF8 = "1"
    $env:PYTHONNOUSERSITE = "1"
    $env:APP_MODE = "prod"
    $env:BIND_HOST = $BindHost
    $env:BACKEND_PORT = $BackendPort

    # 每次拉起 uvicorn 前同步系统实时敏感环境变量，清理已被移除的旧环境变量快照（防止热重启继续继承旧密码）
    foreach ($secVar in @("ADMIN_PASSWORD", "ARK_API_KEY", "LLM_API_KEY", "EMBEDDING_API_KEY", "REGWIKI_PROXY_USER", "REGWIKI_PROXY_PASSWORD")) {
        $liveVal = [Environment]::GetEnvironmentVariable($secVar, "User")
        if ([string]::IsNullOrWhiteSpace($liveVal)) {
            $liveVal = [Environment]::GetEnvironmentVariable($secVar, "Machine")
        }
        if ([string]::IsNullOrWhiteSpace($liveVal)) {
            Remove-Item -Path ("Env:\" + $secVar) -ErrorAction SilentlyContinue
        } else {
            Set-Item -Path ("Env:\" + $secVar) -Value $liveVal
        }
    }

    $EffOutboundProxy = Get-ConfigValue -EnvMap $EnvMap -Name "OUTBOUND_PROXY_URL" -Default ""
    $ProxySummary = Get-RedactedProxyDisplay -RawUrl $EffOutboundProxy
    $RestartFlag = Join-Path $RunDir "restart.flag"
    if (Test-Path -LiteralPath $RestartFlag) {
        Remove-Item -LiteralPath $RestartFlag -Force -ErrorAction SilentlyContinue
    }

    Write-SupervisorLog "正在拉起 uvicorn 单端口服务 (RunAs=$RunAsUser, scheme=$($SslCfg.Scheme), host=$BindHost, port=$BackendPort, proxy=$ProxySummary, python=$PyExe)"
    $uvicornArgs = @("-m", "uvicorn", "app.main:app", "--host", $BindHost, "--port", $BackendPort, "--no-use-colors")
    if ($SslCfg.Enabled) {
        $uvicornArgs += @("--ssl-certfile", $SslCfg.CertFile, "--ssl-keyfile", $SslCfg.KeyFile)
    }
    $manualRestart = $false
    try {
        $proc = Start-Process -FilePath $PyExe `
            -ArgumentList $uvicornArgs `
            -WorkingDirectory $BackendDir `
            -WindowStyle Hidden `
            -RedirectStandardOutput $StdoutLog `
            -RedirectStandardError $StderrLog `
            -PassThru
        Set-Content -Path (Join-Path $RunDir "service_child.pid") -Value $proc.Id -Encoding ASCII
        Write-SupervisorLog "uvicorn 已启动 (ChildPID=$($proc.Id))"

        while (-not $proc.HasExited) {
            if (Test-Path -LiteralPath $RestartFlag) {
                $manualRestart = $true
                Remove-Item -LiteralPath $RestartFlag -Force -ErrorAction SilentlyContinue
                Write-SupervisorLog "[热重启] 检测到 .run\restart.flag，正在重启 uvicorn (ChildPID=$($proc.Id)) 以加载新版本代码..."
                & taskkill.exe /PID $proc.Id /T /F 2>$null | Out-Null
                try { $proc.WaitForExit(5000) | Out-Null } catch {}
                break
            }
            Start-Sleep -Milliseconds 1000
        }

        if ($manualRestart) {
            Write-SupervisorLog "[热重启] 旧 uvicorn 已停止，1 秒后自动拉起新实例..."
        } else {
            Write-SupervisorLog "[WARN] uvicorn 进程已退出 (ExitCode=$($proc.ExitCode))，5 秒后自动拉起..."
        }
    } catch {
        Write-SupervisorLog "[ERROR] 拉起 uvicorn 异常：$($_.Exception.Message)，5 秒后重试..."
    }
    if ($manualRestart) {
        Start-Sleep -Seconds 1
    } else {
        Start-Sleep -Seconds 5
    }
}
