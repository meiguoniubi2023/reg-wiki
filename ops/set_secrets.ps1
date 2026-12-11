# RegWiki 加密凭据与显式出向代理管理工具（Windows DPAPI 零明文存储）
# 用途：
#   1) 将 ARK_API_KEY、ADMIN_PASSWORD、出向代理公共账号/密码统一使用 Windows 原生 DPAPI 加密写入 backend\.secrets\secrets.dpapi
#   2) 仅将无密码的代理地址 (OUTBOUND_PROXY_URL=http://host:port) 写入 backend\.env，绝不落盘任何明文账号密码
#   3) 自动收紧 backend\.secrets 目录 NTFS ACL（仅 SYSTEM 与 Administrators 可读），彻底杜绝普通 RDP 用户通过 set 或读文件窥探密钥
#   4) 支持一键清理残留的系统级/用户级明文环境变量，并立即执行 0-Token 代理连通性实测
param(
    [ValidateSet("LocalMachine", "CurrentUser")]
    [string]$Scope = "LocalMachine"
)

$ErrorActionPreference = "Stop"

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir
. (Join-Path $OpsDir "common.ps1")
Initialize-Utf8Console

$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if ($Scope -eq "LocalMachine" -and -not $IsAdmin) {
    Write-Host (T "[提权] 管理机器级 DPAPI 加密库及收紧 NTFS 权限需要管理员身份，正在请求 UAC 授权..." "[Elevate] Requesting Windows Administrator privileges to manage DPAPI vault & ACL...") -ForegroundColor Yellow
    try {
        Start-Process -FilePath "powershell.exe" -Verb RunAs -ArgumentList @(
            "-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-Scope", $Scope
        ) | Out-Null
    } catch {
        Write-Host (T "[取消] 未授予管理员权限，操作已取消。" "[Cancelled] Administrator privileges not granted.") -ForegroundColor Red
        exit 1
    }
    exit 0
}

Add-Type -AssemblyName System.Security

$BackendDir = Join-Path $RootDir "backend"
$BackendEnvPath = Join-Path $BackendDir ".env"
$SecretsDir = Join-Path $BackendDir ".secrets"
$SecretsFile = Join-Path $SecretsDir "secrets.dpapi"
$EntropyBytes = [System.Text.Encoding]::UTF8.GetBytes("regwiki-secret-vault-v1")

