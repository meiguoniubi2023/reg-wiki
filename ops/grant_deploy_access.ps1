# RegWiki 公用 Windows 机部署目录一键权限配置脚本（A 管理员执行：授权 B 服务账号 + C 发布账号，防无关用户误删）
param(
    [string]$ServiceUser = "",
    [string]$DeployUser = "",
    [switch]$IsolateOtherUsers
)

$ErrorActionPreference = "Stop"

$IsAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $IsAdmin) {
    Write-Host "[提权] 当前非管理员权限，正在自动请求 Windows UAC 管理员授权..." -ForegroundColor Yellow
    $elevArgs = @("-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"")
    if (-not [string]::IsNullOrWhiteSpace($ServiceUser)) { $elevArgs += @("-ServiceUser", "`"$ServiceUser`"") }
    if (-not [string]::IsNullOrWhiteSpace($DeployUser)) { $elevArgs += @("-DeployUser", "`"$DeployUser`"") }
    if ($IsolateOtherUsers) { $elevArgs += "-IsolateOtherUsers" }
    try {
        Start-Process -FilePath "powershell.exe" -Verb RunAs -ArgumentList $elevArgs | Out-Null
    } catch {
        Write-Host "[取消] 未授予管理员权限，操作已取消。" -ForegroundColor Red
        exit 1
    }
    exit 0
}

$OpsDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $OpsDir

function Test-WindowsAccountValid {
    param([string]$AccountName)
    if ([string]::IsNullOrWhiteSpace($AccountName)) { return $false }
    try {
        $nt = New-Object System.Security.Principal.NTAccount($AccountName.Trim())
        $sid = $nt.Translate([System.Security.Principal.SecurityIdentifier])
        return ($null -ne $sid -and -not [string]::IsNullOrWhiteSpace($sid.Value))
    } catch {
        return $false
    }
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  RegWiki 部署目录三角色 NTFS 权限一键配置" -ForegroundColor Cyan
Write-Host "  目标目录：$RootDir" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "说明：将为 SYSTEM、Administrators（管理员 A）保持完全控制，" -ForegroundColor Gray
Write-Host "      并为您指定的「服务运行域账号 B」与「日常发版账号 C」授予完整读写修改权限。" -ForegroundColor Gray
Write-Host ""

if ([string]::IsNullOrWhiteSpace($ServiceUser)) {
    $ServiceUser = (Read-Host "请输入后台服务运行的公共域账号 B（如 CORP\svc_regwiki，留空则跳过）").Trim()
}
if ([string]::IsNullOrWhiteSpace($DeployUser)) {
    $DeployUser = (Read-Host "请输入负责日常发版与热重启的普通账号 C（如 CORP\zhangsan，留空则跳过）").Trim()
}

$AccountsToGrant = New-Object System.Collections.Generic.List[string]
foreach ($acc in @($ServiceUser, $DeployUser)) {
    if ([string]::IsNullOrWhiteSpace($acc)) { continue }
    $clean = $acc.Trim()
    if (-not (Test-WindowsAccountValid -AccountName $clean)) {
        Write-Host "[错误] Windows 无法识别账号：$clean（请检查域前缀与拼写，例如 CORP\username）" -ForegroundColor Red
        exit 1
    }
    if (-not $AccountsToGrant.Contains($clean)) {
        $AccountsToGrant.Add($clean)
    }
}

if ($AccountsToGrant.Count -eq 0) {
    Write-Host "[提示] 未输入任何账号 B 或 C，已取消操作。" -ForegroundColor Yellow
    exit 0
}

$doIsolate = $IsolateOtherUsers.IsPresent
if (-not $doIsolate) {
    Write-Host ""
    Write-Host "是否同时禁用继承并移除无关普通用户（Users / Authenticated Users）访问权限，防止误看/误删？" -ForegroundColor Yellow
    $isoInput = (Read-Host "请输入 [Y/n，默认 Y]").Trim()
    if ([string]::IsNullOrWhiteSpace($isoInput) -or $isoInput -match "^[Yy]") {
        $doIsolate = $true
    }
}

Write-Host ""
Write-Host "[执行计划]" -ForegroundColor Cyan
Write-Host "  目标目录：$RootDir" -ForegroundColor Gray
Write-Host "  保留完全控制：NT AUTHORITY\SYSTEM, BUILTIN\Administrators" -ForegroundColor Gray
Write-Host "  授予修改权限：$($AccountsToGrant -join ', ')" -ForegroundColor Green
Write-Host "  隔离其他普通用户：$(if ($doIsolate) { '是（禁用继承，仅上述账号可访问）' } else { '否（仅追加权限）' })" -ForegroundColor $(if ($doIsolate) { "Yellow" } else { "Gray" })
Write-Host ""

if ($doIsolate) {
    Write-Host "[1/2] 正在禁用父目录继承并重置为白名单权限..." -ForegroundColor Cyan
    & icacls.exe $RootDir /inheritance:r | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[错误] icacls 禁用继承失败 (ExitCode=$LASTEXITCODE)" -ForegroundColor Red
        exit 1
    }
}

$grantArgs = New-Object System.Collections.Generic.List[string]
$grantArgs.Add($RootDir)
$grantArgs.Add("/grant:r")
$grantArgs.Add("NT AUTHORITY\SYSTEM:(OI)(CI)F")
$grantArgs.Add("BUILTIN\Administrators:(OI)(CI)F")
foreach ($acc in $AccountsToGrant) {
    $grantArgs.Add("${acc}:(OI)(CI)M")
}
$grantArgs.Add("/T")
$grantArgs.Add("/C")
$grantArgs.Add("/Q")

Write-Host "[2/2] 正在向下递归应用目录及子文件权限（文件较多时请稍候）..." -ForegroundColor Cyan
& icacls.exe @grantArgs
if ($LASTEXITCODE -ne 0) {
    Write-Host "[警告] icacls 返回非零退出码 ($LASTEXITCODE)，部分正在占用的文件可能被跳过；请检查目录权限。" -ForegroundColor Yellow
    exit 1
}

Write-Host ""
Write-Host "目录 NTFS 权限配置完成！" -ForegroundColor Green
Write-Host "  账号 B 可正常后台读写 vault/、logs/、.run/；" -ForegroundColor DarkCyan
Write-Host "  账号 C 可免管理员覆盖代码并双击 ops\restart_service.bat 热重启服务。" -ForegroundColor DarkCyan
