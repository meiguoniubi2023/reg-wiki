# RegWiki 一键启动 / 重启脚本（读取 backend/.env，支持自定义内网 IP/端口与 dev/prod 双模式）
$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"
$BackendEnvPath = Join-Path $BackendDir ".env"
$RunDir = Join-Path $RootDir ".run"
$PortablePython = Join-Path $RootDir "runtime\python\python.exe"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (Test-Path $PortablePython) {
    $BackendPython = $PortablePython
    $RuntimeLabel = "内置绿色便携 Python (免安装)"
} else {
    $BackendPython = $VenvPython
    $RuntimeLabel = "本地开发虚拟环境 (.venv)"
}

function Read-BackendEnv {
    param([string]$EnvPath)
    $map = @{}
    if (-not (Test-Path $EnvPath)) {
        return $map
    }
    foreach ($line in Get-Content -Path $EnvPath -Encoding UTF8 -ErrorAction SilentlyContinue) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
        $eqIdx = $trimmed.IndexOf("=")
        if ($eqIdx -le 0) { continue }
        $k = $trimmed.Substring(0, $eqIdx).Trim()
        $v = $trimmed.Substring($eqIdx + 1).Trim()
        if ($v.Length -ge 2 -and (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'")))) {
            $v = $v.Substring(1, $v.Length - 2)
        }
        $map[$k] = $v
    }
    return $map
}

function Get-ConfigValue {
    param(
        [hashtable]$EnvMap,
        [string]$Name,
        [string]$Default = ""
    )
    $osVal = [Environment]::GetEnvironmentVariable($Name)
    if (-not [string]::IsNullOrWhiteSpace($osVal)) {
        return $osVal.Trim()
    }
    if ($EnvMap.ContainsKey($Name) -and -not [string]::IsNullOrWhiteSpace($EnvMap[$Name])) {
        return $EnvMap[$Name].Trim()
    }
    return $Default
}

function Get-PortValue {
    param(
        [hashtable]$EnvMap,
        [string]$Name,
        [int]$DefaultPort
    )
    $raw = Get-ConfigValue -EnvMap $EnvMap -Name $Name -Default ([string]$DefaultPort)
    $parsed = 0
    if ([int]::TryParse($raw, [ref]$parsed) -and $parsed -gt 0 -and $parsed -le 65535) {
        return $parsed
    }
    return $DefaultPort
}

function Get-LocalLanIPv4 {
    try {
        $candidates = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {
            $_.IPAddress -notlike "127.*" -and
            $_.IPAddress -notlike "169.254.*" -and
            $_.IPAddress -ne "0.0.0.0" -and
            $_.AddressState -eq "Preferred"
        }
        if ($candidates) {
            $physical = $candidates | Where-Object {
                $_.InterfaceAlias -notmatch "vEthernet|WSL|Docker|VMware|VirtualBox|Loopback|Tailscale|ZeroTier|Hyper-V"
            }
            $pool = if ($physical) { $physical } else { $candidates }
            $private = $pool | Where-Object {
                $_.IPAddress -match "^(192\.168\.|10\.|172\.(1[6-9]|2[0-9]|3[0-1])\.)"
            }
            $picked = if ($private) { $private | Select-Object -First 1 } else { $pool | Select-Object -First 1 }
            if ($picked -and $picked.IPAddress) {
                return [string]$picked.IPAddress
            }
        }
    } catch {
        # 回退到 .NET DNS 探测
    }
    try {
        $addrs = [System.Net.Dns]::GetHostAddresses([System.Net.Dns]::GetHostName()) | Where-Object {
            $_.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork -and
            $_.IPAddressToString -notlike "127.*" -and
            $_.IPAddressToString -notlike "169.254.*"
        }
        if ($addrs) {
            return ($addrs | Select-Object -First 1).IPAddressToString
        }
    } catch {
        # 忽略
    }
    return ""
}

function Encode-PowerShellCommand {
    param([string]$ScriptText)
    $bytes = [System.Text.Encoding]::Unicode.GetBytes($ScriptText)
    return [Convert]::ToBase64String($bytes)
}

