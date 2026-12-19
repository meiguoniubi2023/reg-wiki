# RegWiki Windows 完全离线绿色便携包一键打包脚本
# 产出：release\RegWiki-Portable\（免安装目录）与 release\RegWiki-Portable.zip（可直接 U 盘拷贝到断网新电脑双击运行）
param(
    [switch]$SkipZip,
    [switch]$SkipVault,
    [switch]$SkipFrontendBuild
)

$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$CacheDir = Join-Path $RootDir ".cache"
$ReleaseDir = Join-Path $RootDir "release"
$OutDir = Join-Path $ReleaseDir "RegWiki-Portable"
$ZipPath = Join-Path $ReleaseDir "RegWiki-Portable.zip"

$PyVersion = "3.11.9"
$PyZipName = "python-$PyVersion-embed-amd64.zip"
$PyZipPath = Join-Path $CacheDir $PyZipName
$PyDownloadUrls = @(
    "https://registry.npmmirror.com/-/binary/python/$PyVersion/$PyZipName",
    "https://www.python.org/ftp/python/$PyVersion/$PyZipName"
)

$VenvSitePackages = Join-Path $RootDir "backend\.venv\Lib\site-packages"
$FrontendDir = Join-Path $RootDir "frontend"
$FrontendDist = Join-Path $FrontendDir "dist"

function Invoke-RobocopySafe {
    param(
        [string]$Source,
        [string]$Destination,
        [string[]]$ExtraArgs = @()
    )
    if (-not (Test-Path $Destination)) {
        New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    }
    $argsList = @($Source, $Destination, "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NC", "/NS", "/NP", "/R:2", "/W:1") + $ExtraArgs
    & robocopy.exe @argsList | Out-Null
    $rc = $LASTEXITCODE
    if ($rc -ge 8) {
        throw "robocopy 失败 (ExitCode=$rc): $Source -> $Destination"
    }
}

Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "  RegWiki 完全离线绿色便携包打包工具 (Python $PyVersion)" -ForegroundColor Cyan
Write-Host "=====================================================" -ForegroundColor Cyan

# 1. 前置检查与前端自动重新构建（保证便携包内始终为最新前端代码）
if (-not (Test-Path $VenvSitePackages)) {
    throw "未找到后端虚拟环境依赖目录：$VenvSitePackages，请先在 backend/.venv 安装依赖。"
}

