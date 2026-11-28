# RegWiki 企业法规知识库 — 系统设计文档

> **文档状态**：与当前仓库代码 100% 实时同步（v0.8.0 文档版本迭代自动识别与修订摘要 + Vue 2 独立集成 + 涉密防线与限流熔断版）
> **最后更新**：2026-11-28
> **配套需求活文档**：[REQUIREMENTS.md](./REQUIREMENTS.md)（每次功能改动均须同步更新）

---

## 1. 设计目标与核心思想

本项目面向企业内部法规知识管理（首期规模 ≤200 条法规及配套 Excel 合规台账、Word 解读报告、PDF/PPT 附件与内部案例），**严格遵循 Andrej Karpathy 的标准 LLMWiki 三层分离架构与四步编译流水线**：

* **把“理解”从查询时前移到摄入编译时**：用一次性低成本编译，将离散的多源原始资料持续沉淀为互相链接的 Markdown 复利知识资产，而非传统 RAG 每次提问临时拼碎片。
* **零重型数据库、文件即真相**：首期不引入 SQLite/ES/Milvus/Redis，整个知识库以纯文本 Markdown 存于 `vault/`，肉眼可读、可人工微调、随时可从 `raw/` 从零重建。
* **以内部法规库为主、严格防幻觉可溯源**：回答强制绑定 `[[Page Title]]` 引用，沿页面 `sources` 可穿透回溯至 `raw/` 源文本与原始上传文件；未收录字段或超纲问题严格诚实说明、绝不编造。

---

## 2. 系统总体架构与核心数据流

```mermaid
flowchart TB
    subgraph FE["前端后台管理界面 (Vue 3.4 + Vite 4.5 + TypeScript + Element Plus)"]
        V1["PipelineView.vue<br/>四步流水线：上传摄入 / 编译 / 建索引 / 删除"]
        V1B["RawLibraryView.vue<br/>Layer 1 原始资料库：原件核对 / 全文检索 / Raw→Wiki血缘"]
        V2["WikiBrowserView.vue<br/>标准5类目录树 / Wikilink跳转 / 在线编辑 / Lint / 删除"]
        V3["QueryView.vue<br/>口语问答验证 / 溯源面板 / 三路召回诊断"]
        V4["SettingsView.vue<br/>非敏感模型参数 / ARK_API_KEY 状态 / 连通测试"]
    end

    subgraph BE["后端引擎 (Python 3.11 + FastAPI)"]
        API["app/main.py (REST API + Raw 只读与安全删除保护)"]
        M1["init_repo.py (Step 1: init)"]
        M2["ingest.py (Step 2: 确定性多格式提取)"]
        M3["compiler.py (Step 3: 两阶段并发 LLM 编译)"]
        M4["indexer.py (Step 4: BM25 + 2跳图 + Doubao向量)"]
        M5["query.py (Step 5: 口语改写 + RRF + 预算裁剪 + 引用生成)"]
        M6["linter.py (结构6项校验 + 可选LLM语义巡检)"]
        LLM["llm.py (火山 Ark Responses API + Multimodal Embedding)"]
    end

    subgraph VAULT["标准 LLMWiki 三层文件库 (vault/)"]
        L3["Layer 3: SCHEMA.md (行为契约)"]
        L1["Layer 1: raw/ (只读事实基准)<br/>files/ 存原件 + *.md 存 kind:ref 规范文本"]
        L2["Layer 2: wiki/ (LLM 维护的知识层)<br/>summaries / entities / concepts / comparisons / syntheses<br/>+ index.md + error_book.md + log/YYYYMMDD.md"]
        IDX[".index/ (派生索引缓存)<br/>bm25.json + graph.json + vectors.npz"]
    end

    subgraph ARK["外部模型网关（URL 与模型 ID 由本地 backend/.env 唯一配置 · 密钥读自环境变量 ARK_API_KEY）"]
        A1["对话/编译模型 (LLM_MODEL)<br/>Responses API"]
        A2["语义向量模型 (EMBEDDING_MODEL)<br/>Multimodal Embeddings API"]
    end

    FE <-->|"HTTP JSON / Multipart"| API
    API --> M1 & M2 & M3 & M4 & M5 & M6
    M3 & M4 & M5 & M6 --> LLM
    LLM <--> ARK
    M1 & M2 --> L1 & L3
    M3 & M6 <--> L2 & L3
    M4 <--> L2 & IDX
    M5 <--> L2 & IDX & L1
```

---

## 3. 代码目录与企业级分层职责地图