function Test-AnyUrlReady {
    param([string[]]$Urls)
    foreach ($u in $Urls) {
        try {
            $req = [System.Net.HttpWebRequest]::Create($u)
            $req.Method = "GET"
            $req.Timeout = 1500
            $req.Proxy = [System.Net.GlobalProxySelection]::GetEmptyWebProxy()
            $resp = $req.GetResponse()
            $statusCode = [int]$resp.StatusCode
            $resp.Close()
            if ($statusCode -ge 200 -and $statusCode -lt 500) {
                return $true
            }
        } catch [System.Net.WebException] {
            if ($_.Exception.Response) {
                $statusCode = [int]$_.Exception.Response.StatusCode
                $_.Exception.Response.Close()
                if ($statusCode -ge 200 -and $statusCode -lt 500) {
                    return $true
                }
            }
        } catch {
            # 服务尚未监听，继续尝试下一个地址
        }
    }
    return $false
}

function Wait-ServiceReady {
    param(
        [string[]]$Urls,
        [int]$Port,
        [int]$TimeoutSeconds = 20
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-AnyUrlReady -Urls $Urls) {
            return $true
        }
        Start-Sleep -Milliseconds 400
    }
    # 兜底：若 HTTP 被代理/安全软件拦截但端口已处于 Listen，仍视为已启动
    $listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    return [bool]$listening
}

# 读取 backend/.env 部署参数（未配置时使用合理默认值，零硬编码 IP）
$EnvMap = Read-BackendEnv -EnvPath $BackendEnvPath
$AppMode = (Get-ConfigValue -EnvMap $EnvMap -Name "APP_MODE" -Default "dev").ToLowerInvariant()
if ($AppMode -notin @("dev", "prod")) { $AppMode = "dev" }
$BindHost = Get-ConfigValue -EnvMap $EnvMap -Name "BIND_HOST" -Default "0.0.0.0"
$BackendPort = Get-PortValue -EnvMap $EnvMap -Name "BACKEND_PORT" -DefaultPort 18801
$FrontendPort = Get-PortValue -EnvMap $EnvMap -Name "FRONTEND_PORT" -DefaultPort 15173
$PublicHost = Get-ConfigValue -EnvMap $EnvMap -Name "PUBLIC_HOST" -Default ""

$IsWildcardBind = ($BindHost -in @("0.0.0.0", "::", "*"))
$ProbeHost = if ($IsWildcardBind) { "127.0.0.1" } else { $BindHost }
$LanHost = $PublicHost
if (-not $LanHost) {
    if ($IsWildcardBind) {
        $LanHost = Get-LocalLanIPv4
    } elseif ($BindHost -notin @("127.0.0.1", "localhost")) {
        $LanHost = $BindHost
    }
}

$ModeLabel = if ($AppMode -eq "prod") { "生产模式 (prod · 单端口托管前后端)" } else { "开发模式 (dev · 双窗口热更新)" }

Write-Host "=============================================" -ForegroundColor Cyan
Write-Host "  RegWiki 企业法规知识库 - 一键启动 / 重启" -ForegroundColor Cyan
Write-Host "=============================================" -ForegroundColor Cyan
$PortSummary = if ($AppMode -eq "dev") { "后端端口=$BackendPort | 前端端口=$FrontendPort" } else { "单端口=$BackendPort" }
Write-Host "[运行模式] $ModeLabel" -ForegroundColor DarkCyan
Write-Host "[运行环境] $RuntimeLabel" -ForegroundColor DarkCyan
Write-Host "[监听配置] BIND_HOST=$BindHost | $PortSummary" -ForegroundColor DarkCyan

# 1. 检查 Python 运行时、配置文件与环境变量（绝不打印密钥明文）
if (-not (Test-Path $BackendPython)) {
    Write-Host "[错误] 未找到可用的 Python 运行时：$BackendPython" -ForegroundColor Red
    Write-Host "       便携版请确认存在 runtime\python\python.exe；开发版请确认存在 backend\.venv\Scripts\python.exe。" -ForegroundColor Yellow
    Read-Host "按回车键关闭窗口"
    exit 1
}

if (-not (Test-Path $BackendEnvPath)) {
    Write-Host "[提示] 未检测到 backend\.env，请从 backend\.env.example 复制并填写模型与端口配置。" -ForegroundColor Yellow
}

if ($env:ARK_API_KEY) {
    Write-Host "[密钥检查] 已检测到系统环境变量 ARK_API_KEY" -ForegroundColor Green
} else {
    Write-Host "[警告] 当前终端未检测到系统环境变量 ARK_API_KEY，模型调用可能失败" -ForegroundColor Yellow
}

