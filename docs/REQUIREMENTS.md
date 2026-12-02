# RegWiki 企业法规知识库 — 需求规格与变更维护文档

> **维护铁律（活文档与双端同步规范）**：
> 1. 本文档与 [DESIGN.md](./DESIGN.md)、[PRESENTATION.md](./PRESENTATION.md) 为项目长期维护的核心真相文档。**今后任何新增需求、功能修改、接口变更或架构优化，必须在代码修改的同一轮同步更新本文档的「功能状态矩阵」与「需求变更日志」。**
> 2. **前台首页双端同步铁律**：凡修改主站搜索首页（`frontend/src/views/SearchPortalView.vue` 的视觉样式、场景卡、流式协议、溯源抽屉交互或接口字段），**必须在同一轮同步更新 Vue 2 零依赖外部集成单页 `integrations/vue2/RegWikiSearchPage.vue`**，确保外部业务系统集成版始终与主站一致。

---

## 1. 业务背景与目标范围

1. **知识规模**：企业内部法规知识库，首期范围限定在 **200 份核心法规原件 / 800+ 篇结构化百科** 及对应附件材料（Excel 合规义务台账、Word 深度解读报告、英文官方法规 PDF、PPT 附件与合规案例）。
2. **多源数据接入**：
   * 来源包括内部法规解读与合规义务平台按需导出的 **Excel**（**字段不可写死**，源系统字段可能随时新增、修改或删除），以及 **Word (`.docx`，含切片里程碑图片与嵌套表)、长英文 PDF (`.pdf`)、PPT (`.pptx`)** 文档与案例。
3. **核心用户价值**：
   * 智能化、精准搜索，**严格以内部法规知识库为主依据**，禁止凭模型记忆编造内部未收录条款；
   * 识别业务人员**口语化/大白话提问**，并支持**文档版本持续修订迭代**而不出现新旧口径打架；
   * 回答可点击查看**引用来源**并穿透回溯原始表格行、PDF 法条页码及原始下载文件；
   * 支持无缝嵌入现有 **Vue 2 外部业务系统**。
4. **架构与技术栈基线**：
   * 严格遵循 **Karpathy 标准 LLMWiki 架构**（`raw/` 只读层 + `wiki/` 五类标准目录 `summaries / entities / concepts / comparisons / syntheses` + `SCHEMA.md` 契约 + `init → ingest → compile → index → query/lint` 流水线）；
   * 前端主站采用 **Vue 3 + Element Plus**（兼容 Node 16），外部集成提供 **Vue 2 零依赖单文件组件**；后端采用 **Python 3.11 + FastAPI**（零重型数据库，6 层企业解耦架构）；
   * 前台员工智搜免登录，管理后台与写接口支持轻量口令锁（`ADMIN_PASSWORD`）与 4 层防刷熔断护栏。

---

## 2. 功能需求清单与当前实现状态

