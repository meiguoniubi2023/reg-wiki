# RegWiki 注册每日自动备份任务（默认每天凌晨 02:00 压缩备份 vault/，保留 14 天；请以管理员身份运行）
param(
    [string]$BackupDir = "",
    [string]$Time = "02:00",
    [int]$KeepDays = 14
)

$ErrorActionPreference = "Stop"

$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $IsAdmin) {
    Write-Host "[错误] 请右键「以管理员身份运行」PowerShell 后再执行本脚本！" -ForegroundColor Red
    exit 1
}

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir
$BackupScript = Join-Path $OpsDir "backup_vault.ps1"
$TaskName = "RegWiki-DailyBackup"

if ([string]::IsNullOrWhiteSpace($BackupDir)) {
    $BackupDir = Join-Path $RootDir "backups"
}

$argStr = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$BackupScript`" -BackupDir `"$BackupDir`" -KeepDays $KeepDays"
$Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $argStr -WorkingDirectory $RootDir
$Trigger = New-ScheduledTaskTrigger -Daily -At $Time
$Principal = New-ScheduledTaskPrincipal -UserId "NT AUTHORITY\SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Description "RegWiki 每日定时备份 vault 知识库（保留 $KeepDays 天）" -Force | Out-Null

Write-Host "[已注册] 每日自动备份任务：$TaskName（每天 $Time 备份到 $BackupDir，保留 $KeepDays 天）" -ForegroundColor Green
Write-Host "[立即验证] 正在执行一次首份备份验证..." -ForegroundColor Cyan
& $BackupScript -BackupDir $BackupDir -KeepDays $KeepDays
