# RegWiki 企业法规知识库 — 系统设计文档

> **文档状态**：与当前仓库代码 100% 实时同步（v0.16.3 独立全屏后台换票 + 生产双轮 QA 加固 + DPAPI 加密凭据与跨时区 + 可配置多语言门户 + Vue 2 极简安全嵌入壳）  
> **最后更新**：2026-12-19  
> **配套文档**：[用户操作手册 (USER_MANUAL.md)](./USER_MANUAL.md) ｜ [需求规格与变更日志 (REQUIREMENTS.md)](./REQUIREMENTS.md) ｜ [项目分享与宣讲指南 (PRESENTATION.md)](./PRESENTATION.md) ｜ [Vue 2 独立集成指南](../integrations/vue2/README.md)

---

## 1. 设计目标与核心思想

本项目面向企业内部法规知识管理（首期规模 ≤200 份核心法规及配套 Excel 合规台账、Word 解读报告、长英文 PDF、PPT 附件与内部案例），**严格遵循 Andrej Karpathy 的标准 LLMWiki 三层分离架构与四步编译流水线**：

* **把“理解”从查询时前移到摄入编译时**：用一次性低成本两阶段编译，将离散的多源原始资料持续沉淀为互相链接的中文 Markdown 复利知识资产，而非传统 RAG 每次提问临时拼碎片。
* **零重型数据库、文件即真相**：不引入 SQLite/MySQL/ES/Milvus/Redis，整个知识库以纯文本 Markdown 与轻量派生索引存于 `vault/`，肉眼可读、可人工微调、可一键压缩备份、随时可从 `raw/` 从零重建。
* **以内部法规库为主、双层协同精准溯源**：Wiki 语义层负责口语路由与宏观综合，命中后自动下钻 Layer 1 `raw/` 原始表格行与 PDF 法条原文；回答强制绑定 `[[Page Title]]` 引用并支持穿透下载原件；未收录字段严格如实声明、绝不编造。
* **安全、可控与零门槛内网交付**：密钥严禁落盘、涉密红线强确认、前台免登与后台口令锁分离、4 层防刷限流与每日 Token 预算熔断；支持单端口 `prod` 托管与完全离线 Windows 绿色便携包交付。

---

## 2. 系统总体架构与核心数据流

```mermaid
flowchart TB
    subgraph FE["前端展示层 (frontend/ & integrations/vue2/)"]
        P0["SearchPortalView.vue\nVue 3 员工智搜首页 (免登 · 双语双策略 · 溯源抽屉 · 👍/👎反馈)"]
        P0V2["integrations/vue2/RegWikiIframePage.vue\nVue 2 / 低代码平台极简 Iframe 嵌入壳 (纯 ES5 · 自动透传 userCN)"]
        V1["PipelineView.vue\n四步高亮流水线 / 涉密红线 / 版本替代自动识别 / 白盒规划回滚"]
        V1B["RawLibraryView.vue\n原始资料库 / 章节导航 / 逐字检索 / 历史归档切换"]
        V2["WikiBrowserView.vue\n虚拟树五类百科 / Wikilink / 在线编辑 / Lint 体检"]
        V3["QueryView.vue & AuditView.vue\n问答测试沉淀专题页 / 使用审计与 👍/👎 纠错缺口看板"]
        V4["SettingsView.vue\n5 分栏控制台：模型 / 回答风格与双语策略 / 前台门户 / 容量熔断 / 审计"]
    end

    subgraph BE["FastAPI 后端引擎 (Python 3.11 · 6 层企业解耦架构)"]
        ENTRY["app/main.py\nCORS+PNA 放行 / Lifespan 预热 jieba 与内存索引 / prod 直出 dist"]
        CROSS["横切层 core/\nconfig.py (.env 单一真源) / auth.py (口令锁) / guard.py (4层限流+柔和FIFO排队)"]
        API["薄表现层 api/v1/\nsystem.py / raw.py / wiki.py / audit.py / query.py (SSE+反馈)"]
        SVC["领域服务层 services/\ninit / ingest+ocr / version / raw / compiler / writeback / linter / indexer(内存常驻) / drilldown / output_policy / query(Single-Flight+双语双模式) / audit / wiki"]
        REPO["存储与网关适配层\nvault_repo.py (CSafeLoader+meta_cache) / ark_client.py (共享长连接池)"]
    end

    subgraph VAULT["标准 LLMWiki 三层文件库 (vault/)"]
        L3["Layer 3: SCHEMA.md\n编译与质检行为契约"]
        L1["Layer 1: raw/ (只读事实基准)\nfiles/ 原件 + *.md (kind:ref / version_status: active|superseded)"]
        L2["Layer 2: wiki/ (LLM 维护的知识层)\nsummaries / entities / concepts / comparisons / syntheses + index.md + error_book.md + log/"]
        IDX[".index/ & .audit/ (派生索引、快照与审计)\nbm25 / graph / vectors / meta_cache / output_config_history / usage_daily / events-*.jsonl"]
    end

    subgraph EXT["外部模型与本地离线引擎"]
        A1["对话/编译模型 (LLM_MODEL)\nResponses API / Chat Completions (SSE)"]
        A2["语义向量模型 (EMBEDDING_MODEL)\n可选 · 增量向量化"]
        OCR["纯本地离线引擎\nPillow 切片拼接 + RapidOCR ONNX (零外网零视觉费用)"]
    end

    P0 & P0V2 & V1 & V1B & V2 & V3 & V4 <-->|"HTTP JSON / SSE / Multipart"| ENTRY
    ENTRY --> CROSS --> API --> SVC --> REPO
    SVC --> OCR
    REPO <-->|"OS ENV: ARK_API_KEY"| A1 & A2
    REPO <--> L1 & L2 & L3 & IDX
```

---

## 3. 代码目录与企业级分层职责地图