| 编号 | 需求模块 | 核心需求描述 | 当前状态 | 对应实现位置 |
| :--- | :--- | :--- | :---: | :--- |
| **FR-01** | 标准三层知识库初始化 | 一键幂等初始化 `SCHEMA.md`、`raw/`、`wiki/`（五类目录 + `index.md` + `error_book.md` + `log/`） | ✅ 已上线 | `backend/app/services/init_service.py` |
| **FR-02** | 多源确定性摄入 (`ingest`) | 支持上传 `.xlsx`（无固定字段动态列 + 合并单元格展开 + 跳过首行横幅）、`.docx`、`.pdf`、`.pptx`、`.md`、`.txt`，SHA256 去重，原件以 `kind: ref` 存 `raw/files/` | ✅ 已上线 | `backend/app/services/ingest_service.py`<br/>`frontend/src/views/PipelineView.vue` |
| **FR-03** | LLM Wiki 增量编译 (`compile`) | 依据 `SCHEMA.md` 与 `index.md` 自动拆解并增量融合五类中文 Wiki 页面；两阶段「轻量规划 → 并发纯 Markdown 写页」防截断；自动更新 `index.md`、轻量索引与日日志 | ✅ 已上线 | `backend/app/services/compiler_service.py` |
| **FR-04** | Wiki 混合图索引与增量向量 (`index`) | 建在 `wiki/` 编译产物之上：中文 `BM25Plus`（标题与口语别名 3x 加权）+ `[[Wikilink]]` 正反向 2 跳加权图 + 按内容哈希增量更新的语义向量 → RRF 融合 | ✅ 已上线 | `backend/app/services/indexer_service.py` |
| **FR-05** | 口语化精准问答与强溯源 (`query`) | 识别大白话提问（结合 `index.md` 与 `aliases` 改写路由）、`token_budget` 裁剪、严格内部库依据防幻觉、自动修复 `[[Wikilink]]` 死链并支持穿透下载原始文件 | ✅ 已上线 | `backend/app/services/query_service.py`<br/>`frontend/src/views/QueryView.vue` |
| **FR-06** | 质量巡检与在线微调 (`lint`) | 7 项确定性结构校验（Frontmatter、断链、孤立页、超链接 >2 次、引用已废止页、`contested` 矛盾、`missing_raw_source` 断源）+ 可选 LLM 语义巡检写入 `error_book.md`；支持后台在线编辑 `wiki/*.md` 与 `SCHEMA.md` | ✅ 已上线 | `backend/app/services/linter_service.py`<br/>`frontend/src/views/WikiBrowserView.vue` |
| **FR-07** | 文档安全删除与越权防线 | 支持删除 `raw/` 原始资料（可选联动清理独占 Wiki、自动重算共用页置信度）及删除五类目录下单篇 Wiki 页面；全链路 `resolve_vault_rel` 归一化鉴权，受保护控制文件与 `raw/` 写操作严格 403 拦截 | ✅ 已上线 | `backend/app/services/raw_service.py`<br/>`backend/app/services/wiki_service.py` |
| **FR-08** | 运维启停与多机内网单端口部署 | 提供 Windows 一键启停脚本；所有模型与网络参数（`APP_MODE=dev\|prod`、`BIND_HOST`、`BACKEND_PORT`、`FRONTEND_PORT`、`PUBLIC_HOST`）收敛至本地 `backend/.env`，支持自动探测局域网 IP 与 `prod` 单端口直出前端 | ✅ 已上线 | `start.ps1` / `stop.ps1`<br/>`backend/app/main.py`<br/>`SettingsView.vue` |
| **FR-09** | Raw 原始资料库视角 | 提供独立的 Layer 1 原始资料浏览视角：格式/状态筛选、Sheet/页码章节导航、Top 50 跨原件逐字兜底检索、**Raw → Wiki 血缘反查**及历史归档版本切换 | ✅ 已上线 | `backend/app/services/raw_service.py`<br/>`frontend/src/views/RawLibraryView.vue` |
| **FR-10** | 跨表明细与 PDF 法条精准下钻 | 支持中英文条款号双向归一化（`第12条`/`第十二条` ⇄ `Art.12`/`Art.12a`，精确词边界防误中 `Art.120`）；Excel 跨 Sheet 多对多 1 跳联查零遗漏；英文/中文 PDF 跨页法条原文与 `[Page N]` 页码精准摘录 | ✅ 已上线 | `backend/app/services/drilldown_service.py`<br/>`backend/app/services/query_service.py` |
| **FR-11** | 法务科技蓝员工智搜首页与双栏工作区 | 面向最终用户的 AI 智搜首页：未搜索 820px 居中聚焦（4 类业务场景卡），出结果平滑展开为 1320px 宽屏 7:3 双栏（左主结论+宽表格，右吸顶引用依据/回答目录快速定位/相关追问，窄屏自动回退单栏）；原生 SSE 2~3 秒流式输出 + 右侧栈式溯源抽屉 | ✅ 已上线 | `frontend/src/views/SearchPortalView.vue`<br/>`integrations/vue2/RegWikiSearchPage.vue`<br/>`frontend/src/App.vue` |
| **FR-12** | 增强 Word 拼图与纯本地离线 OCR | 支持 Word 中文标题、页眉、文本框与嵌套子表；自动过滤小图标并将里程碑切片图纵向拼回整图留档，懒加载纯本地离线 `RapidOCR` 按坐标聚行分列还原标准 Markdown 表格（零外网零视觉模型费） | ✅ 已上线 | `backend/app/services/ingest_service.py`<br/>`backend/app/services/ocr_service.py` |
| **FR-13** | 英文长法规 PDF 智能抽纲编译 | 超长英文官方法规 PDF 编译时自动跳过冗长 `Whereas` 序言，精准保留 `CHAPTER/Article/ANNEX` 目录、核心正文与罚则，强制生成简体中文百科并保留英文官方文号别名 | ✅ 已上线 | `backend/app/services/compiler_service.py` |
| **FR-14** | 搜索性能提速与大库规模化优化 | 启动预热 `jieba`、精确编号快速通道、10 分钟自动失效热点缓存（0 Token）、大库超万字 `index.md` 本地 Top 35 初筛防 Token 爆炸；后端 `os.scandir` + 头部流式读取 + `mtime` 缓存；前端虚拟树、分页与独立滚动 | ✅ 已上线 | `backend/app/repositories/vault_repo.py`<br/>`backend/app/services/query_service.py`<br/>`WikiBrowserView.vue` / `PipelineView.vue` |
| **FR-15** | Windows 离线便携打包与高可用运维 | 一键构建约 215 MB 完全离线免安装绿色便携包（含 Embeddable Python 3.11.9、匹配版 VC++ DLL、RapidOCR ONNX 模型与前端 `dist`）；配套原生 PowerShell 开机静默自启、5 秒自愈、日志轮转与每日 02:00 自动定时备份 | ✅ 已上线 | `build_portable.ps1`<br/>`ops/*.ps1` |
| **FR-16** | 管理后台口令锁、涉密红线与 4 层熔断 | 后台口令锁（`ADMIN_PASSWORD` + HMAC-SHA256 令牌）；上传区涉密红线警示与强制确认勾选；4 层防刷限流与每日预算熔断（字数/IP 滑窗/并发/`usage_daily.json`）及 9 项限额免重启在线热修改 | ✅ 已上线 | `backend/app/core/auth.py`<br/>`backend/app/core/guard.py`<br/>`SettingsView.vue` / `PipelineView.vue` |
| **FR-17** | Vue 2 零依赖独立集成页与全域跨域 | 提供与主站 1:1 同步的纯 Vue 2 Options API 单文件组件（零 UI 库、零外部依赖、ES2018 语法、原生 `window.fetch` 防网关拦截、去后台入口）；后端全放开无凭证 CORS + Chrome PNA 预检与 `Content-Disposition` 暴露 | ✅ 已上线 | `integrations/vue2/RegWikiSearchPage.vue`<br/>`integrations/vue2/README.md`<br/>`backend/app/main.py` |
| **FR-18** | 文档版本生命周期（自动识别与修订归档） | 拖入新版文档零 LLM 自动识别同格式疑似旧版（主干名/Sheet 指纹/法规编号）；一键替代归档旧原件为 `superseded`（不占现行配额）、旧独占摘要标 `repealed`、共用百科 `sources` 原子新换旧；修订编译自动生成 `## 版本修订记录` | ✅ 已上线 | `backend/app/services/version_service.py`<br/>`backend/app/api/v1/raw.py`<br/>`PipelineView.vue` / `RawLibraryView.vue` |
| **FR-19** | 白盒编译规划、事实审计与一键回滚 | 编译前支持「规划预览与微调」（含可选提取重点提示、本地 Top 35 防建重与模糊/别名归并、保底摘要页）并保留「一键直出」；超长文档按页主题定向抽取原件板块且既有正文上限扩至 10,000 字；写盘前自动留档快照至 `vault/.snapshots/` 支持一键回滚；写盘后零 Token 自动输出板块覆盖率、事实锚点回验、防缩水预警与红绿行级 Diff；单页失败自动重试隔离 | ✅ 已上线 | `backend/app/services/compile_audit_service.py`<br/>`backend/app/services/compiler_service.py`<br/>`backend/app/api/v1/wiki.py`<br/>`PipelineView.vue` |
| **FR-20** | 批量顺序编译队列与口语评测回归（二期规划） | 支持一键批量排队顺序编译多份 `raw/`（带进度条与断点续跑）、内置口语黄金评测集自动跑分、对接内部平台 API | ⏳ 待规划 | 二期迭代 |
| **FR-21** | PPT/PDF 复杂图表视觉多模态向量（二期规划） | 对含复杂流程图/扫描页的 PPT Slide 与 PDF 页面渲染页图，按需扩展图文联合向量化 | ⏳ 待规划 | 二期迭代 |
| **FR-22** | 组织级多机扩展与细粒度权限隔离（二期规划） | 按需扩展 SSO 单点登录、密级权限隔离、以及基于 Redis 的分布式限流缓存 | ⏳ 待规划 | 二期迭代 |

