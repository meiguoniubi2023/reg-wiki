# RegWiki Windows 运维控制台（由 ops/manage.bat 自动以管理员权限 + Bypass 策略拉起）
$ErrorActionPreference = "Continue"

$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $IsAdmin) {
    Write-Host "[提权] 正在请求 Windows 管理员权限..." -ForegroundColor Yellow
    try {
        Start-Process -FilePath "powershell.exe" -Verb RunAs -ArgumentList @(
            "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`""
        ) | Out-Null
    } catch {
        Write-Host "[取消] 未授予管理员权限，操作已取消。" -ForegroundColor Red
        Read-Host "按回车键退出"
    }
    exit 0
}

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir
$Host.UI.RawUI.WindowTitle = "RegWiki Windows 高可用运维控制台 (管理员)"

function Get-TaskStatusLabel {
    param([string]$TaskName)
    $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $t) { return "未安装" }
    switch ([string]$t.State) {
        "Running" { return "已安装 (运行中)" }
        "Ready"   { return "已安装 (已就绪)" }
        "Disabled" { return "已禁用" }
        default   { return "已安装 ($($t.State))" }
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

function Get-EnvStateLabel {
    param([string]$Name)
    $m = [Environment]::GetEnvironmentVariable($Name, "Machine")
    $u = [Environment]::GetEnvironmentVariable($Name, "User")
    if (-not [string]::IsNullOrWhiteSpace($m)) { return "已配置 (系统级)" }
    if (-not [string]::IsNullOrWhiteSpace($u)) { return "已配置 (用户级，装服务将自动提升)" }
    return "未配置"
}

function Invoke-OpsScript {
    param(
        [string]$ScriptName,
        [hashtable]$ScriptParams = @{}
    )
    $target = Join-Path $OpsDir $ScriptName
    if (-not (Test-Path $target)) {
        Write-Host "[错误] 未找到脚本：$target" -ForegroundColor Red
        return
    }
    Write-Host ""
    Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
    try {
        & $target @ScriptParams
    } catch {
        Write-Host "[执行异常] $($_.Exception.Message)" -ForegroundColor Red
    }
    Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
}

while ($true) {
    Clear-Host
    $srvStatus = Get-TaskStatusLabel -TaskName "RegWiki-Server"
    $srvUser = Get-TaskPrincipalLabel -TaskName "RegWiki-Server"
    $bakStatus = Get-TaskStatusLabel -TaskName "RegWiki-DailyBackup"
    $arkState = Get-EnvStateLabel -Name "ARK_API_KEY"
    $pwdState = Get-EnvStateLabel -Name "ADMIN_PASSWORD"

    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "         RegWiki 企业法规知识库 · Windows 运维控制台        " -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  项目目录 : $RootDir" -ForegroundColor Gray
    Write-Host "  自启服务 : $srvStatus  (RegWiki-Server | 身份: $srvUser)" -ForegroundColor $(if ($srvStatus -like "已安装*") { "Green" } else { "Yellow" })
    Write-Host "  定时备份 : $bakStatus  (RegWiki-DailyBackup)" -ForegroundColor $(if ($bakStatus -like "已安装*") { "Green" } else { "Yellow" })
    Write-Host "  模型密钥 : ARK_API_KEY = $arkState" -ForegroundColor DarkCyan
    Write-Host "  后台口令 : ADMIN_PASSWORD = $pwdState" -ForegroundColor DarkCyan
    Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
    Write-Host "  [1] 安装 / 重装开机静默自启服务（SYSTEM 模式 · 适合已开白名单服务器）"
    Write-Host "  [2] 安装 / 重装开机静默自启服务（指定域账号模式 · 继承域代理权限 / 更新域密码）"
    Write-Host "  [3] 卸载开机自启服务（保留数据与防火墙规则）"
    Write-Host "  [4] 卸载开机自启服务 + 同步清理防火墙规则"
    Write-Host "  [5] 安装每日 02:00 自动压缩备份任务（保留 14 天）"
    Write-Host "  [6] 卸载每日自动备份任务（不删已有备份包）"
    Write-Host "  [7] 立即手动备份一次 vault 知识库"
    Write-Host "  [8] 配置部署目录三角色 NTFS 权限（授权账号 B/C，防无关用户误删）"
    Write-Host "  [0] 退出控制台"
    Write-Host "============================================================" -ForegroundColor Cyan

    $choice = (Read-Host "请输入操作编号 [0-8]").Trim()
    switch ($choice) {
        "1" {
            Invoke-OpsScript -ScriptName "install_service.ps1"
            Read-Host "`n操作完成，按回车键返回菜单"
        }
        "2" {
            Invoke-OpsScript -ScriptName "install_service.ps1" -ScriptParams @{ RunAsDomainUser = $true }
            Read-Host "`n操作完成，按回车键返回菜单"
        }
        "3" {
            Invoke-OpsScript -ScriptName "uninstall_service.ps1"
            Read-Host "`n操作完成，按回车键返回菜单"
        }
        "4" {
            Invoke-OpsScript -ScriptName "uninstall_service.ps1" -ScriptParams @{ RemoveFirewall = $true }
            Read-Host "`n操作完成，按回车键返回菜单"
        }
        "5" {
            Invoke-OpsScript -ScriptName "install_backup_task.ps1"
            Read-Host "`n操作完成，按回车键返回菜单"
        }
        "6" {
            Invoke-OpsScript -ScriptName "uninstall_backup_task.ps1"
            Read-Host "`n操作完成，按回车键返回菜单"
        }
        "7" {
            Invoke-OpsScript -ScriptName "backup_vault.ps1"
            Read-Host "`n操作完成，按回车键返回菜单"
        }
        "8" {
            Invoke-OpsScript -ScriptName "grant_deploy_access.ps1"
            Read-Host "`n操作完成，按回车键返回菜单"
        }
        "0" {
            break
        }
        default {
            Write-Host "无效输入，请输入 0 到 8 之间的数字。" -ForegroundColor Yellow
            Start-Sleep -Seconds 1
        }
    }
    if ($choice -eq "0") { break }
}