```text
reg-wiki-Antigravity/
├── start.bat / start.ps1        # Windows 一键启动/重启（自动优先内置绿色 Python，支持 dev 双窗与 prod 单端口托管）
├── stop.bat  / stop.ps1         # Windows 一键停止服务（读取动态端口并关闭对应进程树与窗口）
├── build_portable.bat / build_portable.ps1 # Windows 完全离线绿色便携包一键打包（双击即用，产出 release/RegWiki-Portable.zip）
├── ops/                         # Windows 多人高可用生产运维套件（纯原生 PowerShell，零第三方依赖）
│   ├── common.ps1               # 运维公共工具库（UTF-8 控制台初始化、.env 读写、DPAPI 状态检测）
│   ├── manage.bat / manage.ps1  # 双击自动 UAC 提权 + Bypass 的中/英自适应运维控制台（[1]-[5] 精简主入口）
│   ├── set_secrets.ps1          # DPAPI 零明文加密凭据库 + 显式出向代理配置 + 清理明文环境变量 + 0-Token 代理探活
│   ├── install_service.ps1      # 注册 SYSTEM 开机静默自启服务 + 放行防火墙端口
│   ├── uninstall_service.ps1    # 停止并卸载后台自启服务（可选 -RemoveFirewall）
│   ├── restart_service.bat / .ps1 # 一键热重启后台 uvicorn 加载新代码或 .env 配置
│   ├── service_runner.ps1       # 无黑框守护进程（崩溃 5 秒自愈 + 实时刷新敏感环境变量 + 日志 10MB 轮转）
│   ├── backup_vault.ps1         # vault/ 与非敏感配置一键压缩快照 + 按保留天数自动清理旧包
│   └── install_backup_task.ps1  # 注册每日 02:00 自动定时备份任务（由 manage.ps1 [5] 统一开关）
├── README.md                    # 项目总览与快速部署指南
├── docs/
│   ├── USER_MANUAL.md           # 全角色用户操作手册（员工智搜 / 管理员治理 / IT 运维）
│   ├── FAQ.md                   # 常见问题汇总（配置原理、模型成本与高频实操答疑）
│   ├── PRESENTATION.md          # 项目分享与宣讲指南（混合受众深度讲稿 + PPT 编排 + Demo 脚本 + Q&A）
│   ├── DESIGN.md                # 本文档：系统架构与详细设计说明
│   └── REQUIREMENTS.md          # 需求基线、验收状态矩阵与功能变更日志（活文档）
├── integrations/
│   └── vue2/
│       ├── RegWikiIframePage.vue # 极简零依赖 Vue 2 / 低代码平台纯 ES5 iframe 壳组件（纯 /?embed=1 + postMessage 内存传人，默认安全不自动降级）
│       └── README.md             # Vue 2 / 业务系统 Iframe 接入与 Nginx SSE 透传指南
├── backend/                     # Python 3.11 + FastAPI（企业标准 6 层解耦架构）
│   ├── requirements.txt         # Python 依赖声明
│   ├── .env.example             # 非敏感运行时参数模板（严禁存密钥与具体商业模型名）
│   ├── app/
│   │   ├── main.py              # 应用装配入口（全放开 CORS/PNA / Lifespan 预热 / 异常处理 / prod 前端 dist 托管）
│   │   ├── core/                # [基础横切层]
│   │   │   ├── config.py        # 无硬编码默认模型：统一读取 backend/.env 与 OS 环境变量 ARK_API_KEY
│   │   │   ├── auth.py          # 管理员口令锁（DPAPI/环境变量 ADMIN_PASSWORD、prod 未设自动锁写、24h HMAC 令牌、服务端单会话吊销与 60s 单次后台换票）
│   │   │   ├── guard.py         # 4 层防刷限流与每日 Token 熔断守护（IP 滑窗 + 并发控制 + usage_daily.json）
│   │   │   ├── logging.py       # 统一结构化日志规范
│   │   │   └── exceptions.py    # 统一领域异常体系 (BadRequest/Unauthorized/Forbidden/NotFound/RateLimit/ModelGateway)
│   │   ├── schemas/             # [契约 DTO 层]
│   │   │   └── api.py           # Pydantic 请求体与字段校验模型
│   │   ├── clients/             # [外部网关适配层]（便于后续扩展多模型厂商）
│   │   │   └── ark_client.py    # Responses API / Chat Completions 兼容客户端（支持 SSE 流式与多模态向量）
│   │   ├── repositories/        # [存储访问层]（隔离文件系统读写，便于未来扩展 DB/对象存储）
│   │   │   └── vault_repo.py    # 安全路径归一化、流式头部 Frontmatter、os.scandir + mtime 内存缓存 + .index/meta_cache.json 持久化冷启动加速、index/log 维护
│   │   ├── services/            # [核心领域业务层]（纯业务逻辑，与 HTTP 解耦）
│   │   │   ├── init_service.py      # Step 1: init 脚手架服务
│   │   │   ├── ingest_service.py    # Step 2: 动态 Excel / 增强 Word(切片拼图+嵌套表) / PDF / PPT 确定性提取服务
│   │   │   ├── ocr_service.py       # 懒加载纯本地离线 RapidOCR 与多列表格坐标重建服务（零商业视觉模型依赖）
│   │   │   ├── version_service.py   # 文档版本生命周期：自动识别疑似旧版 + 替代归档 + 共用百科 sources 新换旧
│   │   │   ├── raw_service.py       # Layer 1 原始库目录、详情大纲、血缘反查、Top 50 逐字搜索与安全删除
│   │   │   ├── compile_audit_service.py # 编译白盒审计与保护：全景大纲、Top35防建重、按主题定向抽文、事实锚点核验、Diff 与快照回滚
│   │   │   ├── compiler_service.py  # Step 3: 白盒两阶段规划与并发 LLMWiki 编译服务（含单页重试容错与修订变更记录模式）
│   │   │   ├── linter_service.py    # 7 项确定性结构校验（含断源检测）+ 可选 LLM 语义巡检服务
│   │   │   ├── indexer_service.py   # Step 4: BM25Plus + 2跳图 + 哈希增量向量与 RRF 融合服务
│   │   │   ├── drilldown_service.py # Layer 1 原始表条款归一化/跨 Sheet 1 跳联查 + PDF 法条按页摘录服务
│   │   │   ├── query_output_policy.py # 回答输出可控策略：中英不可覆写合规铁律、5套场景预设、双语策略元数据、0-Token 乱码拦截与快照回退
│   │   │   ├── query_service.py     # Step 5: 0-Token 乱码拦截 + 512/30m 缓存 + Single-Flight + 双语双模式(parallel/mirror_translate) SSE + 沙箱预览 + 死链自愈
│   │   │   ├── writeback_service.py # LLMWiki 可控知识回补：问答沉淀专题/对比页(溯源继承+锚点核验+快照)与 0 Token 别名回补
│   │   │   ├── audit_service.py     # 多人使用监控、搜索审计与 👍/👎 纠错看板服务（vault/.audit/ 按日 JSONL、聚合洞察、防公式注入 CSV 导出）
│   │   │   └── wiki_service.py      # 脱敏状态、非敏感配置热更新、文件写保护与 Wiki 页面安全删除
│   │   └── api/v1/              # [薄 HTTP 表现层]（按业务域拆分路由）
│   │       ├── router.py        # /api 路由汇总挂载
│   │       ├── system.py        # /status, /auth/*, /init, /config, /config/preview-query, /rollback-query-output, /reset-query-output, /test-models
│   │       ├── raw.py           # /raw, /raw/detail, /raw/search, /raw/detect-version, /ingest, /raw-download/ticket, /raw-download, DELETE /raw
│   │       ├── wiki.py          # /compile/plan, /compile, /compile/snapshots, /compile/rollback, /index, /graph, /lint, /wiki/pages, /wiki/logs, /wiki/writeback/*, /file, DELETE /wiki/page
│   │       ├── query.py         # /query, /query/stream (SSE + 4层限流/排队 + 审计埋点), /query/feedback (👍/👎 公开反馈)
│   │       └── audit.py         # /audit/summary, /audit/events, /audit/export (管理员鉴权)
│   └── tests/
│       ├── test_pipeline.py             # 核心全链路 pytest 自动化测试套件
│       ├── test_qa_regression.py        # 越权/横幅Excel/BM25Plus/OCR/CORS/版本替代/白盒编译/审计/回补/输出策略/200原件800百科压测永久回归门禁
│       ├── test_concurrency_perf.py     # 前台高并发内存索引热重载/Single-Flight/异步 FIFO 排队/连接池回归测试
│       ├── test_feedback_and_followup.py # 公开 👍/👎 反馈、纠错缺口看板与 CSV 导出回归测试
│       ├── test_bilingual_modes.py      # 双语双策略(parallel/mirror_translate)同步/流式/故障隔离/热切换/缓存隔离/回退专项测试
│       └── test_qa_20261219_fixes.py    # 生产发布双轮 QA R01-R13 与 R2 扩展边界永久回归守护套件
├── frontend/                    # Vue 3.4 + Vite 4.5 + TypeScript + Element Plus（Node 16 兼容）
│   ├── vite.config.ts           # 动态读取 BIND_HOST / FRONTEND_PORT / BACKEND_PROXY_TARGET 代理 /api
│   └── src/
│       ├── types/domain.ts      # 全局 TypeScript 领域契约类型
│       ├── api/                 # 按域拆分接口层 + Axios 统一拦截器（自动附带 X-Admin-Token 与 401 鉴权回调）
│       │   ├── http.ts / system.ts / raw.ts / wiki.ts / query.ts / index.ts
│       ├── composables/
│       │   └── useVaultStatus.ts # 全局响应式 Vault 状态共享 Composable
│       ├── utils/
│       │   ├── markdown.ts      # marked 原生扩展 + XSS 净化 + 中文裸 URL 修复 + [[Wikilink]] 交互与可选右侧序号徽章渲染
│       │   └── labels.ts        # 面向终端用户的中文业务术语映射字典（全面去技术化）
│       ├── components/
│       │   └── WritebackDialog.vue  # 问答沉淀专题/对比页白盒审阅与 Diff 弹窗
│       ├── App.vue              # 前后台双模式壳层（法务科技蓝前台免登 + 管理后台口令解锁弹窗）
│       └── views/
│           ├── SearchPortalView.vue # 前台默认首页：初始 820px 居中，出结果展开 1320px/1520px 双栏 + 双语双策略徽标 + 👍/👎 反馈 + 栈式溯源抽屉
│           ├── PipelineView.vue     # 后台四步高亮流水线（涉密红线 + 自动版本替代 + 白盒规划审计与历史回滚）
│           ├── RawLibraryView.vue   # Layer 1 原始资料库（独立滚动 + 筛选分页 + 历史归档切换 + 血缘反查）
│           ├── WikiBrowserView.vue  # Layer 2 虚拟树五类百科 + index.md 分页总览 + 在线编辑 + Lint
│           ├── QueryView.vue        # 后台检索调试台（BM25/向量/2跳图/RRF 诊断 + 沉淀专题百科）
│           ├── AuditView.vue        # 使用监控与审计看板（5 张 KPI / 热门榜 / 盲区榜 / 👍👎 纠错缺口看板 / CSV 导出）
│           └── SettingsView.vue     # 5 分栏控制台：模型接入 / 回答风格与双语策略热切换 / 前台门户配置 / 容量限流熔断 / 审计安全
└── vault/                       # 标准 LLMWiki 运行时知识库目录（已被 .gitignore 隔离）
```

