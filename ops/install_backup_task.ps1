# RegWiki 注册每日自动备份任务（默认每天凌晨 02:00 压缩备份 vault/，保留 14 天）
param(
    [string]$BackupDir = "",
    [string]$Time = "02:00",
    [int]$KeepDays = 14
)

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
    $argList = @("-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"")
    if (-not [string]::IsNullOrWhiteSpace($BackupDir)) { $argList += @("-BackupDir", "`"$BackupDir`"") }
    if (-not [string]::IsNullOrWhiteSpace($Time)) { $argList += @("-Time", "`"$Time`"") }
    $argList += @("-KeepDays", "$KeepDays")
    try {
        Start-Process -FilePath "powershell.exe" -Verb RunAs -ArgumentList $argList | Out-Null
    } catch {
        Write-Host (T "[取消] 未授予管理员权限，注册备份任务已取消。" "[Cancelled] Administrator privileges not granted.") -ForegroundColor Red
        exit 1
    }
    exit 0
}

$BackupScript = Join-Path $OpsDir "backup_vault.ps1"
$TaskName = "RegWiki-DailyBackup"

if ([string]::IsNullOrWhiteSpace($BackupDir)) {
    $BackupDir = Join-Path $RootDir "backups"
}

$argStr = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$BackupScript`" -BackupDir `"$BackupDir`" -KeepDays $KeepDays"
$Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $argStr -WorkingDirectory $RootDir
$triggerAt = try {
    [datetime]::Today.Add([TimeSpan]::ParseExact($Time, "hh\:mm", [System.Globalization.CultureInfo]::InvariantCulture))
} catch {
    [datetime]::Today.AddHours(2)
}
$Trigger = New-ScheduledTaskTrigger -Daily -At $triggerAt
$Principal = New-ScheduledTaskPrincipal -UserId "NT AUTHORITY\SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Description "RegWiki daily vault backup (retain $KeepDays days)" -Force | Out-Null

Write-Host (T "[已注册] 每日自动备份任务：$TaskName（每天 $Time 备份到 $BackupDir，保留 $KeepDays 天）" "[Registered] Daily backup task: $TaskName (daily at $Time -> $BackupDir, retain $KeepDays days)") -ForegroundColor Green
Write-Host (T "[立即验证] 正在执行一次首份备份验证..." "[Verify] Running initial backup check now...") -ForegroundColor Cyan
& $BackupScript -BackupDir $BackupDir -KeepDays $KeepDays
