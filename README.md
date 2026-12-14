# RegWiki — 企业法规标准 LLMWiki 知识库

严格遵循 **Karpathy 三层分离架构（`raw/` 只读原始层 + `wiki/` LLM 维护层 + `SCHEMA.md` 规范契约）** 与 **四步编译流水线（`init → ingest → compile → index` + `query/lint`）** 的企业法规知识库验证版。

## 核心项目文档（随代码持续同步维护）
- **用户操作手册（推荐首次使用必读 · 覆盖全部前后台与运维功能）**：[docs/USER_MANUAL.md](./docs/USER_MANUAL.md)
- **常见问题汇总（持续更新 · 配置原理与高频实操答疑）**：[docs/FAQ.md](./docs/FAQ.md)
- **项目分享与宣讲指南（推荐对外/跨部门讲解）**：[docs/PRESENTATION.md](./docs/PRESENTATION.md)
- **预研与落地培训总结（从 0 到 1 演进复盘 · 含最新 10 页实战 PPT 与口头讲稿）**：[docs/TRAINING_TIMELINE_SUMMARY.md](./docs/TRAINING_TIMELINE_SUMMARY.md) / [docs/PPT逐页口头个人总结讲稿.md](./docs/PPT逐页口头个人总结讲稿.md)
- **系统设计与架构说明**：[docs/DESIGN.md](./docs/DESIGN.md)
- **需求规格与功能变更日志**：[docs/REQUIREMENTS.md](./docs/REQUIREMENTS.md)
- **Vue 2 / 业务系统 Iframe 嵌入集成指南**：[integrations/vue2/README.md](./integrations/vue2/README.md)

## 目录结构

```text
reg-wiki-Antigravity/
├── backend/       # Python 3.11 + FastAPI 6 层后端（零数据库，内存常驻 BM25/图/向量 + Single-Flight + 柔和排队 + 本地离线 OCR + 4层限流熔断）
├── frontend/      # Vue 3 + Vite + TypeScript + Element Plus 员工智搜门户（居中首页 / 嵌入双栏独立滚动 / 智能宽表 / 多语言可配文案 / 试用提示弹框 / 双语流式）与合规治理后台
├── integrations/  # 外部业务系统 Iframe 嵌入式集成壳（Vue 2 纯 ES5 零依赖 RegWikiIframePage.vue，视口高度自适应，免发版自动跟随主站升级）
├── ops/           # Windows 原生高可用运维套件（DPAPI 加密凭据与显式代理 + 开机静默自启 + 热重启 + 每日定时备份 + 非中文系统自动英文控制台）
├── docs/          # 项目分享宣讲指南、系统设计文档与需求变更活文档
└── vault/         # 标准 LLMWiki 知识库目录（启动自动初始化，已由 .gitignore 隔离）
    ├── SCHEMA.md
    ├── raw/       # Layer 1: 只读原始来源（files/ 存大原件，*.md 用 kind:ref 指针引用，支持版本替代归档）
    └── wiki/      # Layer 2: summaries / entities / concepts / comparisons / syntheses + index.md + error_book.md + log/
```

## 快速启动

### 首次环境准备（唯一配置真源：`backend/.env` + DPAPI 加密库）
1. **推荐（无明文残留）**：双击 `ops\manage.bat` 选 **`[1]`**，通过 Windows DPAPI（`backend/.secrets/secrets.dpapi`）加密托管模型密钥（`ARK_API_KEY`）、管理口令（`ADMIN_PASSWORD`）与显式出向代理账号密码（兼容系统环境变量模式，严禁将密钥写入代码或 `.env`）。
2. 复制 `backend/.env.example` 为 `backend/.env`，填写实际模型接口（严格填写完整协议路径，如 `/chat/completions`、`/embeddings`）、模型名称、端口（默认后端 `18801` / 前端 `15173`）与外发请求体护栏（`OUTBOUND_MAX_PAYLOAD_KB`）；`backend/.env` 已在 `.gitignore` 中排除。