---

## 4. 三层存储与契约规范 (`vault/`)

### 4.1 Layer 1：`vault/raw/`（只读事实基准层）
* 原始上传的二进制大文件保存在 `vault/raw/files/<slug>.<ext>`，不重复拷贝；Word 拼接留档图存于 `vault/raw/files/<slug>_stitched_*.png`（删除原件时联动清理）。
* 每次 `ingest` 生成同名规范化文本 `vault/raw/<slug>.md`，Frontmatter 包含 `kind: ref`、`external_path`、`sha256`、`file_type`、`ingested_at`、`compiled`，以及版本生命周期元数据（`version_status: active | superseded`、`version_no`、`supersedes`、`superseded_by`）。
* **只读与越权保护**：全链路使用 `resolve_vault_rel` 先路径归一化再白名单鉴权；`PUT /api/file` 严格拦截对 `raw/` 及 `.index/` 的任何写操作（返回 `403`）。

### 4.2 Layer 2：`vault/wiki/`（LLM 编译维护的知识层）
严格采用标准 LLMWiki 五类本体目录，业务个性收敛在 YAML Frontmatter 中：

| 目录 | `type` | 命名规范 | 法规场景职责 |
| :--- | :--- | :--- | :--- |
| `wiki/summaries/` | `summary` | 来源 slug `kebab-case` | 每份 `raw/` 原始资料对应 1 篇来源摘要，作为事实溯源锚点 |
| `wiki/entities/` | `entity` | 专有名词 | 具体法规、监管机构、内部部门、具体整改案例（`subtype` 区分） |
| `wiki/concepts/` | `concept` | 名词短语 | 抽象合规概念、法定义务、业务红线（`aliases` 存中英官方简称与一线口语俗称） |
| `wiki/comparisons/` | `comparison` | 维度化对比名 | 新旧法规修订对比、多部关联法规适用边界对比 |
| `wiki/syntheses/` | `synthesis` | 专题综合名 | 跨多来源的业务实操指南与高阶问答沉淀 |

**标准 YAML Frontmatter 契约**：
```yaml
title: "页面标准标题"
type: entity                      # summary | entity | concept | comparison | synthesis
subtype: regulation               # 可选：regulation | case | org | obligation | guide
aliases: ["口语别名1", "英文简称"] # 口语检索 3x 加权
status: active                    # active | upcoming | revised | repealed
sources: ["raw/xxx.md"]           # 强绑定 Layer 1 来源列表
confidence: medium                # high(多来源交叉验证) | medium(单一来源) | low(待复核)
contested: false                  # 存在跨来源口径矛盾时标为 true
updated: "YYYY-MM-DD"
```

**控制文件**：
* `wiki/index.md`：按五类目录自动重建的全局主索引（每条含 `[[Title]]`、别名、状态、置信度、一句话摘要与路径）。
* `wiki/error_book.md`：结构检查与语义检查错误本。
* `wiki/log/YYYYMMDD.md`：按日追加的 `init / ingest / compile / index / lint / edit / delete / supersede` 演化审计日志。

### 4.3 Layer 3：`vault/SCHEMA.md`（行为契约层）
每次 `compile` 与 `lint` 前强制注入模型上下文，约定范围声明（Scope）、五类目录命名、强制简体中文撰写（含英文官方法规 PDF 编译规范）、Frontmatter 契约、链接纪律（精确 `[[Page Title]]` 且单页同目标 ≤2 次）与防幻觉底线。

---

## 5. 核心引擎实现机制

### 5.1 Step 2 `ingest`（确定性提取 + 纯本地离线 OCR，零商业视觉费用）
* **动态无固定字段 Excel（`.xlsx`）**：使用 `openpyxl` 遍历所有 Sheet，自动展开合并单元格，智能跳过首行合并标题横幅，动态探测表头与有效列，机械渲染为带 `Row N` 行号的 Markdown 表格。**源系统新增、改名、删减任何字段均 100% 兼容、零报错**。
* **增强 Word（`.docx`）+ 纯本地离线 RapidOCR**：
  * 完整解析中文标题样式（`标题 1/2/3`）、页眉、文本框（`w:txbxContent`）及表格内嵌套子表（`cell.tables`）。
  * 自动过滤小装饰图标，基于 `Pillow` 将解读报告中相邻同宽（±5%）的里程碑切片图无缝纵向拼接为整图留档，再由懒加载的 **`ocr_service.py`（`rapidocr-onnxruntime`，纯 CPU 离线运行）** 按 X/Y 坐标聚行分列重建为标准 Markdown 表格（含多行单元格续行合并），普通文档 0 加载 0 开销。
