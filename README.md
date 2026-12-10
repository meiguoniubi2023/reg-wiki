# RegWiki — 企业法规标准 LLMWiki 知识库

严格遵循 **Karpathy 三层分离架构（`raw/` 只读原始层 + `wiki/` LLM 维护层 + `SCHEMA.md` 规范契约）** 与 **四步编译流水线（`init → ingest → compile → index` + `query/lint`）** 的企业法规知识库验证版。

## 核心项目文档（随代码持续同步维护）
- **用户操作手册（推荐首次使用必读 · 覆盖全部前后台与运维功能）**：[docs/USER_MANUAL.md](./docs/USER_MANUAL.md)
- **常见问题汇总（持续更新 · 配置原理与高频实操答疑）**：[docs/FAQ.md](./docs/FAQ.md)
- **项目分享与宣讲指南（推荐对外/跨部门讲解）**：[docs/PRESENTATION.md](./docs/PRESENTATION.md)
- **预研与落地培训总结（从 0 到 1 演进复盘 · 含 18 页 PPT 蓝图）**：[docs/TRAINING_TIMELINE_SUMMARY.md](./docs/TRAINING_TIMELINE_SUMMARY.md)
- **系统设计与架构说明**：[docs/DESIGN.md](./docs/DESIGN.md)
- **需求规格与功能变更日志**：[docs/REQUIREMENTS.md](./docs/REQUIREMENTS.md)
- **Vue 2 / 业务系统 Iframe 嵌入集成指南**：[integrations/vue2/README.md](./integrations/vue2/README.md)

## 目录结构

```text
reg-wiki-Antigravity/
├── backend/       # Python 3.11 + FastAPI 6 层后端（零数据库，内存常驻 BM25/图/向量 + Single-Flight + 柔和排队 + 本地离线 OCR + 4层限流熔断）
├── frontend/      # Vue 3 + Vite + TypeScript + Element Plus 员工智搜门户（含双语流式与 👍/👎 反馈）与合规治理后台
├── integrations/  # 外部业务系统 Iframe 嵌入式集成壳（Vue 2 纯 ES5 零依赖 RegWikiIframePage.vue，免发版自动跟随主站升级）
├── ops/           # Windows 原生高可用运维套件（开机静默自启 + 5 秒自愈 + 每日定时备份）
├── docs/          # 项目分享宣讲指南、系统设计文档与需求变更活文档
└── vault/         # 标准 LLMWiki 知识库目录（启动自动初始化，已由 .gitignore 隔离）
    ├── SCHEMA.md
    ├── raw/       # Layer 1: 只读原始来源（files/ 存大原件，*.md 用 kind:ref 指针引用，支持版本替代归档）
    └── wiki/      # Layer 2: summaries / entities / concepts / comparisons / syntheses + index.md + error_book.md + log/
```

## 快速启动

### 首次环境准备（唯一配置真源：`backend/.env`）
1. 在系统环境变量中配置模型 API Key（如 **`ARK_API_KEY`**，零明文存储，严禁写入代码或 `.env`）。
2. 复制 `backend/.env.example` 为 `backend/.env`，填写实际模型接口、模型名称及端口配置（`backend/.env` 已在 `.gitignore` 中排除，不会泄露进代码仓库）。

### 一键启动 / 重启（推荐）
直接双击根目录的 [start.bat](file:///d:/AI/reg-wiki-Antigravity/start.bat)（或在 PowerShell 执行 `.\start.ps1`）：
- 自动读取 `backend/.env` 中的 `APP_MODE`、`BIND_HOST`、`BACKEND_PORT`、`FRONTEND_PORT`、`PUBLIC_HOST`；
- 自动清理旧进程与残留日志窗口；
- 自动探测本机局域网 IPv4，并在终端直接打印可发给内网同事的访问地址；
- 如需一键停止，双击 [stop.bat](file:///d:/AI/reg-wiki-Antigravity/stop.bat)（或执行 `.\stop.ps1`）。

### 彻底离线 / 无外网新 Windows 电脑（一键绿色免安装包）
如果目标 Windows 电脑**完全不能上网**且不希望安装 Python / Node.js，直接双击根目录的 [build_portable.bat](file:///d:/AI/reg-wiki-Antigravity/build_portable.bat)（或在 PowerShell 执行 `powershell -NoProfile -ExecutionPolicy Bypass -File .\build_portable.ps1`）：
即可在 `release/` 生成内置免安装 Python 3.11.9、全部依赖、离线 OCR 模型与前端静态包的绿色整包 **`release/RegWiki-Portable.zip`**（约 215 MB）：
1. 把 `RegWiki-Portable.zip` 拷贝到新电脑解压到任意目录；
2. 用记事本按需修改 `backend\.env` 中的 `BACKEND_PORT` / `PUBLIC_HOST`（已默认预设 `APP_MODE=prod` 与 `BIND_HOST=0.0.0.0`）；
3. 如内网可连模型接口，配置系统级环境变量 `ARK_API_KEY`；如需多人高可用防误操作，可同时配置系统级环境变量 `ADMIN_PASSWORD`（前台智搜免登录，进管理后台与写接口需验证口令）；
4. **日常试跑**：双击 `start.bat` 启动，双击 `stop.bat` 停止；**作为多人长期服务器（推荐）**：直接双击 **`ops\manage.bat`**（自动弹出管理员 UAC 授权并临时绕过脚本执行策略，无需手动敲命令），按中文菜单一键安装开机静默自启服务（无黑框防冻结 + 崩溃 5 秒自愈 + 自动放行防火墙）与每日凌晨 02:00 自动定时备份。

### 内网共享 / 迁移到另一台电脑（推荐单端口 `prod` 模式）
当需要将系统迁移到另一台内网电脑（任意内网 IP 与端口）供其他同事访问时：
1. 复制项目目录（含 `vault/`），在新机器安装 Python 3.11+ 虚拟环境依赖（`pip install -r backend/requirements.txt`），并配置系统环境变量 `ARK_API_KEY`；
2. 如已有提前构建好的 `frontend/dist/`，新机器甚至无需安装 Node.js；否则在 `frontend/` 执行一次 `npm install` 与 `npm run build`；
3. 修改 `backend/.env`（无需改动任何代码或脚本）：
   ```ini
   APP_MODE=prod
   BIND_HOST=0.0.0.0
   BACKEND_PORT=8080          # 按需修改为任意空闲端口
   PUBLIC_HOST=               # 留空自动探测本机局域网 IP；多网卡环境可手动指定如 192.168.10.25
   ```
4. 在管理员 PowerShell 放行对应端口（仅需 1 条规则）：
   ```powershell
   New-NetFirewallRule -DisplayName "RegWiki Server" -Direction Inbound -Protocol TCP -LocalPort 8080 -Action Allow
   ```
5. 双击 `start.bat` 即可单进程、单端口同时提供前后端服务，内网同事直接访问 `http://<内网IP>:8080`。

### 手动分步启动（开发模式）
```powershell
# 1. 启动后端
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 0.0.0.0 --port 18801

# 2. 启动前端
cd frontend
npm run dev
```
