# RegWiki 一键注册 Windows 后台开机自启服务（请以管理员身份运行 PowerShell）
# 特性：开机静默自启（免登录桌面）、无黑框防误点冻结、崩溃 5 秒自动拉起、自动放行防火墙端口
# 支持两种运行身份：
#   1) 默认模式：NT AUTHORITY\SYSTEM（适合已由 IT 放行固定 IP/域名白名单的服务器）
#   2) 指定域账号模式（-RunAsDomainUser）：以指定 DOMAIN\user 在后台 Session 0 静默运行，自动继承该域账号代理权限（密码由 Windows LSA 加密托管，0 明文落盘）
param(
    [switch]$RunAsDomainUser,
    [string]$DomainUser = ""
)

$ErrorActionPreference = "Stop"

try {
    [Console]::InputEncoding  = New-Object System.Text.UTF8Encoding($false)
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $OutputEncoding           = New-Object System.Text.UTF8Encoding($false)
} catch {}

$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $IsAdmin) {
    Write-Host "[提权] 当前非管理员权限，正在自动请求 Windows UAC 管理员授权..." -ForegroundColor Yellow
    $elevArgs = @("-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"")
    if ($RunAsDomainUser) { $elevArgs += "-RunAsDomainUser" }
    if (-not [string]::IsNullOrWhiteSpace($DomainUser)) {
        $elevArgs += @("-DomainUser", "`"$DomainUser`"")
    }
    try {
        Start-Process -FilePath "powershell.exe" -Verb RunAs -ArgumentList $elevArgs | Out-Null
    } catch {
        Write-Host "[取消] 未授予管理员权限，安装已取消。" -ForegroundColor Red
        exit 1
    }
    exit 0
}

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir
$BackendEnvPath = Join-Path $RootDir "backend\.env"
$RunnerScript = Join-Path $OpsDir "service_runner.ps1"
$TaskName = "RegWiki-Server"

function Read-BackendEnv {
    param([string]$EnvPath)
    $map = @{}
    if (-not (Test-Path $EnvPath)) { return $map }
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

function Get-DpapiConfiguredKeys {
    $secretsPath = Join-Path $RootDir "backend\.secrets\secrets.dpapi"
    $map = @{}
    if (-not (Test-Path -LiteralPath $secretsPath)) { return $map }
    try {
        $obj = Get-Content -LiteralPath $secretsPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($obj -and $obj.configured_keys) {
            foreach ($k in @($obj.configured_keys)) {
                $nk = ([string]$k).Trim().ToLowerInvariant()
                if ($nk) { $map[$nk] = $true }
            }
        }
    } catch {}
    return $map
}

function Sync-SecretEnvToMachine {
    param(
        [string]$VarName,
        [string]$VaultKeyName = ""
    )
    $vaultKeys = Get-DpapiConfiguredKeys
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

function Normalize-ProxyHostUrl {
    param([string]$RawUrl)
    if ([string]::IsNullOrWhiteSpace($RawUrl)) { return "" }
    $s = $RawUrl.Trim()
    if ($s -notmatch "^[a-zA-Z][a-zA-Z0-9+.-]*://") {
        $s = "http://$s"
    }
    try {
        $uri = [System.Uri]$s
        if (-not $uri.Host) { return "" }
        $portPart = if ($uri.IsDefaultPort) { "" } else { ":$($uri.Port)" }
        return "$($uri.Scheme)://$($uri.Host)$portPart"
    } catch {
        return ""
    }
}

function Read-DesktopSystemProxy {
    $res = @{ HttpProxy = ""; HttpsProxy = "" }
    try {
        $reg = Get-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings" -ErrorAction SilentlyContinue
        if (-not $reg -or $reg.ProxyEnable -ne 1 -or [string]::IsNullOrWhiteSpace($reg.ProxyServer)) {
            return $res
        }
        $raw = [string]$reg.ProxyServer
        if ($raw -match "=") {
            foreach ($part in $raw.Split(";")) {
                $kv = $part.Split("=", 2)
                if ($kv.Length -ne 2) { continue }
                $k = $kv[0].Trim().ToLowerInvariant()
                $v = Normalize-ProxyHostUrl -RawUrl $kv[1]
                if (-not $v) { continue }
                if ($k -eq "http") { $res.HttpProxy = $v }
                elseif ($k -eq "https") { $res.HttpsProxy = $v }
            }
            if (-not $res.HttpsProxy -and $res.HttpProxy) { $res.HttpsProxy = $res.HttpProxy }
            if (-not $res.HttpProxy -and $res.HttpsProxy) { $res.HttpProxy = $res.HttpsProxy }
        } else {
            $norm = Normalize-ProxyHostUrl -RawUrl $raw
            if ($norm) {
                $res.HttpProxy = $norm
                $res.HttpsProxy = $norm
            }
        }
    } catch {}
    return $res
}

function Upsert-BackendEnvKeys {
    param(
        [string]$EnvPath,
        [hashtable]$Updates
    )
    if (-not $Updates -or $Updates.Count -eq 0) { return }
    $lines = @()
    if (Test-Path -LiteralPath $EnvPath) {
        $lines = @(Get-Content -LiteralPath $EnvPath -Encoding UTF8 -ErrorAction SilentlyContinue)
    }
    $remaining = @{}
    foreach ($k in $Updates.Keys) { $remaining[$k] = [string]$Updates[$k] }

    $newLines = New-Object System.Collections.Generic.List[string]
    foreach ($ln in $lines) {
        $trimmed = $ln.Trim()
        $matchedKey = $null
        if ($trimmed -and -not $trimmed.StartsWith("#")) {
            $eqIdx = $trimmed.IndexOf("=")
            if ($eqIdx -gt 0) {
                $k = $trimmed.Substring(0, $eqIdx).Trim()
                if ($remaining.ContainsKey($k)) {
                    $matchedKey = $k
                }
            }
        }
        if ($matchedKey) {
            $newLines.Add("$matchedKey=$($remaining[$matchedKey])")
            $remaining.Remove($matchedKey) | Out-Null
        } else {
            $newLines.Add($ln)
        }
    }
    if ($remaining.Count -gt 0) {
        if ($newLines.Count -gt 0 -and -not [string]::IsNullOrWhiteSpace($newLines[$newLines.Count - 1])) {
            $newLines.Add("")
        }
        foreach ($k in ($remaining.Keys | Sort-Object)) {
            $newLines.Add("$k=$($remaining[$k])")
        }
    }
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllLines($EnvPath, $newLines, $utf8NoBom)
}

$EnvMap = Read-BackendEnv -EnvPath $BackendEnvPath
$BackendPort = if ($EnvMap.ContainsKey("BACKEND_PORT") -and $EnvMap["BACKEND_PORT"]) { [int]$EnvMap["BACKEND_PORT"] } else { 18801 }

$ModeTitle = if ($RunAsDomainUser) { "指定域账号后台常驻模式" } else { "SYSTEM 后台常驻模式" }
Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "  RegWiki 注册 Windows 后台开机自启服务 ($TaskName)" -ForegroundColor Cyan
Write-Host "  运行模式：$ModeTitle" -ForegroundColor Cyan
Write-Host "=====================================================" -ForegroundColor Cyan

# 若为指定域账号模式，安全收集账号与掩码密码（严禁落盘，仅提交给 Windows LSA 内核加密托管）
$TargetRunUser = "NT AUTHORITY\SYSTEM"
$SecurePwd = $null
if ($RunAsDomainUser) {
    $defaultUser = if (-not [string]::IsNullOrWhiteSpace($DomainUser)) {
        $DomainUser.Trim()
    } elseif (-not [string]::IsNullOrWhiteSpace($env:USERDOMAIN) -and -not [string]::IsNullOrWhiteSpace($env:USERNAME)) {
        "$($env:USERDOMAIN)\$($env:USERNAME)"
    } else {
        $env:USERNAME
    }

    Write-Host ""
    Write-Host "[域账号身份配置] 密码仅由 Windows 系统内核 LSA 加密保管，绝不写入脚本、.env 或日志。" -ForegroundColor Yellow
    $inputUser = (Read-Host "请输入用于后台运行的指定域账号（直接回车默认：$defaultUser）").Trim()
    $TargetRunUser = if ([string]::IsNullOrWhiteSpace($inputUser)) { $defaultUser } else { $inputUser }
    if ([string]::IsNullOrWhiteSpace($TargetRunUser)) {
        Write-Host "[错误] 域账号不能为空，安装已取消。" -ForegroundColor Red
        exit 1
    }
    $SecurePwd = Read-Host "请输入 $TargetRunUser 的登录密码（输入时隐藏）" -AsSecureString
    if (-not $SecurePwd -or $SecurePwd.Length -eq 0) {
        Write-Host "[错误] 密码不能为空，安装已取消。" -ForegroundColor Red
        exit 1
    }

    # 检查 Session 0 代理地址配置：若已配置 OUTBOUND_PROXY_URL 或系统/env 代理，则跳过桌面代理同步
    $hasProxyEnv = (
        ($EnvMap.ContainsKey("OUTBOUND_PROXY_URL") -and -not [string]::IsNullOrWhiteSpace($EnvMap["OUTBOUND_PROXY_URL"])) -or
        -not [string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable("HTTPS_PROXY", "Machine")) -or
        -not [string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable("HTTP_PROXY", "Machine")) -or
        ($EnvMap.ContainsKey("HTTPS_PROXY") -and -not [string]::IsNullOrWhiteSpace($EnvMap["HTTPS_PROXY"])) -or
        ($EnvMap.ContainsKey("HTTP_PROXY") -and -not [string]::IsNullOrWhiteSpace($EnvMap["HTTP_PROXY"]))
    )
    if (-not $hasProxyEnv) {
        $deskProxy = Read-DesktopSystemProxy
        if ($deskProxy.HttpsProxy -or $deskProxy.HttpProxy) {
            Write-Host ""
            Write-Host "[代理检测] 检测到当前桌面系统代理：$($deskProxy.HttpsProxy)" -ForegroundColor Cyan
            Write-Host "  说明：后台 Session 0 服务默认不读取个人桌面注册表代理，建议将无密码代理地址写入 backend/.env。" -ForegroundColor Gray
            $syncChoice = (Read-Host "是否自动将该无密码代理地址同步至 backend/.env？[Y/n，默认 Y]").Trim()
            if ([string]::IsNullOrWhiteSpace($syncChoice) -or $syncChoice -match "^[Yy]") {
                $envPatch = @{
                    "HTTP_PROXY"  = $deskProxy.HttpProxy
                    "HTTPS_PROXY" = $deskProxy.HttpsProxy
                }
                if (-not ($EnvMap.ContainsKey("NO_PROXY") -and -not [string]::IsNullOrWhiteSpace($EnvMap["NO_PROXY"]))) {
                    $envPatch["NO_PROXY"] = "127.0.0.1,localhost"
                }
                Upsert-BackendEnvKeys -EnvPath $BackendEnvPath -Updates $envPatch
                Write-Host "[代理已同步] 已写入 backend/.env（仅 host:port，不含账号密码）。" -ForegroundColor Green
            }
        }
    }
}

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
    if (Test-Path $StopScript) {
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

if ($RunAsDomainUser) {
    $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecurePwd)
    $plainPwd = ""
    try {
        $plainPwd = [System.Runtime.InteropServices.Marshal]::PtrToStringUni($bstr)
        $Principal = New-ScheduledTaskPrincipal -UserId $TargetRunUser -LogonType Password -RunLevel Highest
        $TaskObj = New-ScheduledTask `
            -Action $Action `
            -Trigger $Trigger `
            -Principal $Principal `
            -Settings $Settings `
            -Description "RegWiki 企业法规知识库后台单端口常驻服务（指定域账号 Session 0 静默运行 + 域代理保活 + 崩溃自愈）"
        Register-ScheduledTask `
            -TaskName $TaskName `
            -InputObject $TaskObj `
            -User $TargetRunUser `
            -Password $plainPwd `
            -Force `
            -ErrorAction Stop | Out-Null
    } catch {
        Write-Host "[错误] 注册指定域账号后台任务失败：$($_.Exception.Message)" -ForegroundColor Red
        Write-Host "  请排查：① 此处需填写该 Windows/域账号本身的登录密码（不是 RegWiki 管理后台口令，且不支持空密码或 PIN 码）；" -ForegroundColor Yellow
        Write-Host "          ② 账号格式是否正确（例如 DOMAIN\username）；" -ForegroundColor Yellow
        Write-Host "          ③ 该账号是否具有本机「作为批处理作业登录 (SeBatchLogonRight)」策略权限。" -ForegroundColor Yellow
        exit 1
    } finally {
        $plainPwd = $null
        if ($bstr -ne [IntPtr]::Zero) {
            [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }
    }
    Write-Host "[1/3] 已注册 Windows 后台开机自启任务：$TaskName（运行身份：$TargetRunUser，脱离交互桌面）" -ForegroundColor Green
    $secretsDir = Join-Path $RootDir "backend\.secrets"
    if (Test-Path -LiteralPath $secretsDir) {
        Start-Process -FilePath "icacls.exe" -ArgumentList @($secretsDir, "/grant:r", "${TargetRunUser}:(OI)(CI)R") -NoNewWindow -Wait | Out-Null
        Write-Host "[权限同步] 已授予后台域账号 $TargetRunUser 对 backend\.secrets 的只读权限。" -ForegroundColor DarkGray
    }
} else {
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
}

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
    Write-Host "  运行身份：$TargetRunUser" -ForegroundColor Yellow
    Write-Host "  本机地址：http://127.0.0.1:$BackendPort" -ForegroundColor Cyan
    if ($LanIp) {
        Write-Host "  内网共享：http://${LanIp}:$BackendPort" -ForegroundColor Green
    }
    Write-Host "  运行日志：$(Join-Path $RootDir 'logs')" -ForegroundColor DarkCyan
    if ($RunAsDomainUser) {
        Write-Host "  运维提示：若该域账号后续修改密码，请重新运行 ops\manage.bat 选择 [2] 刷新凭据；便携机请关闭接电睡眠与合盖休眠。" -ForegroundColor DarkGray
    }
    Write-Host "  卸载服务：管理员运行 ops\manage.bat 或 ops\uninstall_service.ps1" -ForegroundColor DarkGray
} else {
    Write-Host "[警告] 服务在 15 秒内未返回 200，请查看日志目录：$(Join-Path $RootDir 'logs')" -ForegroundColor Red
}