* **PDF（`.pdf`）**：使用 `pymupdf` 逐页提取并插入 `## [Page N]` 锚点；针对超长英文官方法规 PDF，编译阶段自动通过 `_build_smart_compile_excerpt` 跳过冗长 `Whereas` 序言，全量保留 `CHAPTER`/`Article`/`ANNEX` 目录、核心正文与末尾生效/罚则条款。
* **PPT（`.pptx`）**：使用 `python-pptx` 逐页提取标题、文本、表格与演讲者备注并插入 `## [Slide N]` 锚点。
* **去重与容错**：按文件 SHA256 自动去重；同日同名采用安全防碰撞 slug；损坏文件提取失败时自动回滚孤儿原件。

### 5.2 Step 3 `compile`（白盒两阶段可审阅编译器 + 零成本事实审计与快照回滚）
针对大型法规台账与百页英文 PDF 采用**白盒两阶段编译 + 确定性护栏架构**，彻底消除黑盒截断、重复建页、覆盖吞字与无法撤销的风险：
1. **Stage 1（白盒规划预览 `POST /api/compile/plan`）**：
   * 提取文档全景结构大纲（全部 Sheet/表头/章节与字数）并用本地关键词相关度初筛 **Top 35 最相关既有百科**（彻底取代 `index.md[:8000]` 盲截断）；
   * 支持管理员选填「本次提取重点提示」；
   * 规划完成后执行**两项确定性护栏**：① 强制保底 1 篇 `summaries` 来源摘要页；② 对规划标题执行精确 → 归一化（去括号/空格差异）→ 别名三层匹配归并防建重，前端弹出《规划预览与微调》弹窗供管理员增删改页或改选合并目标（同时保留「一键直出」快捷模式）。
2. **Stage 2（定向抽文并发写页 + 单页容错重试）**：
   * 写盘前自动备份将被覆盖的老页面及 `raw/*.md` 至 **`vault/.snapshots/<compile_id>/`**（滚动保留 20 次，受 `read_vault_file` / `save_vault_file` 403 保护）；
   * 每篇页面不再盲吃同一份截断头部，而是由 `build_focused_excerpt` 按该页 `title + aliases + focus` 从全量原文中**定向抽取最相关 Sheet/章节**；既有正文传参截断上限扩至 `10,000` 字防吞内容；
   * 使用 `asyncio.Semaphore(4)` 并发写页，单页异常自动重试 1 次，持续失败仅隔离记入 `failed_pages` 不拖垮其余已成功页面。
3. **Stage 3（确定性事实审计、行级 Diff 与一键回滚）**：
   * 写盘后重建 `wiki/index.md`、刷新轻量索引、跑 7 项结构校验，并由 `compile_audit_service.py` 产出**零额外 LLM 成本的《编译质量与覆盖审计报告》**：① 原件板块/Sheet 覆盖率清单；② **事实锚点回验（Grounding Check）**自动比对生成正文中的法规文号、条款号（中英双向归一化）、年份与百分比是否在原件/既有来源中存在，未匹配项标黄提示人工核对；③ 增量更新正文缩水超 40% 自动标红预警；④ 使用 Python 标准库 `difflib` 生成红绿行级统一 Diff；
   * 管理员对结果不满意时可随时调用 `POST /api/compile/rollback` 一键原子还原旧页面、删除本次新建页并恢复索引与原件编译状态。

### 5.3 Step 4 `index` 与 Step 5 `query`（大库双层协同混合图检索 + 原生 SSE）
* **三路索引（存 `.index/`）**：
  1. `bm25.json`：`jieba.cut_for_search`（启动 Lifespan 预热词典消除 360ms 首查冷启动）+ **`BM25Plus`**（解决小样本冷启动负分零召回），对 `title` 和 `aliases` 做 **3 倍权重增强**；写操作自动同步轻量索引，消除幽灵页与漏检。
  2. `graph.json`：基于精确 `[[Page Title]]` 构建正向出链与反向入链邻接表，查询时从高分种子页沿双向边执行 **2 跳加权扩展**（1 跳 `0.6`，2 跳 `0.3`）。
  3. `vectors.npz`：调用所配置的 `EMBEDDING_MODEL` 按页面内容哈希**增量更新** L2 归一化向量（未改动页直接复用旧向量）；并在 `vectors_meta.json` 记录 `embedding_model`（切换不同向量模型后自动标为待同步、检索期安全跳过旧空间向量、重建索引自动全量重算且兼容历史旧索引）；未配置时自动降级为 BM25Plus + 2 跳图。
* **高性能问答链路（Wiki 语义层 + Raw 明细层双层协同）**：
  1. **30 分钟热点缓存（512 条）与 Single-Flight 同题合并**：基于归一化问题 + 索引修改指纹，命中直接 0 Token 秒级返回，免扣限流与每日预算；高并发同题未命中时自动合并仅调 1 次模型。
  2. **大库防 Token 爆炸与快速通道**：精确法规/义务编号（如 `PPWR-OBL-012`）直接跳过 LLM 改写进入快速通道；当 `wiki/index.md` 超过 10,000 字时，先用本地 BM25/向量初筛跨 5 类目录的 **Top 35 候选页** 再送 `LLM_MODEL` 路由，杜绝盲截断丢失 `entities/concepts/syntheses`。
  3. **RRF（k=60）融合排序**：融合 BM25Plus、向量、Index 路由（1.5x）与 2 跳图扩展，默认过滤 `status: repealed` 废止页。
  4. **Layer 1 精准下钻（`drilldown_service.py`）**：沿命中 Wiki 页 `sources`（仅现行非 `superseded` 原件）溯源至 `raw/*.md`：
     * **Excel 明细跨表联查**：双向归一化中英文条款号（`第十二条`/`第12条` ⇄ `Art.12`/`Art.12a`，精确词边界防误中 `Art.120`）及中英双语关键词（`PFAS`/`DPP` + `jieba`），跨全部 Sheet 提取匹配行并执行 **1 跳跨表关联**（超过 25 行透明提示截断）。
     * **PDF 法条按页下钻**：从纯文本 PDF 精准提取跨页 `Article N` / `第N条` 原文段落及 `[Page N]` 页码。
  5. **防幻觉上下文拼装与原生 SSE 流式输出**：剥离内部 YAML Frontmatter（仅在废止/未生效/口径冲突时注入自然中文警示），按 `token_budget` 优先装入下钻明细 + 完整百科；通过 `POST /api/query/stream` 以 `status → meta → delta → done` 推送（~2 秒先下发依据胶囊，首字 2~3 秒流式打字机呈现），生成后自动归并修复模型改写过的 `[[Wikilink]]` 并剥离死链。
  6. **双语搜索双策略热切换引擎（`QUERY_BILINGUAL_MODE`，支持 `parallel` / `mirror_translate` 免重启切换）**：
     * **策略 A — `parallel`（独立同源英文生成，默认）**：共享同一批内部法规资料与原件下钻证据，中文路（`build_answer_system_prompt`）与英文路（`build_answer_system_prompt_en`）并发调用流式作答，中英同时出首字、英文原生专业；两路引用统一归并修复至 `cited_pages`，缓存键按 `bilingual_mode` 维度隔离且单路异常不污染热点缓存；
     * **策略 B — `mirror_translate`（中文 1:1 镜像块级流水线翻译）**：通过 `_MarkdownBlockSplitter`（标题绑定正文、整表与围栏代码块保护）与 `_TranslationCitationRegistry`（单调 `[[CITE_N]]` 锁号 + 增量 `meta(phase="streaming_bilingual")`）配合 `asyncio.Semaphore(2)` 并发预译与有序发射器，实现标题与表格行列 100% 1:1 对齐且英文侧省约 60% 输入 Token；
     * 两种模式均由前端英文栏统一渲染纯英文 **`③ Ref.3`**（悬停展示完整原始标题且三方高亮联动）并展示轻量模式徽标（`同源直出` / `1:1 镜像`）；管理员在后台切换后原地写回 `.env`、自动清缓存并纳入 10 版输出配置快照回退闭环。

