# RegWiki 知识库 vault/ 自动压缩备份脚本（支持按天数自动清理旧备份）
param(
    [string]$BackupDir = "",
    [int]$KeepDays = 14
)

$ErrorActionPreference = "Stop"

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir
. (Join-Path $OpsDir "common.ps1")
Initialize-Utf8Console
$BackendDir = Join-Path $RootDir "backend"
$EnvFile = Join-Path $BackendDir ".env"
$LogDir = Join-Path $RootDir "logs"

function Parse-DotEnvValue {
    param([string]$RawValue)
    $s = $RawValue.Trim()
    if ([string]::IsNullOrEmpty($s)) { return "" }
    $quote = $s[0]
    if ($quote -eq '"' -or $quote -eq "'") {
        $sb = New-Object System.Text.StringBuilder
        for ($i = 1; $i -lt $s.Length; $i++) {
            $ch = $s[$i]
            if ($quote -eq '"' -and $ch -eq '\' -and ($i + 1) -lt $s.Length -and $s[$i + 1] -eq '"') {
                [void]$sb.Append('"')
                $i++
                continue
            }
            if ($ch -eq $quote) {
                # 忽略闭合引号后的行尾注释（如 VAULT_DIR="../custom vault"  # 资料库）
                return $sb.ToString()
            }
            [void]$sb.Append($ch)
        }
        return $sb.ToString()
    }
    # 无引号值：按 python-dotenv 规则剥离空白后的行尾 # 注释
    $s = [regex]::Replace($s, '\s+#.*$', '')
    return $s.Trim()
}

function Expand-DotEnvVars {
    param(
        [string]$Value,
        [hashtable]$EnvMap
    )
    if ([string]::IsNullOrEmpty($Value) -or ($Value.IndexOf('${') -lt 0)) {
        return $Value
    }
    return [regex]::Replace($Value, '\$\{([A-Za-z_][A-Za-z0-9_]*)\}', {
        param($m)
        $varName = $m.Groups[1].Value
        # 与 python-dotenv / pydantic-settings 一致：.env 内已解析键优先于继承的 OS 环境变量
        if ($EnvMap -and $EnvMap.ContainsKey($varName)) { return [string]$EnvMap[$varName] }
        $osVal = [Environment]::GetEnvironmentVariable($varName)
        if ($null -ne $osVal) { return $osVal }
        return ""
    })
}

function Resolve-VaultViaBackendPython {
    param(
        [string]$ProjectRoot,
        [string]$BackendRoot
    )
    $candidates = @(
        @{ Exe = (Join-Path $ProjectRoot "runtime\python\python.exe"); Portable = $true },
        @{ Exe = (Join-Path $BackendRoot ".venv\Scripts\python.exe"); Portable = $false }
    )
    $pyInfo = $null
    foreach ($cand in $candidates) {
        if (Test-Path -LiteralPath $cand.Exe) {
            $pyInfo = $cand
            break
        }
    }
    if (-not $pyInfo) { return $null }

    $pyCode = @'
import json, os, sys
sys.path.insert(0, os.getcwd())
from app.core.config import Settings
s = Settings()
print(json.dumps({"path": str(s.vault_path), "raw": s.vault_dir}, ensure_ascii=True))
'@
    $oldNoUserSite = $env:PYTHONNOUSERSITE
    $oldUtf8 = $env:PYTHONUTF8
    Push-Location -LiteralPath $BackendRoot
    try {
        if ($pyInfo.Portable) { $env:PYTHONNOUSERSITE = "1" }
        $env:PYTHONUTF8 = "1"
        $outLines = @($pyCode | & $pyInfo.Exe - 2>$null)
        if ($LASTEXITCODE -ne 0 -or $outLines.Count -eq 0) {
            return $null
        }
        $jsonLine = ($outLines | Where-Object { $_.Trim().StartsWith("{") } | Select-Object -Last 1)
        if ([string]::IsNullOrWhiteSpace($jsonLine)) { return $null }
        $parsed = $jsonLine | ConvertFrom-Json
        if ([string]::IsNullOrWhiteSpace($parsed.path)) { return $null }
        return @{
            Path = [string]$parsed.path
            RawValue = [string]$parsed.raw
        }
    } catch {
        return $null
    } finally {
        Pop-Location
        $env:PYTHONNOUSERSITE = $oldNoUserSite
        $env:PYTHONUTF8 = $oldUtf8
    }
}

