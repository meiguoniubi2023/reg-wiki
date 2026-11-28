# RegWiki 知识库 vault/ 自动压缩备份脚本（支持按天数自动清理旧备份）
param(
    [string]$BackupDir = "",
    [int]$KeepDays = 14
)

$ErrorActionPreference = "Stop"

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir
$VaultDir = Join-Path $RootDir "vault"
$LogDir = Join-Path $RootDir "logs"

if ([string]::IsNullOrWhiteSpace($BackupDir)) {
    $BackupDir = Join-Path $RootDir "backups"
}

New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null
New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
$BackupLog = Join-Path $LogDir "backup.log"

if (-not (Test-Path $VaultDir)) {
    throw "未找到知识库目录：$VaultDir"
}

$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$zipName = "RegWiki-Vault-$stamp.zip"
$zipPath = Join-Path $BackupDir $zipName
$tempStage = Join-Path $env:TEMP ("regwiki_backup_" + $stamp)

try {
    New-Item -ItemType Directory -Path (Join-Path $tempStage "vault") -Force | Out-Null
    & robocopy.exe $VaultDir (Join-Path $tempStage "vault") /E /NFL /NDL /NJH /NJS /NC /NS /NP /R:2 /W:1 | Out-Null
    if ($LASTEXITCODE -ge 8) {
        throw "复制 vault 快照失败 (ExitCode=$LASTEXITCODE)"
    }
    # 同步备份非敏感 backend/.env（不含密钥）
    $envFile = Join-Path $RootDir "backend\.env"
    if (Test-Path $envFile) {
        Copy-Item -Path $envFile -Destination (Join-Path $tempStage "backend.env.bak") -Force
    }

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $tempStage,
        $zipPath,
        [System.IO.Compression.CompressionLevel]::Optimal,
        $false
    )

    $sizeMB = [math]::Round(((Get-Item $zipPath).Length / 1MB), 2)

    # 自动清理超过 KeepDays 天的历史备份
    $cutoff = (Get-Date).AddDays(-[Math]::Abs($KeepDays))
    $removed = 0
    Get-ChildItem -Path $BackupDir -Filter "RegWiki-Vault-*.zip" -File | Where-Object {
        $_.LastWriteTime -lt $cutoff
    } | ForEach-Object {
        Remove-Item -Path $_.FullName -Force -ErrorAction SilentlyContinue
        $removed++
    }

    $msg = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] 备份成功：$zipPath ($sizeMB MB) | 清理过期备份：$removed 份 (保留 $KeepDays 天)"
    Add-Content -Path $BackupLog -Value $msg -Encoding UTF8
    Write-Host $msg -ForegroundColor Green
} finally {
    if (Test-Path $tempStage) {
        Remove-Item -Path $tempStage -Recurse -Force -ErrorAction SilentlyContinue
    }
}
