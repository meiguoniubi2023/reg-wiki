# RegWiki 一键停止服务脚本（读取 backend/.env 动态端口，按 PID 进程树 + 窗口标题 + 端口彻底清理）
param(
    [switch]$NoPause
)

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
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
$BackendPort = Get-PortValue -EnvMap $EnvMap -Name "BACKEND_PORT" -DefaultPort 8000
$FrontendPort = Get-PortValue -EnvMap $EnvMap -Name "FRONTEND_PORT" -DefaultPort 5173

function Stop-ProcessTreeById {
    param(
        [int]$TargetPid,
        [string]$Label
    )
    if ($TargetPid -le 0 -or $TargetPid -eq $PID) {
        return $false
    }
    $proc = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue
    if (-not $proc) {
        return $false
    }
    Write-Host "[停止] $Label (PID=$TargetPid，关闭整个进程树及窗口)" -ForegroundColor Yellow
    & taskkill.exe /PID $TargetPid /T /F 2>$null | Out-Null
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

# 3. 端口兜底清理（按当前配置端口清理，防止手动启动或父子进程脱离）
$portEntries = @(
    @{ Port = $BackendPort; Label = "后端 FastAPI" }
)
if ($FrontendPort -ne $BackendPort) {
    $portEntries += @{ Port = $FrontendPort; Label = "前端 Vite" }
}
foreach ($pEntry in $portEntries) {
    $conns = Get-NetTCPConnection -LocalPort $pEntry.Port -State Listen -ErrorAction SilentlyContinue
    if ($conns) {
        $leafPids = $conns | Select-Object -ExpandProperty OwningProcess -Unique
        foreach ($leafPid in $leafPids) {
            if ($leafPid -gt 0) {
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

# 4. 等待配置端口彻底释放，避免重启时端口冲突
foreach ($pEntry in $portEntries) {
    $isFree = Wait-PortReleased -Port $pEntry.Port -TimeoutSeconds 5
    if (-not $isFree) {
        Write-Host "[警告] 端口 $($pEntry.Port) 仍未完全释放，请检查是否有其他程序占用。" -ForegroundColor Red
    }
}

if ($StoppedAny) {
    Write-Host "服务及对应命令窗口已全部关闭。" -ForegroundColor Green
} else {
    Write-Host "未发现运行中的服务或残留窗口。" -ForegroundColor DarkGray
}

if (-not $NoPause) {
    Start-Sleep -Milliseconds 1200
}