function Resolve-VaultDirectory {
    param(
        [string]$ProjectRoot,
        [string]$BackendRoot,
        [string]$BackendEnvPath
    )
    $osVaultVal = [Environment]::GetEnvironmentVariable("VAULT_DIR")
    $hasEnvKey = $false
    if (Test-Path -LiteralPath $BackendEnvPath) {
        foreach ($line in Get-Content -LiteralPath $BackendEnvPath -Encoding UTF8 -ErrorAction SilentlyContinue) {
            $t = $line.Trim()
            if ($t.StartsWith("export ")) { $t = $t.Substring(7).Trim() }
            if ($t -match '^VAULT_DIR\s*=') { $hasEnvKey = $true; break }
        }
    }

    # 优先通过后端同一套 Settings.vault_path 解析（100% 保持与后端单一真源一致，原生支持 ${VAR} 插值与全部 dotenv 规则）
    $pyRes = Resolve-VaultViaBackendPython -ProjectRoot $ProjectRoot -BackendRoot $BackendRoot
    if ($pyRes) {
        $resolved = $pyRes.Path
        if (Test-Path -LiteralPath $resolved) {
            $resolved = (Get-Item -LiteralPath $resolved).FullName
        }
        $src = if (-not [string]::IsNullOrWhiteSpace($osVaultVal)) {
            "ENV:VAULT_DIR"
        } elseif ($hasEnvKey) {
            "backend/.env"
        } else {
            "default:../vault"
        }
        return @{
            Path = $resolved
            Source = $src
            RawValue = $pyRes.RawValue
        }
    }

    # 兜底路径（无 Python 运行时）：PowerShell 本地兼容解析（支持引号、行尾 # 注释与 ${VAR} 展开）
    $rawVal = $osVaultVal
    $sourceLabel = "ENV:VAULT_DIR"
    $envMap = @{}
    if (Test-Path -LiteralPath $BackendEnvPath) {
        foreach ($line in Get-Content -LiteralPath $BackendEnvPath -Encoding UTF8 -ErrorAction SilentlyContinue) {
            $trimmed = $line.Trim()
            if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
            if ($trimmed.StartsWith("export ")) {
                $trimmed = $trimmed.Substring(7).Trim()
            }
            $eqIdx = $trimmed.IndexOf("=")
            if ($eqIdx -le 0) { continue }
            $k = $trimmed.Substring(0, $eqIdx).Trim()
            $v = Parse-DotEnvValue -RawValue $trimmed.Substring($eqIdx + 1)
            $v = Expand-DotEnvVars -Value $v -EnvMap $envMap
            $envMap[$k] = $v
            if ([string]::IsNullOrWhiteSpace($osVaultVal) -and $k -eq "VAULT_DIR" -and (-not [string]::IsNullOrWhiteSpace($v))) {
                $rawVal = $v
                $sourceLabel = "backend/.env"
            }
        }
    }
    if ([string]::IsNullOrWhiteSpace($rawVal)) {
        $rawVal = "../vault"
        $sourceLabel = "default:../vault"
    }
    $rawVal = $rawVal.Trim()
    if ([System.IO.Path]::IsPathRooted($rawVal)) {
        $resolved = [System.IO.Path]::GetFullPath($rawVal)
    } else {
        $resolved = [System.IO.Path]::GetFullPath((Join-Path $BackendRoot $rawVal))
    }
    if (Test-Path -LiteralPath $resolved) {
        $resolved = (Get-Item -LiteralPath $resolved).FullName
    }
    return @{
        Path = $resolved
        Source = $sourceLabel
        RawValue = $rawVal
    }
}

$VaultInfo = Resolve-VaultDirectory -ProjectRoot $RootDir -BackendRoot $BackendDir -BackendEnvPath $EnvFile
$VaultDir = $VaultInfo.Path

if ([string]::IsNullOrWhiteSpace($BackupDir)) {
    $BackupDir = Join-Path $RootDir "backups"
}

[System.IO.Directory]::CreateDirectory($BackupDir) | Out-Null
[System.IO.Directory]::CreateDirectory($LogDir) | Out-Null
$BackupLog = Join-Path $LogDir "backup.log"