if (-not $SkipFrontendBuild) {
    Write-Host "[0/6] 正在自动构建最新前端静态包 (npm run build)..." -ForegroundColor Cyan
    Push-Location $FrontendDir
    try {
        & npm run build
        if ($LASTEXITCODE -ne 0) {
            throw "前端构建失败 (ExitCode=$LASTEXITCODE)，请先修复前端错误后再打包。"
        }
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[0/6] 已按 -SkipFrontendBuild 跳过前端重新构建，直接复用现有 frontend\dist。" -ForegroundColor DarkGray
}

if (-not (Test-Path (Join-Path $FrontendDist "index.html"))) {
    throw "未找到前端生产构建产物：$FrontendDist\index.html，请先在 frontend 目录执行 npm run build。"
}

# 2. 获取官方 Python 3.11.9 Embeddable 绿色运行时（带本地 .cache 复用）
if (-not (Test-Path $CacheDir)) {
    New-Item -ItemType Directory -Path $CacheDir -Force | Out-Null
}
$needDownload = $true
if (Test-Path $PyZipPath) {
    $len = (Get-Item $PyZipPath).Length
    if ($len -gt 5MB) {
        Write-Host "[1/6] 复用已缓存的绿色 Python 运行时：$PyZipPath" -ForegroundColor Green
        $needDownload = $false
    }
}
if ($needDownload) {
    Write-Host "[1/6] 正在下载官方 Python $PyVersion 绿色免安装包 (~11 MB)..." -ForegroundColor Yellow
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $downloaded = $false
    foreach ($url in $PyDownloadUrls) {
        try {
            Write-Host "      尝试源：$url" -ForegroundColor DarkGray
            Invoke-WebRequest -Uri $url -OutFile $PyZipPath -UseBasicParsing -TimeoutSec 45
            if ((Test-Path $PyZipPath) -and ((Get-Item $PyZipPath).Length -gt 5MB)) {
                $downloaded = $true
                Write-Host "      下载成功 ($([math]::Round((Get-Item $PyZipPath).Length / 1MB, 1)) MB)" -ForegroundColor Green
                break
            }
        } catch {
            Write-Host "      该源不可用，切换备用源... ($($_.Exception.Message))" -ForegroundColor DarkYellow
            Remove-Item -Path $PyZipPath -Force -ErrorAction SilentlyContinue
        }
    }
    if (-not $downloaded) {
        throw "无法下载 $PyZipName，请检查当前电脑网络后重试。"
    }
}

# 3. 准备输出目录并解压绿色 Python + 配置路径无关 ._pth
Write-Host "[2/6] 正在构建免安装绿色 Python 运行时..." -ForegroundColor Cyan
if (Test-Path $OutDir) {
    Remove-Item -Path $OutDir -Recurse -Force
}
if (-not (Test-Path $ReleaseDir)) {
    New-Item -ItemType Directory -Path $ReleaseDir -Force | Out-Null
}
$RuntimePyDir = Join-Path $OutDir "runtime\python"
New-Item -ItemType Directory -Path $RuntimePyDir -Force | Out-Null

Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::ExtractToDirectory($PyZipPath, $RuntimePyDir)

# 配置 python311._pth（无 BOM ASCII，相对 runtime\python 解析：启用 Lib\site-packages、..\..\backend 与 import site）
$PthPath = Join-Path $RuntimePyDir "python311._pth"
$pthLines = @(
    "python311.zip",
    ".",
    "Lib\site-packages",
    "..\..\backend",
    "import site"
)
[System.IO.File]::WriteAllLines($PthPath, $pthLines, [System.Text.Encoding]::ASCII)

# 随绿色 Python 同目录打包同版本匹配的 VC++ 运行库 DLL（解决全新 Win10 缺 msvcp140.dll / msvcp140_1.dll 导致 pymupdf 与 onnxruntime 报错）
$Sys32Dir = Join-Path $env:SystemRoot "System32"
$VcDlls = @("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_1.dll")
$copiedVc = 0
foreach ($dll in $VcDlls) {
    $srcDll = Join-Path $Sys32Dir $dll
    if (Test-Path $srcDll) {
        Copy-Item -Path $srcDll -Destination (Join-Path $RuntimePyDir $dll) -Force
        $copiedVc++
    } else {
        Write-Host "      [警告] 本机 System32 未找到 $dll，全新 Windows 上可能需安装 VC_redist.x64.exe" -ForegroundColor Yellow
    }
}
Write-Host "      已随包内置 $copiedVc/4 个同版本 VC++ 运行库 DLL（免装 VC_redist）" -ForegroundColor Green

# 复制运行时依赖（含 RapidOCR 本地 3 个 ONNX 模型与 jieba 词典，排除 pytest/pip/__pycache__）
Write-Host "[3/6] 正在拷贝全部运行时依赖与离线 OCR 模型（约需 10-20 秒）..." -ForegroundColor Cyan
$TargetSitePackages = Join-Path $RuntimePyDir "Lib\site-packages"
Invoke-RobocopySafe -Source $VenvSitePackages -Destination $TargetSitePackages -ExtraArgs @(
    "/XD", "__pycache__", "pytest", "_pytest", "pip", "pluggy", "iniconfig", "packaging.dist-info",
    "/XF", "*.pyc", "*.pyo"
)
# 清理测试/pip 的 dist-info 瘦身
Get-ChildItem -Path $TargetSitePackages -Directory -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -match "^(pytest|pip|pluggy|iniconfig)-.*\.dist-info$"
} | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