### 5.4 安全删除与防误删机制
* `DELETE /api/raw`：删除 `raw/*.md`、对应 `raw/files/` 二进制原件与 Word 拼接留档图；开启 `cleanup_exclusive_wiki=true` 时，自动删除**仅由该文件独占生成**的 Wiki 页面，多来源共用页面仅摘除该来源引用并自动重算 `confidence`；同步重建 `index.md`、轻量索引与 `error_book.md`（Lint 新增 `missing_raw_source` 断源校验）。
* `DELETE /api/wiki/page`：仅允许删除五类标准目录下的 `.md` 页面，严禁删除 `SCHEMA.md`、`wiki/index.md`、`wiki/error_book.md` 与 `wiki/log/*`（返回 `403`）。

### 5.5 文档版本生命周期机制 (`version_service.py`)
面向合规团队随法规进展持续修订 Excel 台账与 Word 解读报告的常态场景：
1. **上传前零字节涉密闸门 + 零 LLM 自动识别旧版（`POST /api/raw/detect-version`）**：前端严格要求勾选涉密脱敏确认后才触发版本探测（选文件、换文件、取消均保持 0 字节外传）；后端按非字母数字边界（兼容 `_v1`/`_v2`、`-v2`、括号版号与日期季度）归一化主干名、Excel Sheet 结构指纹、同格式法规编号与标题相似度自动推荐疑似历史旧版（仅 Sheet 同名但法规主体不同时绝不误匹配）。
2. **上传替代原子归档与重编窗口防旧数泄漏（`POST /api/ingest` 携带 `replace_map`）**：
   * 旧 `raw/*.md` 标记 `version_status: superseded` 与 `superseded_by: <新路径>`，保留审计留档，默认从检索、下钻、默认列表与 `MAX_RAW_DOCS` 现行配额中排除；
   * 仅由旧原件独占的旧摘要标为 `status: repealed`；
   * 多来源共用 Wiki 页面自动把 `sources` 中的旧路径原子替换为新路径，**同步打标 `stale_source_updated: true` 并立即清空问答热点缓存**；
   * **重编窗口期“路由桥接、正文旁路 + 后台显式待重编标识”防泄漏（v0.12.1）**：在管理员尚未重编该共用百科的空窗期内，该页仍保留为口语检索路由桥接（不掉召回），但 `query_service.py` **严格跳过其过时百科正文**，直接向大模型注入最新现行版 `raw/*.md` 原文片段并强约束以新版为准；同时 `WikiBrowserView.vue` 在目录树、总览卡片与详情页顶部均将该页标为橙色「待重编（原件已更新）」并展示正文上方提示横幅；待重编完成后自动清除 `stale_source_updated` 并刷新索引与缓存。
3. **修订模式编译**：`compiler_service.py` 检测到原件含 `supersedes` 后，自动注入修订指令——用新版数据覆盖过期结论并在正文末尾追加 `## 版本修订记录`，重编完成即清除旧版待重编标记并清空问答缓存。

### 5.6 4 层防刷熔断、口令锁与跨域放行机制
* **无数据库 4 层成本防线（`core/guard.py`）**：
  1. 提问字数上限（`MAX_QUESTION_CHARS=500`）；
  2. 按客户端 IP（兼容 `X-Forwarded-For` / `X-Real-IP`）的分钟/小时内存滑动窗限流（`12/min`、`100/hr`，热点缓存免扣额）；
  3. 全局并发槽位与柔和 FIFO 排队保护（默认 `MAX_CONCURRENT_LLM_QUERIES=12`）；
  4. 持久化每日账本 `vault/.index/usage_daily.json`（`.tmp` 原子替换 + 跨天懒重置），超 `DAILY_LLM_CALL_LIMIT=800` 或 `DAILY_TOKEN_BUDGET=2000000` 自动触发 HTTP `429` 熔断（已缓存问题与原文浏览不受影响）。
  * 上述限额与上传限额（`MAX_RAW_DOCS=200` / `MAX_UPLOAD_BATCH=20` / `MAX_UPLOAD_FILE_MB=50`）共 9 项均支持 `POST /api/config` **内存热生效 + 原地原子键更新写回 `backend/.env`**（仅改写变更键，完整保留 `FRONTEND_DIST_DIR`、`VAULT_DIR` 等部署参数与注释，防重启丢配置）。
* **管理后台轻量口令锁与单会话吊销（`core/auth.py`）**：严格从 DPAPI 加密库或操作系统环境变量 `ADMIN_PASSWORD` 读取口令（`APP_MODE=prod` 未配置口令时自动拒绝全部管理写入，fail-closed 保护生产安全；`dev` 模式未配置则默认开放），签发 24 小时 HMAC-SHA256 `X-Admin-Token` 保护全部写操作、`/api/config` 与 `/api/audit/*`，同时保持员工前台搜索、原文预览与下载免登录；`POST /api/auth/logout` 服务端即时吊销当前令牌而不影响其他在线管理员会话；嵌入态进后台支持 60 秒单次有效换票码（`handoff`）在新标签页独立全屏打开并清空 URL。
* **多人使用监控、搜索审计与 👍/👎 纠错看板（`audit_service.py`）**：
  * **零数据库按日轮转存储**：线程安全追加写入 `vault/.audit/events-YYYY-MM-DD.jsonl`（随 `ops/backup_vault.ps1` 自动备份），写盘失败兜底吞咽绝不阻断搜索；按 `AUDIT_RETENTION_DAYS=90`（可在线热改，0=永久）自动清理过期旧日志。
  * **全链路低噪音埋点与实名下载票据**：记录用户搜索（`client_ip`/`remote_ip`、`source`、`user_label`、完整提问、双语/缓存标识、命中状态、命中百科标题、原件下钻数、耗时、预估 Token、前 120 字摘要）、公开回答反馈（`POST /api/query/feedback`，👍 有帮助 / 👎 需纠错及原因说明）、原件下载（前端通过 `POST /api/raw-download/ticket` 换取 60 秒单次下载票据绑定 `source` 与 `user_label`，票据接口失败时严控阻断并报错，绝不静默降级匿名下载）与后台登录/关键写操作（`admin_action`，严禁落盘口令与密钥明文）。
  * **严格隔离与运营看板**：`read_vault_file` 对 `.audit/` 与 `.index/` 返回 `403`；管理后台「使用监控与审计（`AuditView.vue`）」通过 `/api/audit/summary`、`/api/audit/events` 与 `/api/audit/export`（UTF-8 BOM + 防 Excel 公式注入）展示核心指标、热门搜索 Top 10、知识库未命中盲区 Top 10、用户纠错与回答质量缺口看板、活跃 IP 榜及多维明细筛选。