```text
reg-wiki-Antigravity/
├── start.bat / start.ps1        # Windows 一键启动/重启（自动优先内置绿色 Python，支持 dev 双窗与 prod 单端口托管）
├── stop.bat  / stop.ps1         # Windows 一键停止服务（读取动态端口并关闭对应进程树与窗口）
├── build_portable.ps1           # Windows 完全离线绿色便携包一键打包脚本（产出 release/RegWiki-Portable.zip）
├── integrations/
│   └── vue2/                    # 面向外部 Vue 2 业务系统的零依赖独立集成单页（须与 SearchPortalView.vue 双端同步）
│       ├── RegWikiSearchPage.vue # 纯 Vue 2 Options API + 零 UI 库 + 原生 fetch SSE + 内置安全 Markdown/抽屉
│       └── README.md            # 接入指南与 HTTPS 业务系统 Nginx 透传（关流式缓冲）参考配置
├── ops/                         # Windows 多人高可用生产运维套件（纯原生 PowerShell，零第三方依赖）
│   ├── install_service.ps1      # 管理员一键注册开机静默自启服务 + 提升密钥变量 + 放行防火墙端口
│   ├── uninstall_service.ps1    # 管理员一键停止并卸载后台自启服务（可选 -RemoveFirewall）
│   ├── service_runner.ps1       # 无黑框守护进程（崩溃 5 秒自愈 + 日志 10MB 自动轮转）
│   ├── backup_vault.ps1         # vault/ 与非敏感配置一键压缩快照 + 按保留天数自动清理旧包
│   ├── install_backup_task.ps1  # 管理员一键注册每日 02:00 自动定时备份任务
│   └── uninstall_backup_task.ps1 # 管理员一键卸载每日自动备份定时任务（不删历史备份文件）
├── README.md                    # 项目总览与快速启动说明
├── docs/
│   ├── DESIGN.md                # 本文档：系统架构与详细设计说明
│   └── REQUIREMENTS.md          # 需求基线、验收状态矩阵与功能变更日志（活文档）
├── backend/                     # Python 3.11 + FastAPI（企业标准 6 层解耦架构）
│   ├── requirements.txt         # Python 依赖声明
│   ├── .env.example             # 非敏感运行时参数模板（严禁存密钥）
│   ├── app/
│   │   ├── main.py              # 应用装配入口（CORS / Lifespan / 异常处理 / 路由挂载 / prod 模式前端 dist 托管）
│   │   ├── core/                # [基础横切层]
│   │   │   ├── config.py        # 无硬编码默认模型：统一读取 backend/.env 与系统环境变量 ARK_API_KEY
│   │   │   ├── auth.py          # 管理员口令锁（读自系统环境变量 ADMIN_PASSWORD + HMAC-SHA256 无状态令牌）
│   │   │   ├── guard.py         # 4 层防刷限流与每日 Token 熔断守护（IP 滑窗 + 并发控制 + usage_daily.json）
│   │   │   ├── logging.py       # 统一结构化日志规范
│   │   │   └── exceptions.py    # 统一领域异常体系 (BadRequest/Forbidden/NotFound/ModelGateway)
│   │   ├── schemas/             # [契约 DTO 层]
│   │   │   └── api.py           # Pydantic 请求体与字段校验模型
│   │   ├── clients/             # [外部网关适配层]（便于后续扩展多模型厂商）
│   │   │   └── ark_client.py    # 火山 Ark Responses API 与 Multimodal Embedding 客户端
│   │   ├── repositories/        # [存储访问层]（隔离文件系统读写，便于未来扩展 DB/对象存储）
│   │   │   └── vault_repo.py    # Frontmatter、安全路径、index.md 重建、日日志、原始/Wiki列表
│   │   ├── services/            # [核心领域业务层]（纯业务逻辑，与 HTTP 解耦）
│   │   │   ├── init_service.py      # Step 1: init 脚手架服务
│   │   │   ├── ingest_service.py    # Step 2: 动态 Excel / 增强 Word(切片拼图+嵌套表) / PDF / PPT 确定性提取服务
│   │   │   ├── ocr_service.py       # 懒加载纯本地离线 RapidOCR 与多列表格坐标重建服务（零商业视觉模型依赖）
│   │   │   ├── version_service.py   # 文档版本生命周期：自动识别疑似旧版 + 替代归档 + 共用百科 sources 新换旧
│   │   │   ├── raw_service.py       # Layer 1 原始库目录、详情大纲、血缘反查、逐字搜索与安全删除
│   │   │   ├── compiler_service.py  # Step 3: 两阶段并发 LLMWiki 编译服务
│   │   │   ├── linter_service.py    # 6 项确定性结构校验 + 可选 LLM 语义巡检服务
│   │   │   ├── indexer_service.py   # Step 4: BM25 + 2跳图 + Doubao 向量与 RRF 融合服务
│   │   │   ├── drilldown_service.py # Layer 1 原始表条款归一化与跨 Sheet 1 跳联查服务
│   │   │   ├── query_service.py     # Step 5: 口语理解 + 双层检索 + 防幻觉溯源问答服务
│   │   │   └── wiki_service.py      # 系统状态、非敏感配置、文件写保护与 Wiki 页面安全删除
│   │   └── api/v1/              # [薄 HTTP 表现层]（按业务域拆分路由）
│   │       ├── router.py        # /api 路由汇总挂载
│   │       ├── system.py        # /status, /init, /config, /test-models
│   │       ├── raw.py           # /raw, /raw/detail, /raw/search, /ingest, /raw-download, DELETE /raw
│   │       ├── wiki.py          # /compile, /index, /graph, /lint, /wiki/pages, /wiki/logs, /file, DELETE /wiki/page
│   │       └── query.py         # /query
│   └── tests/
│       ├── test_pipeline.py     # 核心全链路 pytest 自动化测试套件
│       └── test_qa_regression.py # 安全越权/横幅Excel/BM25冷启动/自动索引/Art.12a&PFAS下钻永久回归门禁
├── frontend/                    # Vue 3.4 + Vite 4.5 + TypeScript + Element Plus（企业模块化分层）
│   ├── vite.config.ts           # 动态读取 BIND_HOST / FRONTEND_PORT / BACKEND_PROXY_TARGET 代理 /api
│   └── src/
│       ├── types/domain.ts      # 全局 TypeScript 领域契约类型
│       ├── api/                 # 按域拆分接口层 + Axios 统一错误拦截器
│       │   ├── http.ts / system.ts / raw.ts / wiki.ts / query.ts / index.ts
│       ├── composables/
│       │   └── useVaultStatus.ts # 全局响应式 Vault 状态共享 Composable
│       ├── utils/
│       │   ├── markdown.ts      # 原生 marked 扩展：Markdown 渲染 + [[Page Title]] 交互链接安全转换
│       │   └── labels.ts        # 面向终端用户的中文业务术语映射字典（分类/状态/置信度去技术化）
│       ├── App.vue              # 前后台双模式壳层（默认进入极简用户端门户，右上角一键切后台治理台）
│       └── views/
│           ├── SearchPortalView.vue # 前台默认首页：极简同页 AI 法规搜索（单搜索框原地出结果 + 按需滑出溯源抽屉）
│           ├── PipelineView.vue     # 后台四步流水线台（上传/预览/下载/编译/建索引/删除原件）
│           ├── RawLibraryView.vue   # Layer 1 原始资料库（筛选/Sheet章节导航/逐字检索/Raw→Wiki血缘反查）
│           ├── WikiBrowserView.vue  # Layer 2 标准五类目录树浏览/Wikilink跳转/在线编辑/Lint/删除页面
│           ├── QueryView.vue        # 后台检索调试台（研发诊断：BM25/向量/2跳图/RRF分数明细）
│           └── SettingsView.vue     # 模型参数配置/ARK_API_KEY 状态展示/一键连通性测试
└── vault/                       # 标准 LLMWiki 运行时知识库目录
```