# 4. 拷贝后端源码、配置（强制预设 APP_MODE=prod + BIND_HOST=0.0.0.0）、前端静态包、脚本与数据
Write-Host "[4/6] 正在装配后端、前端静态包、启动脚本与知识库数据..." -ForegroundColor Cyan
Invoke-RobocopySafe -Source (Join-Path $RootDir "backend\app") -Destination (Join-Path $OutDir "backend\app") -ExtraArgs @("/XD", "__pycache__", "/XF", "*.pyc")
Copy-Item -Path (Join-Path $RootDir "backend\.env.example") -Destination (Join-Path $OutDir "backend\.env.example") -Force
Copy-Item -Path (Join-Path $RootDir "backend\requirements.txt") -Destination (Join-Path $OutDir "backend\requirements.txt") -Force

# 生成便携包专用 backend/.env（保留现有模型配置，自动切换为单端口 prod + 0.0.0.0，绝不写密钥）
$SrcEnvPath = if (Test-Path (Join-Path $RootDir "backend\.env")) {
    Join-Path $RootDir "backend\.env"
} else {
    Join-Path $RootDir "backend\.env.example"
}
$envLines = [System.Collections.Generic.List[string]]::new()
$seenMode = $false
$seenBind = $false
foreach ($line in Get-Content -Path $SrcEnvPath -Encoding UTF8) {
    if ($line -match "^\s*APP_MODE\s*=") {
        $envLines.Add("APP_MODE=prod")
        $seenMode = $true
    } elseif ($line -match "^\s*BIND_HOST\s*=") {
        $envLines.Add("BIND_HOST=0.0.0.0")
        $seenBind = $true
    } elseif ($line -match "^\s*(ARK_API_KEY|LLM_API_KEY|EMBEDDING_API_KEY|ADMIN_PASSWORD)\s*=") {
        # 安全红线：严禁将任何密钥或管理员口令写入便携包 .env
        continue
    } else {
        $envLines.Add($line)
    }
}
if (-not $seenMode) { $envLines.Add("APP_MODE=prod") }
if (-not $seenBind) { $envLines.Add("BIND_HOST=0.0.0.0") }
[System.IO.File]::WriteAllLines((Join-Path $OutDir "backend\.env"), $envLines, [System.Text.UTF8Encoding]::new($false))

# 拷贝前端构建产物
Invoke-RobocopySafe -Source $FrontendDist -Destination (Join-Path $OutDir "frontend\dist")

# 拷贝知识库数据（默认携带现有法规与百科数据）
$VaultSrc = Join-Path $RootDir "vault"
if ((-not $SkipVault) -and (Test-Path $VaultSrc)) {
    Invoke-RobocopySafe -Source $VaultSrc -Destination (Join-Path $OutDir "vault")
}

# 拷贝一键启停脚本与高可用运维脚本 (ops/)
foreach ($scriptFile in @("start.bat", "start.ps1", "stop.bat", "stop.ps1")) {
    Copy-Item -Path (Join-Path $RootDir $scriptFile) -Destination (Join-Path $OutDir $scriptFile) -Force
}
$OpsSrc = Join-Path $RootDir "ops"
if (Test-Path $OpsSrc) {
    Invoke-RobocopySafe -Source $OpsSrc -Destination (Join-Path $OutDir "ops")
}

# 生成清晰易懂的离线部署说明书（UTF-8 BOM，记事本直接打开不乱码）
$ReadmeContent = @"
============================================================
  RegWiki 企业法规知识库 — Windows 完全离线免安装绿色便携包
============================================================

本压缩包已内置免安装 Python $PyVersion 运行时、全部后端依赖、
本地离线 OCR 模型（RapidOCR）、已构建好的前端界面与高可用运维脚本：
  - 目标 Windows 电脑无需安装 Python / Node.js，无需联网安装依赖

【快速试跑（桌面窗模式）】
1. 解压到任意目录（例如 D:\RegWiki-Portable）。
2. 按需用记事本修改 backend\.env 中的 BACKEND_PORT / PUBLIC_HOST / 模型地址
   （默认已开启 APP_MODE=prod 单端口模式与 BIND_HOST=0.0.0.0）。