---

## 3. 非功能与安全约束基线

* **NFR-01（密钥零明文安全红线）**：模型密钥（`ARK_API_KEY`）与管理口令（`ADMIN_PASSWORD`）统一通过操作系统环境变量注入，严禁在代码、前端表单、日志、`.env` 文件或便携包中明文存储或回传。
* **NFR-02（模型与网络配置唯一真源）**：
  * Git 跟踪代码（`backend/app/core/config.py`）与模板（`backend/.env.example`）严禁硬编码具体商业模型名、供应商地址或本机 `127.0.0.1` 地址；
  * 对话/编译模型、语义向量模型、网络部署参数及 9 项容量/限流阈值全部收敛至本地私有 `backend/.env` 单点配置，支持任意内网机器迁移与在线热调整。
* **NFR-03（本地与离线运行环境兼容）**：后端兼容 Python 3.11+ 与 Windows Embeddable 免安装运行环境；前端主站锁定 Vite 4.5 + Vue 3.4 + Element Plus 2.7（完整兼容 Node.js v16.20）；Vue 2 外部集成页严格保持 ES2018 语法零依赖兼容。
* **NFR-04（法规防幻觉底线）**：严禁编造原始资料中不存在的生效日期、条文编号或处罚金额；缺失字段必须如实声明不作推断；正文回答严禁泄露内部 YAML 技术字段。
* **NFR-05（接口脱敏与权限分离）**：公开状态接口（`/api/status`）严格脱敏，不暴露模型名称、接口域名与服务器本地目录；前台智搜与溯源免登录，所有管理写入与运维配置接口统一受 `require_admin` 鉴权保护。
* **NFR-06（涉密合规与成本熔断保护）**：上传入口强制展示涉密红线并要求人工确认勾选；4 层成本护栏防止刷量与并发打垮上游网关，触发每日熔断时仍保障已缓存热点问答与原文浏览可用。
* **NFR-07（规模化性能基线）**：在 200 份大原件 / 800+ 篇 Wiki 规模下，元数据目录扫描保持在 250ms 以内，问答路由通过本地 Top 35 初筛控制 Token 消耗不随库增长线性失控，并由 `tests/test_qa_regression.py` 永久压测门禁守护。

---

## 4. 需求与功能变更日志 (Changelog)