---

## 4. 三层存储与契约规范 (`vault/`)

### 4.1 Layer 1：`vault/raw/`（只读事实基准层）
* 原始上传的二进制大文件保存在 `vault/raw/files/<slug>.<ext>`，不重复拷贝。
* 每次 `ingest` 生成同名规范化文本 `vault/raw/<slug>.md`，Frontmatter 强制包含 `kind: ref`、`external_path`、`sha256`、`file_type`、`ingested_at`、`compiled`。
* **只读保护**：`PUT /api/file` 严格拦截对 `raw/` 的任何修改（返回 `403`）；仅管理员可通过显式删除接口移除误上传的原始资料。

### 4.2 Layer 2：`vault/wiki/`（LLM 编译维护的知识层）
严格采用标准 LLMWiki 五类本体目录，业务个性收敛在 YAML Frontmatter 中：

| 目录 | `type` | 命名规范 | 法规场景职责 |
| :--- | :--- | :--- | :--- |
| `wiki/summaries/` | `summary` | 来源 slug `kebab-case` | 每份 `raw/` 原始资料对应 1 篇来源摘要，作为事实溯源锚点 |
| `wiki/entities/` | `entity` | 专有名词 | 具体法规、监管机构、内部部门、具体整改案例（`subtype` 区分） |
| `wiki/concepts/` | `concept` | 名词短语 | 抽象合规概念、法定义务、业务红线（`aliases` 存一线口语俗称） |
| `wiki/comparisons/` | `comparison` | 维度化对比名 | 新旧法规修订对比、多部关联法规适用边界对比 |
| `wiki/syntheses/` | `synthesis` | 专题综合名 | 跨多来源的业务实操指南与高阶问答沉淀 |

