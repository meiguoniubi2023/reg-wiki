# RegWiki 卸载每日自动备份定时任务（仅移除 RegWiki-DailyBackup 计划任务，绝不删除已有备份文件；请以管理员身份运行）
param(
    [switch]$Quiet
)

$ErrorActionPreference = "Continue"

$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $IsAdmin) {
    Write-Host "[错误] 请右键「以管理员身份运行」PowerShell 后再执行本脚本！" -ForegroundColor Red
    exit 1
}

$TaskName = "RegWiki-DailyBackup"
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    if (-not $Quiet) {
        Write-Host "[已卸载] 每日自动备份定时任务 $TaskName 已移除（已有 backups\ 压缩包文件均完整保留）。" -ForegroundColor Yellow
    }
} else {
    if (-not $Quiet) {
        Write-Host "[提示] 未检测到名为 $TaskName 的定时备份任务，无需卸载。" -ForegroundColor DarkGray
    }
}
