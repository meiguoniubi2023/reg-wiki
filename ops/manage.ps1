# RegWiki Windows 运维控制台（由 ops/manage.bat 自动以管理员权限 + Bypass 策略拉起）
$ErrorActionPreference = "Continue"

# 强制 UTF-8 控制台编码（兼容英文版 Windows 默认 CP437 代码页，避免中文乱码）
try {
    [Console]::InputEncoding  = New-Object System.Text.UTF8Encoding($false)
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $OutputEncoding           = New-Object System.Text.UTF8Encoding($false)
} catch {}

$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $IsAdmin) {
    Write-Host "[提权 / Elevate] 正在请求 Windows 管理员权限..." -ForegroundColor Yellow
    try {
        Start-Process -FilePath "powershell.exe" -Verb RunAs -ArgumentList @(
            "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`""
        ) | Out-Null
    } catch {
        Write-Host "[取消 / Cancelled] 未授予管理员权限，操作已取消。" -ForegroundColor Red
        Read-Host "按回车键退出 (Press Enter to exit)"
    }
    exit 0
}

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir
$Host.UI.RawUI.WindowTitle = "RegWiki Ops Console (Admin)"

function Get-TaskStatusLabel {
    param([string]$TaskName)
    $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $t) { return "未安装 (Not Installed)" }
    switch ([string]$t.State) {
        "Running"  { return "已安装 · 运行中 (Running)" }
        "Ready"    { return "已安装 · 已就绪 (Ready)" }
        "Disabled" { return "已禁用 (Disabled)" }
        default    { return "已安装 ($($t.State))" }
    }
}

function Get-TaskPrincipalLabel {
    param([string]$TaskName)
    $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $t -or -not $t.Principal -or [string]::IsNullOrWhiteSpace($t.Principal.UserId)) {
        return "-"
    }
    return [string]$t.Principal.UserId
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

function Read-BackendEnvValue {
    param([string]$KeyName)
    $envPath = Join-Path $RootDir "backend\.env"
    if (-not (Test-Path -LiteralPath $envPath)) { return "" }
    foreach ($line in Get-Content -LiteralPath $envPath -Encoding UTF8 -ErrorAction SilentlyContinue) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
        $eqIdx = $trimmed.IndexOf("=")
        if ($eqIdx -le 0) { continue }
        $k = $trimmed.Substring(0, $eqIdx).Trim()
        if ($k -eq $KeyName) {
            $v = $trimmed.Substring($eqIdx + 1).Trim()
            if ($v.Length -ge 2 -and (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'")))) {
                $v = $v.Substring(1, $v.Length - 2)
            }
            return $v
        }
    }
    return ""
}

function Get-SecretStateLabel {
    param(
        [string]$EnvName,
        [string]$VaultKey,
        [hashtable]$VaultKeys = @{}
    )
    $inVault = ($null -ne $VaultKeys) -and $VaultKeys.ContainsKey($VaultKey)
    $m = [Environment]::GetEnvironmentVariable($EnvName, "Machine")
    $u = [Environment]::GetEnvironmentVariable($EnvName, "User")
    $hasMachine = -not [string]::IsNullOrWhiteSpace($m)
    $hasUser = -not [string]::IsNullOrWhiteSpace($u)

    if ($inVault -and ($hasMachine -or $hasUser)) {
        return "已配置 (DPAPI + 明文环境变量，建议选 [1] 清理明文)"
    }
    if ($inVault) { return "已配置 (DPAPI 加密库 · set 不可见)" }
    if ($hasMachine) { return "已配置 (系统明文 · 建议选 [1] 迁入 DPAPI)" }
    if ($hasUser) { return "已配置 (用户明文 · 建议选 [1] 迁入 DPAPI)" }
    return "未配置 (Not Set)"
}

function Invoke-OpsScript {
    param(
        [string]$ScriptName,
        [hashtable]$ScriptParams = @{}
    )
    $target = Join-Path $OpsDir $ScriptName
    if (-not (Test-Path -LiteralPath $target)) {
        Write-Host "[错误 / Error] 未找到脚本：$target" -ForegroundColor Red
        return
    }
    Write-Host ""
    Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
    try {
        & $target @ScriptParams
    } catch {
        Write-Host "[执行异常 / Error] $($_.Exception.Message)" -ForegroundColor Red
    }
    Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
}

function Invoke-BackupMenu {
    $bakTask = Get-ScheduledTask -TaskName "RegWiki-DailyBackup" -ErrorAction SilentlyContinue
    $toggleText = if ($bakTask) {
        "关闭每日 02:00 自动备份任务 (Disable Daily Backup Task · 保留已有备份包)"
    } else {
        "开启每日 02:00 自动备份任务 (Enable Daily 02:00 Backup Task · 保留 14 天)"
    }
    Write-Host ""
    Write-Host "  [1] 立即手动备份一次 vault 知识库 (Backup Now)"
    Write-Host "  [2] $toggleText"
    Write-Host "  [0] 返回主菜单 (Back)"
    $sub = (Read-Host "请选择备份操作 [0-2]").Trim()
    switch ($sub) {
        "1" { Invoke-OpsScript -ScriptName "backup_vault.ps1" }
        "2" {
            if ($bakTask) {
                Write-Host ""
                Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
                Stop-ScheduledTask -TaskName "RegWiki-DailyBackup" -ErrorAction SilentlyContinue
                Unregister-ScheduledTask -TaskName "RegWiki-DailyBackup" -Confirm:$false -ErrorAction SilentlyContinue
                Write-Host "[已卸载 / Removed] 每日自动备份任务 RegWiki-DailyBackup 已关闭（已有 backups\ 压缩包完整保留）。" -ForegroundColor Yellow
                Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
            } else {
                Invoke-OpsScript -ScriptName "install_backup_task.ps1"
            }
        }
    }
}