| 日期 | 版本 | 变更类型 | 变更摘要 |
| :--- | :--- | :--- | :--- |
| 2026-11-28 | v0.1.0 | 初始落地 | 完成标准 LLMWiki 三层架构后端（FastAPI）与 Vue 3 + Element Plus 后台（FR-01 ~ FR-06），通过单元与构建测试。 |
| 2026-11-28 | v0.1.1 | 安全升级 | 全面切换为操作系统环境变量 `ARK_API_KEY` 读取，移除前后端密钥输入框与 `.env` 密钥写盘逻辑（NFR-01）。 |
| 2026-11-28 | v0.1.2 | 接口与编译修复 | 原生适配火山 Ark `/api/v3/responses` 与 `/api/v3/embeddings/multimodal`；将编译器升级为「两阶段规划 + 并发纯 Markdown 写页」并关闭冗余长思考（`thinking: disabled`），使用真实 PPWR 30KB Excel 完整跑通 `compile → index → query`（0 校验错误）。 |
| 2026-11-28 | v0.1.3 | 运维增强 | 新增 Windows 一键启动/重启脚本（`start.bat`/`start.ps1`）与停止脚本（`stop.bat`/`stop.ps1`）（FR-08）。 |
| 2026-11-28 | v0.1.4 | 功能新增 | 新增安全删除原始资料（含可选联动清理独占 Wiki）与删除单篇 Wiki 页面功能，严禁删除控制文件（FR-07）。 |
| 2026-11-28 | v0.1.5 | 文档沉淀 | 建立项目级活文档 `docs/DESIGN.md` 与 `docs/REQUIREMENTS.md`，确立后续功能改动同步更新机制。 |
| 2026-11-28 | v0.1.6 | 功能新增 | 新增独立 **「Raw 原始资料库（Layer 1）」** 视角：支持格式/状态筛选、Sheet/章节导航、跨原件与文档内逐字兜底检索，以及 **Raw → Wiki 血缘反查**双向跳转（FR-09）。 |
| 2026-11-28 | v0.1.7 | 检索核心增强 | 新增 **Layer 1 原始明细表精准下钻引擎（`drilldown_service.py`）**：支持中文/英文条款号精准归一化（`第12条` ⇄ `Art.12`）与跨 Sheet 多对多 1 跳联查（`章节解读 ⇄ 合规义务评估`），彻底解决精确条款/明细行问答遗漏问题（FR-10）。 |
| 2026-11-28 | v0.2.0 | 架构重构 | 按企业级标准分层架构重构前后端：后端解耦为 `core / schemas / clients / repositories / services / api/v1` 六层并引入统一领域异常与结构化日志；前端解耦为 `types / api(按域拆分+统一拦截器) / composables / utils / views`，对外接口 100% 兼容。 |
| 2026-11-28 | v0.2.1 | 前台首页上线 | 正式上线用户端 **极简同页 AI 法规搜索首页**（`SearchPortalView.vue`）作为默认入口：单搜索框原地出结果不跳页、按需滑出右侧原件/Wiki 溯源抽屉，并支持前后台一键切换（FR-11）。 |
| 2026-11-28 | v0.2.2 | 缺陷根治 | 重构前端 `markdown.ts` 为 `marked` 原生行内 Tokenizer 扩展，彻底修复反引号包裹 `` `[[Page Title]]` `` 或代码块中泄漏 `<a class="wikilink-chip" href="javascript:void(0)">` 源码的问题，并同步规范问答 Prompt 与 `error_book.md` 格式。 |
| 2026-11-28 | v0.2.3 | 体验文案优化 | 全面优化前后台界面文案，新增 `utils/labels.ts` 统一中文业务映射，将 `Layer 1/2`、`Vault`、`Ingest/Compile`、`Lint`、`entities/concepts/syntheses` 等技术术语替换为面向最终用户与合规管理员的直白中文表述；首页副标题精简为「查法规 · 问条款 · 溯原文」。 |
| 2026-11-28 | v0.2.4 | 运维启停脚本升级 | 重构 `start.ps1` / `stop.ps1` / `stop.bat`：移除 `-NoExit`，新增 `.run/*.pid` 进程树登记、`taskkill /T /F` 进程树与残留标题窗口全量关闭、端口释放等待与 HTTP 健康检查就绪探测；保留双可见日志窗的同时彻底解决重启窗口堆积与停止后窗口不关闭问题。 |
| 2026-11-28 | v0.2.5 | 问答正文去技术字段泄露 | 优化 `query_service.py`：剥离传给大模型的原始 YAML Frontmatter（仅在废止/未生效/口径冲突时注入自然中文警示），并更新问答提示词严禁输出 `status: active`、`contested: false` 等内部元数据字段。 |
| 2026-11-28 | v0.3.0 | QA 全量缺陷修复与检索智能化升级 | ① 安全与完整性：全链路改为 `resolve_vault_rel` 先归一化后白名单鉴权（彻底封堵 `..` 写 `raw/`、删 `SCHEMA.md`、越权下载与写 `.index/`），前端 `markdown.ts` 增加 XSS 净化（仅放行安全 `<br/>` 与合法 URL 协议），修复同日同名 slug 碰撞与损坏文件孤儿回滚；② 检索智能化与精度：BM25 升级 `BM25Plus` 解决冷启动负分零召回、新增写操作自动同步轻量索引（消除幽灵页与漏检）、Excel 智能跳过首行合并标题横幅、下钻支持 `Art.12a` 精确词边界与中英双语（`PFAS`/`DPP` + `jieba`）相关度排序、超 25 行透明截断提示；③ 治理与测试：删除共享原件自动重算置信度、Lint 新增 `missing_raw_source` 校验、补齐前端 `vite-env.d.ts`、`tests/test_qa_regression.py` 永久回归门禁。 |
| 2026-11-28 | v0.3.1 | 前台门户极简收口 | 按方案 A 精简前台顶栏，移除「法规知识库」与「原始文件」导航入口及抽屉内跳后台按钮，首页右上角仅保留「已收录 N 份资料」状态徽标 +「管理后台 ↗」，彻底隔离普通用户智搜与后台维护职责。 |
| 2026-11-28 | v0.3.2 | 英文官方法规 PDF 智能引擎升级 | ① 双语编译规范：强制 Wiki 层以规范简体中文提炼撰写，同时在 `aliases` 强制保留英文官方文号/简称与中文俗称；② 长法规 PDF 智能抽纲（`_build_smart_compile_excerpt`）：自动跳过超长 `Whereas` 立法序言，全量提取 `CHAPTER`/`Article`/`ANNEX` 目录、核心正文与末尾生效/罚则条款；③ PDF 法条按页精准下钻：扩展 `drilldown_service` 支持从纯文本 PDF 精准抽取跨页 `Article N`/`第N条` 原文段落及 `[Page N]` 页码（含前后台依据抽屉原文段落渲染）。 |
| 2026-11-28 | v0.3.3 | 入库流程真实待办联动 | 后端 `/api/status` 新增实时索引同步度统计（`bm25_indexed_count` / `vector_indexed_count` / `vector_pending_count` 及内容哈希比对）；后台「资料导入与生成」顶部 4 步流程条与「刷新搜索索引」按钮改为按真实待办动态亮灯与角标提示，明确告知管理员何时需生成百科、何时需补齐语义向量、何时已全部就绪无需重复点击。 |
| 2026-11-28 | v0.3.4 | 修复中文紧邻 URL 吞字断链 | 在 `frontend/src/utils/markdown.ts` 新增 `safeBareUrlExtension` 扩展，仅按 RFC-3986 ASCII 字符边界识别裸链接并剥离尾随不匹配标点，彻底解决 GFM 自动链接把紧邻的中文括号与文字（如 `）编制。`）吞进 `href` 导致链接失效的问题。 |
| 2026-11-28 | v0.3.5 | 修复回答内引用标签改写失配无法点击 | 后端 `query_service.py` 增加精确引用标题白名单与 `_normalize_answer_wikilinks` 自动归并修复（把模型微调过的标题如 `[[欧盟包装和包装废弃物法规（PPWR）]]` 自动绑定到真实页面 `欧盟包装和包装废弃物法规（EU 2025/40）`，并剥离不存在的死链避免渲染空按钮）；前端 `SearchPortalView.vue` 增加归一化/别名/全库兜底跳转与抽屉内二次点击跳转，抽屉宽度加宽至 `min(720px, 92vw)`。 |
| 2026-11-28 | v0.3.6 | 右侧依据抽屉内置历史栈与面包屑返回 | 在 `SearchPortalView.vue` 为右侧依据抽屉引入浏览栈（`drawerStack`）与正文缓存：将「← 返回」与可点击面包屑固定在抽屉顶部 `#header` 区域（滚动正文时始终置顶可见），进入新页自动回顶、返回前页精准还原上次阅读滚动位置（`scrollTop`），并支持防循环去重与 0ms 瞬时返回。 |
| 2026-11-28 | v0.4.0 | 搜索效率与成本全面提速升级 | ① 原生 SSE 流式输出（`ark_client.chat_text_stream` + `POST /api/query/stream` + 前台打字机渲染与中断控制），首字等待从 ~20s 降至 ~2.5~3.5s 且 ~2s 提前展示命中依据胶囊；② Step 4 增量语义向量刷新（按内容哈希复用未改动页向量，仅算新增/编辑页）；③ 热点问题 10 分钟自动失效缓存（按索引修改时间自动刷新）+ 启动预热 `jieba`（消除 360ms 首查冷启动）+ 精确编号快速通道（如 `PPWR-OBL-012` 跳过 2s LLM 改写）。 |
| 2026-11-28 | v0.4.1 | 后台分栏独立滚动与目录检索体验升级 | 将「法规百科与质检」与「原始文件库」统一升级为桌面端满屏定高多栏独立滚动布局（`calc(100vh - 94px)`，窄屏自动回退上下流式）：左侧目录固定不动且新增实时标题筛选框（日志默认折叠），右侧操作顶栏永久吸顶、正文独立滚动且切换文档自动回顶、编辑框自适应撑满视口；清理残留旧文案，同步消除 124 页 PDF 章节标签过多挤压正文的问题（章节栏限高内部滚动）。 |
| 2026-11-28 | v0.4.2 | 模型敏感信息分层脱敏隔离 | 移除后台全局顶栏具体商业模型名称（`deepseek-...`）与冗余技术标签，替换为中性状态「● 智能引擎就绪」；清理「系统与模型配置」页硬编码模型商占位符；后端将公开 `/api/status` 与运维专属 `GET /api/config` 彻底隔离，前台抓包不再暴露模型名称、接口域名与服务器本地目录路径。 |
| 2026-11-28 | v0.4.3 | 纯本地 Word 复杂模板增强与切片拼接图留档 | 升级 `ingest_service._extract_docx`（纯本地零模型依赖）：支持中文标题样式（`标题 1/2/3`）、页眉信息、文本框（`w:txbxContent`）、表格内嵌套子表（`cell.tables`）与首行合并横幅识别；自动过滤小图标并基于 `Pillow` 将相邻同宽（±5%）里程碑切片图无缝纵向拼回整图留档（删原件同步清理）。 |
| 2026-11-28 | v0.4.4 | 本地离线 RapidOCR 里程碑表格还原 | 新增懒加载离线 `ocr_service.py`（基于 `rapidocr-onnxruntime`，纯 CPU 零外网零商业视觉模型费）：普通 Word 与其他格式 0 加载 0 影响；对自动拼回的 Word 里程碑切片整图执行离线 OCR 并按 X/Y 坐标聚行分列重建为标准 Markdown 表格（含多行单元格续行合并），直接支持精准条款/日期下钻。 |
| 2026-11-28 | v0.5.0 | 配置唯一真源与内网多机便携部署 | ① 清空 `config.py` 与 `.env.example` 中硬编码的具体商业模型名与地址，全量收敛至本地 `backend/.env` 唯一真源；② 新增 `APP_MODE=dev|prod`、`BIND_HOST=0.0.0.0`、`BACKEND_PORT`、`FRONTEND_PORT`、`PUBLIC_HOST` 全动态部署配置；③ `APP_MODE=prod` 时 FastAPI 直接托管 `frontend/dist` 静态产物与 SPA 路由（内网部署仅需 1 进程、1 端口、免装 Node 运行时）；④ 升级 `vite.config.ts`、`start.ps1` 与 `stop.ps1` 自动读取 `.env`、自动探测内网 IPv4 并打印可分享的内网访问地址。 |
| 2026-11-28 | v0.5.1 | Windows 完全离线免安装绿色便携打包 | 新增一键打包脚本 `build_portable.ps1` 并升级 `start.ps1` 自动优先识别内置绿色 Python：内嵌官方 Python 3.11.9 Embeddable（路径无关 `python311._pth` + `PYTHONNOUSERSITE=1` 隔离）+ 全部后端依赖 + 本地 RapidOCR 3 个 ONNX 模型 + 前端 `dist` 静态包 + 现有 `vault/` 数据，产出可直接拷贝至无外网新 Windows 电脑双击运行的 `release/RegWiki-Portable/` 及单文件 `RegWiki-Portable.zip`（约 215 MB）。 |
| 2026-11-28 | v0.5.2 | 多人高可用运维套件与管理后台口令锁 | ① 新增管理后台轻量口令锁（严格读自系统环境变量 `ADMIN_PASSWORD`，零明文落盘，HMAC-SHA256 无状态令牌）：普通员工首页智搜与溯源免登录，进入管理后台及所有写操作/配置接口强制鉴权，后台顶栏支持一键「退出管理」；② 新增纯 Windows 原生高可用运维脚本组 `ops/`（`install_service.ps1` / `uninstall_service.ps1` / `service_runner.ps1` / `backup_vault.ps1` / `install_backup_task.ps1`），实现免登录开机静默自启、无黑框防冻结、崩溃 5 秒自愈、日志 10MB 滚动切分、自动放行防火墙端口与每日 02:00 定时压缩备份 `vault/`（自动保留 14 天），并全量同步打入离线便携包。 |
| 2026-11-28 | v0.6.0 | 200 份原件 / 800+ 篇百科规模化 P0 升级 | ① 后端性能与防 Token 爆炸：`list_raw_sources` 改为仅流式读头部 Frontmatter（不读大正文）+ 全量 `raw/` 与 `wiki/` 元数据按 `(mtime, size)` 自动失效内存缓存；`search_raw_verbatim` 支持 Top 50 截断与命中总份数返回；问答路由升级为超万字 `index.md` 时自动用本地 BM25/向量初筛 Top 35 候选后再送 LLM（彻底消除大库盲截断丢失 `entities/concepts/syntheses` 与 Token 暴涨）；② 前端大库适配：`PipelineView` 补齐搜索/状态/格式筛选 + 15/30/50 分页 + 右侧吸顶；`RawLibraryView` 增加文件名瞬时筛选 + 左侧分页 + 搜索截断提示；`WikiBrowserView` 升级虚拟滚动树 `<el-tree-v2>` + 默认折叠五类目录 + 标题/别名/状态联合筛选 + `wiki/index.md` 分页卡片总览 + 多来源折叠；`QueryView` 明细表限高防撑屏；③ 新增 200 份大原件 + 800 篇百科真实压测回归用例。 |
| 2026-11-29 | v0.7.0 | 流程待办高亮、涉密红线、容量限额与 4 层防刷熔断 | ① `PipelineView` 顶部 4 步流程升级为高辨识度卡片态（待处理步骤橙色高亮 + 呼吸脉冲点 + 待办行动直达横幅），上传区新增主流红线「严禁上传公司涉密资料」警示条、上传前强制确认勾选框及动态容量配额标签；② 新增 `app/core/guard.py` 4 层限流熔断防线（提问字数封顶、按 IP 分钟/小时滑动窗限流且热点缓存免扣额、全局并发保护、按日持久化 `usage_daily.json` 调用次数与 Token 预算熔断）；③ 后端 `/api/ingest` 强制校验总文档上限（同 SHA256 去重不占新额）、单批份数与单文件体积；④ 所有 9 项限额全部外置至 `backend/.env`，并在 `SettingsView` 新增「今日容量与模型用量监控」及全套限额免重启在线热修改表单。 |
| 2026-11-29 | v0.7.1 | 前台搜索首页法务科技蓝 UI 视觉升级 | 按方案 A（法务科技蓝）全面焕新 `App.vue` 与 `SearchPortalView.vue`：引入晴空蓝径向氛围背景与磨砂顶栏、品牌蓝靛渐变 Logo 与「智能搜索」主标题、立体光晕聚焦搜索框、4 色轻图标场景引导卡（条款明细/红线限值/里程碑/包装标签，出结果后自动收起）、底部信任背书条以及白卡式清爽问答阅读区。 |
| 2026-11-29 | v0.7.2 | Vue 2 零依赖单文件外部集成页 + 彻底跨域放行 | ① 新增独立导出目录 `integrations/vue2/RegWikiSearchPage.vue` 与 `README.md`：纯 Vue 2 Options API（零 UI 库、零 npm 依赖、内置安全 Markdown/Wikilink/XSS 渲染器与原生滑出溯源抽屉），去掉右上角状态与后台入口，全部接口走原生 `window.fetch` 防止业务系统网关拦截，并同步确立主站首页 ↔ Vue 2 集成页双端同步铁律；② 升级后端 `main.py` 为标准无凭证 `Access-Control-Allow-Origin: *` + Chrome 私有网络 PNA 预检头 + `Content-Disposition` 暴露，并通过 CORS 自动化回归测试。 |
| 2026-11-29 | v0.8.0 | 文档版本生命周期（自动识别旧版 + 替代归档 + 自动修订变更摘要） | ① 新增 `version_service.py` 与 `POST /api/raw/detect-version`：拖入文件零模型费用自动按去日期/版本号主干 + Excel Sheet 结构指纹 + 法规编号匹配同格式疑似旧版；② 上传替代旧版时（`replace_map`）自动归档旧原件为 `version_status: superseded`（保留审计留档且**不占 `MAX_RAW_DOCS` 现行配额**），旧版独占摘要标为 `repealed`，共用百科自动完成 `sources` 新换旧，确保日常检索与明细下钻 100% 仅读最新现行版；③ 编译器自动感知 `supersedes` 血缘并切换「修订版本更新模式」，以新版覆盖过期结论并在正文末尾自动生成 `## 版本修订记录`；④ `PipelineView` 新增拖入自动识别一键确认卡、`RawLibraryView` 与列表新增「显示历史归档版本」开关与一键跳最新版。 |
| 2026-11-29 | v0.8.1 | 宣讲文档建设与核心活文档全量对齐 | ① 新增面向管理层/业务与研发混合受众的深度分享指南 `docs/PRESENTATION.md`（含 4 张 Mermaid 架构/时序/状态图、14 页 PPT 分页与讲稿建议、5 幕 Live Demo 剧本及 10 个高频 Q&A 应答库）；② 全量翻新 `docs/DESIGN.md` 与 `docs/REQUIREMENTS.md` 至 v0.8.0 最新 6 层架构、FR-01~FR-21 功能矩阵、26 个 REST API 鉴权清单，并清理正文中残留的早期文件名与商业模型名；③ 同步完善 `README.md` 文档导航与目录树。 |
| 2026-11-29 | v0.9.0 | 编译引擎白盒化、事实锚点审计与快照一键回滚 | ① 新增 `compile_audit_service.py` 与 `/api/compile/plan`、`/api/compile/snapshots`、`/api/compile/rollback`：默认「规划预览微调」（支持增删页、改分类/标题、指定合并目标与选填提取重点提示）并保留「一键直出」；② 彻底消除两大盲截断：规划期改用本地相关度 Top 35 既有页 + 精确/归一化/别名防建重归并 + 强制保底摘要页，写页期按每页主题从全量原文定向抽取对应 Sheet/章节且既有正文传参上限扩至 10,000 字；③ 新增零 Token 确定性审计报告（原件板块覆盖率、文号/条款/年份/百分比事实锚点回验、增量缩水 >40% 预警、红绿行级 Diff）、单页重试隔离与 `vault/.snapshots/` 自动快照一键回滚；④ 前端 `PipelineView.vue` 新增「编译规则说明」抽屉、规划微调弹窗、审计 Diff 弹窗与历史快照回滚入口；后端自动化回归增至 23 项全绿（`conftest.py` 隔离宿主机 `ADMIN_PASSWORD`）。 |
| 2026-11-29 | v0.9.1 | 搜索结果页宽屏 7:3 双栏工作区升级（主站 + Vue 2 双端同步） | 解决桌面宽屏结果页两侧留白过大、表格被挤折行与引用来源沉底问题：初始首页保持 `820px` 居中极简，搜索出结果后平滑展开至 `1320px` 宽屏 7:3 双栏（左侧宽敞主结论与表格横向滚动保护；右侧 `336px` 吸顶常驻「引用依据卡片」「回答 `##/###` 目录一键定位」与「相关追问」，`< 1040px` 窄屏自动回退单栏），同步更新 `SearchPortalView.vue` 与 `integrations/vue2/RegWikiSearchPage.vue`。 |
| 2026-12-01 | v0.9.2 | 正文出处链接序号徽章与右侧引用依据双向联动（双端同步） | ① 扩展主站 `markdown.ts`（`renderWikiMarkdown(md, citationIndexMap)`）与 Vue 2 内置渲染器，在首页主回答正文的 `[[出处链接]]` 内嵌与右侧「引用依据」严格对齐的微型圆形序号徽章（后端 `raw_drilldown` 占前序编号时自动精确顺延，抽屉内部与后台页面零副作用隔离）；② 新增正文出处胶囊与右侧依据卡片的双向悬停联动高亮（悬停任一侧即刻同步点亮另一侧），同步更新 `SearchPortalView.vue` 与 `integrations/vue2/RegWikiSearchPage.vue`。 |
| 2026-12-01 | v0.10.0 | 中英文双语并发对照搜索（后端并发 SSE + 主站与 Vue 2 双端同步） | ① 后端 `QueryRequest` 新增可选 `bilingual: bool`、`query_service.py` 新增 `ANSWER_SYSTEM_PROMPT_EN` 与同源 1 次检索 + 2 路并发流式推送（`delta: { text, lang: "zh"\|"en" }`），中英引用各自修复并自动合并 `cited_pages`，10 分钟热点缓存键按 `bilingual` 维度隔离；② 主站 `SearchPortalView.vue` 与外部 Vue 2 集成页 `RegWikiSearchPage.vue` 同步在搜索主按钮后新增「中/EN 双语搜索」描边按钮，双语模式容器微扩至 `1520px`（右侧引用依据保持现状），左主卡默认 50/50 并排对照并支持 `[ 并排对照 \| 上下对照 ]` 切换、独立复制及中/英/右三方序号悬停联动高亮；后端回归增至 24 项全绿。 |
| 2026-12-02 | v0.10.1 | Windows 免配置双击自动提权运维控制台与脚本自提权 | 解决全新 Windows 电脑右键直接运行 `.ps1` 受 `Restricted` 执行策略与非管理员权限拦截的问题：① 新增纯 ASCII 自动 UAC 提权引导器 `ops/manage.bat` + 中文实时状态交互控制台 `ops/manage.ps1` 与根目录 `build_portable.bat`（进程级 `-ExecutionPolicy Bypass`，不修改目标电脑全局安全策略）；② 升级 `ops/` 下 4 个管理员脚本支持非管理员命令行直接调用时自动弹 UAC 提权并透传参数；③ 同步更新 `build_portable.ps1` 离线说明书与 `README.md`。 |
| 2026-12-02 | v0.10.2 | 双语回答 1:1 镜像结构对齐与 `Ref.N` 纯英文编号引用统一 | 解决双语模式下中英文内容结构不一致、英文引用中英混杂及序号错位问题：① 后端改为「权威中文流式定稿 → 二次 `meta` 提前锁定右侧最终引用序号 → 程序级 `[[CITE_N]]` 不可变占位保护 + 1:1 镜像流式英译」（结构与条款 100% 镜像一致且省 ~60% 输入 Token）；② 主站 `markdown.ts` / `SearchPortalView.vue` 与外部 Vue 2 集成页 `RegWikiSearchPage.vue` 同步支持 `citeDisplayMode='ref'`，英文栏引用统一渲染为纯英文 **`③ Ref.3`**（悬停提示完整原始标题并三方高亮联动、点击直达右侧溯源抽屉）。 |
| 2026-12-02 | v0.10.3 | 双语段落/块级流水线同步流式翻译（左右同步打字 + 100% 镜像对齐） | 彻底消除 v0.10.2 串行等待中文全文完成（6–8s）导致的右侧英文栏长时间空白问题：① 后端 `query_service.py` 新增 `_MarkdownBlockSplitter`（标题绑定正文、GFM 表格与代码块整块保护、超长列表安全切分）与全局单调 `_TranslationCitationRegistry`，在中文流式生成同时逐块归一化、单调追加推送 `meta(phase="streaming_bilingual")` 并通过 `asyncio.Semaphore(2)` 并发预译 + 严格保序发射器交错输出 `delta(lang="zh"\|"en")`，中文首段完成后 ~1.5–2.5s 即刻同步流出英文且全程保持结构/表格 1:1 镜像与右侧零跳号；② 主站 `SearchPortalView.vue` 与 Vue 2 集成页 `RegWikiSearchPage.vue` 1:1 同步双栏独立打字光标、首段等待文案及增量 `meta` 引用保留；③ 后端自动化回归增至 25 项全绿。 |
| 2026-12-02 | v0.11.0 | 多人使用监控与搜索审计系统（按日 JSONL + 后台可视化看板 + CSV 导出） | 面向测试/生产服务器多人共享场景补齐可观测与运营分析能力：① 新增 `audit_service.py` 与 `/api/audit/summary`、`/api/audit/events`、`/api/audit/export`（全部 `require_admin` 鉴权），按日追加写入 `vault/.audit/events-YYYY-MM-DD.jsonl`（默认保留 90 天自动滚动清理，写盘异常绝不阻断搜索，`read_vault_file` 对 `.audit/` 与 `.index/` 返回 403），覆盖用户搜索（IP、入口来源、可选用户标识、提问、双语/缓存、未命中盲区 `empty_hit`/限流/中断/异常、命中法规、耗时与 Token、120 字摘要）、原件下载与后台登录/写操作安全审计（严禁落盘口令明文）；② 管理后台新增「使用监控与审计（`AuditView.vue`）」与设置页热开关（KPI 卡片、热门搜索/未命中盲区/活跃 IP 三榜、多维分页明细与 UTF-8 BOM 防公式注入 CSV 导出）；③ 主站与 Vue 2 集成页同步附带 `X-RegWiki-Source`，Vue 2 页新增可选 `userLabel` prop 透传当前用户；后端回归增至 26 项全绿。 |
| 2026-12-02 | v0.12.0 | 企业级 LLMWiki 可控知识回补闭环（问答沉淀专题页 + 0 Token 别名回补 + 过期巡检） | 在严控合规幻觉风险的前提下落地标准 LLMWiki 知识复利闭环：① 新增 `writeback_service.py` 与 3 个管理员鉴权接口（`/api/wiki/writeback/draft`、`/commit`、`/alias`），内置 4 道防污染护栏：强制沿引用页向上继承真实 `raw/*.md`（无源/空命中拒绝回补）、零成本事实锚点核验、相似专题防建重与合并 Diff、入库前自动备份 `.snapshots/` 支持一键回滚，并支持单页增量向量同步；② `linter_service.py` 新增 `stale_writeback_source` 巡检，底层原件发生版本替代/修订时自动提醒复核 `origin: query_writeback` 专题页；③ 新增白盒审阅弹窗 `WritebackDialog.vue`，打通 `QueryView`「沉淀为专题百科」与 `AuditView` 热门/盲区榜「补别名 / 去沉淀 / 去导入」完整闭环；后端回归增至 27 项全绿。 |