### 一键启动 / 重启（推荐）
直接双击根目录的 [start.bat](./start.bat)（或在 PowerShell 执行 `.\start.ps1`）：
- 自动读取 `backend/.env` 中的 `APP_MODE`、`BIND_HOST`、`BACKEND_PORT`、`FRONTEND_PORT`、`PUBLIC_HOST`；
- 自动清理旧进程与残留日志窗口；
- 自动探测本机局域网 IPv4，并在终端直接打印可发给内网同事的访问地址；
- 如需一键停止，双击 [stop.bat](./stop.bat)（或执行 `.\stop.ps1`）。

### 彻底离线 / 无外网新 Windows 电脑（一键绿色免安装包）
如果目标 Windows 电脑**完全不能上网**且不希望安装 Python / Node.js，直接双击根目录的 [build_portable.bat](./build_portable.bat)（或在 PowerShell 执行 `powershell -NoProfile -ExecutionPolicy Bypass -File .\build_portable.ps1`）：
即可在 `release/` 生成内置免安装 Python 3.11.9、全部依赖、离线 OCR 模型与前端静态包的绿色整包 **`release/RegWiki-Portable.zip`**（约 215 MB）：
1. 把 `RegWiki-Portable.zip` 拷贝到新电脑解压到任意目录；
2. 用记事本按需修改 `backend\.env` 中的 `BACKEND_PORT` / `PUBLIC_HOST`（默认 `APP_MODE=prod`、`BIND_HOST=0.0.0.0`、`BACKEND_PORT=18801`）；
3. 双击 **`ops\manage.bat`**（自动弹 UAC 提权，在英文/非中文 Windows 上自动切换纯英文菜单防乱码），选 **`[1]`** 加密配置 `ARK_API_KEY`、`ADMIN_PASSWORD` 与可选显式代理（或配置系统级环境变量）；
4. **日常试跑**：双击 `start.bat` 启动，双击 `stop.bat` 停止；**作为多人长期服务器（推荐）**：在 `ops\manage.bat` 选 **`[2]`** 一键安装开机静默自启服务（无黑框防冻结 + 崩溃 5 秒自愈 + 自动放行防火墙），选 **`[3]`** 热重启加载新代码/新 `.env`，选 **`[5]`** 管理每日凌晨 02:00 自动定时备份。

### 内网共享 / 迁移到另一台电脑（推荐单端口 `prod` 模式）
当需要将系统迁移到另一台内网电脑（任意内网 IP 与端口）供其他同事访问时：
1. 复制项目目录（含 `vault/`），在新机器安装 Python 3.11+ 虚拟环境依赖（`pip install -r backend/requirements.txt`），并配置系统环境变量 `ARK_API_KEY`；
2. 如已有提前构建好的 `frontend/dist/`，新机器甚至无需安装 Node.js；否则在 `frontend/` 执行一次 `npm install` 与 `npm run build`；
3. 修改 `backend/.env`（无需改动任何代码或脚本）：
   ```ini
   APP_MODE=prod
   BIND_HOST=0.0.0.0
   BACKEND_PORT=18801         # 默认 18801，也可按需修改为任意空闲端口
   PUBLIC_HOST=               # 留空自动探测本机局域网 IP；多网卡环境可手动指定如 192.168.10.25
   ```
4. 在管理员 PowerShell 放行对应端口（仅需 1 条规则）：
   ```powershell
   New-NetFirewallRule -DisplayName "RegWiki Server" -Direction Inbound -Protocol TCP -LocalPort 18801 -Action Allow
   ```
5. 双击 `start.bat` 即可单进程、单端口同时提供前后端服务，内网同事直接访问 `http://<内网IP>:18801`。

### 手动分步启动（开发模式）
```powershell
# 1. 启动后端
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 0.0.0.0 --port 18801

# 2. 启动前端
cd frontend
npm run dev
```