if (-not (Test-Path -LiteralPath $VaultDir)) {
    throw "未找到知识库目录：$VaultDir（解析来源：$($VaultInfo.Source) = $($VaultInfo.RawValue)）"
}

$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$zipName = "RegWiki-Vault-$stamp.zip"
$zipPath = Join-Path $BackupDir $zipName
$tempStage = Join-Path $env:TEMP ("regwiki_backup_" + $stamp + "_" + ([guid]::NewGuid().ToString("N").Substring(0, 6)))

try {
    $stageVaultDir = Join-Path $tempStage "vault"
    [System.IO.Directory]::CreateDirectory($stageVaultDir) | Out-Null
    & robocopy.exe $VaultDir $stageVaultDir /E /NFL /NDL /NJH /NJS /NC /NS /NP /R:2 /W:1 | Out-Null
    if ($LASTEXITCODE -ge 8) {
        throw "复制 vault 快照失败 (ExitCode=$LASTEXITCODE)"
    }
    # 同步备份非敏感 backend/.env（不含密钥）
    if (Test-Path -LiteralPath $EnvFile) {
        Copy-Item -LiteralPath $EnvFile -Destination (Join-Path $tempStage "backend.env.bak") -Force
    }

    # 生成含真实源路径与逐文件 SHA256 的校验清单，杜绝“备份错目录”的静默假备份
    $stageVaultFull = (Get-Item -LiteralPath $stageVaultDir).FullName.TrimEnd('\', '/')
    $stagePrefixLen = $stageVaultFull.Length + 1
    $manifestFiles = New-Object System.Collections.ArrayList
    $totalBytes = [int64]0
    Get-ChildItem -LiteralPath $stageVaultFull -Recurse -File | Sort-Object FullName | ForEach-Object {
        $rel = $_.FullName.Substring($stagePrefixLen).Replace('\', '/')
        $hashObj = Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256
        $totalBytes += $_.Length
        [void]$manifestFiles.Add([ordered]@{
            rel_path = $rel
            size = $_.Length
            sha256 = $hashObj.Hash.ToLowerInvariant()
        })
    }
    $manifestObj = [ordered]@{
        created_at = (Get-Date -Format "yyyy-MM-dd HH:mm:ss")
        source_vault_dir = $VaultDir
        vault_dir_source = $VaultInfo.Source
        vault_dir_raw = $VaultInfo.RawValue
        file_count = $manifestFiles.Count
        total_bytes = $totalBytes
        files = $manifestFiles
    }
    $manifestJson = $manifestObj | ConvertTo-Json -Depth 4
    [System.IO.File]::WriteAllText((Join-Path $tempStage "backup-manifest.json"), $manifestJson, [System.Text.UTF8Encoding]::new($false))

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $tempStage,
        $zipPath,
        [System.IO.Compression.CompressionLevel]::Optimal,
        $false
    )

    $sizeMB = [math]::Round(((Get-Item -LiteralPath $zipPath).Length / 1MB), 2)

    # 自动清理超过 KeepDays 天的历史备份
    $cutoff = (Get-Date).AddDays(-[Math]::Abs($KeepDays))
    $removed = 0
    Get-ChildItem -LiteralPath $BackupDir -Filter "RegWiki-Vault-*.zip" -File | Where-Object {
        $_.LastWriteTime -lt $cutoff
    } | ForEach-Object {
        Remove-Item -LiteralPath $_.FullName -Force -ErrorAction SilentlyContinue
        $removed++
    }

    $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    $msgLog = "[$ts] 备份成功：$zipPath ($sizeMB MB) | 源库：$VaultDir ($($VaultInfo.Source)) | 文件数：$($manifestFiles.Count) | 清理过期备份：$removed 份 (保留 $KeepDays 天)"
    $msgCon = T $msgLog "[$ts] Backup OK: $zipPath ($sizeMB MB) | Source: $VaultDir ($($VaultInfo.Source)) | Files: $($manifestFiles.Count) | Pruned: $removed (retain $KeepDays days)"
    Add-Content -LiteralPath $BackupLog -Value $msgLog -Encoding UTF8
    Write-Host $msgCon -ForegroundColor Green
} finally {
    if (Test-Path -LiteralPath $tempStage) {
        Remove-Item -LiteralPath $tempStage -Recurse -Force -ErrorAction SilentlyContinue
    }
}