3. 配置环境变量（在 PowerShell 执行，不写明文进配置文件）：
   - 模型密钥（如需 AI 编译与智能问答）：
     [Environment]::SetEnvironmentVariable("ARK_API_KEY", "替换成你的真实Key", "Machine")
   - 管理后台口令锁（生产模式 APP_MODE=prod 必须配置，未设口令将自动禁用管理写入；前台员工智搜免登录，进后台需验证口令）：
     [Environment]::SetEnvironmentVariable("ADMIN_PASSWORD", "替换成管理员口令", "Machine")
4. 双击根目录 start.bat 启动，停止双击 stop.bat。

【推荐：注册为多人高可用后台常驻服务（无黑框 + 开机自启 + 崩溃自动拉起 + 每日备份）】
直接双击 ops\manage.bat（会自动弹出 Windows 管理员授权框，并自动绕过脚本执行策略，无需手动敲命令）：
  [1] 配置加密凭据与显式代理（DPAPI 加密保存 ARK_API_KEY / ADMIN_PASSWORD / 代理账密 + 清理明文环境变量 + 代理实测）
  [2] 安装 / 重装后台开机自启服务（SYSTEM 静默常驻模式，自动放行防火墙端口，日志写入 logs\ 并滚动切分）
  [3] 热重启后台服务（加载新版本代码或 .env 配置）
  [4] 卸载后台常驻服务（可选同步清理防火墙规则，保留知识库数据）
  [5] 知识库备份管理（子菜单：[1] 立即手动备份一次 vault\ / [2] 开关每日凌晨 02:00 自动压缩备份）

⚠️ 首次生产上线前请务必先执行 [1] 设置管理员口令（APP_MODE=prod 未设口令时将自动禁用管理写入保护安全）。
（如需自定义备份目录如其他盘/NAS，也可在 PowerShell 执行：
  powershell -NoProfile -ExecutionPolicy Bypass -File .\ops\install_backup_task.ps1 -BackupDir "E:\RegWikiBackups"）
"@
$ReadmeOutPath = Join-Path $OutDir "离线部署说明.txt"
[System.IO.File]::WriteAllText($ReadmeOutPath, $ReadmeContent, [System.Text.UTF8Encoding]::new($true))

# 校验离线部署说明菜单编号与 ops\manage.ps1 严格一致，防止日后漂移导致误卸载
$ManageText = Get-Content -Raw -Encoding UTF8 (Join-Path $OutDir "ops\manage.ps1")
if (($ReadmeContent -notmatch '\[4\]\s*卸载') -or ($ManageText -notmatch '\[4\].*卸载') -or ($ReadmeContent -notmatch '\[5\]\s*知识库备份管理') -or ($ManageText -notmatch '\[5\].*备份管理')) {
    throw "打包校验失败：离线部署说明.txt 与 ops\manage.ps1 的菜单编号不一致！"
}

