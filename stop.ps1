# RegWiki 一键停止服务脚本（读取 backend/.env 动态端口，按 PID 进程树 + 窗口标题 + 端口彻底清理）
param(
    [switch]$NoPause
)

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$CommonScript = Join-Path $RootDir "ops\common.ps1"
if (Test-Path -LiteralPath $CommonScript) {
    . $CommonScript
    Initialize-Utf8Console
} else {
    function T { param([string]$Zh, [string]$En) return $En }
}
$BackendEnvPath = Join-Path $RootDir "backend\.env"
$RunDir = Join-Path $RootDir ".run"
$StoppedAny = $false

function Read-BackendEnv {
    param([string]$EnvPath)
    $map = @{}
    if (-not (Test-Path $EnvPath)) {
        return $map
    }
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

function Get-ConfigValue {
    param(
        [hashtable]$EnvMap,
        [string]$Name,
        [string]$Default = ""
    )
    $osVal = [Environment]::GetEnvironmentVariable($Name)
    if (-not [string]::IsNullOrWhiteSpace($osVal)) {
        return $osVal.Trim()
    }
    if ($EnvMap.ContainsKey($Name) -and -not [string]::IsNullOrWhiteSpace($EnvMap[$Name])) {
        return $EnvMap[$Name].Trim()
    }
    return $Default
}

function Get-PortValue {
    param(
        [hashtable]$EnvMap,
        [string]$Name,
        [int]$DefaultPort
    )
    $raw = Get-ConfigValue -EnvMap $EnvMap -Name $Name -Default ([string]$DefaultPort)
    $parsed = 0
    if ([int]::TryParse($raw, [ref]$parsed) -and $parsed -gt 0 -and $parsed -le 65535) {
        return $parsed
    }
    return $DefaultPort
}

$EnvMap = Read-BackendEnv -EnvPath $BackendEnvPath
$AppMode = (Get-ConfigValue -EnvMap $EnvMap -Name "APP_MODE" -Default "dev").ToLowerInvariant()
$BackendPort = Get-PortValue -EnvMap $EnvMap -Name "BACKEND_PORT" -DefaultPort 18801
$FrontendPort = Get-PortValue -EnvMap $EnvMap -Name "FRONTEND_PORT" -DefaultPort 15173
$RootDirNorm = $RootDir.TrimEnd("\").ToLowerInvariant()

function Test-IsRegWikiProcess {
    param([int]$TargetPid)
    if ($TargetPid -le 0 -or $TargetPid -eq $PID) { return $false }
    $current = $TargetPid
    for ($depth = 0; $depth -lt 5; $depth++) {
        $pObj = Get-Process -Id $current -ErrorAction SilentlyContinue
        if ($pObj) {
            if ($pObj.MainWindowTitle -like "RegWiki*") {
                return $true
            }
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
        if ($cmdLine -and $cmdLine.ToLowerInvariant().Contains($RootDirNorm) -and ($cmdLine -match "service_runner\.ps1|uvicorn|vite|RegWiki")) {
            return $true
        }
        if (-not $info.ParentProcessId -or $info.ParentProcessId -le 4 -or $info.ParentProcessId -eq $current) {
            break
        }
        $current = [int]$info.ParentProcessId
    }
    return $false
}

function Stop-ProcessTreeById {
    param(
        [int]$TargetPid,
        [string]$Label,
        [switch]$SkipOwnershipCheck
    )
    if ($TargetPid -le 0 -or $TargetPid -eq $PID) {
        return $false
    }
    $proc = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue
    if (-not $proc) {
        return $false
    }
    if (-not $SkipOwnershipCheck -and -not (Test-IsRegWikiProcess -TargetPid $TargetPid)) {
        Write-Host (T "[安全保护] $Label 对应 PID=$TargetPid ($($proc.ProcessName)) 不属于当前 RegWiki 目录，已跳过终止，绝不误伤其他项目！" "[SafeGuard] $Label PID=$TargetPid ($($proc.ProcessName)) does not belong to this RegWiki folder; skipped.") -ForegroundColor Yellow
        return $false
    }
    Write-Host (T "[停止] $Label (PID=$TargetPid，关闭整个进程树及窗口)" "[Stop] $Label (PID=$TargetPid, terminating process tree)") -ForegroundColor Yellow
    try {
        Start-Process -FilePath "taskkill.exe" -ArgumentList @("/PID", "$TargetPid", "/T", "/F") -WindowStyle Hidden -Wait -ErrorAction SilentlyContinue | Out-Null
    } catch {
        # 进程可能已随父进程树一并退出，安全忽略
    }
    return $true
}

function Find-ServiceRootPid {
    param([int]$LeafPid)
    $current = $LeafPid
    for ($depth = 0; $depth -lt 5; $depth++) {
        $info = Get-CimInstance Win32_Process -Filter "ProcessId = $current" -ErrorAction SilentlyContinue
        if (-not $info -or -not $info.ParentProcessId -or $info.ParentProcessId -le 4) {
            break
        }
        $parent = Get-CimInstance Win32_Process -Filter "ProcessId = $($info.ParentProcessId)" -ErrorAction SilentlyContinue
        if (-not $parent) {
            break
        }
        $pName = ($parent.Name -as [string]).ToLowerInvariant()
        $pCmd = ($parent.CommandLine -as [string])
        if ($pName -in @("python.exe", "node.exe", "cmd.exe")) {
            $current = [int]$parent.ProcessId
            continue
        }
        if ($pName -in @("powershell.exe", "pwsh.exe")) {
            $pWin = Get-Process -Id $parent.ProcessId -ErrorAction SilentlyContinue
            if (($pWin -and $pWin.MainWindowTitle -like "RegWiki*") -or ($pCmd -match "RegWiki|uvicorn|vite")) {
                $current = [int]$parent.ProcessId
            }
            break
        }
        break
    }
    return $current
}

function Wait-PortReleased {
    param([int]$Port, [int]$TimeoutSeconds = 5)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
        if (-not $busy) {
            return $true
        }
        Start-Sleep -Milliseconds 200
    }
    return $false
}

# 1. 优先通过 .run/*.pid 精确关闭上次启动的宿主窗口与整个进程树（即使修改了端口也能精准关闭）
$pidEntries = @(
    @{ File = "backend.pid";  Label = "后端/服务窗口 (RegWiki)" },
    @{ File = "frontend.pid"; Label = "前端窗口 (RegWiki Frontend)" }
)
foreach ($entry in $pidEntries) {
    $pidFile = Join-Path $RunDir $entry.File
    if (Test-Path $pidFile) {
        $rawText = (Get-Content -Path $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
        $savedPid = 0
        if ($rawText -and [int]::TryParse($rawText.Trim(), [ref]$savedPid)) {
            if (Stop-ProcessTreeById -TargetPid $savedPid -Label $entry.Label) {
                $StoppedAny = $true
            }
        }
        Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
    }
}

# 2. 清理按标题匹配的当前实例遗留窗口（精确匹配当前 .env 端口，确保同机多目录双开互不误杀）
$targetTitles = @(
    "RegWiki Backend :$BackendPort",
    "RegWiki Frontend :$FrontendPort",
    "RegWiki Server :$BackendPort"
)
$titledWindows = Get-Process -Name powershell, pwsh -ErrorAction SilentlyContinue | Where-Object {
    $_.Id -ne $PID -and ($targetTitles -contains $_.MainWindowTitle)
}
foreach ($win in $titledWindows) {
    if (Stop-ProcessTreeById -TargetPid $win.Id -Label "残留窗口 [$($win.MainWindowTitle)]") {
        $StoppedAny = $true
    }
}

# 3. 端口兜底清理（严格校验归属权：仅终止属于当前 RegWiki 目录的进程；prod 模式绝不触碰前端 15173 端口）
$portEntries = @(
    @{ Port = $BackendPort; Label = "后端 FastAPI" }
)
if ($AppMode -eq "dev" -and $FrontendPort -ne $BackendPort) {
    $portEntries += @{ Port = $FrontendPort; Label = "前端 Vite" }
}
$ForeignPortConflict = @{}
foreach ($pEntry in $portEntries) {
    $conns = Get-NetTCPConnection -LocalPort $pEntry.Port -State Listen -ErrorAction SilentlyContinue
    if ($conns) {
        $leafPids = $conns | Select-Object -ExpandProperty OwningProcess -Unique
        foreach ($leafPid in $leafPids) {
            if ($leafPid -gt 0) {
                if (-not (Test-IsRegWikiProcess -TargetPid $leafPid)) {
                    $pObj = Get-Process -Id $leafPid -ErrorAction SilentlyContinue
                    $pName = if ($pObj) { $pObj.ProcessName } else { "unknown" }
                    Write-Host (T "[安全保护] 端口 $($pEntry.Port) 当前被其他项目进程占用 (PID=$leafPid, 进程=$pName)，已跳过终止！请修改 backend\.env 更换空闲端口。" "[SafeGuard] Port $($pEntry.Port) is owned by another project (PID=$leafPid, proc=$pName); skipped. Change port in backend\.env.") -ForegroundColor Red
                    $ForeignPortConflict[$pEntry.Port] = $true
                    continue
                }
                $rootPid = Find-ServiceRootPid -LeafPid $leafPid
                if (Stop-ProcessTreeById -TargetPid $rootPid -Label "$($pEntry.Label) (Port $($pEntry.Port))") {
                    $StoppedAny = $true
                }
                if ($rootPid -ne $leafPid) {
                    Stop-ProcessTreeById -TargetPid $leafPid -Label "$($pEntry.Label) 子进程 (Port $($pEntry.Port))" | Out-Null
                }
            }
        }
    }
}

# 4. 等待配置端口彻底释放，避免重启时端口冲突（跳过明确被其他项目占用的端口）
foreach ($pEntry in $portEntries) {
    if ($ForeignPortConflict.ContainsKey($pEntry.Port)) {
        continue
    }
    $isFree = Wait-PortReleased -Port $pEntry.Port -TimeoutSeconds 5
    if (-not $isFree) {
        Write-Host (T "[警告] 端口 $($pEntry.Port) 仍未完全释放，请检查是否有其他程序占用。" "[Warn] Port $($pEntry.Port) is still in use.") -ForegroundColor Red
    }
}

if ($StoppedAny) {
    Write-Host (T "服务及对应命令窗口已全部关闭。" "RegWiki service and windows stopped.") -ForegroundColor Green
} else {
    Write-Host (T "未发现运行中的服务或残留窗口。" "No running RegWiki service or windows found.") -ForegroundColor DarkGray
}

if (-not $NoPause) {
    Start-Sleep -Milliseconds 1200
}
