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
    Write-Host (T "[提权] 当前非管理员权限，正在自动请求 Windows UAC 管理员授权..." "[Elevate] Requesting Windows Administrator privileges...") -ForegroundColor Yellow
    try {
        Start-Process -FilePath "powershell.exe" -Verb RunAs -ArgumentList @(
            "-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`""
        ) | Out-Null
    } catch {
        Write-Host (T "[取消] 未授予管理员权限，安装已取消。" "[Cancelled] Administrator privileges not granted.") -ForegroundColor Red
        exit 1
    }
    exit 0
}

$BackendDir = Join-Path $RootDir "backend"
$BackendEnvPath = Join-Path $BackendDir ".env"
$RunnerScript = Join-Path $OpsDir "service_runner.ps1"
$TaskName = "RegWiki-Server"
$BackendPort = Read-BackendPort -EnvPath $BackendEnvPath -DefaultPort 18801
$BindHost = Read-BackendBindHost -EnvPath $BackendEnvPath -DefaultHost "0.0.0.0"
$ProbeHost = Resolve-ProbeHost -BindHost $BindHost
$SslCfg = Read-BackendSslConfig -EnvPath $BackendEnvPath -BackendDir $BackendDir
if (-not $SslCfg.Valid) {
    Write-Host "[ERROR] $($SslCfg.Error)" -ForegroundColor Red
    exit 1
}
$Scheme = $SslCfg.Scheme
if ($SslCfg.Warning) {
    Write-Host "[WARN] $($SslCfg.Warning)" -ForegroundColor Yellow
}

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
            Write-Host (T "[加密凭据] 已在 DPAPI 加密库检测到 $VarName（同时存在系统明文环境变量，建议在控制台选 [1] 清理明文）" "[Secret] $VarName found in DPAPI vault (plaintext Machine env also exists; run [1] to clean it)") -ForegroundColor Green
        } else {
            Write-Host (T "[加密凭据] 已在 DPAPI 加密库检测到 $VarName（零明文环境变量，后台服务自动安全解密）" "[Secret] $VarName found in DPAPI vault (zero plaintext env vars)") -ForegroundColor Green
        }
        return
    }
    if (-not [string]::IsNullOrWhiteSpace($machineVal)) {
        Write-Host (T "[环境变量] 已检测到系统级环境变量 $VarName（建议在控制台选 [1] 迁入 DPAPI 加密库以隐藏明文）" "[Env] Machine env $VarName detected (run [1] to migrate into DPAPI vault)") -ForegroundColor Green
        return
    }
    $userVal = [Environment]::GetEnvironmentVariable($VarName, "User")
    if ([string]::IsNullOrWhiteSpace($userVal)) {
        $userVal = [Environment]::GetEnvironmentVariable($VarName, "Process")
    }
    if (-not [string]::IsNullOrWhiteSpace($userVal)) {
        [Environment]::SetEnvironmentVariable($VarName, $userVal, "Machine")
        Write-Host (T "[环境变量] 已将当前用户的 $VarName 同步提升为系统级变量（确保 SYSTEM 后台服务可见；建议后续选 [1] 迁入 DPAPI）" "[Env] Promoted User env $VarName to Machine scope (run [1] to migrate into DPAPI)") -ForegroundColor Green
    } else {
        Write-Host (T "[提示] 未检测到 $VarName（建议在控制台选 [1] 写入 DPAPI 加密库后再重启服务）" "[Hint] $VarName not configured (run [1] to store it in DPAPI vault)") -ForegroundColor Yellow
    }
}

Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host (T "  RegWiki 注册 Windows 后台开机自启服务 ($TaskName)" "  RegWiki Install Windows Background Service ($TaskName)") -ForegroundColor Cyan
Write-Host (T "  运行模式：NT AUTHORITY\SYSTEM 后台静默常驻模式" "  Identity: NT AUTHORITY\SYSTEM (Session 0 Auto-Start)") -ForegroundColor Cyan
Write-Host "=====================================================" -ForegroundColor Cyan

