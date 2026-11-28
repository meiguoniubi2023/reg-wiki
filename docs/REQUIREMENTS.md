# RegWiki 企业法规知识库 — 需求规格与变更维护文档

> **维护铁律（活文档与双端同步规范）**：
> 1. 本文档与 [DESIGN.md](./DESIGN.md) 为项目长期维护的核心真相文档。**今后任何新增需求、功能修改、接口变更或架构优化，必须在代码修改的同一轮同步更新本文档的「功能状态矩阵」与「需求变更日志」。**
> 2. **前台首页双端同步铁律**：凡修改主站搜索首页（`frontend/src/views/SearchPortalView.vue` 的视觉样式、场景卡、流式协议、溯源抽屉交互或接口字段），**必须在同一轮同步更新 Vue 2 零依赖外部集成单页 `integrations/vue2/RegWikiSearchPage.vue`**，确保外部业务系统集成版始终与主站一致。

---

## 1. 业务背景与目标范围

1. **知识规模**：企业内部法规知识库，首期范围限定在 **200 条核心法规** 及对应附件材料（Word 解读报告、PDF/PPT 附件、合规案例）。
2. **多源数据接入**：
   * 来源包括内部法规解读与合规义务平台按需导出的 **Excel**（**字段不可写死**，源系统字段可能随时新增、修改或删除），以及普通 **Word (`.docx`)、PDF (`.pdf`)、PPT (`.pptx`)** 文档与案例。
3. **核心用户价值**：
   * 智能化、精准搜索，**严格以内部法规知识库为主依据**，禁止凭模型记忆编造内部未收录条款；
   * 识别业务人员**口语化/大白话提问**；
   * 回答可点击查看**引用来源**并穿透回溯原始文件。
4. **架构与技术栈基线**：
   * 严格遵循 **Karpathy 标准 LLMWiki 架构**（`raw/` 只读层 + `wiki/` 五类标准目录 `summaries / entities / concepts / comparisons / syntheses` + `SCHEMA.md` 契约 + `init → ingest → compile → index → query/lint` 流水线）；
   * 前端采用 **Vue 3 + Element Plus** 成熟组件库，后端采用 **Python FastAPI**；
   * 一期暂不考虑权限与密级隔离，聚焦快速跑通完整智能查询与后台编译治理闭环。

---

## 2. 功能需求清单与当前实现状态