* **Vue 2 / 业务系统 Iframe 极简嵌入与跨域放行**：`integrations/vue2/` 统一采用极简零依赖纯 ES5 壳组件 **`RegWikiIframePage.vue`** + 主站 `/?embed=1` 纯内存 `postMessage` 嵌入模式（自动读取业务系统 `getUserInfoSync().userCN` 并通过内存消息同步，URL 零敏感参数；混合内容默认 `autoDowngradeToHttp=false` 安全基线，区分首包 `regwiki:html-loaded` 与 Vue 挂载防误降级，禁降级或非标准端口时展示明确引导条，过渡期可按需显式开启自动降级）；`main.py` 启用无凭证 `allow_origins=["*"]`、`expose_headers=["Content-Disposition"]` 与 Starlette 原生 `allow_private_network=True`。

### 5.7 企业级 LLMWiki 可控知识回补闭环 (`writeback_service.py`, v0.12.0)
在企业法规严合规场景下，绝不做“无审核自动写回”，而是通过 **人机协同 + 4 道确定性护栏** 补齐标准 LLMWiki 的复利飞轮：
1. **通道 A（问答沉淀专题/对比页：`POST /api/wiki/writeback/draft` → `/commit`）**：管理员在后台「问答效果测试（`QueryView.vue`）」或从「使用监控与审计（`AuditView.vue`）」热门榜跳转后，一键起草 `wiki/syntheses/` 或 `wiki/comparisons/` 专题页；后端强制向上继承现行 `raw/*.md` 真实来源（无源拒答直接返回 `400` 禁止回补）、推荐相似既有专题支持增量合并与红绿 Diff、复用 `compile_audit_service` 做零成本事实锚点核验；确认入库前自动备份 `vault/.snapshots/` 回滚快照，写盘标记 `origin: query_writeback` 并同步刷新 `index.md`、BM25/2跳图、可选单页增量向量与缓存清空。
2. **通道 B（零成本口语别名回补：`POST /api/wiki/writeback/alias`）**：管理员在 `AuditView` 热门搜索/未命中盲区榜一键将员工常用俗称/缩写追加至既有百科 `aliases`（0 Token、绝不改正文、零幻觉风险、BM25 即刻享受 3× 权重加成）。
3. **通道 C（盲区闭环与过期回补巡检）**：`AuditView` 盲区榜支持一键跳「资料导入与生成」补录缺失法规；`linter_service.py` 新增 `stale_writeback_source` 巡检项，当回补页依赖的底层 `raw/` 发生新版替代（`superseded`）或修订时自动标黄/标红提醒管理员复核。

---

## 6. 外部模型接入、网络部署配置与密钥安全规范

所有非敏感模型参数、网络部署参数与 9 项防刷限额全部收敛在本地私有 **`backend/.env`**（已被 `.gitignore` 忽略），Git 仓库中的 `config.py` 与 `.env.example` **严禁硬编码具体商业模型名、供应商地址或本机 IP**。

| 配置分组 | 核心配置项（`backend/.env`） | 说明与关键适配策略 |
| :--- | :--- | :--- |
| **问答 / 编译模型** | `LLM_BASE_URL`、`LLM_MODEL`、`TOKEN_BUDGET`、`OUTBOUND_MAX_PAYLOAD_KB` | 严格按配置的完整协议地址调用（如 `/api/v3/responses` 或 `/chat/completions`，不做隐式路径猜测）；兼容智谱等 OpenAI 网关（`bigmodel.cn` 自动钳制 `temperature` 在 `[0.01, 0.99]`）；显式控制 `thinking: {"type": "disabled"}`、对话请求体默认 `850 KB` 裁剪护栏（可按内网代理权限调低），支持原生 SSE 流式输出（`chat_text_stream`）。 |
| **语义向量模型** | `EMBEDDING_BASE_URL`、`EMBEDDING_MODEL` | 可选配置（严格填写完整接口路径，如 `/embeddings/multimodal` 或 `/embeddings`）：按内容哈希增量更新 L2 归一化向量；遇 HTTP 400 超长输入自动裁剪重试（`2400 → 900`）；留空时自动退化为 BM25Plus + 2 跳图混合检索。 |
| **多机内网部署与跨时区** | `APP_MODE`（`dev`/`prod`）、`BIND_HOST`（默认 `0.0.0.0`）、`BACKEND_PORT`（默认 `18801`）、`FRONTEND_PORT`（默认 `15173`）、`PUBLIC_HOST` | `prod` 模式下 FastAPI 直接托管 `frontend/dist` 与 SPA 路由（防目录越权，未知 `/api/*` 严格返回 404）；后端所有审计/更新/反馈时间戳统一按 **UTC ISO-8601 (`Z`)** 存储，前端按访问者浏览器本地时区渲染（`frontend/src/utils/time.ts`）。 |
| **回答输出与双语策略** | `QUERY_STYLE_PRESET`（3 档：`balanced`/`conclusion_first`/`strict_table`，旧值自动兼容回退）、`QUERY_CITATION_DISPLAY`（`full`/`compact`）、`QUERY_BILINGUAL_MODE`（`parallel`/`mirror_translate`）、`QUERY_TEMPERATURE`、`QUERY_MAX_OUTPUT_TOKENS`、`QUERY_NONSENSE_GUARD_ENABLED`、`QUERY_MIN_VECTOR_SIM`、`QUERY_REFUSAL_MESSAGE`、`QUERY_CUSTOM_RULES` | 支持管理后台「回答风格与防乱答」免重启热切换、原地写回 `.env`、自动清缓存及 10 版快照一键回退。 |
| **容量与防刷熔断** | `MAX_RAW_DOCS`、`MAX_UPLOAD_BATCH`、`MAX_UPLOAD_FILE_MB`、`MAX_QUESTION_CHARS`、`RATE_LIMIT_QUERY_PER_MIN`、`RATE_LIMIT_QUERY_PER_HOUR`、`MAX_CONCURRENT_LLM_QUERIES`、`DAILY_LLM_CALL_LIMIT`、`DAILY_TOKEN_BUDGET` | 任一项设为 `0` 表示不限制；均支持管理后台「系统与模型配置」免重启热修改并持久化写回 `.env`。 |

> [!CAUTION]
> **密钥零明文红线**：`ARK_API_KEY`（可选独立覆盖 `LLM_API_KEY` / `EMBEDDING_API_KEY`）、`ADMIN_PASSWORD` 与显式出向代理凭据严禁硬编码在代码、前端表单、`.env` 文件或便携包中。推荐通过 **`ops\manage.bat` 选 `[1]` 写入 Windows DPAPI 加密库（`backend/.secrets/secrets.dpapi`，仅 `SYSTEM` + `Administrators` 可读）**，兼容宿主机环境变量注入；API 与前端界面仅展示检测状态，永不回显或落盘明文。