# 2. 调用统一停止脚本：关闭旧日志窗口 + 清理进程树 + 等待端口释放
& (Join-Path $RootDir "stop.ps1") -NoPause

if (-not (Test-Path $RunDir)) {
    New-Item -ItemType Directory -Path $RunDir -Force | Out-Null
}

if ($AppMode -eq "prod") {
    # 3A. 生产单端口模式：检查前端静态产物，不存在则自动构建
    $DistIndex = Join-Path $FrontendDir "dist\index.html"
    if (-not (Test-Path $DistIndex)) {
        Write-Host "[自动构建] 未检测到 frontend\dist\index.html，正在执行前端生产构建 (npm run build)..." -ForegroundColor Yellow
        Push-Location $FrontendDir
        try {
            & npm run build
            if ($LASTEXITCODE -ne 0 -or -not (Test-Path $DistIndex)) {
                Write-Host "[错误] 前端构建失败，无法以 prod 模式启动。请检查 Node 环境后重试。" -ForegroundColor Red
                Read-Host "按回车键关闭窗口"
                exit 1
            }
        } finally {
            Pop-Location
        }
    }

    Write-Host "[启动服务] 单端口生产服务 http://${BindHost}:${BackendPort} ..." -ForegroundColor Green
    $serverScript = @"
`$Host.UI.RawUI.WindowTitle = 'RegWiki Server :$BackendPort'
`$env:PYTHONUTF8 = '1'
`$env:PYTHONNOUSERSITE = '1'
`$env:APP_MODE = 'prod'
`$env:BIND_HOST = '$BindHost'
`$env:BACKEND_PORT = '$BackendPort'
Set-Location '$BackendDir'
& '$BackendPython' -m uvicorn app.main:app --host $BindHost --port $BackendPort --no-use-colors
`$code = `$LASTEXITCODE
if (`$null -ne `$code -and `$code -ne 0) {
    Write-Host ''
    Write-Host "[异常退出] RegWiki 服务已停止 (ExitCode=`$code)" -ForegroundColor Red
    Read-Host '按回车键关闭此窗口'
}
"@
    $serverB64 = Encode-PowerShellCommand -ScriptText $serverScript
    $serverProc = Start-Process powershell.exe -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", $serverB64
    ) -PassThru
    Set-Content -Path (Join-Path $RunDir "backend.pid") -Value $serverProc.Id -Encoding ASCII

    Write-Host "[健康检查] 正在等待单端口服务就绪..." -ForegroundColor DarkCyan
    $srvReady = Wait-ServiceReady -Urls @("http://${ProbeHost}:${BackendPort}/api/status") -Port $BackendPort -TimeoutSeconds 25

    Write-Host ""
    if ($srvReady) {
        Write-Host "RegWiki 生产服务已就绪！（单窗口单端口，前后端合一）" -ForegroundColor Green
        Write-Host "  本机访问：http://${ProbeHost}:${BackendPort}" -ForegroundColor Cyan
        if ($LanHost) {
            Write-Host "  内网共享：http://${LanHost}:${BackendPort}  (发给内网同事直接打开)" -ForegroundColor Green
            Write-Host "  防火墙提示：如其他电脑无法访问，请在管理员 PowerShell 放行 TCP $BackendPort 端口" -ForegroundColor DarkGray
        }
        Write-Host "  接口文档：http://${ProbeHost}:${BackendPort}/docs" -ForegroundColor DarkCyan
        Write-Host "  停止服务：双击 stop.bat（会自动关闭服务窗口）" -ForegroundColor DarkGray
        Start-Sleep -Milliseconds 2200
    } else {
        Write-Host "[警告] 服务端口 $BackendPort 在 25 秒内未响应，请查看「RegWiki Server :$BackendPort」窗口日志。" -ForegroundColor Red
        Read-Host "按回车键关闭此提示窗口"
    }
    exit 0
}

