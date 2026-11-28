# RegWiki 停止并卸载 Windows 后台开机自启服务（仅移除 RegWiki-Server，保留数据与备份任务；可选 -RemoveFirewall 一并移除防火墙规则）
param(
    [switch]$Quiet,
    [switch]$RemoveFirewall
)

$ErrorActionPreference = "Continue"

$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $IsAdmin) {
    Write-Host "[错误] 请右键「以管理员身份运行」PowerShell 后再执行本脚本！" -ForegroundColor Red
    exit 1
}

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir
$RunDir = Join-Path $RootDir ".run"
$TaskName = "RegWiki-Server"

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    if (-not $Quiet) {
        Write-Host "[已卸载] Windows 后台任务 $TaskName 已移除。" -ForegroundColor Yellow
    }
}

foreach ($pidFile in @("service_supervisor.pid", "service_child.pid")) {
    $p = Join-Path $RunDir $pidFile
    if (Test-Path $p) {
        $raw = (Get-Content $p -ErrorAction SilentlyContinue | Select-Object -First 1)
        $targetPid = 0
        if ($raw -and [int]::TryParse($raw.Trim(), [ref]$targetPid) -and $targetPid -gt 0) {
            & taskkill.exe /PID $targetPid /T /F 2>$null | Out-Null
        }
        Remove-Item -Path $p -Force -ErrorAction SilentlyContinue
    }
}

$StopScript = Join-Path $RootDir "stop.ps1"
if (Test-Path $StopScript) {
    & $StopScript -NoPause | Out-Null
}

if ($RemoveFirewall) {
    $rules = Get-NetFirewallRule -DisplayName "RegWiki Server TCP *" -ErrorAction SilentlyContinue
    if ($rules) {
        $rules | Remove-NetFirewallRule -ErrorAction SilentlyContinue
        if (-not $Quiet) {
            Write-Host "[已清理] 已移除 RegWiki Server 防火墙入站规则。" -ForegroundColor Yellow
        }
    }
}

if (-not $Quiet) {
    Write-Host "RegWiki 后台服务进程已全部停止（vault/ 数据与每日备份任务均完好保留）。" -ForegroundColor Green
}