| 编号 | 需求模块 | 核心需求描述 | 当前状态 | 对应实现位置 |
| :--- | :--- | :--- | :---: | :--- |
| **FR-01** | 标准三层知识库初始化 | 一键幂等初始化 `SCHEMA.md`、`raw/`、`wiki/`（五类目录 + `index.md` + `error_book.md` + `log/`） | ✅ 已上线 | `backend/app/init_repo.py` |
| **FR-02** | 多源确定性摄入 (`ingest`) | 支持上传 `.xlsx`（无固定字段动态列 + 合并单元格展开）、`.docx`、`.pdf`、`.pptx`、`.md`、`.txt`，SHA256 去重，原件以 `kind: ref` 存 `raw/files/` | ✅ 已上线 | `backend/app/ingest.py`<br/>`frontend/src/views/PipelineView.vue` |
| **FR-03** | LLM Wiki 增量编译 (`compile`) | 依据 `SCHEMA.md` 与 `index.md` 自动拆解并增量融合五类 Wiki 页面；两阶段「轻量规划 → 并发纯 Markdown 写页」防截断；自动更新 `index.md` 与日日志 | ✅ 已上线 | `backend/app/compiler.py` |
| **FR-04** | Wiki 混合图索引 (`index`) | 建在 `wiki/` 编译产物之上：中文 BM25（标题与口语别名 3x 加权）+ `[[Wikilink]]` 正反向 2 跳加权图 + Doubao 2048 维向量 → RRF 融合 | ✅ 已上线 | `backend/app/indexer.py` |
| **FR-05** | 口语化精准问答与溯源 (`query`) | 识别大白话提问（结合 `index.md` 与 `aliases` 改写路由）、`token_budget` 裁剪、严格内部库依据防幻觉、输出可点击 `[[Page Title]]` 并穿透下载原始文件 | ✅ 已上线 | `backend/app/query.py`<br/>`frontend/src/views/QueryView.vue` |
| **FR-06** | 质量巡检与在线微调 (`lint`) | 6 项确定性结构校验（Frontmatter、断链、孤立页、超链接 >2 次、引用已废止页、`contested` 矛盾）+ 可选 LLM 语义巡检写入 `error_book.md`；支持后台在线编辑 `wiki/*.md` 与 `SCHEMA.md` | ✅ 已上线 | `backend/app/linter.py`<br/>`frontend/src/views/WikiBrowserView.vue` |
| **FR-07** | 文档安全删除 | 支持删除 `raw/` 原始资料（可选联动清理独占 Wiki 页面）及删除五类目录下单篇 Wiki 页面；受保护控制文件（`SCHEMA.md`/`index.md`/`error_book.md`/`log/`）拦截禁止删除 | ✅ 已上线 | `backend/app/main.py`<br/>`PipelineView.vue` / `WikiBrowserView.vue` |
| **FR-08** | 运维启停与多机内网便携部署 | 提供 Windows 一键启动/重启与停止脚本；所有模型与网络参数（`APP_MODE=dev|prod`、`BIND_HOST`、`BACKEND_PORT`、`FRONTEND_PORT`、`PUBLIC_HOST`）统一由本地 `backend/.env` 管理，支持内网自定义 IP/端口、自动探测本机局域网 IP、`prod` 单端口前后端合一托管与后台一键测试模型连通性 | ✅ 已上线 | `start.bat` / `start.ps1`<br/>`stop.bat` / `stop.ps1`<br/>`backend/app/main.py`<br/>`SettingsView.vue` |
| **FR-09** | Raw 原始资料库视角 | 提供独立的 Layer 1 原始资料浏览视角：支持按格式/编译状态筛选、按 Sheet/页码章节快捷跳转、跨全部原件与单文档内逐字关键词兜底检索、以及 **Raw → Wiki 血缘反查**双向跳转 | ✅ 已上线 | `backend/app/main.py` (`/api/raw/detail`, `/api/raw/search`)<br/>`frontend/src/views/RawLibraryView.vue` |
| **FR-10** | 跨表结构化明细精准下钻问答 | 支持口语条款号归一化（`第12条` / `第十二条` ⇄ `Art.12`，词边界精准匹配防误中 `Art.120`）；问答时沿 Wiki `sources` 自动下钻 `raw/` 多 Sheet 表格明细行并执行 1 跳跨表联查（支持 `章节 ⇄ 合规义务` 多对多零遗漏精准作答，零硬编码列名） | ✅ 已上线 | `backend/app/raw_drilldown.py`<br/>`backend/app/query.py`<br/>`frontend/src/views/QueryView.vue` |
| **FR-11** | 独立前台员工 AI 智搜首页 | 面向最终用户的极简同页 AI 法规搜索首页：单搜索框不跳页原地展开单栏清爽结果、行内轻角标与底部来源胶囊、点击按需滑出右侧溯源抽屉（查看原始 Excel 命中行/下载原件/查看 Wiki）；右上角一键切换至管理后台 | ✅ 已上线 | `frontend/src/views/SearchPortalView.vue`<br/>`frontend/src/App.vue` |
| **FR-12** | PPT/PDF 复杂页视觉多模态向量（二期规划） | 对含流程图/复杂表格的 PPT Slide 与 PDF 页面渲染页图，调用 `doubao-embedding-vision-251215` 图文联合向量化 | ⏳ 待规划 | 二期迭代 |
| **FR-13** | Git 版本 Diff 审阅门禁与回滚（二期规划） | 引入 `v-code-diff` 发布前人工审阅草稿与历史版本一键回滚 | ⏳ 待规划 | 二期迭代 |
| **FR-14** | 批量/定时增量同步与评测回归（二期规划） | 支持一键批量编译多份 `raw/`、内置口语黄金评测集自动跑分、对接内部平台 API | ⏳ 待规划 | 二期迭代 |

---

## 3. 非功能与安全约束基线

* **NFR-01（密钥零明文安全红线）**：模型密钥统一通过操作系统环境变量 **`ARK_API_KEY`** 注入，严禁在代码、前端表单、日志或 `.env` 文件中明文存储或回传密钥。
* **NFR-02（模型与网络配置唯一真源）**：
  * Git 跟踪代码（`backend/app/core/config.py`）与模板（`backend/.env.example`）严禁硬编码具体商业模型名、供应商地址或本机 `127.0.0.1` 地址；
  * 对话/编译模型（`LLM_BASE_URL` / `LLM_MODEL`）、语义向量模型（`EMBEDDING_BASE_URL` / `EMBEDDING_MODEL`）及网络部署参数（`APP_MODE` / `BIND_HOST` / `BACKEND_PORT` / `FRONTEND_PORT` / `PUBLIC_HOST`）全部收敛至本地私有 `backend/.env` 单点配置，支持任意内网机器迁移与自由切换端口。
* **NFR-03（本地运行环境兼容）**：后端兼容 Python 3.11+；前端锁定 Vite 4.5 + Vue 3.4 + Element Plus 2.7，完整兼容本地 Node.js v16.20 环境。
* **NFR-04（法规防幻觉底线）**：严禁编造原始资料中不存在的生效日期、条文编号或处罚金额；缺失字段必须如实声明不作推断。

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