while ($true) {
    Clear-Host
    $srvStatus = Get-TaskStatusLabel -TaskName "RegWiki-Server"
    $srvUser = Get-TaskPrincipalLabel -TaskName "RegWiki-Server"
    $bakStatus = Get-TaskStatusLabel -TaskName "RegWiki-DailyBackup"
    $vaultKeys = Get-DpapiConfiguredKeys
    $arkState = Get-SecretStateLabel -EnvName "ARK_API_KEY" -VaultKey "ark_api_key" -VaultKeys $vaultKeys
    $pwdState = Get-SecretStateLabel -EnvName "ADMIN_PASSWORD" -VaultKey "admin_password" -VaultKeys $vaultKeys
    $proxyUrl = Read-BackendEnvValue -KeyName "OUTBOUND_PROXY_URL"
    $proxyState = if (-not [string]::IsNullOrWhiteSpace($proxyUrl)) {
        $authTag = if (($null -ne $vaultKeys) -and $vaultKeys.ContainsKey("proxy_user") -and $vaultKeys.ContainsKey("proxy_password")) {
            "DPAPI Auth OK"
        } else {
            "No DPAPI Auth"
        }
        "$proxyUrl ($authTag)"
    } else {
        "未启用显式代理 (System/Direct)"
    }

    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "       RegWiki 企业法规知识库 · Windows 运维控制台 (Admin)   " -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  项目目录 (Dir)    : $RootDir" -ForegroundColor Gray
    Write-Host "  后台服务 (Service): $srvStatus  (身份: $srvUser)" -ForegroundColor $(if ($srvStatus -like "已安装*") { "Green" } else { "Yellow" })
    Write-Host "  定时备份 (Backup) : $bakStatus" -ForegroundColor $(if ($bakStatus -like "已安装*") { "Green" } else { "Yellow" })
    Write-Host "  模型密钥 (ARK_KEY): $arkState" -ForegroundColor DarkCyan
    Write-Host "  后台口令 (ADMIN)  : $pwdState" -ForegroundColor DarkCyan
    Write-Host "  出向代理 (PROXY)  : $proxyState" -ForegroundColor DarkCyan
    Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
    Write-Host "  [1] 配置加密凭据与显式代理 (Secrets & Proxy / DPAPI / 代理实测)"
    Write-Host "  [2] 安装 / 重装后台开机自启服务 (Install Service · SYSTEM 模式)"
    Write-Host "  [3] 热重启后台服务 · 加载新代码或 .env 配置 (Hot Restart)"
    Write-Host "  [4] 卸载后台常驻服务 (Uninstall Service · 可选清理防火墙)"
    Write-Host "  [5] 知识库备份管理 · 手动备份 / 开关每日 02:00 自动备份 (Backup)"
    Write-Host "  [0] 退出控制台 (Exit)"
    Write-Host "============================================================" -ForegroundColor Cyan

    $choice = (Read-Host "请输入操作编号 [0-5]").Trim()
    switch ($choice) {
        "1" {
            Invoke-OpsScript -ScriptName "set_secrets.ps1"
            Read-Host "`n操作完成，按回车键返回菜单 (Press Enter)"
        }
        "2" {
            Invoke-OpsScript -ScriptName "install_service.ps1"
            Read-Host "`n操作完成，按回车键返回菜单 (Press Enter)"
        }
        "3" {
            Invoke-OpsScript -ScriptName "restart_service.ps1"
            Read-Host "`n操作完成，按回车键返回菜单 (Press Enter)"
        }
        "4" {
            $rmFw = (Read-Host "是否同时移除防火墙入站规则 (Remove Firewall Rule)? [y/N]").Trim()
            if ($rmFw -match "^[Yy]") {
                Invoke-OpsScript -ScriptName "uninstall_service.ps1" -ScriptParams @{ RemoveFirewall = $true }
            } else {
                Invoke-OpsScript -ScriptName "uninstall_service.ps1"
            }
            Read-Host "`n操作完成，按回车键返回菜单 (Press Enter)"
        }
        "5" {
            Invoke-BackupMenu
            Read-Host "`n操作完成，按回车键返回菜单 (Press Enter)"
        }
        "0" {
            break
        }
        default {
            Write-Host "无效输入，请输入 0 到 5 之间的数字 (Invalid choice)." -ForegroundColor Yellow
            Start-Sleep -Seconds 1
        }
    }
    if ($choice -eq "0") { break }
}