**标准 YAML Frontmatter 契约**：
```yaml
title: "页面标准标题"
type: entity                      # summary | entity | concept | comparison | synthesis
subtype: regulation               # 可选：regulation | case | org | obligation | guide
aliases: ["口语别名1", "简称2"]    # 口语检索 3x 加权
status: active                    # active | upcoming | revised | repealed
sources: ["raw/xxx.md"]           # 强绑定 Layer 1 来源列表
confidence: medium                # high(多来源交叉验证) | medium(单一来源) | low(待复核)
contested: false                  # 存在跨来源口径矛盾时标为 true
updated: "YYYY-MM-DD"
```

**控制文件**：
* `wiki/index.md`：按五类目录自动重建的全局主索引（每条含 `[[Title]]`、别名、状态、置信度、一句话摘要与路径）。
* `wiki/error_book.md`：结构检查与语义检查错误本。
* `wiki/log/YYYYMMDD.md`：按日追加的 `init / ingest / compile / index / lint / edit / delete` 演化审计日志。

### 4.3 Layer 3：`vault/SCHEMA.md`（行为契约层）
每次 `compile` 与 `lint` 前强制注入模型上下文，约定范围声明（Scope）、五类目录命名、Frontmatter 规范、链接纪律（精确 `[[Page Title]]` 且单页同目标 ≤2 次）与日志纪律。

---

## 5. 核心引擎实现机制

### 5.1 Step 2 `ingest`（确定性提取，零 LLM，可重复执行）
* **动态无固定字段 Excel（`.xlsx`）**：使用 `openpyxl` 遍历所有 Sheet，自动展开合并单元格，动态探测表头与有效列，机械渲染为带 `Row N` 行号的 Markdown 表格。**源系统新增、改名、删减任何字段均 100% 兼容、零报错**。
* **Word（`.docx`）**：按文档阅读顺序保留 Heading 层级、段落与 Markdown 表格。
* **PDF（`.pdf`）**：使用 `pymupdf` 逐页提取并插入 `## [Page N]` 锚点。
* **PPT（`.pptx`）**：使用 `python-pptx` 逐页提取标题、文本、表格与演讲者备注并插入 `## [Slide N]` 锚点。
* **去重**：按文件 SHA256 自动去重，重复上传直接返回已有记录。

### 5.2 Step 3 `compile`（两阶段高稳定编译器）
针对大型法规 Excel（如 30KB / 84 章节）采用**两阶段编译架构**，彻底消除巨型 JSON 截断与转义失败问题：
1. **Stage 1（轻量 JSON 规划）**：读取 `SCHEMA.md`、`wiki/index.md` 与 `raw/*.md`，仅输出约 500 Tokens 的 `compile_summary` 与 4~6 篇 `planned_pages` 元数据规划。
2. **Stage 2（并发纯 Markdown 写页）**：汇总「既有标题 + 本次规划标题」作为精确允许链接白名单，使用 `asyncio.Semaphore(4)` 并发调用 `llm_client.chat_text()` 直接输出每页**纯 Markdown 正文**（若有同名既有页面则自动注入旧正文执行增量融合）。
3. **Stage 3（确定性组装与闭环校验）**：程序合并 `sources` / `aliases`、自动按来源数量计算 `confidence`、写入目标文件、标记 `raw/*.md` 为 `compiled: true`、重建 `wiki/index.md`、执行结构校验更新 `wiki/error_book.md`、追加日日志。