Sync-SecretEnvToMachine -VarName "ARK_API_KEY" -VaultKeyName "ark_api_key"
Sync-SecretEnvToMachine -VarName "ADMIN_PASSWORD" -VaultKeyName "admin_password"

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
    -Description "RegWiki background single-port service (SYSTEM auto-start & self-healing)" `
    -Force `
    -ErrorAction Stop | Out-Null
Write-Host (T "[1/3] 已注册 Windows 后台开机自启任务：$TaskName（运行身份：NT AUTHORITY\SYSTEM）" "[1/3] Registered Windows scheduled task: $TaskName (NT AUTHORITY\SYSTEM)") -ForegroundColor Green

$RuleName = "RegWiki Server TCP $BackendPort"
if (-not (Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName $RuleName -Direction Inbound -Protocol TCP -LocalPort $BackendPort -Action Allow | Out-Null
    Write-Host (T "[2/3] 已放行 Windows 防火墙入站端口：TCP $BackendPort" "[2/3] Allowed Windows Firewall inbound port: TCP $BackendPort") -ForegroundColor Green
} else {
    Write-Host (T "[2/3] 防火墙规则已存在：$RuleName" "[2/3] Firewall rule already exists: $RuleName") -ForegroundColor DarkGray
}

Start-ScheduledTask -TaskName $TaskName -ErrorAction Stop
Write-Host (T "[3/3] 正在启动后台服务并等待 ${Scheme}://${ProbeHost}:${BackendPort} 就绪（最长 30 秒）..." "[3/3] Starting background service and waiting for ${Scheme}://${ProbeHost}:${BackendPort} (up to 30s)...") -ForegroundColor Cyan

$ready = $false
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Milliseconds 500
    if (Test-RegWikiEndpointReady -Url "${Scheme}://${ProbeHost}:${BackendPort}/api/status") {
        $ready = $true
        break
    }
}

$LanIp = if ($BindHost -notin @("0.0.0.0", "::", "*", "127.0.0.1", "localhost")) {
    $BindHost
} else {
    (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {
        $_.IPAddress -match "^(192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.)" -and
        $_.InterfaceAlias -notmatch "vEthernet|WSL|Docker|VMware|VirtualBox|Loopback"
    } | Select-Object -First 1 -ExpandProperty IPAddress)
}

Write-Host ""
if ($ready) {
    Write-Host (T "RegWiki 后台常驻服务已部署并运行正常！（无黑框、开机自启、崩溃 5 秒自愈）" "RegWiki background service is installed and running! (Auto-start & 5s self-healing)") -ForegroundColor Green
    Write-Host ((T "  运行身份：" "  Identity : ") + "NT AUTHORITY\SYSTEM") -ForegroundColor Yellow
    Write-Host ((T "  监听地址：" "  Bind URL : ") + "${Scheme}://${ProbeHost}:${BackendPort} (BIND_HOST=$BindHost)") -ForegroundColor Cyan
    if ($LanIp -and $LanIp -ne $ProbeHost) {
        Write-Host ((T "  内网共享：" "  LAN URL  : ") + "${Scheme}://${LanIp}:$BackendPort") -ForegroundColor Green
    }
    Write-Host ((T "  运行日志：" "  Logs Dir : ") + (Join-Path $RootDir "logs")) -ForegroundColor Gray
    Write-Host ((T "  管理控制台：" "  Console  : ") + "ops\manage.bat") -ForegroundColor DarkGray
} else {
    Write-Host (T "[警告] 后台任务已注册，但 ${Scheme}://${ProbeHost}:${BackendPort} 在 30 秒内未响应，请查看日志目录：$(Join-Path $RootDir 'logs')" "[Warn] Task registered, but ${Scheme}://${ProbeHost}:${BackendPort} did not respond within 30s. Check logs: $(Join-Path $RootDir 'logs')") -ForegroundColor Red
}