---

## 7. 后端 REST API 契约清单 (`backend/app/api/v1/`)

| Method | Path | 鉴权要求 | 说明 |
| :--- | :--- | :---: | :--- |
| `GET` | `/api/status` | 公开 | 脱敏业务统计（原件/百科/关联数/索引同步度/引擎就绪态，不暴露模型名与本地路径） |
| `GET` | `/api/changelog` | 公开 | 前台知识库收录范围说明、可见更新动态（含批量合并）与现行资料清单（供右上角悬停浮层） |
| `GET` | `/api/changelog/admin` | 管理员 | 后台读取完整更新日志（含已隐藏条目）与收录范围说明 |
| `PUT` | `/api/changelog/scope` | 管理员 | 更新前台知识库收录范围说明（持久化至 `vault/.index/kb_changelog.json`） |
| `POST` | `/api/changelog/entries` | 管理员 | 手动发布前台更新公告 / 里程碑日志（支持置顶） |
| `PUT` | `/api/changelog/entries/{entry_id}` | 管理员 | 编辑、置顶或隐藏/恢复任意更新日志条目（含自动记录与人工公告） |
| `DELETE` | `/api/changelog/entries/{entry_id}` | 管理员 | 删除指定更新日志展示记录（不影响底层 `raw/` 原始资料） |
| `GET` | `/api/auth/status` | 公开 | 查询是否启用管理口令锁、生产模式未设口令锁写状态（`password_unconfigured`）及当前 `X-Admin-Token` 是否有效 |
| `POST` | `/api/auth/login` | 公开 | 校验 `ADMIN_PASSWORD` 并签发 24h HMAC-SHA256 令牌 |
| `POST` | `/api/auth/logout` | 公开 | 服务端即时吊销当前调用方 `X-Admin-Token`（不影响其他在线管理员会话）并配合前端清理本地令牌 |
| `POST` | `/api/auth/handoff/exchange` | 管理员 | 嵌入态口令验证后签发 60 秒单次有效独立全屏后台换票码（服务端绑定令牌与操作人，URL 零用户信息） |
| `POST` | `/api/auth/handoff/status` | 公开 | 新标签页消费 60 秒单次换票码换回后台登录态与操作人标识，随后自动清空地址栏查询参数 |
| `POST` | `/api/init` | 管理员 | Step 1：幂等初始化 `vault/` 三层目录与 `SCHEMA.md` |
| `GET` | `/api/config` | 管理员 | 读取非敏感模型参数、9 项限额及今日实时用量快照（`daily_usage`） |
| `POST` | `/api/config` | 管理员 | 免重启热更新非敏感模型参数、9 项限额与回答输出控制（原地原子更新 `backend/.env` 并自动备份上一版输出配置快照） |
| `POST` | `/api/config/preview-query` | 管理员 | 沙箱试问预览：使用未保存草稿回答风格/参数/门禁试跑问答（不改线上配置与缓存） |
| `POST` | `/api/config/rollback-query-output` | 管理员 | 一键回退回答输出控制配置至上一版或指定历史快照并清空问答缓存 |
| `POST` | `/api/config/reset-query-output` | 管理员 | 一键恢复回答输出控制配置为系统出厂默认基线（恢复前自动留档快照） |
| `PUT` | `/api/config/recommended-queries` | 管理员 | 配置首页推荐搜索场景卡片（0~8 条，持久化至 `vault/.index/portal_config.json`，通过 `/api/status` 下发前台） |
| `PUT` | `/api/config/welcome-notice` | 管理员 | 配置前台进入友好提示弹框（开关、标题/正文/免责/按钮文案、频率 `daily`/`always`） |
| `PUT` | `/api/config/portal-texts` | 管理员 | 配置前台 33 项多语言/多地区门户展示文案（内置中文/英文/双语预设，持久化至 `portal_config.json`） |
| `POST` | `/api/test-models` | 管理员 | 实测当前配置的对话模型与向量模型连通性 |
| `GET` | `/api/raw` | 公开 | 列出 Layer 1 原始资料目录、编译状态与衍生百科数（`include_superseded` 控制是否含历史归档） |
| `GET` | `/api/raw/detail` | 公开 | 读取指定 `raw/*.md` 规范正文、Sheet/页码大纲与 **Raw → Wiki 血缘列表** |
| `GET` | `/api/raw/search` | 公开 | 跨全部 `raw/*.md` 的确定性逐字关键词兜底检索（Top 50 截断 + 总命中份数） |
| `POST` | `/api/raw/detect-version` | 管理员 | 上传前零 LLM 自动探测同格式疑似历史旧版（主干名/Sheet 指纹/法规编号） |
| `POST` | `/api/ingest` | 管理员 | Step 2：批量上传并确定性提取原件（校验容量/批次/单文件上限，支持 `replace_map` 替代旧版） |
| `DELETE` | `/api/raw` | 管理员 | 删除原始资料、原件及 Word 拼接图，`cleanup_exclusive_wiki` 控制联动清理独占 Wiki |
| `POST` | `/api/raw-download/ticket` | 公开 | 签发 60 秒单次有效原件下载票据，服务端绑定当前请求 `X-RegWiki-Source` 与 `X-RegWiki-User` 审计上下文 |
| `GET` | `/api/raw-download` | 公开 | 安全下载 `raw/files/` 下的原始上传文件（优先消费单次 `ticket` 保留嵌入实名审计，暴露 `Content-Disposition`） |
| `POST` | `/api/compile/plan` | 管理员 | Step 3a：白盒编译规划预览（全景大纲 + Top 35 防建重归并 + 强制保底摘要 + 可选重点提示） |
| `POST` | `/api/compile` | 管理员 | Step 3b：执行编译（支持传入微调规划或一键直出），自动快照留档并返回质量审计报告与行级 Diff |
| `GET` | `/api/compile/snapshots` | 管理员 | 列出最近 20 次可回滚编译快照清单（时间、源文档、改动页数与回滚状态） |
| `POST` | `/api/compile/rollback` | 管理员 | 按快照 ID 一键原子回滚指定编译（还原旧页、删新建页、恢复原件状态与检索索引） |
| `POST` | `/api/index` | 管理员 | Step 4：重建 BM25Plus + 2 跳图 + 可选内容哈希增量向量索引 |
| `GET` | `/api/graph` | 公开 | 获取 `.index/graph.json` 节点与双向链接边数据 |
| `POST` | `/api/lint` | 管理员 | 运行 7 项确定性结构校验及可选 LLM 语义巡检，更新 `wiki/error_book.md` |
| `GET` | `/api/wiki/pages` | 公开 | 列出五类标准目录下全部 Wiki 页面元数据（基于 `os.scandir` + 内存/持久化 `.index/meta_cache.json` 冷启动加速，不读正文） |
| `GET` | `/api/wiki/logs` | 公开 | 读取最近 14 天 `wiki/log/YYYYMMDD.md` 演化审计日志 |
| `POST` | `/api/wiki/writeback/draft` | 管理员 | 通道 A 起草：从已验证问答起草专题/对比页（强制继承 `raw/*.md` 来源 + 相似防建重 + 事实锚点核验） |
| `POST` | `/api/wiki/writeback/commit` | 管理员 | 通道 A 入库：自动快照留档至 `.snapshots/`、写入 `origin: query_writeback` 专题页并刷新索引/向量/缓存 |
| `POST` | `/api/wiki/writeback/alias` | 管理员 | 通道 B 零成本口语别名回补（0 Token、不改正文、即刻享受 BM25 3× 权重加成） |
| `GET` | `/api/audit/summary` | 管理员 | 多人使用监控与搜索审计聚合统计（核心指标、热门搜索、未命中盲区、活跃 IP、纠错看板与每日趋势，支持 `tz_offset` 对齐访问者本地日期） |
| `GET` | `/api/audit/events` | 管理员 | 分页与多维筛选查询 `vault/.audit/events-YYYY-MM-DD.jsonl` 审计明细（含提交人标签与 `tz_offset` 日期对齐） |
| `GET` | `/api/audit/export` | 管理员 | 导出 UTF-8 BOM 防 Excel 公式注入的搜索审计 CSV 报表（支持按 `tz_offset` 本地时间格式化导出） |
| `GET` | `/api/file` | 公开 | 读取任意 Vault 允许范围内的 Markdown/文本文件 |
| `PUT` | `/api/file` | 管理员 | 在线保存 `SCHEMA.md` 或 `wiki/*.md`（严格拦截写 `raw/` 与 `.index/` 返回 403） |
| `DELETE` | `/api/wiki/page` | 管理员 | 删除五类标准目录下的单篇 Wiki 页面（控制文件受 403 保护） |
| `POST` | `/api/query` | 公开 + 4层限流 | Step 5：同步版口语化双层检索问答（支持 `bilingual=true` 双模式 `parallel`/`mirror_translate`、512 条/30 分钟自动失效热点缓存、Single-Flight 同题并发合并与柔和 FIFO 排队） |
| `POST` | `/api/query/stream` | 公开 + 4层限流 | Step 5：原生 SSE 流式问答（`status(含queued/coalescing) → meta(含bilingual_mode) → delta(zh/en) → done`），英文栏统一渲染 `Ref.N` 与模式徽标 |
| `POST` | `/api/query/feedback` | 公开 | 员工前台回答质量反馈（`up` 有帮助 / `down` 需纠错及原因标签/补充说明），写入审计流并汇总至后台纠错缺口看板 |

