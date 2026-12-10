# RegWiki 一键注册 Windows 后台开机自启服务（SYSTEM 模式：免登录桌面、无黑框防冻结、崩溃 5 秒自愈、自动放行防火墙）
$ErrorActionPreference = "Stop"

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir
. (Join-Path $OpsDir "common.ps1")
Initialize-Utf8Console

$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $IsAdmin) {
    Write-Host "[提权] 当前非管理员权限，正在自动请求 Windows UAC 管理员授权..." -ForegroundColor Yellow
    try {
        Start-Process -FilePath "powershell.exe" -Verb RunAs -ArgumentList @(
            "-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`""
        ) | Out-Null
    } catch {
        Write-Host "[取消] 未授予管理员权限，安装已取消。" -ForegroundColor Red
        exit 1
    }
    exit 0
}

$BackendEnvPath = Join-Path $RootDir "backend\.env"
$RunnerScript = Join-Path $OpsDir "service_runner.ps1"
$TaskName = "RegWiki-Server"
$BackendPort = Read-BackendPort -EnvPath $BackendEnvPath -DefaultPort 18801

function Sync-SecretEnvToMachine {
    param(
        [string]$VarName,
        [string]$VaultKeyName = ""
    )
    $vaultKeys = Get-DpapiConfiguredKeys -RootDir $RootDir
    $inVault = (-not [string]::IsNullOrWhiteSpace($VaultKeyName)) -and ($null -ne $vaultKeys) -and $vaultKeys.ContainsKey($VaultKeyName.ToLowerInvariant())
    $machineVal = [Environment]::GetEnvironmentVariable($VarName, "Machine")
    if ($inVault) {
        if (-not [string]::IsNullOrWhiteSpace($machineVal)) {
            Write-Host "[加密凭据] 已在 DPAPI 加密库检测到 $VarName（同时存在系统明文环境变量，建议在控制台选 [1] 清理明文）" -ForegroundColor Green
        } else {
            Write-Host "[加密凭据] 已在 DPAPI 加密库检测到 $VarName（零明文环境变量，后台服务自动安全解密）" -ForegroundColor Green
        }
        return
    }
    if (-not [string]::IsNullOrWhiteSpace($machineVal)) {
        Write-Host "[环境变量] 已检测到系统级环境变量 $VarName（建议在控制台选 [1] 迁入 DPAPI 加密库以隐藏明文）" -ForegroundColor Green
        return
    }
    $userVal = [Environment]::GetEnvironmentVariable($VarName, "User")
    if ([string]::IsNullOrWhiteSpace($userVal)) {
        $userVal = [Environment]::GetEnvironmentVariable($VarName, "Process")
    }
    if (-not [string]::IsNullOrWhiteSpace($userVal)) {
        [Environment]::SetEnvironmentVariable($VarName, $userVal, "Machine")
        Write-Host "[环境变量] 已将当前用户的 $VarName 同步提升为系统级变量（确保 SYSTEM 后台服务可见；建议后续选 [1] 迁入 DPAPI）" -ForegroundColor Green
    } else {
        Write-Host "[提示] 未检测到 $VarName（建议在控制台选 [1] 写入 DPAPI 加密库后再重启服务）" -ForegroundColor Yellow
    }
}

Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "  RegWiki 注册 Windows 后台开机自启服务 ($TaskName)" -ForegroundColor Cyan
Write-Host "  运行模式：NT AUTHORITY\SYSTEM 后台静默常驻模式" -ForegroundColor Cyan
Write-Host "=====================================================" -ForegroundColor Cyan

# 1. 确保后台服务能读到密钥与管理员口令（优先识别 DPAPI 加密库，绝不回显明文）
Sync-SecretEnvToMachine -VarName "ARK_API_KEY" -VaultKeyName "ark_api_key"
Sync-SecretEnvToMachine -VarName "ADMIN_PASSWORD" -VaultKeyName "admin_password"

# 2. 先卸载旧后台守护任务（防旧守护进程抢着拉起），再清理可能残留的桌面窗与服务进程
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    $UninstallScript = Join-Path $OpsDir "uninstall_service.ps1"
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        & $UninstallScript -Quiet
    }
    $StopScript = Join-Path $RootDir "stop.ps1"
    if (Test-Path -LiteralPath $StopScript) {
        & $StopScript -NoPause
    }
} finally {
    $ErrorActionPreference = $prevEap
}

# 3. 注册开机自启后台任务（永不超时终止，异常自动重启，脱离任何 RDP 交互会话）
$Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$RunnerScript`"" -WorkingDirectory $RootDir
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew
$Principal = New-ScheduledTaskPrincipal -UserId "NT AUTHORITY\SYSTEM" -LogonType ServiceAccount -RunLevel Highest

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Principal $Principal `
    -Settings $Settings `
    -Description "RegWiki 企业法规知识库后台单端口常驻服务（SYSTEM 开机自启 + 崩溃自愈）" `
    -Force `
    -ErrorAction Stop | Out-Null
Write-Host "[1/3] 已注册 Windows 后台开机自启任务：$TaskName（运行身份：NT AUTHORITY\SYSTEM）" -ForegroundColor Green

# 4. 自动放行对应 TCP 端口防火墙规则
$RuleName = "RegWiki Server TCP $BackendPort"
if (-not (Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName $RuleName -Direction Inbound -Protocol TCP -LocalPort $BackendPort -Action Allow | Out-Null
    Write-Host "[2/3] 已放行 Windows 防火墙入站端口：TCP $BackendPort" -ForegroundColor Green
} else {
    Write-Host "[2/3] 防火墙规则已存在：$RuleName" -ForegroundColor DarkGray
}

# 5. 立即启动并探活验证
Start-ScheduledTask -TaskName $TaskName -ErrorAction Stop
Write-Host "[3/3] 正在启动后台服务并等待端口 $BackendPort 就绪..." -ForegroundColor Cyan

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

$LanIp = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {
    $_.IPAddress -match "^(192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.)" -and
    $_.InterfaceAlias -notmatch "vEthernet|WSL|Docker|VMware|VirtualBox|Loopback"
} | Select-Object -First 1 -ExpandProperty IPAddress)

Write-Host ""
if ($ready) {
    Write-Host "RegWiki 后台常驻服务已部署并运行正常！（无黑框、开机自启、崩溃 5 秒自愈）" -ForegroundColor Green
    Write-Host "  运行身份：NT AUTHORITY\SYSTEM" -ForegroundColor Yellow
    Write-Host "  本机地址：http://127.0.0.1:$BackendPort" -ForegroundColor Cyan
    if ($LanIp) {
        Write-Host "  内网共享：http://${LanIp}:$BackendPort" -ForegroundColor Green
    }
    Write-Host "  运行日志：$(Join-Path $RootDir 'logs')" -ForegroundColor Gray
    Write-Host "  管理控制台：管理员运行 ops\manage.bat" -ForegroundColor DarkGray
} else {
    Write-Host "[警告] 后台任务已注册，但端口 $BackendPort 在 15 秒内未响应，请查看日志目录：$(Join-Path $RootDir 'logs')" -ForegroundColor Red
}
