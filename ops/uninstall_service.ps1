# RegWiki 停止并卸载 Windows 后台开机自启服务（保留数据与备份任务；可选 -RemoveFirewall）
param(
    [switch]$Quiet,
    [switch]$RemoveFirewall
)

$ErrorActionPreference = "Continue"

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
    if ($Quiet) { $argList += "-Quiet" }
    if ($RemoveFirewall) { $argList += "-RemoveFirewall" }
    try {
        Start-Process -FilePath "powershell.exe" -Verb RunAs -ArgumentList $argList | Out-Null
    } catch {
        Write-Host (T "[取消] 未授予管理员权限，卸载已取消。" "[Cancelled] Administrator privileges not granted.") -ForegroundColor Red
        exit 1
    }
    exit 0
}

$RootDirNorm = $RootDir.TrimEnd("\").ToLowerInvariant()
$RunDir = Join-Path $RootDir ".run"
$TaskName = "RegWiki-Server"

function Test-IsRegWikiServicePid {
    param([int]$TargetPid)
    if ($TargetPid -le 0 -or $TargetPid -eq $PID) { return $false }
    $current = $TargetPid
    for ($depth = 0; $depth -lt 4; $depth++) {
        $pObj = Get-Process -Id $current -ErrorAction SilentlyContinue
        if ($pObj) {
            $pPath = try { ($pObj.Path -as [string]) } catch { "" }
            if ($pPath -and $pPath.ToLowerInvariant().StartsWith("$RootDirNorm\")) {
                return $true
            }
        }
        $info = try { Get-CimInstance Win32_Process -Filter "ProcessId = $current" -ErrorAction SilentlyContinue } catch { $null }
        if (-not $info) { break }
        $exePath = ($info.ExecutablePath -as [string])
        if ($exePath -and $exePath.ToLowerInvariant().StartsWith("$RootDirNorm\")) {
            return $true
        }
        $cmdLine = ($info.CommandLine -as [string])
        if ($cmdLine -and $cmdLine.ToLowerInvariant().Contains($RootDirNorm) -and ($cmdLine -match "service_runner\.ps1|uvicorn")) {
            return $true
        }
        if (-not $info.ParentProcessId -or $info.ParentProcessId -le 4 -or $info.ParentProcessId -eq $current) {
            break
        }
        $current = [int]$info.ParentProcessId
    }
    return $false
}

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    if (-not $Quiet) {
        Write-Host (T "[已卸载] Windows 后台任务 $TaskName 已移除。" "[Removed] Windows scheduled task $TaskName unregistered.") -ForegroundColor Yellow
    }
}

foreach ($pidFile in @("service_supervisor.pid", "service_child.pid")) {
    $p = Join-Path $RunDir $pidFile
    if (Test-Path -LiteralPath $p) {
        $raw = (Get-Content -LiteralPath $p -ErrorAction SilentlyContinue | Select-Object -First 1)
        $targetPid = 0
        if ($raw -and [int]::TryParse($raw.Trim(), [ref]$targetPid) -and $targetPid -gt 0) {
            if (Test-IsRegWikiServicePid -TargetPid $targetPid) {
                try {
                    Start-Process -FilePath "taskkill.exe" -ArgumentList @("/PID", "$targetPid", "/T", "/F") -WindowStyle Hidden -Wait -ErrorAction SilentlyContinue | Out-Null
                } catch {}
            } elseif (-not $Quiet) {
                Write-Host (T "[安全保护] $pidFile 中的 PID=$targetPid 已非当前 RegWiki 进程（可能被系统复用），已跳过终止。" "[SafeGuard] PID=$targetPid in $pidFile is not a RegWiki process; skipped.") -ForegroundColor DarkYellow
            }
        }
        Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue
    }
}

$StopScript = Join-Path $RootDir "stop.ps1"
if (Test-Path -LiteralPath $StopScript) {
    & $StopScript -NoPause | Out-Null
}

if ($RemoveFirewall) {
    $rules = Get-NetFirewallRule -DisplayName "RegWiki Server TCP *" -ErrorAction SilentlyContinue
    if ($rules) {
        $rules | Remove-NetFirewallRule -ErrorAction SilentlyContinue
        if (-not $Quiet) {
            Write-Host (T "[已清理] 已移除 RegWiki Server 防火墙入站规则。" "[Cleaned] Removed RegWiki Server firewall inbound rule(s).") -ForegroundColor Yellow
        }
    }
}

if (-not $Quiet) {
    Write-Host (T "RegWiki 后台服务进程已全部停止（vault/ 数据与每日备份任务均完好保留）。" "RegWiki background service stopped (vault/ data and daily backup task preserved).") -ForegroundColor Green
}