# 5. 隔离自检：用便携包自带 python.exe 验证全模块导入与离线 OCR 引擎就绪
Write-Host "[5/6] 正在执行绿色运行时独立自检（验证零宿主机 Python 依赖）..." -ForegroundColor Cyan
$PortablePyExe = Join-Path $RuntimePyDir "python.exe"
$oldNoUserSite = $env:PYTHONNOUSERSITE
$env:PYTHONNOUSERSITE = "1"
Push-Location (Join-Path $OutDir "backend")
try {
    $checkCode = @'
import sys, pathlib, io
exe = pathlib.Path(sys.executable).resolve()
assert "RegWiki-Portable" in str(exe), f"Unexpected executable: {exe}"
for req_dll in ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_1.dll"):
    assert (exe.parent / req_dll).exists(), f"Missing bundled VC++ DLL: {req_dll}"
for p in sys.path:
    assert ".venv" not in p and "Python311" not in p, f"Leaked host path: {p}"
import fastapi, uvicorn, pydantic_settings, openai, httpx, openpyxl, docx, pymupdf, pptx, PIL, yaml, jieba, rank_bm25, numpy
from rapidocr_onnxruntime import RapidOCR
from fastapi.testclient import TestClient
from app.main import app
from PIL import Image, ImageDraw
# 验证离线 OCR 推理（零联网）
ocr = RapidOCR()
im = Image.new("RGB", (260, 70), (255, 255, 255))
ImageDraw.Draw(im).text((20, 22), "PPWR 2026-08-12", fill=(0, 0, 0))
buf = io.BytesIO()
im.save(buf, format="PNG")
ocr_res, _ = ocr(buf.getvalue())
# 验证单端口 prod 模式同时托管前端首页与 /api/status + 分发版本与关键路由门禁
from app.core.config import settings
openapi_paths = set(app.openapi().get("paths", {}).keys())
required_routes = (
    "/api/status",
    "/api/query",
    "/api/query/stream",
    "/api/raw/detect-version",
    "/api/compile/plan",
    "/api/compile/rollback",
    "/api/audit/summary",
    "/api/audit/events",
    "/api/audit/export",
    "/api/wiki/writeback/draft",
    "/api/wiki/writeback/commit",
    "/api/wiki/writeback/alias",
    "/api/config/preview-query",
    "/api/config/rollback-query-output",
    "/api/config/reset-query-output",
)
missing_routes = [rp for rp in required_routes if rp not in openapi_paths]
assert not missing_routes, f"Missing critical API routes in portable build: {missing_routes}"
assert app.version == settings.app_version, f"Version mismatch: {app.version} != {settings.app_version}"
ver_parts = tuple(int(x) for x in app.version.split(".")[:3])
assert ver_parts >= (0, 13, 0), f"Stale portable build version detected: {app.version}"
c = TestClient(app)
r_home = c.get("/")
assert r_home.status_code == 200 and '<div id="app">' in r_home.text, f"Frontend SPA check failed: {r_home.status_code}"
r_api = c.get("/api/status")
assert r_api.status_code == 200 and "raw_count" in r_api.json(), f"API status check failed: {r_api.status_code}"
r_audit = c.get("/api/audit/summary")
assert r_audit.status_code in (200, 401), f"Audit route unexpected status: {r_audit.status_code}"
r_wb = c.post("/api/wiki/writeback/alias", json={})
assert r_wb.status_code in (400, 401, 422), f"Writeback route unexpected status: {r_wb.status_code}"
st = r_api.json()
print(f"SELF_TEST_OK | v{app.version} | Python {sys.version.split()[0]} | Frontend=200 | API=200 | Routes={len(required_routes)}/{len(required_routes)} (total={len(openapi_paths)}) | raw={st['raw_count']} wiki={st['wiki_count']} | OCR_lines={len(ocr_res or [])}")
'@
    $checkCode | & $PortablePyExe -
    if ($LASTEXITCODE -ne 0) {
        throw "便携包独立自检失败！"
    }
} finally {
    Pop-Location
    $env:PYTHONNOUSERSITE = $oldNoUserSite
}

$dirSizeMB = [math]::Round(((Get-ChildItem -Path $OutDir -Recurse -File | Measure-Object -Property Length -Sum).Sum / 1MB), 1)
Write-Host "      绿色目录体积：$dirSizeMB MB" -ForegroundColor Green

# 6. 生成单文件 ZIP 压缩包
if (-not $SkipZip) {
    Write-Host "[6/6] 正在压缩生成单文件便携包：$ZipPath ..." -ForegroundColor Cyan
    if (Test-Path $ZipPath) {
        Remove-Item -Path $ZipPath -Force
    }
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $OutDir,
        $ZipPath,
        [System.IO.Compression.CompressionLevel]::Optimal,
        $true
    )
    $zipSizeMB = [math]::Round(((Get-Item $ZipPath).Length / 1MB), 1)
    Write-Host "      压缩包已生成：$ZipPath ($zipSizeMB MB)" -ForegroundColor Green
} else {
    Write-Host "[6/6] 已跳过 ZIP 压缩 (-SkipZip)。" -ForegroundColor DarkGray
}

Write-Host ""
Write-Host "=====================================================" -ForegroundColor Green
Write-Host "  打包完成！可直接拷贝到无外网的新 Windows 电脑运行" -ForegroundColor Green
Write-Host "  目录：$OutDir" -ForegroundColor Cyan
if (-not $SkipZip) {
    Write-Host "  压缩包：$ZipPath" -ForegroundColor Cyan
}
Write-Host "=====================================================" -ForegroundColor Green