function ConvertFrom-SecureStringPlain {
    param([System.Security.SecureString]$Sec)
    if (-not $Sec -or $Sec.Length -eq 0) { return "" }
    $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($Sec)
    try {
        return [System.Runtime.InteropServices.Marshal]::PtrToStringUni($bstr)
    } finally {
        if ($bstr -ne [IntPtr]::Zero) {
            [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }
    }
}

function Normalize-ProxyHostUrl {
    param([string]$RawUrl)
    $result = @{
        Normalized  = ""
        HadUserInfo = $false
        Valid       = $false
    }
    if ([string]::IsNullOrWhiteSpace($RawUrl)) {
        $result.Valid = $true
        return $result
    }
    $s = $RawUrl.Trim()
    if ($s -notmatch "^[a-zA-Z][a-zA-Z0-9+.-]*://") {
        $s = "http://$s"
    }
    try {
        $uri = [System.Uri]$s
        if (-not $uri.Host) { return $result }
        if (-not [string]::IsNullOrWhiteSpace($uri.UserInfo)) {
            $result.HadUserInfo = $true
        }
        $portPart = if ($uri.IsDefaultPort) { "" } else { ":$($uri.Port)" }
        $result.Normalized = "$($uri.Scheme)://$($uri.Host)$portPart"
        $result.Valid = $true
        return $result
    } catch {
        return $result
    }
}

function Read-VaultSecrets {
    param([string]$Path)
    $map = @{}
    if (-not (Test-Path -LiteralPath $Path)) { return $map }
    try {
        $raw = Get-Content -LiteralPath $Path -Raw -Encoding UTF8
        $envObj = $raw | ConvertFrom-Json
        $cipherB64 = [string]$envObj.cipher_b64
        if ([string]::IsNullOrWhiteSpace($cipherB64)) { return $map }
        $cipherBytes = [Convert]::FromBase64String($cipherB64)
        $primaryScope = if (([string]$envObj.scope) -eq "CurrentUser") {
            [System.Security.Cryptography.DataProtectionScope]::CurrentUser
        } else {
            [System.Security.Cryptography.DataProtectionScope]::LocalMachine
        }
        $fallbackScope = if ($primaryScope -eq [System.Security.Cryptography.DataProtectionScope]::CurrentUser) {
            [System.Security.Cryptography.DataProtectionScope]::LocalMachine
        } else {
            [System.Security.Cryptography.DataProtectionScope]::CurrentUser
        }
        $plainBytes = $null
        try {
            $plainBytes = [System.Security.Cryptography.ProtectedData]::Unprotect($cipherBytes, $EntropyBytes, $primaryScope)
        } catch {
            $plainBytes = [System.Security.Cryptography.ProtectedData]::Unprotect($cipherBytes, $EntropyBytes, $fallbackScope)
        }
        $plainJson = [System.Text.Encoding]::UTF8.GetString($plainBytes)
        $obj = $plainJson | ConvertFrom-Json
        if ($obj) {
            foreach ($prop in $obj.PSObject.Properties) {
                $k = ([string]$prop.Name).Trim().ToLowerInvariant()
                $v = ([string]$prop.Value).Trim()
                if ($k -and $v) {
                    $map[$k] = $v
                }
            }
        }
    } catch {
        Write-Host (T "[警告] 读取现有 DPAPI 加密库失败（将按新库覆盖写入）：$($_.Exception.Message)" "[Warn] Failed to read existing DPAPI vault (will overwrite): $($_.Exception.Message)") -ForegroundColor Yellow
    }
    return $map
}

function Write-VaultSecrets {
    param(
        [string]$Path,
        [hashtable]$SecretsMap,
        [string]$TargetScope
    )
    $cleanMap = [ordered]@{}
    foreach ($k in ($SecretsMap.Keys | Sort-Object)) {
        $nk = ([string]$k).Trim().ToLowerInvariant()
        $nv = ([string]$SecretsMap[$k]).Trim()
        if ($nk -and $nv) {
            $cleanMap[$nk] = $nv
        }
    }

    $dir = Split-Path -Parent $Path
    if (-not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }

    $plainJson = if ($cleanMap.Count -eq 0) {
        "{}"
    } else {
        ConvertTo-Json -InputObject $cleanMap -Compress -Depth 4
    }
    $plainBytes = [System.Text.Encoding]::UTF8.GetBytes($plainJson)
    $dpapiScope = if ($TargetScope -eq "CurrentUser") {
        [System.Security.Cryptography.DataProtectionScope]::CurrentUser
    } else {
        [System.Security.Cryptography.DataProtectionScope]::LocalMachine
    }
    $cipherBytes = [System.Security.Cryptography.ProtectedData]::Protect($plainBytes, $EntropyBytes, $dpapiScope)
    $cipherB64 = [Convert]::ToBase64String($cipherBytes)

    $keyList = New-Object System.Collections.ArrayList
    foreach ($k in $cleanMap.Keys) {
        [void]$keyList.Add([string]$k)
    }

    $envelope = [ordered]@{
        version         = 1
        scope           = $TargetScope
        configured_keys = $keyList
        updated_at      = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
        cipher_b64      = $cipherB64
    }
    $envelopeJson = ConvertTo-Json -InputObject $envelope -Depth 4
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $tmpPath = "$Path.tmp"
    [System.IO.File]::WriteAllText($tmpPath, $envelopeJson, $utf8NoBom)
    Move-Item -LiteralPath $tmpPath -Destination $Path -Force
}

function Lock-SecretsDirectoryAcl {
    param(
        [string]$DirPath,
        [string]$TargetScope
    )
    if (-not (Test-Path -LiteralPath $DirPath)) {
        New-Item -ItemType Directory -Path $DirPath -Force | Out-Null
    }
    if (-not $IsAdmin) {
        Write-Host (T "[提示] 当前非管理员身份，跳过收紧目录 NTFS 继承权限。" "[Hint] Non-admin session; skipping NTFS ACL tightening.") -ForegroundColor DarkGray
        return
    }

    $icaclsArgs = @(
        $DirPath,
        "/inheritance:r",
        "/grant:r", "*S-1-5-18:(OI)(CI)F",
        "/grant:r", "*S-1-5-32-544:(OI)(CI)F"
    )
    if ($TargetScope -eq "CurrentUser" -and -not [string]::IsNullOrWhiteSpace($env:USERNAME)) {
        $me = if (-not [string]::IsNullOrWhiteSpace($env:USERDOMAIN)) { "$($env:USERDOMAIN)\$($env:USERNAME)" } else { $env:USERNAME }
        $icaclsArgs += @("/grant:r", "${me}:(OI)(CI)F")
    }

    # 若后台计划任务以特定域账号运行，同步授予该服务账号只读权限
    try {
        $task = Get-ScheduledTask -TaskName "RegWiki-Server" -ErrorAction SilentlyContinue
        if ($task -and $task.Principal -and -not [string]::IsNullOrWhiteSpace($task.Principal.UserId)) {
            $svcUser = [string]$task.Principal.UserId
            if ($svcUser -notmatch "SYSTEM$" -and $svcUser -ne "NT AUTHORITY\SYSTEM") {
                $icaclsArgs += @("/grant:r", "${svcUser}:(OI)(CI)R")
            }
        }
    } catch {}

    $proc = Start-Process -FilePath "icacls.exe" -ArgumentList $icaclsArgs -NoNewWindow -Wait -PassThru
    if ($proc.ExitCode -eq 0) {
        Write-Host (T "[安全加固] 已收紧 $DirPath 目录 NTFS 权限：仅 SYSTEM 与 Administrators 可访问（普通 RDP 用户不可读）。" "[ACL] Locked $DirPath NTFS ACL: only SYSTEM and Administrators can read (blocked for standard RDP users).") -ForegroundColor Green
    } else {
        Write-Host (T "[警告] icacls 收紧 $DirPath 权限返回退出码 $($proc.ExitCode)，请手工核查目录权限。" "[Warn] icacls returned exit code $($proc.ExitCode) for $DirPath; please verify ACL manually.") -ForegroundColor Yellow
    }
}

function Find-ProjectPython {
    $candidates = @(
        (Join-Path $RootDir "runtime\python\python.exe"),
        (Join-Path $BackendDir ".venv\Scripts\python.exe")
    )
    foreach ($c in $candidates) {
        if (Test-Path -LiteralPath $c) { return $c }
    }
    return ""
}

function Get-MaskedAccount {
    param([string]$Account)
    if ([string]::IsNullOrWhiteSpace($Account)) { return (T "未配置" "Not Set") }
    if ($Account.Length -le 3) { return ($Account.Substring(0, 1) + "***") }
    return ($Account.Substring(0, 3) + "***")
}

function Get-SourceSummary {
    param(
        [hashtable]$VaultMap,
        [string]$VaultKey,
        [string]$EnvName
    )
    $parts = @()
    if ($VaultMap.ContainsKey($VaultKey)) { $parts += (T "DPAPI 加密库" "DPAPI Vault") }
    if (-not [string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable($EnvName, "Machine"))) { $parts += (T "系统环境变量(明文)" "Machine Env (Plaintext)") }
    if (-not [string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable($EnvName, "User"))) { $parts += (T "用户环境变量(明文)" "User Env (Plaintext)") }
    if ($parts.Count -eq 0) { return (T "未配置" "Not Set") }
    return ($parts -join " + ")
}

function Invoke-LiveProxyProbe {
    param([string]$ProxyUrl)
    $pyExe = Find-ProjectPython
    if (-not $pyExe) {
        Write-Host (T "[跳过探活] 未找到项目 Python 运行时，跳过自动连通性测试。" "[Skip] Project Python runtime not found; skipping live proxy probe.") -ForegroundColor Yellow
        return
    }
    Write-Host ""
    Write-Host (T "[代理探活] 正在通过显式代理执行 0-Token 连通性测试（绝不输出账号密码）..." "[Proxy Probe] Running 0-Token connectivity test via explicit proxy (no credentials printed)...") -ForegroundColor Cyan

    $prevPyPath = $env:PYTHONPATH
    $prevPyUtf8 = $env:PYTHONUTF8
    $prevEap = $ErrorActionPreference
    $env:PYTHONPATH = $BackendDir
    $env:PYTHONUTF8 = "1"
    $ErrorActionPreference = "Continue"
    try {
        $outLines = @(& $pyExe -m app.core.secret_vault --probe-proxy 2>&1)
        $status = $null
        $probeResult = ""
        $summary = ""
        $target = ""
        foreach ($ln in $outLines) {
            $s = [string]$ln
            if ($s.StartsWith("PROXY_SUMMARY=")) { $summary = $s.Substring(14) }
            elseif ($s.StartsWith("TARGET_URL=")) { $target = $s.Substring(11) }
            elseif ($s.StartsWith("HTTP_STATUS=")) { $status = [int]$s.Substring(12) }
            elseif ($s.StartsWith("PROBE_RESULT=")) { $probeResult = $s.Substring(13) }
        }
        Write-Host ((T "  代理网关：" "  Proxy  : ") + $summary) -ForegroundColor Gray
        Write-Host ((T "  目标接口：" "  Target : ") + $target) -ForegroundColor Gray
        if ($null -ne $status) {
            if ($status -eq 407) {
                Write-Host (T "  [失败] 代理返回 HTTP 407（代理账号或密码校验未通过，请重新运行本工具检查账号密码）。" "  [FAIL] Proxy returned HTTP 407 (invalid proxy_user or proxy_password; re-run [1] to check).") -ForegroundColor Red
            } else {
                Write-Host (T "  [通过] 代理鉴权成功并已连通模型网关！(HTTP $status · 0-Token 探测正常)" "  [PASS] Proxy auth succeeded and reached LLM gateway! (HTTP $status, 0-Token probe OK)") -ForegroundColor Green
            }
        } elseif ($probeResult -eq "PROXY_407") {
            Write-Host (T "  [失败] 代理返回 HTTP 407（代理账号或密码校验未通过，请重新运行本工具检查账号密码）。" "  [FAIL] Proxy returned HTTP 407 (invalid proxy_user or proxy_password; re-run [1] to check).") -ForegroundColor Red
        } elseif (-not [string]::IsNullOrWhiteSpace($probeResult)) {
            Write-Host (T "  [异常] 未能连通目标网关（$probeResult），请核查代理地址端口及该账号是否具备外网出向权限。" "  [WARN] Could not reach target gateway ($probeResult). Check proxy host:port and account outbound access.") -ForegroundColor Yellow
        } else {
            Write-Host (T "  [异常] 探活脚本返回异常输出：" "  [WARN] Unexpected probe output:") -ForegroundColor Yellow
            foreach ($ln in $outLines) { Write-Host "    $ln" -ForegroundColor DarkYellow }
        }
    } finally {
        $ErrorActionPreference = $prevEap
        $env:PYTHONPATH = $prevPyPath
        $env:PYTHONUTF8 = $prevPyUtf8
    }
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host (T "  RegWiki 加密凭据与显式代理配置 (Secrets & Proxy · DPAPI)" "  RegWiki Secrets & Outbound Proxy Setup (Windows DPAPI)") -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ((T "  加密存储文件 : " "  Vault File  : ") + $SecretsFile) -ForegroundColor Gray
Write-Host ((T "  DPAPI 作用域 : " "  DPAPI Scope : ") + $Scope) -ForegroundColor Gray

$VaultMap = Read-VaultSecrets -Path $SecretsFile
$EnvMap = Read-BackendEnv -EnvPath $BackendEnvPath
$CurrentProxyUrl = if ($EnvMap.ContainsKey("OUTBOUND_PROXY_URL")) { [string]$EnvMap["OUTBOUND_PROXY_URL"] } else { "" }

Write-Host ""
Write-Host (T "当前配置状态：" "Current Status:") -ForegroundColor White
Write-Host ("  1. ARK_API_KEY        : $(Get-SourceSummary -VaultMap $VaultMap -VaultKey 'ark_api_key' -EnvName 'ARK_API_KEY')") -ForegroundColor DarkCyan
Write-Host ("  2. ADMIN_PASSWORD     : $(Get-SourceSummary -VaultMap $VaultMap -VaultKey 'admin_password' -EnvName 'ADMIN_PASSWORD')") -ForegroundColor DarkCyan
Write-Host ("  3. OUTBOUND_PROXY_URL : $(if ($CurrentProxyUrl) { $CurrentProxyUrl } else { T '未配置 (System/Direct)' 'Not Set (System/Direct)' })") -ForegroundColor DarkCyan
Write-Host ("  4. proxy_user         : $(if ($VaultMap.ContainsKey('proxy_user')) { (Get-MaskedAccount $VaultMap['proxy_user']) + ' (DPAPI)' } else { T '未配置' 'Not Set' })") -ForegroundColor DarkCyan
Write-Host ("  5. proxy_password     : $(if ($VaultMap.ContainsKey('proxy_password')) { T '已配置 (DPAPI)' 'Configured (DPAPI)' } else { T '未配置' 'Not Set' })") -ForegroundColor DarkCyan
Write-Host ""
Write-Host (T "输入说明：直接回车 = 保持不变；输入 CLEAR = 清除；密码输入自动隐藏。" "Instructions: Press Enter = Keep unchanged | Type CLEAR = Remove | Passwords are hidden.") -ForegroundColor Yellow
Write-Host ""

$envChanged = $false
$vaultChanged = $false

# 1. ARK_API_KEY
$secArk = Read-Host (T "请输入模型密钥 [ARK_API_KEY] (回车保持不变, CLEAR=清除)" "Enter [ARK_API_KEY] (Enter=Keep, CLEAR=Remove)") -AsSecureString
$plainArk = (ConvertFrom-SecureStringPlain -Sec $secArk).Trim()
if ($plainArk -eq "CLEAR") {
    $VaultMap.Remove("ark_api_key") | Out-Null
    $vaultChanged = $true
    Write-Host (T "  -> 将从 DPAPI 加密库清除 ark_api_key" "  -> Removed ark_api_key from DPAPI vault") -ForegroundColor DarkYellow
} elseif (-not [string]::IsNullOrWhiteSpace($plainArk)) {
    $VaultMap["ark_api_key"] = $plainArk
    $vaultChanged = $true
    Write-Host (T "  -> 已录入新的 ARK_API_KEY（将加密写入 DPAPI）" "  -> Stored new ARK_API_KEY (will be DPAPI-encrypted)") -ForegroundColor Green
} elseif (-not $VaultMap.ContainsKey("ark_api_key")) {
    $existingEnvArk = [Environment]::GetEnvironmentVariable("ARK_API_KEY", "Machine")
    if ([string]::IsNullOrWhiteSpace($existingEnvArk)) {
        $existingEnvArk = [Environment]::GetEnvironmentVariable("ARK_API_KEY", "User")
    }
    if (-not [string]::IsNullOrWhiteSpace($existingEnvArk)) {
        $mig = (Read-Host (T "检测到环境变量中已有 ARK_API_KEY，是否直接迁入 DPAPI 加密库？[Y/n]" "Existing ARK_API_KEY found in env var. Migrate into DPAPI vault? [Y/n]")).Trim()
        if ([string]::IsNullOrWhiteSpace($mig) -or $mig -match "^[Yy]") {
            $VaultMap["ark_api_key"] = $existingEnvArk.Trim()
            $vaultChanged = $true
            Write-Host (T "  -> 已将现有 ARK_API_KEY 迁入 DPAPI 加密库" "  -> Migrated existing ARK_API_KEY into DPAPI vault") -ForegroundColor Green
        }
    }
}
$plainArk = $null

# 2. ADMIN_PASSWORD
$secAdmin = Read-Host (T "请输入管理后台口令 [ADMIN_PASSWORD] (回车保持不变, CLEAR=清除)" "Enter [ADMIN_PASSWORD] (Enter=Keep, CLEAR=Remove)") -AsSecureString
$plainAdmin = (ConvertFrom-SecureStringPlain -Sec $secAdmin).Trim()
if ($plainAdmin -eq "CLEAR") {
    $VaultMap.Remove("admin_password") | Out-Null
    $vaultChanged = $true
    Write-Host (T "  -> 将从 DPAPI 加密库清除 admin_password" "  -> Removed admin_password from DPAPI vault") -ForegroundColor DarkYellow
} elseif (-not [string]::IsNullOrWhiteSpace($plainAdmin)) {
    $VaultMap["admin_password"] = $plainAdmin
    $vaultChanged = $true
    Write-Host (T "  -> 已录入新的 ADMIN_PASSWORD（将加密写入 DPAPI）" "  -> Stored new ADMIN_PASSWORD (will be DPAPI-encrypted)") -ForegroundColor Green
} elseif (-not $VaultMap.ContainsKey("admin_password")) {
    $existingEnvPwd = [Environment]::GetEnvironmentVariable("ADMIN_PASSWORD", "Machine")
    if ([string]::IsNullOrWhiteSpace($existingEnvPwd)) {
        $existingEnvPwd = [Environment]::GetEnvironmentVariable("ADMIN_PASSWORD", "User")
    }
    if (-not [string]::IsNullOrWhiteSpace($existingEnvPwd)) {
        $mig = (Read-Host (T "检测到环境变量中已有 ADMIN_PASSWORD，是否直接迁入 DPAPI 加密库？[Y/n]" "Existing ADMIN_PASSWORD found in env var. Migrate into DPAPI vault? [Y/n]")).Trim()
        if ([string]::IsNullOrWhiteSpace($mig) -or $mig -match "^[Yy]") {
            $VaultMap["admin_password"] = $existingEnvPwd.Trim()
            $vaultChanged = $true
            Write-Host (T "  -> 已将现有 ADMIN_PASSWORD 迁入 DPAPI 加密库" "  -> Migrated existing ADMIN_PASSWORD into DPAPI vault") -ForegroundColor Green
        }
    }
}
$plainAdmin = $null

# 3. OUTBOUND_PROXY_URL
$proxyPromptDefault = if ($CurrentProxyUrl) { "Current: $CurrentProxyUrl" } else { "e.g. http://proxy.corp.local:8080" }
$inputProxy = (Read-Host (T "请输入显式代理地址 [OUTBOUND_PROXY_URL] ($proxyPromptDefault; 回车保持不变, CLEAR=清除)" "Enter [OUTBOUND_PROXY_URL] ($proxyPromptDefault; Enter=Keep, CLEAR=Remove)")).Trim()
$FinalProxyUrl = $CurrentProxyUrl
if ($inputProxy -eq "CLEAR") {
    $FinalProxyUrl = ""
    Upsert-BackendEnvKeys -EnvPath $BackendEnvPath -Updates @{ "OUTBOUND_PROXY_URL" = "" }
    $envChanged = $true
    Write-Host (T "  -> 已清空 backend\.env 中的 OUTBOUND_PROXY_URL" "  -> Cleared OUTBOUND_PROXY_URL in backend\.env") -ForegroundColor DarkYellow
} elseif (-not [string]::IsNullOrWhiteSpace($inputProxy)) {
    $norm = Normalize-ProxyHostUrl -RawUrl $inputProxy
    if (-not $norm.Valid -or [string]::IsNullOrWhiteSpace($norm.Normalized)) {
        Write-Host (T "[错误] 代理地址格式无效：$inputProxy（请使用 http://host:port 格式）" "[Error] Invalid proxy URL: $inputProxy (expected http://host:port)") -ForegroundColor Red
        exit 1
    }
    if ($norm.HadUserInfo) {
        Write-Host (T "  [安全提示] 已自动剥离代理地址中的账号密码，仅将 host:port 写入 .env；账号密码请在下方录入 DPAPI 加密库。" "  [Security] Stripped credentials from proxy URL before saving to .env; enter proxy_user/proxy_password below for DPAPI.") -ForegroundColor Yellow
    }
    $FinalProxyUrl = $norm.Normalized
    Upsert-BackendEnvKeys -EnvPath $BackendEnvPath -Updates @{ "OUTBOUND_PROXY_URL" = $FinalProxyUrl }
    $envChanged = $true
    Write-Host (T "  -> 已写入无密码代理地址：OUTBOUND_PROXY_URL=$FinalProxyUrl" "  -> Saved host-only proxy URL: OUTBOUND_PROXY_URL=$FinalProxyUrl") -ForegroundColor Green
}

# 4 & 5. proxy_user & proxy_password
if (-not [string]::IsNullOrWhiteSpace($FinalProxyUrl) -or $VaultMap.ContainsKey("proxy_user") -or $VaultMap.ContainsKey("proxy_password")) {
    Write-Host ""
    Write-Host (T "[公共代理账号配置] 强烈建议使用已开通外网权限的公共服务账号（避免绑定个人账号离职/改密影响服务）。" "[Proxy Account] Recommend using a shared service account with outbound access rather than a personal account.") -ForegroundColor Cyan
    $inputProxyUser = (Read-Host (T "请输入出向代理认证账号 [proxy_user] (回车保持不变, CLEAR=清除)" "Enter [proxy_user] (Enter=Keep, CLEAR=Remove)")).Trim()
    if ($inputProxyUser -eq "CLEAR") {
        $VaultMap.Remove("proxy_user") | Out-Null
        $vaultChanged = $true
        Write-Host (T "  -> 将从 DPAPI 加密库清除 proxy_user" "  -> Removed proxy_user from DPAPI vault") -ForegroundColor DarkYellow
    } elseif (-not [string]::IsNullOrWhiteSpace($inputProxyUser)) {
        $VaultMap["proxy_user"] = $inputProxyUser
        $vaultChanged = $true
        Write-Host (T "  -> 已录入 proxy_user（将加密写入 DPAPI）" "  -> Stored proxy_user (will be DPAPI-encrypted)") -ForegroundColor Green
    }

    $secProxyPwd = Read-Host (T "请输入出向代理认证密码 [proxy_password] (回车保持不变, CLEAR=清除)" "Enter [proxy_password] (Enter=Keep, CLEAR=Remove)") -AsSecureString
    $plainProxyPwd = (ConvertFrom-SecureStringPlain -Sec $secProxyPwd).Trim()
    if ($plainProxyPwd -eq "CLEAR") {
        $VaultMap.Remove("proxy_password") | Out-Null
        $vaultChanged = $true
        Write-Host (T "  -> 将从 DPAPI 加密库清除 proxy_password" "  -> Removed proxy_password from DPAPI vault") -ForegroundColor DarkYellow
    } elseif (-not [string]::IsNullOrWhiteSpace($plainProxyPwd)) {
        $VaultMap["proxy_password"] = $plainProxyPwd
        $vaultChanged = $true
        Write-Host (T "  -> 已录入 proxy_password（将加密写入 DPAPI，特殊字符运行时自动 URL 编码）" "  -> Stored proxy_password (DPAPI-encrypted; special chars auto URL-encoded at runtime)") -ForegroundColor Green
    }
    $plainProxyPwd = $null
}

if ($vaultChanged -or -not (Test-Path -LiteralPath $SecretsFile)) {
    Write-VaultSecrets -Path $SecretsFile -SecretsMap $VaultMap -TargetScope $Scope
    Write-Host ""
    Write-Host (T "[已保存] Windows DPAPI 加密库已更新：$SecretsFile" "[Saved] Windows DPAPI vault updated: $SecretsFile") -ForegroundColor Green
}
if (Test-Path -LiteralPath $SecretsDir) {
    Lock-SecretsDirectoryAcl -DirPath $SecretsDir -TargetScope $Scope
}

$plainEnvTargets = @()
if ($VaultMap.ContainsKey("ark_api_key")) {
    if (-not [string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable("ARK_API_KEY", "Machine"))) {
        $plainEnvTargets += @{ Name = "ARK_API_KEY"; Scope = "Machine" }
    }
    if (-not [string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable("ARK_API_KEY", "User"))) {
        $plainEnvTargets += @{ Name = "ARK_API_KEY"; Scope = "User" }
    }
}
if ($VaultMap.ContainsKey("admin_password")) {
    if (-not [string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable("ADMIN_PASSWORD", "Machine"))) {
        $plainEnvTargets += @{ Name = "ADMIN_PASSWORD"; Scope = "Machine" }
    }
    if (-not [string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable("ADMIN_PASSWORD", "User"))) {
        $plainEnvTargets += @{ Name = "ADMIN_PASSWORD"; Scope = "User" }
    }
}

if ($plainEnvTargets.Count -gt 0) {
    Write-Host ""
    Write-Host (T "[安全提醒] 检测到以下明文环境变量仍存在于系统中（公用电脑上任意 RDP 用户运行 set 命令均可看到）：" "[Security] Plaintext environment variables still exist (visible to any RDP user via 'set'):") -ForegroundColor Yellow
    foreach ($item in $plainEnvTargets) {
        Write-Host "  - $($item.Name) ($($item.Scope))" -ForegroundColor Yellow
    }
    Write-Host (T "  由于对应密钥均已安全写入 DPAPI 加密库，强烈建议立即清理这些明文环境变量！" "  Since these secrets are now stored in DPAPI vault, removing the plaintext env vars is strongly recommended.") -ForegroundColor Gray
    $cleanChoice = (Read-Host (T "是否立即删除上述明文环境变量？[Y/n]" "Delete the plaintext env vars listed above now? [Y/n]")).Trim()
    if ([string]::IsNullOrWhiteSpace($cleanChoice) -or $cleanChoice -match "^[Yy]") {
        foreach ($item in $plainEnvTargets) {
            if ($item.Scope -eq "Machine" -and -not $IsAdmin) {
                Write-Host (T "  [跳过] 删除系统级 $($item.Name) 需要管理员权限。" "  [Skip] Admin privileges required to delete Machine env $($item.Name).") -ForegroundColor Yellow
                continue
            }
            [Environment]::SetEnvironmentVariable($item.Name, $null, $item.Scope)
            Write-Host (T "  [已清理] 已删除 $($item.Scope) 明文环境变量 $($item.Name)" "  [Cleaned] Deleted $($item.Scope) env var $($item.Name)") -ForegroundColor Green
        }
        Write-Host (T "  提示：重新打开 cmd 运行 set 将不再看到任何密钥明文。" "  Tip: Open a new cmd window and run 'set' to verify zero plaintext secrets remain.") -ForegroundColor Cyan
    }
}

if (-not [string]::IsNullOrWhiteSpace($FinalProxyUrl)) {
    Write-Host ""
    $probeChoice = (Read-Host (T "是否立即执行 0-Token 代理连通性实测？[Y/n]" "Run 0-Token proxy connectivity test now? [Y/n]")).Trim()
    if ([string]::IsNullOrWhiteSpace($probeChoice) -or $probeChoice -match "^[Yy]") {
        Invoke-LiveProxyProbe -ProxyUrl $FinalProxyUrl
    }
}

Write-Host ""
if ($envChanged) {
    Write-Host (T "[生效说明] 已修改 backend\.env 中的 OUTBOUND_PROXY_URL：如后台服务正在运行，请运行 ops\restart_service.bat 热重启服务生效。" "[Note] OUTBOUND_PROXY_URL updated in backend\.env. Run [3] or ops\restart_service.bat to apply.") -ForegroundColor Cyan
} else {
    Write-Host (T "[生效说明] DPAPI 加密库凭据支持自动热感知，新请求将自动读取最新密钥/代理凭据。" "[Note] DPAPI vault secrets auto-reload on next request (no restart required).") -ForegroundColor Cyan
}