# 3B. 开发模式：双可见日志窗口（支持自定义内网 IP 与端口）
Write-Host "[启动后端] http://${BindHost}:${BackendPort} ..." -ForegroundColor Green
$backendScript = @"
`$Host.UI.RawUI.WindowTitle = 'RegWiki Backend :$BackendPort'
`$env:PYTHONUTF8 = '1'
`$env:PYTHONNOUSERSITE = '1'
`$env:APP_MODE = 'dev'
`$env:BIND_HOST = '$BindHost'
`$env:BACKEND_PORT = '$BackendPort'
Set-Location '$BackendDir'
& '$BackendPython' -m uvicorn app.main:app --reload --host $BindHost --port $BackendPort --no-use-colors
`$code = `$LASTEXITCODE
if (`$null -ne `$code -and `$code -ne 0) {
    Write-Host ''
    Write-Host "[异常退出] 后端服务已停止 (ExitCode=`$code)" -ForegroundColor Red
    Read-Host '按回车键关闭此窗口'
}
"@
$backendB64 = Encode-PowerShellCommand -ScriptText $backendScript
$backendProc = Start-Process powershell.exe -ArgumentList @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", $backendB64
) -PassThru
Set-Content -Path (Join-Path $RunDir "backend.pid") -Value $backendProc.Id -Encoding ASCII

$ProxyTarget = "http://${ProbeHost}:${BackendPort}"
Write-Host "[启动前端] http://${BindHost}:${FrontendPort} (API 代理 -> $ProxyTarget) ..." -ForegroundColor Green
$frontendScript = @"
`$Host.UI.RawUI.WindowTitle = 'RegWiki Frontend :$FrontendPort'
`$env:BIND_HOST = '$BindHost'
`$env:FRONTEND_PORT = '$FrontendPort'
`$env:BACKEND_PORT = '$BackendPort'
`$env:BACKEND_PROXY_TARGET = '$ProxyTarget'
Set-Location '$FrontendDir'
npm run dev -- --host $BindHost --port $FrontendPort
`$code = `$LASTEXITCODE
if (`$null -ne `$code -and `$code -ne 0) {
    Write-Host ''
    Write-Host "[异常退出] 前端服务已停止 (ExitCode=`$code)" -ForegroundColor Red
    Read-Host '按回车键关闭此窗口'
}
"@
$frontendB64 = Encode-PowerShellCommand -ScriptText $frontendScript
$frontendProc = Start-Process powershell.exe -ArgumentList @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", $frontendB64
) -PassThru
Set-Content -Path (Join-Path $RunDir "frontend.pid") -Value $frontendProc.Id -Encoding ASCII

# 4. 等待前后端真实就绪（绕过系统代理，兼容 localhost 与指定网卡 IP）
Write-Host "[健康检查] 正在等待前后端服务就绪..." -ForegroundColor DarkCyan
$beReady = Wait-ServiceReady -Urls @("http://${ProbeHost}:${BackendPort}/api/status") -Port $BackendPort -TimeoutSeconds 20
$feUrls = @("http://${ProbeHost}:${FrontendPort}")
if ($ProbeHost -eq "127.0.0.1") { $feUrls += "http://localhost:${FrontendPort}" }
$feReady = Wait-ServiceReady -Urls $feUrls -Port $FrontendPort -TimeoutSeconds 20

Write-Host ""
if ($beReady -and $feReady) {
    Write-Host "前后端已就绪！（旧窗口已自动关闭，当前仅保留最新 2 个日志窗）" -ForegroundColor Green
    Write-Host "  本机访问：http://${ProbeHost}:${FrontendPort}" -ForegroundColor Cyan
    if ($LanHost) {
        Write-Host "  内网共享：http://${LanHost}:${FrontendPort}  (发给内网同事直接打开)" -ForegroundColor Green
        Write-Host "  防火墙提示：内网正式共享推荐在 backend\.env 设置 APP_MODE=prod（仅需放行 1 个端口 $BackendPort）" -ForegroundColor DarkGray
    }
    Write-Host "  后端文档：http://${ProbeHost}:${BackendPort}/docs" -ForegroundColor DarkCyan
    Write-Host "  停止服务：双击 stop.bat（会自动关闭这两个日志窗口）" -ForegroundColor DarkGray
    Start-Sleep -Milliseconds 2000
} else {
    if (-not $beReady) { Write-Host "[警告] 后端 $BackendPort 端口在 20 秒内未响应，请查看「RegWiki Backend :$BackendPort」窗口日志。" -ForegroundColor Red }
    if (-not $feReady) { Write-Host "[警告] 前端 $FrontendPort 端口在 20 秒内未响应，请查看「RegWiki Frontend :$FrontendPort」窗口日志。" -ForegroundColor Red }
    Read-Host "按回车键关闭此提示窗口"
}