### 5.3 Step 4 `index` 与 Step 5 `query`（建在 Wiki 之上的混合图检索）
* **三路索引（存 `.index/`）**：
  1. `bm25.json`：`jieba.cut_for_search` 中文分词 + `BM25Okapi`，对 `title` 和 `aliases` 做 **3 倍权重增强**以精准命中口语表达；
  2. `graph.json`：基于精确 `[[Page Title]]` 构建正向出链与反向入链邻接表，查询时从高分种子页沿双向边执行 **2 跳加权扩展**（1 跳权重 `0.6`，2 跳权重 `0.3`）；
  3. `vectors.npz`：调用 `doubao-embedding-vision-251215` 生成 2048 维 L2 归一化向量存单文件；未配置时自动降级为 BM25 + 2 跳图。
* **问答链路（Wiki 语义层 + Raw 明细层双层协同）**：
  1. `deepseek-v4-1-flash-261017` 通读 `wiki/index.md`，将口语问题改写为规范检索子句并直接路由候选页面标题；
  2. 将 BM25、向量、Index 路由（1.5x 权重）与 2 跳图扩展通过 **RRF（k=60）** 融合排序，默认过滤 `status: repealed` 废止页；
  3. **Layer 1 原始明细表精准下钻（`raw_drilldown.py`）**：沿命中 Wiki 页的 `sources` 溯源至对应 `raw/*.md`，自动归一化条款号（`第12条`/`第十二条` ⇄ `Art.12`，词边界精确防误匹配 `Art.120`）与 IT 编号（如 `PPWR-OBL-012`），跨全部 Sheet 提取完整匹配行并执行 1 跳跨表关联（如义务分号引用多条章节自动反查章节解读行），零硬编码字段；
  4. 按 `token_budget`（默认 12,000 Tokens）优先装入原始明细精准命中行 + 高分完整 Wiki 页面上下文；
  5. 严格要求基于内部证据作答、逐条完整列出命中的义务与解读、用 `[[Page Title]]` 标注引用，并在返回体中返回 `raw_drilldown` 命中表供前端核对展示。

### 5.4 安全删除与防误删机制
* `DELETE /api/raw`：删除 `raw/*.md` 及对应 `raw/files/` 二进制原件；开启 `cleanup_exclusive_wiki=true` 时，自动删除**仅由该文件独占生成**的 Wiki 页面，多来源共用页面仅摘除该来源引用而不误删；同步重建 `index.md` 与 `error_book.md`。
* `DELETE /api/wiki/page`：仅允许删除五类标准目录下的 `.md` 页面，严禁删除 `SCHEMA.md`、`wiki/index.md`、`wiki/error_book.md` 与 `wiki/log/*`（返回 `403`）。

---

## 6. 外部模型接入、网络部署配置与密钥安全规范

所有非敏感模型参数与内网网络参数全部收敛在本地私有 **`backend/.env`**（已被 `.gitignore` 忽略），Git 仓库中的 `config.py` 与 `.env.example` **严禁硬编码具体商业模型名或本机 IP**。

| 配置分组 | 核心配置项（`backend/.env`） | 说明与关键适配策略 |
| :--- | :--- | :--- |
| **问答 / 编译模型** | `LLM_BASE_URL`、`LLM_MODEL` | 原生对接 Responses API（`instructions` + `input`）；显式传入 `thinking: {"type": "disabled"}` 并设置充足 `max_output_tokens`，支持原生 SSE 流式输出（`chat_text_stream`）。 |
| **语义向量模型** | `EMBEDDING_BASE_URL`、`EMBEDDING_MODEL` | 可选配置：文本模式生成 L2 归一化向量并按内容哈希增量更新；留空时自动退化为 BM25 + 2 跳图混合检索。 |
| **多机内网部署** | `APP_MODE`（`dev` / `prod`）、`BIND_HOST`（默认 `0.0.0.0`）、`BACKEND_PORT`、`FRONTEND_PORT`、`PUBLIC_HOST` | `prod` 模式下由 FastAPI 直接托管 `frontend/dist` 静态产物与 SPA 路由（安全拦截目录越权，未知 `/api/*` 严格返回 404），内网部署仅需 1 个进程、1 个端口；`PUBLIC_HOST` 留空时 `start.ps1` 自动探测本机局域网 IPv4 并打印内网访问地址。 |

> [!CAUTION]
> **密钥零明文红线**：API Key 严禁硬编码在代码、前端表单或 `.env` 文件中。后端统一在运行时通过 `os.environ.get("ARK_API_KEY")`（可选独立覆盖 `LLM_API_KEY` / `EMBEDDING_API_KEY`）动态读取，API 与前端界面仅展示检测状态（如 `ENV: ARK_API_KEY`），永不回显或持久化密钥明文。

---

## 7. 后端 REST API 契约清单 (`app/main.py`)

