# RegWiki Windows 运维控制台（由 ops/manage.bat 自动以管理员权限 + Bypass 策略拉起）
# 自动适配中/英文 Windows：中文系统显示中文，英文/欧洲系统自动显示纯英文（彻底杜绝 cmd/conhost 问号乱码）
$ErrorActionPreference = "Continue"

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir
$BackendEnvPath = Join-Path $RootDir "backend\.env"
. (Join-Path $OpsDir "common.ps1")
Initialize-Utf8Console

$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $IsAdmin) {
    Write-Host (T "[提权] 正在请求 Windows 管理员权限..." "[Elevate] Requesting Windows Administrator privileges...") -ForegroundColor Yellow
    try {
        Start-Process -FilePath "powershell.exe" -Verb RunAs -ArgumentList @(
            "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`""
        ) | Out-Null
    } catch {
        Write-Host (T "[取消] 未授予管理员权限，操作已取消。" "[Cancelled] Administrator privileges not granted.") -ForegroundColor Red
        Read-Host (T "按回车键退出" "Press Enter to exit")
    }
    exit 0
}

$Host.UI.RawUI.WindowTitle = "RegWiki Ops Console (Admin)"

function Get-TaskStatusLabel {
    param([string]$TaskName)
    $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $t) { return (T "未安装" "Not Installed") }
    switch ([string]$t.State) {
        "Running"  { return (T "已安装 · 运行中" "Installed (Running)") }
        "Ready"    { return (T "已安装 · 已就绪" "Installed (Ready)") }
        "Disabled" { return (T "已禁用" "Disabled") }
        default    { return (T "已安装 ($($t.State))" "Installed ($($t.State))") }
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
        return (T "已配置 (DPAPI + 明文环境变量，建议选 [1] 清理明文)" "Configured (DPAPI + Plaintext Env - run [1] to clean env)")
    }
    if ($inVault) { return (T "已配置 (DPAPI 加密库 · set 不可见)" "Configured (DPAPI Vault - hidden from 'set')") }
    if ($hasMachine) { return (T "已配置 (系统明文 · 建议选 [1] 迁入 DPAPI)" "Configured (Machine Env - run [1] to move to DPAPI)") }
    if ($hasUser) { return (T "已配置 (用户明文 · 建议选 [1] 迁入 DPAPI)" "Configured (User Env - run [1] to move to DPAPI)") }
    return (T "未配置" "Not Set")
}

function Invoke-OpsScript {
    param(
        [string]$ScriptName,
        [hashtable]$ScriptParams = @{}
    )
    $target = Join-Path $OpsDir $ScriptName
    if (-not (Test-Path -LiteralPath $target)) {
        Write-Host (T "[错误] 未找到脚本：$target" "[Error] Script not found: $target") -ForegroundColor Red
        return
    }
    Write-Host ""
    Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
    try {
        & $target @ScriptParams
    } catch {
        Write-Host (T "[执行异常] $($_.Exception.Message)" "[Error] $($_.Exception.Message)") -ForegroundColor Red
    }
    Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
}

function Invoke-BackupMenu {
    $bakTask = Get-ScheduledTask -TaskName "RegWiki-DailyBackup" -ErrorAction SilentlyContinue
    $toggleText = if ($bakTask) {
        T "关闭每日 02:00 自动备份任务（保留已有备份包）" "Disable daily 02:00 auto-backup task (keeps existing zips)"
    } else {
        T "开启每日 02:00 自动备份任务（保留 14 天）" "Enable daily 02:00 auto-backup task (keeps 14 days)"
    }
    Write-Host ""
    Write-Host ("  [1] " + (T "立即手动备份一次 vault 知识库" "Backup vault now"))
    Write-Host "  [2] $toggleText"
    Write-Host ("  [0] " + (T "返回主菜单" "Back to main menu"))
    $sub = (Read-Host (T "请选择备份操作 [0-2]" "Select backup action [0-2]")).Trim()
    switch ($sub) {
        "1" { Invoke-OpsScript -ScriptName "backup_vault.ps1" }
        "2" {
            if ($bakTask) {
                Write-Host ""
                Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
                Stop-ScheduledTask -TaskName "RegWiki-DailyBackup" -ErrorAction SilentlyContinue
                Unregister-ScheduledTask -TaskName "RegWiki-DailyBackup" -Confirm:$false -ErrorAction SilentlyContinue
                Write-Host (T "[已卸载] 每日自动备份任务 RegWiki-DailyBackup 已关闭（已有 backups\ 压缩包完整保留）。" "[Removed] Daily backup task RegWiki-DailyBackup disabled (existing zips kept).") -ForegroundColor Yellow
                Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
            } else {
                Invoke-OpsScript -ScriptName "install_backup_task.ps1"
            }
        }
    }
}