---

## 8. 运维部署、离线交付与测试验证

* **开发 / 单机一键启停**：双击根目录 `start.bat`（或 `.\start.ps1`）自动读取 `.env` 并优先识别内置绿色 Python；`APP_MODE=dev` 拉起前后端双日志窗，`APP_MODE=prod` 仅拉起 1 个单端口 `RegWiki Server`；`stop.bat` / `.\stop.ps1` 按 PID 树与窗口标题彻底清理进程。
* **完全离线 Windows 绿色便携包（`build_portable.ps1`）**：一键构建 `release/RegWiki-Portable.zip`（约 215 MB），内嵌官方 Python 3.11.9 Embeddable（`python311._pth` + `PYTHONNOUSERSITE=1` 环境隔离）、全部运行时依赖、4 个版本匹配 VC++ DLL（`vcruntime140*.dll` / `msvcp140*.dll`）、本地 RapidOCR 3 个 ONNX 模型、前端 `dist` 与 `ops/` 脚本，并内置**版本 + 15 条关键 API 路由（全量 36 条路由）+ SPA/API 实测分发门禁**，拷贝至无外网、无 Python/Node 的新 Win10 电脑解压即用。
* **Windows 原生高可用运维套件（`ops/`）**：
  * `manage.bat` + `manage.ps1`：5 项精简管理员控制台（`[1]` 凭据与代理、`[2]` 安装/重装服务、`[3]` 热重启、`[4]` 卸载、`[5]` 备份管理），自动检测非中文 Windows 系统并切换纯英文输出防乱码；
  * `set_secrets.ps1` + `common.ps1`：基于 Windows DPAPI（`backend/.secrets/secrets.dpapi`，仅 `SYSTEM` + `Administrators` 可读）统一加密托管 `ARK_API_KEY`、`ADMIN_PASSWORD` 与显式出向代理公共账号密码，支持一键清理明文环境变量、0-Token 代理探活及 `--probe-payload-tiers` 体积阶梯压测；
  * `install_service.ps1` / `uninstall_service.ps1` / `restart_service.ps1` + `service_runner.ps1`：基于 Windows 任务计划程序（`NT AUTHORITY\SYSTEM`）实现免登录开机静默自启、无黑框防冻结、崩溃 5 秒自愈、日志 10 MB 自动轮转、热重启重载 `.env`（含 `BIND_HOST`/`BACKEND_PORT`）与实际监听地址 30 秒就绪探测；
  * `backup_vault.ps1` + `install_backup_task.ps1`：与后端 `config.py` 同规则解析 `VAULT_DIR`（`ENV:VAULT_DIR` > `backend/.env` > `../vault`），每日 02:00 自动压缩备份真实在用知识库与非敏感配置，并在包内写入含源路径与逐文件 SHA256 的 `backup-manifest.json`，默认滚动保留 14 天（在 `manage.bat` `[5]` 一键开关）。
* **自动化测试与构建门禁**：
  * 后端测试：`cd backend; .\.venv\Scripts\python.exe -m pytest -q`（**79 项自动化回归用例全绿**，覆盖全链路编译问答、越权防线、离线 OCR、口令锁与 `prod` 未设口令锁写/单会话登出吊销/60s 独立后台换票、4 层限流熔断与异步 FIFO 排队、内存常驻索引 `mtime` 热重载、20 并发 Single-Flight 合并与 Leader 中途取消接管、共享 HTTP 连接池复用、公开 👍/👎 反馈与后台纠错提交人/分页看板、60s 单次原件下载票据实名审计与 503 阻断、CORS/PNA、无空格中文专名与数值召回、文档版本替代防旧数泄漏与失败原子回滚、零字节/纯空白上传拦截、原地 `.env` 更新、下划线版本号正则边界、模型切换向量自动重算、单页知识沉淀精准单页向量同步、3 档回答风格预设与旧值兼容回退/0-Token 乱码拦截/沙箱预览/历史回退与复位、双语双策略 `parallel`/`mirror_translate` 并发流式与热切换缓存隔离、白盒规划/定向抽文/事实锚点/缩水预警/自动快照回滚、多人审计与 UTC 跨时区对齐、前台试用版欢迎弹框（`daily`/`always`）与 33 项多语言文案配置、智谱/OpenAI 网关参数兼容、DPAPI 加密库/显式代理/阶梯探针/外发字节护栏以及 200 原件 / 800 百科冷启动 `< 250ms` 真实性能压测）。
  * 前端校验：`cd frontend; npx tsc --noEmit; npm run build`（Node 16.20 + Vite 4.5 严格 0 报错，含嵌入双栏防滚动穿透、右下角悬浮返回、双通道剪贴板复制、流式/宽表双引擎与严格票据下载），并同步校验 `integrations/vue2/RegWikiIframePage.vue` 纯 ES5 语法、严格幂等视口高度自适应与混合内容安全默认策略。