| Method | Path | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/status` | 获取脱敏后的公开业务统计（原件/百科/关联数/索引同步度/引擎就绪态，不暴露模型名与服务器路径） |
| `POST` | `/api/init` | Step 1：幂等初始化 `vault/` 三层目录与 `SCHEMA.md` |
| `GET` / `POST` | `/api/config` | 运维配置页专属：读取/更新非敏感模型参数（URL / Model / Token Budget）并写入 `backend/.env` |
| `POST` | `/api/test-models` | 实测当前 `backend/.env` 所配置的对话模型与向量模型实时连通性 |
| `GET` | `/api/raw` | 列出 Layer 1 `raw/*.md` 来源清单、编译状态与衍生 Wiki 数量 (`derived_wiki_count`) |
| `GET` | `/api/raw/detail` | 读取指定 `raw/*.md` 规范正文、Sheet/页码章节大纲与 **Raw → Wiki 血缘列表** |
| `GET` | `/api/raw/search` | 跨全部 `raw/*.md` 的确定性逐字关键词兜底检索（返回命中片段与所在章节） |
| `POST` | `/api/ingest` | Step 2：批量上传并确定性提取 `.xlsx/.docx/.pdf/.pptx/.md/.txt` 到 `raw/` |
| `DELETE` | `/api/raw` | 删除原始资料及原件，参数 `cleanup_exclusive_wiki` 控制是否联动清理独占 Wiki |
| `POST` | `/api/compile` | Step 3：对指定 `raw_path` 执行两阶段并发编译，输出五类 Wiki 页面与校验计数 |
| `POST` | `/api/index` | Step 4：重建 BM25 + 2 跳图 + 可选 Doubao 向量索引 |
| `GET` | `/api/graph` | 获取 `.index/graph.json` 节点与双向链接边数据 |
| `POST` | `/api/query` | Step 5：口语化智能问答（同步版，含 10 分钟自动失效热点缓存），返回改写意图、引用页与三路召回诊断 |
| `POST` | `/api/query/stream` | Step 5：原生 SSE 流式智能问答（`status → meta → delta → done`），首字 2~3 秒实时打字机输出并提前下发溯源依据 |
| `POST` | `/api/lint` | 运行确定性 6 项结构校验及可选 LLM 语义巡检，更新 `wiki/error_book.md` |
| `GET` | `/api/wiki/pages` | 列出五类标准目录下全部 Wiki 页面元数据 |
| `GET` | `/api/wiki/logs` | 读取最近 14 天 `wiki/log/YYYYMMDD.md` 构建日志 |
| `GET` / `PUT` | `/api/file` | 读取任意 Vault 文本文件 / 在线保存 `SCHEMA.md` 或 `wiki/*.md`（严禁写 `raw/`） |
| `DELETE` | `/api/wiki/page` | 删除五类标准目录下的单篇 Wiki 页面（控制文件受 403 保护） |
| `GET` | `/api/raw-download` | 下载 `raw/files/` 下的原始上传文件 |

---

## 8. 运维启停与测试验证

* **一键启动 / 重启**：双击根目录 `start.bat` 或执行 `.\start.ps1`。自动读取 `backend/.env` 中的 `APP_MODE`、`BIND_HOST`、`BACKEND_PORT`、`FRONTEND_PORT`、`PUBLIC_HOST`：
  * `APP_MODE=dev`：拉起前后端双可见日志窗并自动注入 Vite 动态代理，同时打印本机与内网共享地址；
  * `APP_MODE=prod`（内网多机部署推荐）：自动检查/构建 `frontend/dist`，仅拉起 1 个单端口 `RegWiki Server` 窗口同时托管前端与 `/api`，内网只需放行 1 个 TCP 端口。
* **一键停止**：双击根目录 `stop.bat` 或执行 `.\stop.ps1`（动态读取 `.env` 端口，通过 `.run/*.pid` + 窗口标题匹配 + `taskkill /T /F` 彻底关闭旧进程树与窗口）。
* **后端自动化测试**：`cd backend; .\.venv\Scripts\python.exe -m pytest -v tests/`（覆盖动态 Excel、增强 Word 切片拼图 + 离线 RapidOCR、两阶段编译、Lint 错误本、2 跳图与 RRF 问答、`raw/` 只读与安全删除、配置唯一真源与 `prod` 单端口 SPA 托管）。
* **前端类型检查与生产构建**：`cd frontend; .\node_modules\.bin\tsc.cmd --noEmit; npm run build`（Node 16.20 + Vite 4.5 实测通过）。