while ($true) {
    Clear-Host
    $srvTask = Get-ScheduledTask -TaskName "RegWiki-Server" -ErrorAction SilentlyContinue
    $bakTask = Get-ScheduledTask -TaskName "RegWiki-DailyBackup" -ErrorAction SilentlyContinue
    $srvStatus = Get-TaskStatusLabel -TaskName "RegWiki-Server"
    $srvUser = Get-TaskPrincipalLabel -TaskName "RegWiki-Server"
    $bakStatus = Get-TaskStatusLabel -TaskName "RegWiki-DailyBackup"
    $vaultKeys = Get-DpapiConfiguredKeys -RootDir $RootDir
    $arkState = Get-SecretStateLabel -EnvName "ARK_API_KEY" -VaultKey "ark_api_key" -VaultKeys $vaultKeys
    $pwdState = Get-SecretStateLabel -EnvName "ADMIN_PASSWORD" -VaultKey "admin_password" -VaultKeys $vaultKeys
    $proxyUrl = Read-BackendEnvValue -EnvPath $BackendEnvPath -KeyName "OUTBOUND_PROXY_URL"
    $proxyState = if (-not [string]::IsNullOrWhiteSpace($proxyUrl)) {
        $authTag = if (($null -ne $vaultKeys) -and $vaultKeys.ContainsKey("proxy_user") -and $vaultKeys.ContainsKey("proxy_password")) {
            "DPAPI Auth OK"
        } else {
            "No DPAPI Auth"
        }
        "$proxyUrl ($authTag)"
    } else {
        T "未启用显式代理 (System/Direct)" "Disabled (System/Direct)"
    }

    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host (T "       RegWiki 企业法规知识库 · Windows 运维控制台 (Admin)   " "           RegWiki Enterprise Ops Console (Admin)           ") -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host ((T "  项目目录 : " "  Project Dir : ") + $RootDir) -ForegroundColor Gray
    Write-Host ((T "  后台服务 : " "  Service     : ") + "$srvStatus  ($srvUser)") -ForegroundColor $(if ($srvTask) { "Green" } else { "Yellow" })
    Write-Host ((T "  定时备份 : " "  DailyBackup : ") + $bakStatus) -ForegroundColor $(if ($bakTask) { "Green" } else { "Yellow" })
    Write-Host ((T "  模型密钥 : " "  ARK_API_KEY : ") + $arkState) -ForegroundColor DarkCyan
    Write-Host ((T "  后台口令 : " "  ADMIN_PWD   : ") + $pwdState) -ForegroundColor DarkCyan
    Write-Host ((T "  出向代理 : " "  OUT_PROXY   : ") + $proxyState) -ForegroundColor DarkCyan
    Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
    Write-Host ("  [1] " + (T "配置加密凭据与显式代理（DPAPI / 清理明文变量 / 代理实测）" "Configure Secrets & Outbound Proxy (DPAPI / Clean Env / Probe)"))
    Write-Host ("  [2] " + (T "安装 / 重装后台开机自启服务（SYSTEM 静默常驻模式）" "Install / Reinstall Background Service (SYSTEM Auto-Start)"))
    Write-Host ("  [3] " + (T "热重启后台服务（加载新代码或 .env 配置）" "Hot-Restart Background Service (Apply Code / .env Changes)"))
    Write-Host ("  [4] " + (T "卸载后台常驻服务（可选同步清理防火墙规则）" "Uninstall Background Service (Optional Firewall Cleanup)"))
    Write-Host ("  [5] " + (T "知识库备份管理（手动备份 / 开关每日 02:00 自动备份）" "Vault Backup (Backup Now / Toggle Daily 02:00 Task)"))
    Write-Host ("  [0] " + (T "退出控制台" "Exit Console"))
    Write-Host "============================================================" -ForegroundColor Cyan

    $choice = (Read-Host (T "请输入操作编号 [0-5]" "Enter option [0-5]")).Trim()
    switch ($choice) {
        "1" {
            Invoke-OpsScript -ScriptName "set_secrets.ps1"
            Read-Host ("`n" + (T "操作完成，按回车键返回菜单" "Done. Press Enter to return to menu"))
        }
        "2" {
            Invoke-OpsScript -ScriptName "install_service.ps1"
            Read-Host ("`n" + (T "操作完成，按回车键返回菜单" "Done. Press Enter to return to menu"))
        }
        "3" {
            Invoke-OpsScript -ScriptName "restart_service.ps1"
            Read-Host ("`n" + (T "操作完成，按回车键返回菜单" "Done. Press Enter to return to menu"))
        }
        "4" {
            $rmFw = (Read-Host (T "是否同时移除防火墙入站规则？[y/N]" "Also remove Windows Firewall inbound rule? [y/N]")).Trim()
            if ($rmFw -match "^[Yy]") {
                Invoke-OpsScript -ScriptName "uninstall_service.ps1" -ScriptParams @{ RemoveFirewall = $true }
            } else {
                Invoke-OpsScript -ScriptName "uninstall_service.ps1"
            }
            Read-Host ("`n" + (T "操作完成，按回车键返回菜单" "Done. Press Enter to return to menu"))
        }
        "5" {
            Invoke-BackupMenu
            Read-Host ("`n" + (T "操作完成，按回车键返回菜单" "Done. Press Enter to return to menu"))
        }
        "0" {
            break
        }
        default {
            Write-Host (T "无效输入，请输入 0 到 5 之间的数字。" "Invalid input. Please enter 0 to 5.") -ForegroundColor Yellow
            Start-Sleep -Seconds 1
        }
    }
    if ($choice -eq "0") { break }
}
