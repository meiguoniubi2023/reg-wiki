<template>
  <div class="settings-console" v-loading="loading">
    <!-- 1. Sticky Compact Command Bar (1-Line Live Health + Single Global Save + Dirty State) -->
    <div class="command-bar">
      <div class="cmd-health">
        <span class="health-pill" :class="usage?.circuit_open ? 'is-danger' : 'is-ok'">
          <span class="pill-dot" />
          {{ usage?.circuit_open ? '今日额度已熔断' : '运行正常' }}
        </span>
        <span class="health-metric">
          <span class="m-k">模型</span>
          <strong :class="configInfo?.llm_configured ? 'text-ok' : 'text-warn'">
            {{ configInfo?.llm_configured ? '已就绪' : '待配密钥' }}
          </strong>
        </span>
        <span class="health-sep" />
        <span class="health-metric">
          <span class="m-k">原件</span>
          <strong>{{ status?.raw_count ?? 0 }}</strong>
          <span class="m-sub">/ {{ form.max_raw_docs > 0 ? form.max_raw_docs : '∞' }}</span>
        </span>
        <span class="health-sep" />
        <span class="health-metric">
          <span class="m-k">今日调用</span>
          <strong>{{ usage?.calls ?? 0 }}</strong>
          <span class="m-sub">/ {{ form.daily_llm_call_limit > 0 ? form.daily_llm_call_limit : '∞' }}</span>
        </span>
        <span class="health-sep" />
        <span class="health-metric">
          <span class="m-k">回答风格</span>
          <strong>{{ activePreset?.name || form.query_style_preset }}</strong>
        </span>
      </div>

      <div class="cmd-actions">
        <template v-if="totalDirtyCount > 0">
          <span class="dirty-badge">
            <span class="dirty-dot" />
            有 {{ totalDirtyCount }} 项未保存
          </span>
          <el-button size="small" @click="discardChanges">放弃修改</el-button>
        </template>
        <el-button
          :type="totalDirtyCount > 0 ? 'primary' : 'default'"
          size="small"
          :loading="saving"
          @click="handleSave"
        >
          {{ totalDirtyCount > 0 ? '保存并立即生效' : '保存配置' }}
        </el-button>
      </div>
    </div>

    <!-- 2. Focused 4-Tab Segmented Navigation -->
    <div class="tab-nav-wrap" role="tablist" aria-label="系统配置分组">
      <button
        v-for="tab in navTabs"
        :key="tab.id"
        type="button"
        role="tab"
        :aria-selected="activeTab === tab.id"
        class="tab-nav-btn"
        :class="{ 'is-active': activeTab === tab.id }"
        @click="activeTab = tab.id"
      >
        <span class="tab-icon" aria-hidden="true">{{ tab.icon }}</span>
        <span class="tab-label">{{ tab.label }}</span>
        <span v-if="dirtyCountByTab[tab.id] > 0" class="tab-dirty-dot" :title="`该分组有 ${dirtyCountByTab[tab.id]} 项未保存修改`" />
      </button>
    </div>

    <!-- 3. Single-Screen Focused Content Area -->
    <el-form :model="form" label-position="top" size="default" class="settings-form-root">
      <!-- ==================== TAB 1: AI 模型与接入 ==================== -->
      <div v-show="activeTab === 'models'" class="tab-panel">
        <!-- Compact 1-Line Secret Custody Strip -->
        <div class="key-strip" :class="configInfo?.llm_configured ? 'is-ok' : 'is-warn'">
          <div class="key-strip-left">
            <span class="key-badge">{{ configInfo?.llm_configured ? '✓ 密钥托管正常' : '⚠ 未检测到密钥' }}</span>
            <span class="key-detail">
              问答：<strong>{{ configInfo?.llm_key_source || '检测中...' }}</strong>
              <span class="key-sep">·</span>
              向量：<strong>{{ configInfo?.embedding_key_source || '检测中...' }}</strong>
            </span>
          </div>
          <el-tooltip
            content="API Key 严格从系统环境变量（LLM_API_KEY / EMBEDDING_API_KEY / ARK_API_KEY）动态读取，永不落盘至 .env 或前端。跨厂商换模型需更新环境变量并重启服务。"
            placement="top"
          >
            <span class="info-trigger">环境变量说明 ?</span>
          </el-tooltip>
        </div>

        <div class="two-col-grid">
          <!-- Left Card: Dialogue / Compile Engine -->
          <el-card shadow="never" class="clean-card">
            <template #header>
              <div class="card-head">
                <div class="card-head-title">
                  <span class="card-title">问答与百科生成引擎</span>
                  <el-tag size="small" type="primary" effect="plain">核心必填</el-tag>
                </div>
                <el-tooltip
                  content="标准 OpenAI 兼容网关请写至 /chat/completions 结尾；仅填根路径时默认拼接 /responses 走 Responses API。"
                  placement="top"
                >
                  <span class="info-trigger">协议说明 ?</span>
                </el-tooltip>
              </div>
            </template>

            <el-form-item label="接口地址 (LLM_BASE_URL)">
              <el-input v-model="form.llm_base_url" placeholder="例如：https://api.example.com/v1/chat/completions" />
              <div class="short-hint">标准 OpenAI 兼容网关请以 <code>/chat/completions</code> 结尾</div>
            </el-form-item>

            <el-form-item label="模型标识 (LLM_MODEL)">
              <el-input v-model="form.llm_model" placeholder="请输入对话与编译模型标识 (Model ID)" />
            </el-form-item>

            <el-form-item label="单次问答参考上下文预算 (Tokens)" class="mb-0">
              <div class="inline-field">
                <el-input-number v-model="form.token_budget" :min="2000" :max="64000" :step="1000" />
                <span class="short-hint">单次送入模型的法规正文参考上限</span>
              </div>
            </el-form-item>
          </el-card>

          <!-- Right Card: Optional Semantic Embedding Engine -->
          <el-card shadow="never" class="clean-card">
            <template #header>
              <div class="card-head">
                <div class="card-head-title">
                  <span class="card-title">语义检索向量引擎</span>
                  <el-tag size="small" type="info" effect="plain">可选增强</el-tag>
                </div>
                <el-tooltip
                  content="标准 OpenAI 兼容向量接口请写至 /embeddings 结尾；仅填根路径默认走 /embeddings/multimodal。更换不同向量模型保存后，到知识库点一次「刷新搜索索引」即自动全量重算。"
                  placement="top"
                >
                  <span class="info-trigger">换模型说明 ?</span>
                </el-tooltip>
              </div>
            </template>

            <el-form-item label="接口地址 (EMBEDDING_BASE_URL)">
              <el-input v-model="form.embedding_base_url" placeholder="留空则自动降级为 BM25 + 关联图检索" />
              <div class="short-hint">标准 OpenAI 兼容接口请以 <code>/embeddings</code> 结尾</div>
            </el-form-item>

            <el-form-item label="模型标识 (EMBEDDING_MODEL)" class="mb-0">
              <el-input v-model="form.embedding_model" placeholder="请输入语义向量模型标识 (Model ID)" />
              <div class="short-hint">更换模型后点击「刷新搜索索引」自动识别并全量重算，无需删缓存</div>
            </el-form-item>
          </el-card>
        </div>

        <!-- Dedicated Single Model Connectivity Diagnostic Card -->
        <el-card shadow="never" class="clean-card mt-14">
          <div class="diag-bar">
            <div>
              <div class="card-title">模型连通性实时探测</div>
              <div class="short-hint" style="margin-top: 2px;">
                先保存最新地址与模型标识，再发起实测；将同步检测对话模型与向量模型（含向量维度）。
              </div>
            </div>
            <el-button type="success" plain :loading="testing" @click="handleTest">
              测试模型连通性
            </el-button>
          </div>

          <div v-if="testRes" class="two-col-grid mt-12">
            <el-alert
              :type="testRes.llm.ok ? 'success' : 'error'"
              :closable="false"
              show-icon
              :title="`问答 / 编译引擎：${testRes.llm.message}`"
            />
            <el-alert
              :type="testRes.embedding.ok ? 'success' : 'warning'"
              :closable="false"
              show-icon
              :title="`语义向量引擎：${testRes.embedding.message}`"
            />
          </div>
        </el-card>
      </div>

      <!-- ==================== TAB 2: 回答风格与防乱答 ==================== -->
      <div v-show="activeTab === 'output'" class="tab-panel">
        <!-- Focused Output Control Toolbar + Collapsible Hard Guardrails -->
        <el-card shadow="never" class="clean-card mb-14">
          <div class="output-toolbar">
            <div class="guard-shield-summary">
              <span class="shield-badge">🛡 核心合规底线已锁死</span>
              <span class="short-hint">内部唯一依据 · 禁编造 · 强制蓝字溯源 · 废止过滤 · 双语策略热切换</span>
              <el-button link type="primary" size="small" @click="showGuardDetails = !showGuardDetails">
                {{ showGuardDetails ? '收起' : '查看详情' }}
              </el-button>
            </div>

            <div class="tool-btn-row">
              <el-button type="primary" plain size="small" @click="openPreviewDialog">
                沙箱试问预览
              </el-button>

              <el-dropdown
                v-if="outputHistory.length > 0"
                trigger="click"
                @command="handleRollbackSnapshot"
              >
                <el-button size="small" type="warning" plain :loading="rollingBack">
                  撤销至上一版 ({{ outputHistory.length }}) ▾
                </el-button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item
                      v-for="(snap, idx) in outputHistory"
                      :key="snap.snapshot_id"
                      :command="snap.snapshot_id"
                    >
                      <div class="hist-item">
                        <div class="hist-head">
                          <strong>{{ idx === 0 ? '上一版' : `历史 #${idx + 1}` }}</strong>
                          <span>{{ formatLocalMinute(snap.saved_at) }}</span>
                        </div>
                        <div class="hist-sub">{{ snap.summary }}</div>
                      </div>
                    </el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>

              <el-button size="small" type="danger" plain :loading="resetting" @click="handleResetOutputDefaults">
                恢复系统默认
              </el-button>
            </div>
          </div>

          <div v-if="showGuardDetails" class="guard-details-box">
            后端将 System Prompt 硬拆为「不可篡改的核心合规铁律段」与「下方可调表达层」：无论预设、双语策略或补充规则如何修改，系统始终强制仅依据内部法规库与原始台账作答、保留 <code>[[资料标题]]</code> 精确溯源并自动剥离死链，同时过滤已废止法规。
          </div>

          <!-- 5 Curated Enterprise Presets -->
          <div class="section-row-head mt-14">
            <span class="sub-heading">场景风格预设（推荐直接选用预设）</span>
            <div class="section-row-ops" v-if="activePreset">
              <el-button link type="primary" size="small" @click="applyPresetRecommendedParams">
                套用推荐参数 (temp={{ activePreset.recommended_temperature }}, max={{ activePreset.recommended_max_tokens }})
              </el-button>
              <el-button link type="info" size="small" @click="showSamplePreview = !showSamplePreview">
                {{ showSamplePreview ? '收起效果样例' : '查看「' + activePreset.name + '」样例 ▾' }}
              </el-button>
            </div>
          </div>

          <div class="preset-grid">
            <button
              v-for="preset in stylePresets"
              :key="preset.id"
              type="button"
              class="preset-card"
              :class="{ 'is-active': form.query_style_preset === preset.id }"
              @click="selectPreset(preset)"
            >
              <div class="preset-card-top">
                <strong class="preset-name">{{ preset.name }}</strong>
                <span class="preset-tag">
                  {{ form.query_style_preset === preset.id ? '✓ 当前' : preset.tag }}
                </span>
              </div>
              <div class="preset-desc">{{ preset.description }}</div>
            </button>
          </div>

          <div v-if="activePreset && showSamplePreview" class="preset-sample-drawer">
            <div class="sample-drawer-cap">
              「{{ activePreset.name }}」×「{{ form.query_citation_display === 'compact' ? '极简数字角标' : '完整资料标题标签' }}」静态排版样例（点击右上角「沙箱试问预览」可用真实法规库实测）
            </div>
            <div
              class="markdown-body preset-sample-body"
              v-html="renderWikiMarkdown(activePreset.sample_preview, sampleCiteIndexMap, form.query_citation_display)"
            />
          </div>

          <!-- Citation Display Mode Switcher (Reversible Hot-Switch) -->
          <div class="bilingual-mode-section">
            <div class="section-row-head">
              <span class="sub-heading">正文引用呈现方式（免重启热切换 · 随时可一键切回）</span>
              <span class="short-hint">控制前台搜索正文中 [[资料标题]] 的呈现形态，切换保存后全站即刻生效</span>
            </div>
            <div class="bilingual-mode-grid">
              <button
                v-for="opt in citationDisplayOptions"
                :key="opt.id"
                type="button"
                class="preset-card bilingual-mode-card"
                :class="{ 'is-active': form.query_citation_display === opt.id }"
                @click="form.query_citation_display = opt.id"
              >
                <div class="preset-card-top">
                  <div class="bm-title-group">
                    <strong class="preset-name">{{ opt.name }}</strong>
                    <code class="bm-code">{{ opt.id }}</code>
                  </div>
                  <span class="preset-tag">
                    {{ form.query_citation_display === opt.id ? '✓ 当前生效' : opt.tag }}
                  </span>
                </div>
                <div class="preset-desc">{{ opt.description }}</div>
              </button>
            </div>
          </div>

          <!-- Bilingual English Generation Mode Switcher -->
          <div class="bilingual-mode-section">
            <div class="section-row-head">
              <span class="sub-heading">双语搜索英文生成策略（支持免重启热切换对比）</span>
              <span class="short-hint">切换保存后立即自动清空热点问答缓存，首页「中/EN 双语搜索」即时生效</span>
            </div>
            <div class="bilingual-mode-grid">
              <button
                v-for="opt in bilingualModeOptions"
                :key="opt.id"
                type="button"
                class="preset-card bilingual-mode-card"
                :class="{ 'is-active': form.query_bilingual_mode === opt.id }"
                @click="form.query_bilingual_mode = opt.id"
              >
                <div class="preset-card-top">
                  <div class="bm-title-group">
                    <strong class="preset-name">{{ opt.name }}</strong>
                    <code class="bm-code">{{ opt.id }}</code>
                  </div>
                  <span class="preset-tag">
                    {{ form.query_bilingual_mode === opt.id ? '✓ 当前生效' : opt.tag }}
                  </span>
                </div>
                <div class="preset-desc">{{ opt.description }}</div>
              </button>
            </div>
          </div>
        </el-card>

        <!-- Balanced 2-Column Bounded Controls -->
        <div class="two-col-grid">
          <el-card shadow="never" class="clean-card">
            <template #header>
              <div class="card-head">
                <span class="card-title">程序硬门禁与拒答文案</span>
                <span class="card-meta">0 Token 确定性拦截</span>
              </div>
            </template>

            <el-form-item>
              <template #label>
                <span class="label-with-tip">
                  无意义 / 乱码输入前置拦截
                  <el-tooltip
                    content="自动拦截 666666、???、aaaaaa、123456 等无义输入（0 LLM 调用、不扣每日预算、0 无关引用）；自动放行 PPWR、PFAS、第12条、2025/40 等有效短词。"
                    placement="top"
                  >
                    <span class="q-mark">?</span>
                  </el-tooltip>
                </span>
              </template>
              <div class="switch-inline">
                <el-switch v-model="form.query_nonsense_guard_enabled" />
                <span class="switch-label">
                  {{ form.query_nonsense_guard_enabled ? '已开启（拦截乱码，放行短法规词）' : '已关闭' }}
                </span>
              </div>
            </el-form-item>

            <el-form-item label="向量相关性最低门槛（0.25 ~ 0.65）">
              <div class="slider-row">
                <el-slider
                  v-model="form.query_min_vector_sim"
                  :min="0.25"
                  :max="0.65"
                  :step="0.01"
                  style="flex: 1; min-width: 120px;"
                />
                <el-input-number
                  v-model="form.query_min_vector_sim"
                  :min="0.25"
                  :max="0.65"
                  :step="0.02"
                  :precision="2"
                  size="small"
                  style="width: 102px;"
                />
              </div>
              <div class="pill-row">
                <button type="button" class="mini-pill" :class="{ active: form.query_min_vector_sim === 0.25 }" @click="form.query_min_vector_sim = 0.25">宽松 0.25</button>
                <button type="button" class="mini-pill" :class="{ active: form.query_min_vector_sim === 0.32 }" @click="form.query_min_vector_sim = 0.32">标准 0.32</button>
                <button type="button" class="mini-pill" :class="{ active: form.query_min_vector_sim === 0.42 }" @click="form.query_min_vector_sim = 0.42">严格 0.42</button>
              </div>
            </el-form-item>

            <el-form-item label="未命中知识库时的标准拒答话术（留空用系统默认）" class="mb-0">
              <el-input
                v-model="form.query_refusal_message"
                type="textarea"
                :rows="2"
                maxlength="200"
                show-word-limit
                placeholder="默认：当前企业内部法规知识库暂未收录与该问题直接相关的资料..."
              />
            </el-form-item>
          </el-card>

          <el-card shadow="never" class="clean-card">
            <template #header>
              <div class="card-head">
                <span class="card-title">生成参数与补充表达要求</span>
                <span class="card-meta">仅调控排版与语气</span>
              </div>
            </template>

            <div class="sub-grid-2">
              <el-form-item label="回答随机性 Temperature（0.0 ~ 0.5）">
                <div class="slider-row">
                  <el-slider
                    v-model="form.query_temperature"
                    :min="0"
                    :max="0.5"
                    :step="0.05"
                    style="flex: 1; min-width: 90px;"
                  />
                  <el-input-number
                    v-model="form.query_temperature"
                    :min="0"
                    :max="0.5"
                    :step="0.05"
                    :precision="2"
                    size="small"
                    style="width: 96px;"
                  />
                </div>
                <div class="short-hint">0.0 最稳定严谨，上限硬锁 0.5</div>
              </el-form-item>

              <el-form-item label="单次回答最大长度 (Tokens)">
                <el-input-number
                  v-model="form.query_max_output_tokens"
                  :min="1024"
                  :max="8192"
                  :step="256"
                  class="full-num"
                />
                <div class="short-hint">精简建议 1200，深度建议 4096</div>
              </el-form-item>
            </div>

            <el-form-item label="补充表达要求（可选，≤ 500 字）" class="mb-0">
              <el-input
                v-model="form.query_custom_rules"
                type="textarea"
                :rows="3"
                maxlength="500"
                show-word-limit
                placeholder="例如：涉及截止日期与罚款比例一律加粗；末尾附一句执行提醒。"
              />
              <div class="pill-row">
                <span class="short-hint">快捷插入：</span>
                <button
                  v-for="chip in customRuleChips"
                  :key="chip"
                  type="button"
                  class="mini-pill"
                  @click="appendCustomRule(chip)"
                >
                  + {{ chip }}
                </button>
              </div>
            </el-form-item>
          </el-card>
        </div>
      </div>

      <!-- ==================== TAB 3: 前台门户配置 ==================== -->
      <div v-show="activeTab === 'portal'" class="tab-panel">
        <!-- Card 1: Portal Texts & Multi-Language Presets -->
        <el-card shadow="never" class="clean-card mb-14">
          <template #header>
            <div class="card-head">
              <div class="card-head-title">
                <span class="card-title">前台搜索页文案与多国语言配置</span>
                <el-tag v-if="portalTextsDirty" size="small" type="warning" effect="plain">有未保存改动</el-tag>
              </div>
              <div class="tool-btn-row">
                <el-button
                  v-for="preset in portalTextPresets"
                  :key="preset.id"
                  size="small"
                  plain
                  @click="applyPortalTextPreset(preset)"
                >
                  套用 {{ preset.name }}
                </el-button>
                <el-button
                  size="small"
                  type="primary"
                  :loading="savingPortalTexts"
                  :disabled="!portalTextsDirty"
                  @click="handleSavePortalTexts"
                >
                  保存搜索页文案
                </el-button>
              </div>
            </div>
          </template>

          <div class="wn-intro-tip">
            面向不同国家/地区用户，可先点击上方一键套用「简体中文」「English」或「中英双语」模板，再按业务口径逐项微调。保存后前台搜索页免重启即时生效；顶部眉标、副标题、底部信任条与免责声明支持留空以隐藏对应区块。
          </div>

          <div class="pt-group">
            <div class="pt-group-title">A. 首页抬头与资料数标签</div>
            <div class="pt-grid">
              <div class="pt-field span-2">
                <label>顶部小眉标（留空隐藏）</label>
                <el-input v-model="portalTextsForm.hero_eyebrow" size="small" maxlength="120" />
              </div>
              <div class="pt-field">
                <label>主标题前半</label>
                <el-input v-model="portalTextsForm.hero_title" size="small" maxlength="60" />
              </div>
              <div class="pt-field">
                <label>主标题高亮后半</label>
                <el-input v-model="portalTextsForm.hero_title_accent" size="small" maxlength="60" />
              </div>
              <div class="pt-field">
                <label>副标题口号（留空隐藏）</label>
                <el-input v-model="portalTextsForm.hero_subtitle" size="small" maxlength="120" />
              </div>
              <div class="pt-field">
                <label>已收录资料胶囊（使用 <code>{count}</code> 占位数字）</label>
                <el-input v-model="portalTextsForm.corpus_badge_template" size="small" maxlength="60" />
              </div>
            </div>
          </div>

          <div class="pt-group">
            <div class="pt-group-title">B. 搜索栏、推荐区与底部信任条</div>
            <div class="pt-grid">
              <div class="pt-field span-2">
                <label>搜索框占位提示文字</label>
                <el-input v-model="portalTextsForm.search_placeholder" size="small" maxlength="200" />
              </div>
              <div class="pt-field">
                <label>主搜索按钮</label>
                <el-input v-model="portalTextsForm.search_btn" size="small" maxlength="32" />
              </div>
              <div class="pt-field">
                <label>双语搜索按钮</label>
                <el-input v-model="portalTextsForm.bilingual_btn" size="small" maxlength="32" />
              </div>
              <div class="pt-field">
                <label>停止生成按钮</label>
                <el-input v-model="portalTextsForm.stop_btn" size="small" maxlength="24" />
              </div>
              <div class="pt-field">
                <label>推荐场景区小标题</label>
                <el-input v-model="portalTextsForm.scenarios_label" size="small" maxlength="80" />
              </div>
              <div class="pt-field span-2">
                <label>底部信任说明 1 / 2 / 3（留空自动隐藏对应项）</label>
                <div class="pt-trust-inputs">
                  <el-input v-model="portalTextsForm.trust_item_1" size="small" maxlength="120" placeholder="信任说明 1" />
                  <el-input v-model="portalTextsForm.trust_item_2" size="small" maxlength="120" placeholder="信任说明 2" />
                  <el-input v-model="portalTextsForm.trust_item_3" size="small" maxlength="120" placeholder="信任说明 3" />
                </div>
              </div>
            </div>
          </div>

          <div class="pt-group">
            <div class="pt-group-title">C. 导航与右下角悬浮按钮</div>
            <div class="pt-grid pt-grid-4">
              <div class="pt-field">
                <label>搜索栏旁返回按钮</label>
                <el-input v-model="portalTextsForm.back_home_short" size="small" maxlength="32" />
              </div>
              <div class="pt-field">
                <label>右下角悬浮返回按钮</label>
                <el-input v-model="portalTextsForm.back_home_float" size="small" maxlength="40" />
              </div>
              <div class="pt-field">
                <label>右下角试用说明按钮</label>
                <el-input v-model="portalTextsForm.welcome_btn" size="small" maxlength="32" />
              </div>
              <div class="pt-field">
                <label>右下角管理后台按钮</label>
                <el-input v-model="portalTextsForm.admin_btn" size="small" maxlength="32" />
              </div>
            </div>
          </div>

          <div class="pt-group">
            <div class="pt-group-title">D. 结果页、侧栏标题与反馈免责声明</div>
            <div class="pt-grid">
              <div class="pt-field span-2">
                <label>检索加载中提示</label>
                <el-input v-model="portalTextsForm.loading_status" size="small" maxlength="160" />
              </div>
              <div class="pt-field span-2">
                <label>底部免责声明（留空隐藏）</label>
                <el-input v-model="portalTextsForm.disclaimer" size="small" maxlength="200" />
              </div>
              <div class="pt-field">
                <label>反馈引导语</label>
                <el-input v-model="portalTextsForm.feedback_prompt" size="small" maxlength="60" />
              </div>
              <div class="pt-field pt-inline-pair">
                <div>
                  <label>赞按钮</label>
                  <el-input v-model="portalTextsForm.feedback_up" size="small" maxlength="32" />
                </div>
                <div>
                  <label>踩/纠错按钮</label>
                  <el-input v-model="portalTextsForm.feedback_down" size="small" maxlength="32" />
                </div>
              </div>
              <div class="pt-field pt-inline-triple span-2">
                <div>
                  <label>复制按钮</label>
                  <el-input v-model="portalTextsForm.copy_btn" size="small" maxlength="32" />
                </div>
                <div>
                  <label>复制双语按钮</label>
                  <el-input v-model="portalTextsForm.copy_bilingual_btn" size="small" maxlength="40" />
                </div>
                <div>
                  <label>清空结果按钮</label>
                  <el-input v-model="portalTextsForm.clear_btn" size="small" maxlength="32" />
                </div>
              </div>
              <div class="pt-field pt-inline-triple span-2">
                <div>
                  <label>侧栏：引用依据</label>
                  <el-input v-model="portalTextsForm.side_sources_title" size="small" maxlength="40" />
                </div>
                <div>
                  <label>侧栏：回答目录</label>
                  <el-input v-model="portalTextsForm.side_toc_title" size="small" maxlength="40" />
                </div>
                <div>
                  <label>侧栏：相关追问</label>
                  <el-input v-model="portalTextsForm.side_followups_title" size="small" maxlength="40" />
                </div>
              </div>
              <div class="pt-field pt-inline-pair">
                <div>
                  <label>来源徽章：原件</label>
                  <el-input v-model="portalTextsForm.source_kind_raw" size="small" maxlength="24" />
                </div>
                <div>
                  <label>来源徽章：百科</label>
                  <el-input v-model="portalTextsForm.source_kind_wiki" size="small" maxlength="24" />
                </div>
              </div>
              <div class="pt-field">
                <label>纠错提交按钮</label>
                <el-input v-model="portalTextsForm.feedback_submit_btn" size="small" maxlength="32" />
              </div>
              <div class="pt-field span-2">
                <label>纠错卡片标题</label>
                <el-input v-model="portalTextsForm.feedback_panel_title" size="small" maxlength="120" />
              </div>
              <div class="pt-field span-2">
                <label>纠错补充说明占位提示</label>
                <el-input v-model="portalTextsForm.feedback_comment_placeholder" size="small" maxlength="180" />
              </div>
            </div>
          </div>
        </el-card>

        <!-- Homepage Recommended Search Cards Editor -->
        <el-card shadow="never" class="clean-card mt-14">
          <template #header>
            <div class="card-head">
              <div class="card-head-title">
                <span class="card-title">首页推荐搜索场景配置</span>
                <el-tag size="small" type="info" effect="plain">
                  当前 {{ recQueries.length }} / 8 条
                </el-tag>
                <span v-if="recQueriesDirty" class="dirty-badge">
                  <span class="dirty-dot" />
                  推荐词未保存
                </span>
              </div>
              <div class="card-head-ops">
                <el-button
                  size="small"
                  :disabled="recQueries.length >= 8"
                  @click="addRecQuery"
                >
                  + 添加一条
                </el-button>
                <el-button size="small" plain @click="resetRecQueriesToDefault">
                  恢复默认 4 条
                </el-button>
                <el-button
                  size="small"
                  type="primary"
                  :loading="savingRecQueries"
                  @click="handleSaveRecQueries"
                >
                  保存推荐搜索
                </el-button>
              </div>
            </div>
          </template>

          <div class="short-hint" style="margin-bottom: 10px;">
            配置后同步生效于：初始首页「常见合规检索场景」卡片、结果页顶部快捷胶囊与右侧「相关追问」（推荐配 4 条呈 2×2 整齐网格；清空为 0 条则隐藏首页推荐区）。
          </div>

          <div v-if="recQueries.length" class="rec-query-list">
            <div v-for="(item, idx) in recQueries" :key="idx" class="rec-query-row">
              <span class="rec-idx">{{ idx + 1 }}</span>
              <el-select v-model="item.tone" size="small" style="width: 92px;">
                <el-option label="科技蓝" value="blue" />
                <el-option label="翠绿色" value="emerald" />
                <el-option label="紫罗兰" value="violet" />
                <el-option label="琥珀橙" value="amber" />
              </el-select>
              <el-select
                v-model="item.icon"
                size="small"
                filterable
                allow-create
                default-first-option
                style="width: 72px;"
                title="图标符号"
              >
                <el-option label="§" value="§" />
                <el-option label="✓" value="✓" />
                <el-option label="◷" value="◷" />
                <el-option label="✎" value="✎" />
                <el-option label="★" value="★" />
                <el-option label="⚖" value="⚖" />
                <el-option label="📄" value="📄" />
              </el-select>
              <el-input
                v-model="item.tag"
                size="small"
                maxlength="24"
                placeholder="场景短标签（如：条款精查）"
                style="width: 156px;"
              />
              <el-input
                v-model="item.query"
                size="small"
                maxlength="120"
                placeholder="输入点击后直接搜索的推荐提问..."
                style="flex: 1; min-width: 220px;"
              />
              <div class="rec-row-ops">
                <el-button size="small" link :disabled="idx === 0" title="上移" @click="moveRecQuery(idx, -1)">↑</el-button>
                <el-button size="small" link :disabled="idx === recQueries.length - 1" title="下移" @click="moveRecQuery(idx, 1)">↓</el-button>
                <el-button size="small" link type="danger" title="删除" @click="removeRecQuery(idx)">删除</el-button>
              </div>
            </div>
          </div>
          <el-empty
            v-else
            description="当前已清空首页推荐搜索（保存后首页将隐藏推荐卡片区，仅保留极简搜索框）"
            :image-size="48"
          />
        </el-card>

        <!-- Portal Welcome / Trial Notice Popup Config -->
        <el-card shadow="never" class="clean-card mt-14">
          <template #header>
            <div class="card-head">
              <div class="card-head-title">
                <span class="card-title">前台进入友好提示弹框（试用版说明 / 免责引导）</span>
                <el-tag size="small" :type="welcomeNoticeForm.enabled ? 'success' : 'info'" effect="plain">
                  {{ welcomeNoticeForm.enabled ? '已启用' : '已关闭' }}
                </el-tag>
                <el-tag v-if="welcomeNoticeDirty" size="small" type="warning" effect="plain">有未保存改动</el-tag>
              </div>
              <div class="tool-btn-row">
                <el-button size="small" plain @click="welcomePreviewVisible = true">预览弹框效果</el-button>
                <el-button size="small" plain @click="resetWelcomeNoticeToDefault">恢复默认模板</el-button>
                <el-button
                  size="small"
                  type="primary"
                  :loading="savingWelcomeNotice"
                  :disabled="!welcomeNoticeDirty"
                  @click="handleSaveWelcomeNotice"
                >
                  保存提示配置
                </el-button>
              </div>
            </div>
          </template>

          <div class="wn-intro-tip">
            用户进入前台搜索页时以友好弹框展示当前系统说明（例如提示处于试点试用期、说明收录边界、引导点击 👎 提意见）。保存后前台免重启热生效；若在「每天首次」或「每版仅首次」模式下修改了文案，用户下次进入会自动重新提醒一次。
          </div>

          <el-form label-width="110px" size="small" class="wn-form">
            <el-form-item label="启用弹框提示">
              <div class="wn-switch-row">
                <el-switch v-model="welcomeNoticeForm.enabled" />
                <span class="wn-hint">关闭后用户进入前台将不再自动弹出（右下角「试用说明」入口同步隐藏）</span>
              </div>
            </el-form-item>

            <el-form-item label="弹出频次">
              <el-radio-group v-model="welcomeNoticeForm.frequency" :disabled="!welcomeNoticeForm.enabled">
                <el-radio-button label="daily">每天首次进入（推荐）</el-radio-button>
                <el-radio-button label="always">每次进入都弹出</el-radio-button>
                <el-radio-button label="once">每版文案仅首次弹出</el-radio-button>
              </el-radio-group>
            </el-form-item>

            <el-form-item label="顶部小徽章">
              <el-input
                v-model="welcomeNoticeForm.badge"
                maxlength="24"
                show-word-limit
                :disabled="!welcomeNoticeForm.enabled"
                placeholder="选填，如：内部试用版说明（留空则不显示徽章）"
                style="max-width: 340px;"
              />
            </el-form-item>

            <el-form-item label="弹框标题">
              <el-input
                v-model="welcomeNoticeForm.title"
                maxlength="80"
                show-word-limit
                :disabled="!welcomeNoticeForm.enabled"
                placeholder="例如：欢迎试用企业法规智能搜索（试点版）"
                style="max-width: 560px;"
              />
            </el-form-item>

            <el-form-item label="提示正文">
              <el-input
                v-model="welcomeNoticeForm.content"
                type="textarea"
                :rows="6"
                maxlength="2000"
                show-word-limit
                :disabled="!welcomeNoticeForm.enabled"
                placeholder="支持换行、**加粗** 与 - 分点列表；建议说明当前为试用阶段、提醒核对原件并欢迎提意见"
              />
            </el-form-item>

            <el-form-item label="确认按钮文字">
              <el-input
                v-model="welcomeNoticeForm.confirm_text"
                maxlength="24"
                show-word-limit
                :disabled="!welcomeNoticeForm.enabled"
                placeholder="例如：我知道了，开始试用"
                style="max-width: 280px;"
              />
            </el-form-item>
          </el-form>
        </el-card>
      </div>

      <!-- ==================== TAB 3: 容量限流与熔断 ==================== -->
      <div v-show="activeTab === 'quotas'" class="tab-panel">
        <!-- Live Daily Usage Dashboard (Directly Paired with Quota Controls Below) -->
        <el-card shadow="never" class="clean-card mb-14">
          <template #header>
            <div class="card-head">
              <div class="card-head-title">
                <span class="card-title">今日实时用量监控 ({{ usage?.date || '今日' }})</span>
                <el-tag v-if="usage?.circuit_open" type="danger" size="small" effect="dark">⚠ 已触发熔断</el-tag>
                <el-tag v-else type="success" size="small" effect="plain">正常</el-tag>
              </div>
              <el-button size="small" @click="loadConfig">刷新用量</el-button>
            </div>
          </template>

          <div class="usage-grid">
            <div class="usage-box accent-blue">
              <div class="usage-top">
                <span class="usage-label">原始文档容量</span>
                <span v-if="form.max_raw_docs > 0" class="usage-pct">{{ calcPct(status?.raw_count ?? 0, form.max_raw_docs) }}%</span>
              </div>
              <div class="usage-val">
                <strong>{{ status?.raw_count ?? 0 }}</strong>
                <span>/ {{ form.max_raw_docs > 0 ? `${form.max_raw_docs} 份` : '不限' }}</span>
              </div>
              <el-progress
                v-if="form.max_raw_docs > 0"
                :percentage="calcPct(status?.raw_count ?? 0, form.max_raw_docs)"
                :status="calcProgressStatus(status?.raw_count ?? 0, form.max_raw_docs)"
                :stroke-width="6"
                :show-text="false"
              />
              <div v-else class="usage-sub">未限制文档上限</div>
            </div>

            <div class="usage-box accent-teal">
              <div class="usage-top">
                <span class="usage-label">今日模型调用</span>
                <span v-if="form.daily_llm_call_limit > 0" class="usage-pct">{{ calcPct(usage?.calls ?? 0, form.daily_llm_call_limit) }}%</span>
              </div>
              <div class="usage-val">
                <strong>{{ usage?.calls ?? 0 }}</strong>
                <span>/ {{ form.daily_llm_call_limit > 0 ? `${form.daily_llm_call_limit} 次` : '不限' }}</span>
              </div>
              <el-progress
                v-if="form.daily_llm_call_limit > 0"
                :percentage="calcPct(usage?.calls ?? 0, form.daily_llm_call_limit)"
                :status="calcProgressStatus(usage?.calls ?? 0, form.daily_llm_call_limit)"
                :stroke-width="6"
                :show-text="false"
              />
              <div v-else class="usage-sub">未限制每日调用</div>
            </div>

            <div class="usage-box accent-indigo">
              <div class="usage-top">
                <span class="usage-label">今日估算 Token</span>
                <span v-if="form.daily_token_budget > 0" class="usage-pct">{{ calcPct(usage?.estimated_tokens ?? 0, form.daily_token_budget) }}%</span>
              </div>
              <div class="usage-val">
                <strong>{{ formatNum(usage?.estimated_tokens ?? 0) }}</strong>
                <span>/ {{ form.daily_token_budget > 0 ? formatNum(form.daily_token_budget) : '不限' }}</span>
              </div>
              <el-progress
                v-if="form.daily_token_budget > 0"
                :percentage="calcPct(usage?.estimated_tokens ?? 0, form.daily_token_budget)"
                :status="calcProgressStatus(usage?.estimated_tokens ?? 0, form.daily_token_budget)"
                :stroke-width="6"
                :show-text="false"
              />
              <div v-else class="usage-sub">未限制每日 Token</div>
            </div>

            <div class="usage-box accent-amber">
              <div class="usage-top">
                <span class="usage-label">当前问答并发</span>
                <span class="usage-pct">实时</span>
              </div>
              <div class="usage-val">
                <strong>{{ usage?.active_concurrency ?? 0 }}</strong>
                <span>/ {{ form.max_concurrent_llm_queries > 0 ? `${form.max_concurrent_llm_queries} 并发` : '不限' }}</span>
              </div>
              <div class="usage-sub">
                问答 {{ usage?.by_category?.query ?? 0 }} 次 · 编译 {{ usage?.by_category?.compile ?? 0 }} 次
              </div>
            </div>
          </div>
        </el-card>

        <!-- Document & Upload Limits -->
        <el-card shadow="never" class="clean-card mb-14">
          <template #header>
            <div class="card-head">
              <span class="card-title">文档容量与上传限额</span>
              <span class="card-meta">填 0 表示不限制</span>
            </div>
          </template>

          <div class="three-col-grid">
            <el-form-item label="原始文档总上限 (份)" class="mb-0">
              <el-input-number v-model="form.max_raw_docs" :min="0" :max="100000" :step="10" class="full-num" />
              <div class="short-hint">同 SHA256 重复上传与版本替代不增配额</div>
            </el-form-item>

            <el-form-item label="单次批量上传上限 (份)" class="mb-0">
              <el-input-number v-model="form.max_upload_batch" :min="0" :max="500" :step="5" class="full-num" />
              <div class="short-hint">单次提交允许同时上传的最大文件数</div>
            </el-form-item>

            <el-form-item label="单文件体积上限 (MB)" class="mb-0">
              <el-input-number v-model="form.max_upload_file_mb" :min="0" :max="500" :step="10" class="full-num" />
              <div class="short-hint">超过体积的单文件将在解析前被拒绝</div>
            </el-form-item>
          </div>
        </el-card>

        <!-- Rate Limiting & Daily Circuit Breaker -->
        <el-card shadow="never" class="clean-card">
          <template #header>
            <div class="card-head">
              <span class="card-title">防刷限流与每日 Token 熔断保护</span>
              <span class="card-meta">填 0 表示不限制 · 命中缓存与 0 Token 拦截均不扣额</span>
            </div>
          </template>

          <div class="three-col-grid">
            <el-form-item label="单次提问最大字数">
              <el-input-number v-model="form.max_question_chars" :min="0" :max="10000" :step="100" class="full-num" />
              <div class="short-hint">防粘贴超长文本灌入消耗 Token</div>
            </el-form-item>

            <el-form-item label="单 IP 每分钟问答上限">
              <el-input-number v-model="form.rate_limit_query_per_min" :min="0" :max="1000" :step="2" class="full-num" />
              <div class="short-hint">按客户端 IP 滚动滑窗限流</div>
            </el-form-item>

            <el-form-item label="单 IP 每小时问答上限">
              <el-input-number v-model="form.rate_limit_query_per_hour" :min="0" :max="50000" :step="10" class="full-num" />
              <div class="short-hint">单 IP 每小时最高外调次数</div>
            </el-form-item>

            <el-form-item label="全站问答最大并发数" class="mb-0">
              <el-input-number v-model="form.max_concurrent_llm_queries" :min="0" :max="200" :step="1" class="full-num" />
              <div class="short-hint">保护上游网关免受瞬时并发冲击</div>
            </el-form-item>

            <el-form-item label="全站每日调用次数熔断" class="mb-0">
              <el-input-number v-model="form.daily_llm_call_limit" :min="0" :max="1000000" :step="100" class="full-num" />
              <div class="short-hint">含问答与编译，触线停止外调</div>
            </el-form-item>

            <el-form-item label="全站每日 Token 预算熔断" class="mb-0">
              <el-input-number v-model="form.daily_token_budget" :min="0" :max="1000000000" :step="100000" class="full-num" />
              <div class="short-hint">按日持久化，重启不丢累计</div>
            </el-form-item>
          </div>
        </el-card>
      </div>

      <!-- ==================== TAB 4: 审计与存储安全 ==================== -->
      <div v-show="activeTab === 'audit'" class="tab-panel">
        <div class="two-col-grid">
          <el-card shadow="never" class="clean-card">
            <template #header>
              <div class="card-head">
                <span class="card-title">使用监控与搜索审计日志</span>
                <span class="card-meta">按日存储于 vault/.audit/</span>
              </div>
            </template>

            <el-form-item label="开启使用审计记录">
              <div class="switch-inline">
                <el-switch v-model="form.audit_log_enabled" />
                <span class="switch-label">{{ form.audit_log_enabled ? '已开启（记录搜索、下载与后台操作）' : '已暂停记录' }}</span>
              </div>
            </el-form-item>

            <el-form-item label="审计日志自动保留天数" class="mb-0">
              <div class="inline-field">
                <el-input-number v-model="form.audit_retention_days" :min="0" :max="3650" :step="30" />
                <span class="short-hint">超期自动滚动清理，填 0 表示永久保留</span>
              </div>
            </el-form-item>
          </el-card>

          <el-card shadow="never" class="clean-card">
            <template #header>
              <div class="card-head">
                <span class="card-title">配置持久化与安全托管规范</span>
                <el-tag size="small" type="success" effect="plain">只读说明</el-tag>
              </div>
            </template>

            <ul class="ops-notes-list">
              <li>
                <strong>免重启原地保存</strong>：所有非敏感配置以原子方式原地更新至 <code>backend/.env</code>，完整保留 <code>FRONTEND_DIST_DIR</code>、<code>VAULT_DIR</code> 等部署参数。
              </li>
              <li>
                <strong>密钥零明文落盘</strong>：模型密钥与管理员口令仅从操作系统环境变量读取，绝不写入配置文件或下发给浏览器。
              </li>
              <li>
                <strong>自动缓存刷新</strong>：修改模型参数、回答风格或执行回退/复位后，系统自动清空 10 分钟热点问答缓存，确保全员立即生效。
              </li>
              <li>
                <strong>快照与备份</strong>：回答输出配置每次变更自动保留最近 10 版快照，知识库与审计日志可随 <code>ops/manage.bat</code> 一键压缩备份。
              </li>
            </ul>
          </el-card>
        </div>
      </div>
    </el-form>

    <!-- Admin Sandbox Preview Dialog (Tests unsaved draft config with zero live user impact) -->
    <el-dialog
      v-model="previewVisible"
      title="回答输出沙箱试问预览（使用当前草稿配置 · 0 影响在线员工）"
      width="min(920px, 94vw)"
      top="6vh"
    >
      <div class="sandbox-meta-bar">
        <el-tag size="small" type="primary">预设：{{ activePreset?.name || form.query_style_preset }}</el-tag>
        <el-tag size="small" :type="form.query_citation_display === 'compact' ? 'success' : 'info'">
          引用：{{ form.query_citation_display === 'compact' ? '极简角标 [1]' : '完整标题标签' }}
        </el-tag>
        <el-tag size="small" type="info">temp={{ form.query_temperature }}</el-tag>
        <el-tag size="small" type="info">max={{ form.query_max_output_tokens }}</el-tag>
        <el-tag size="small" type="info">sim≥{{ form.query_min_vector_sim }}</el-tag>
        <el-tag size="small" :type="form.query_nonsense_guard_enabled ? 'success' : 'warning'">
          乱码拦截：{{ form.query_nonsense_guard_enabled ? '开' : '关' }}
        </el-tag>
      </div>

      <div class="sandbox-input-row">
        <el-input
          v-model="previewQuestion"
          placeholder="输入测试问题，或点击下方快捷测试题..."
          @keyup.enter="runSandboxPreview"
        />
        <el-button type="primary" :loading="previewLoading" @click="runSandboxPreview">
          运行沙箱试问
        </el-button>
      </div>

      <div class="pill-row" style="margin-bottom: 12px;">
        <span class="short-hint">一键测试样例：</span>
        <button
          v-for="sq in previewSampleQuestions"
          :key="sq"
          type="button"
          class="mini-pill"
          @click="previewQuestion = sq; runSandboxPreview()"
        >
          {{ sq }}
        </button>
      </div>

      <div v-if="previewResult" class="sandbox-result-box" v-loading="previewLoading">
        <div class="sandbox-res-head">
          <div style="display: flex; gap: 6px; align-items: center; flex-wrap: wrap;">
            <el-tag v-if="previewResult.guard_reason === 'nonsense_input'" size="small" type="warning" effect="dark">
              ✓ 命中 0 Token 无意义输入拦截（未调用大模型）
            </el-tag>
            <el-tag v-else-if="previewResult.guard_reason === 'empty_hit'" size="small" type="info" effect="dark">
              ✓ 未命中内部依据 · 触发标准拒答
            </el-tag>
            <el-tag v-else size="small" type="success">
              ✓ 正常生成（引用 {{ previewResult.cited_pages?.length || 0 }} 篇百科 / {{ previewResult.raw_drilldown?.hits?.length || 0 }} 份原件）
            </el-tag>
            <span class="short-hint">耗时 {{ previewResult.timings?.total_ms ?? 0 }} ms</span>
          </div>
        </div>
        <div
          class="markdown-body sandbox-answer"
          v-html="renderWikiMarkdown(previewResult.answer || '', previewCiteIndexMap, form.query_citation_display)"
        />
      </div>
      <el-empty v-else description="输入问题或点击上方一键测试样例，即时预览当前草稿配置的输出风格与拦截效果" :image-size="56" />

      <template #footer>
        <el-button @click="previewVisible = false">关闭</el-button>
        <el-button type="primary" :loading="saving" @click="saveFromPreview">
          效果满意，保存并立即应用到全站
        </el-button>
      </template>
    </el-dialog>

    <!-- Live 1:1 Preview of Portal Welcome / Trial Notice Popup -->
    <PortalWelcomeModal
      v-model="welcomePreviewVisible"
      :notice="welcomeNoticeForm"
      preview-mode
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  api,
  type AdminConfigInfo,
  type BilingualMode,
  type BilingualModeOption,
  type CitationDisplayMode,
  type CitationDisplayOption,
  type OutputConfigHistoryItem,
  type PortalTextPresetOption,
  type PortalTextsConfig,
  type QueryStylePresetInfo,
  type RecommendedQueryItem,
  type StatusInfo,
  type WelcomeNoticeConfig,
} from '../api'
import PortalWelcomeModal from '../components/PortalWelcomeModal.vue'
import { normalizeWikiTitleKey, renderWikiMarkdown } from '../utils/markdown'
import { formatLocalMinute } from '../utils/time'

type SettingsTabId = 'models' | 'output' | 'portal' | 'quotas' | 'audit'

defineProps<{ status: StatusInfo | null }>()
const emit = defineEmits<{ (e: 'refresh-status'): void }>()

const activeTab = ref<SettingsTabId>('models')
const navTabs: Array<{ id: SettingsTabId; label: string; icon: string }> = [
  { id: 'models', label: 'AI 模型与接入', icon: '🤖' },
  { id: 'output', label: '回答风格与防乱答', icon: '💬' },
  { id: 'portal', label: '前台门户配置', icon: '🌐' },
  { id: 'quotas', label: '容量限流与熔断', icon: '🛡️' },
  { id: 'audit', label: '审计与存储安全', icon: '📋' },
]

const TAB_FIELD_GROUPS: Record<SettingsTabId, Array<keyof typeof form>> = {
  models: ['llm_base_url', 'llm_model', 'embedding_base_url', 'embedding_model', 'token_budget'],
  output: [
    'query_style_preset',
    'query_bilingual_mode',
    'query_citation_display',
    'query_temperature',
    'query_max_output_tokens',
    'query_nonsense_guard_enabled',
    'query_min_vector_sim',
    'query_refusal_message',
    'query_custom_rules',
  ],
  portal: [],
  quotas: [
    'max_raw_docs',
    'max_upload_batch',
    'max_upload_file_mb',
    'max_question_chars',
    'rate_limit_query_per_min',
    'rate_limit_query_per_hour',
    'max_concurrent_llm_queries',
    'daily_llm_call_limit',
    'daily_token_budget',
  ],
  audit: ['audit_log_enabled', 'audit_retention_days'],
}

const loading = ref(false)
const configInfo = ref<AdminConfigInfo | null>(null)
const usage = computed(() => configInfo.value?.daily_usage)
const stylePresets = computed<QueryStylePresetInfo[]>(() => configInfo.value?.query_style_presets || [])
const FALLBACK_BILINGUAL_OPTIONS: BilingualModeOption[] = [
  {
    id: 'parallel',
    name: '独立同源英文生成',
    tag: '推荐默认',
    short_label: '同源直出',
    description: '共享同一批内部法规依据，中英文两路并发独立流式作答；英文更原生专业，中英同时出首字。',
  },
  {
    id: 'mirror_translate',
    name: '中文 1:1 镜像翻译',
    tag: '严格对齐',
    short_label: '1:1 镜像',
    description: '中文流式生成同时按块锁号预译为英文；标题与表格行列 100% 一一对齐，英文侧省约 60% 输入 Token。',
  },
]
const bilingualModeOptions = computed<BilingualModeOption[]>(
  () => configInfo.value?.bilingual_mode_options || FALLBACK_BILINGUAL_OPTIONS,
)
const FALLBACK_CITATION_DISPLAY_OPTIONS: CitationDisplayOption[] = [
  {
    id: 'full',
    name: '完整资料标题标签',
    tag: '经典溯源',
    short_label: '完整标题',
    description: '正文内直接展示带编号的完整资料标题芯片，适合法务逐句核对来源文档名称。',
  },
  {
    id: 'compact',
    name: '极简数字角标',
    tag: 'Google 风格',
    short_label: '极简角标',
    description: '正文仅展示精致数字上标 [1][2] 不打断阅读；悬停看完整标题、点击打开右侧原文抽屉，并精简顶部状态栏与次要侧栏条目。',
  },
]
const citationDisplayOptions = computed<CitationDisplayOption[]>(
  () => configInfo.value?.citation_display_options || FALLBACK_CITATION_DISPLAY_OPTIONS,
)
const sampleCiteIndexMap: Record<string, number> = {
  [normalizeWikiTitleKey('欧盟包装和包装废弃物法规')]: 1,
  [normalizeWikiTitleKey('包装分类标签义务')]: 2,
}
const previewCiteIndexMap = computed<Record<string, number>>(() => {
  const map: Record<string, number> = {}
  const res = previewResult.value
  if (!res) return map
  const pages = (res.cited_pages?.length ? res.cited_pages : res.retrieved_pages) || []
  const rawOffset = Array.isArray(res.raw_drilldown?.hits) ? res.raw_drilldown.hits.length : 0
  pages.forEach((p: any, idx: number) => {
    const num = rawOffset + idx + 1
    const key = normalizeWikiTitleKey(String(p?.title || ''))
    if (key && !map[key]) map[key] = num
    const stem = key.replace(/\([^)]*\)/g, '')
    if (stem.length >= 4 && !map[stem]) map[stem] = num
  })
  return map
})
const outputHistory = computed<OutputConfigHistoryItem[]>(() => configInfo.value?.output_config_history || [])

const form = reactive({
  llm_base_url: '',
  llm_model: '',
  embedding_base_url: '',
  embedding_model: '',
  token_budget: 12000,
  max_raw_docs: 200,
  max_upload_batch: 20,
  max_upload_file_mb: 50,
  max_question_chars: 500,
  rate_limit_query_per_min: 12,
  rate_limit_query_per_hour: 100,
  max_concurrent_llm_queries: 12,
  daily_llm_call_limit: 800,
  daily_token_budget: 2000000,
  audit_log_enabled: true,
  audit_retention_days: 90,
  query_style_preset: 'balanced',
  query_bilingual_mode: 'parallel' as BilingualMode,
  query_citation_display: 'full' as CitationDisplayMode,
  query_temperature: 0.1,
  query_max_output_tokens: 2048,
  query_nonsense_guard_enabled: true,
  query_min_vector_sim: 0.32,
  query_refusal_message: '',
  query_custom_rules: '',
})

const initialSnapshot = ref<Record<string, any>>({ ...form })

function isFieldDirty(k: keyof typeof form): boolean {
  const cur = form[k]
  const orig = initialSnapshot.value[k]
  if (typeof cur === 'string' && typeof orig === 'string') {
    return cur.trim() !== orig.trim()
  }
  return cur !== orig
}

const dirtyCountByTab = computed<Record<SettingsTabId, number>>(() => ({
  models: TAB_FIELD_GROUPS.models.filter(isFieldDirty).length,
  output: TAB_FIELD_GROUPS.output.filter(isFieldDirty).length,
  portal: (portalTextsDirty.value ? 1 : 0) + (welcomeNoticeDirty.value ? 1 : 0) + (recQueriesDirty.value ? 1 : 0),
  quotas: TAB_FIELD_GROUPS.quotas.filter(isFieldDirty).length,
  audit: TAB_FIELD_GROUPS.audit.filter(isFieldDirty).length,
}))

const totalDirtyCount = computed(
  () =>
    dirtyCountByTab.value.models +
    dirtyCountByTab.value.output +
    dirtyCountByTab.value.quotas +
    dirtyCountByTab.value.audit,
)

function discardChanges() {
  Object.assign(form, initialSnapshot.value)
  ElMessage.info('已放弃未保存修改')
}

const activePreset = computed<QueryStylePresetInfo | null>(() => {
  return stylePresets.value.find((p) => p.id === form.query_style_preset) || stylePresets.value[0] || null
})

const showSamplePreview = ref(false)
const showGuardDetails = ref(false)

const customRuleChips = [
  '涉及截止日期、比例限值和罚款数字一律加粗',
  '每段不超过3句话，禁止寒暄开场白',
  '涉及不同国家/地区要求时优先用对比表格呈现',
]
const previewSampleQuestions = [
  '进口商合规义务有哪些？',
  'PPWR 第12条对应哪些合规义务？',
  '包装回收标签什么时候正式生效？',
  '666666',
]

function selectPreset(preset: QueryStylePresetInfo) {
  form.query_style_preset = preset.id
}

function applyPresetRecommendedParams() {
  if (!activePreset.value) return
  form.query_temperature = activePreset.value.recommended_temperature
  form.query_max_output_tokens = activePreset.value.recommended_max_tokens
  ElMessage.info(`已填入「${activePreset.value.name}」推荐参数，可先沙箱试问或点击顶部保存`)
}

function appendCustomRule(snippet: string) {
  const cur = (form.query_custom_rules || '').trim()
  if (cur.includes(snippet)) return
  const next = cur ? `${cur}\n- ${snippet}` : `- ${snippet}`
  if (next.length > 500) {
    ElMessage.warning('补充表达要求不能超过 500 字')
    return
  }
  form.query_custom_rules = next
}

function calcPct(used: number, limit: number): number {
  if (!limit || limit <= 0) return 0
  return Math.min(100, Math.round((used / limit) * 100))
}

function calcProgressStatus(used: number, limit: number): '' | 'success' | 'warning' | 'exception' {
  if (!limit || limit <= 0) return ''
  const ratio = used / limit
  if (ratio >= 1) return 'exception'
  if (ratio >= 0.8) return 'warning'
  return 'success'
}

function formatNum(n: number): string {
  return Number(n || 0).toLocaleString()
}

async function loadConfig() {
  loading.value = true
  try {
    const cfg = await api.getConfig()
    configInfo.value = cfg
    form.llm_base_url = cfg.llm_base_url
    form.llm_model = cfg.llm_model
    form.embedding_base_url = cfg.embedding_base_url
    form.embedding_model = cfg.embedding_model
    form.token_budget = cfg.token_budget
    form.max_raw_docs = cfg.max_raw_docs
    form.max_upload_batch = cfg.max_upload_batch
    form.max_upload_file_mb = cfg.max_upload_file_mb
    form.max_question_chars = cfg.max_question_chars
    form.rate_limit_query_per_min = cfg.rate_limit_query_per_min
    form.rate_limit_query_per_hour = cfg.rate_limit_query_per_hour
    form.max_concurrent_llm_queries = cfg.max_concurrent_llm_queries
    form.daily_llm_call_limit = cfg.daily_llm_call_limit
    form.daily_token_budget = cfg.daily_token_budget
    form.audit_log_enabled = cfg.audit_log_enabled ?? true
    form.audit_retention_days = cfg.audit_retention_days ?? 90
    form.query_style_preset = cfg.query_style_preset || 'balanced'
    form.query_bilingual_mode = cfg.query_bilingual_mode === 'mirror_translate' ? 'mirror_translate' : 'parallel'
    form.query_citation_display = cfg.query_citation_display === 'compact' ? 'compact' : 'full'
    form.query_temperature = cfg.query_temperature ?? 0.1
    form.query_max_output_tokens = cfg.query_max_output_tokens ?? 2048
    form.query_nonsense_guard_enabled = cfg.query_nonsense_guard_enabled ?? true
    form.query_min_vector_sim = cfg.query_min_vector_sim ?? 0.32
    form.query_refusal_message = cfg.query_refusal_message || ''
    form.query_custom_rules = cfg.query_custom_rules || ''
    initialSnapshot.value = { ...form }
    const loadedRecs = Array.isArray(cfg.recommended_queries) ? cfg.recommended_queries : []
    recQueries.value = loadedRecs.map((it) => ({ ...it }))
    recQueriesSnapshot.value = JSON.stringify(recQueries.value)
    if (cfg.welcome_notice) {
      applyWelcomeNoticeToForm(cfg.welcome_notice)
    }
    welcomeNoticeSnapshot.value = JSON.stringify(welcomeNoticeForm)
    if (cfg.portal_texts) {
      applyPortalTextsToForm(cfg.portal_texts)
    }
    portalTextsSnapshot.value = JSON.stringify(portalTextsForm)
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || '读取模型配置失败')
  } finally {
    loading.value = false
  }
}

const saving = ref(false)
const savingRecQueries = ref(false)
const recQueries = ref<RecommendedQueryItem[]>([])
const recQueriesSnapshot = ref('[]')
const recQueriesDirty = computed(() => JSON.stringify(recQueries.value) !== recQueriesSnapshot.value)

const savingWelcomeNotice = ref(false)
const welcomePreviewVisible = ref(false)
const welcomeNoticeForm = reactive<WelcomeNoticeConfig>({
  enabled: true,
  frequency: 'daily',
  badge: '内部试用版说明',
  title: '欢迎试用企业法规智能搜索（试点版）',
  content: '',
  confirm_text: '我知道了，开始试用',
})
const welcomeNoticeSnapshot = ref('')
const welcomeNoticeDirty = computed(() => JSON.stringify(welcomeNoticeForm) !== welcomeNoticeSnapshot.value)

const savingPortalTexts = ref(false)
const portalTextPresets = computed<PortalTextPresetOption[]>(() => configInfo.value?.portal_text_presets || [])
const portalTextsForm = reactive<PortalTextsConfig>({
  hero_eyebrow: '企业内部合规智能检索 · 严格依据法规原文溯源',
  hero_title: '企业法规',
  hero_title_accent: '智能搜索',
  hero_subtitle: '查法规 · 问条款 · 溯原文',
  corpus_badge_template: '已收录 {count} 份资料',
  search_placeholder: '输入业务问题、法规简称或条款号，例如：PPWR 第12条对应哪些合规义务？',
  search_btn: '智能搜索',
  bilingual_btn: '双语搜索',
  stop_btn: '停止',
  scenarios_label: '常见合规检索场景 · 点击直接体验',
  trust_item_1: '仅依据企业内部法规库作答，杜绝外部臆测',
  trust_item_2: '每条结论绑定可点击来源，一键穿透原文',
  trust_item_3: '支持合规台账与官方法条精准定位',
  back_home_short: '返回主页',
  back_home_float: '返回搜索主页',
  welcome_btn: '试用说明',
  admin_btn: '管理后台',
  loading_status: '正在检索企业内部法规库并核对原件条款...',
  feedback_prompt: '回答有帮助吗？',
  feedback_up: '有帮助',
  feedback_down: '需纠错',
  disclaimer: '严格基于企业内部法规库生成，重大决策请复核法务意见',
  copy_btn: '复制结论',
  copy_bilingual_btn: '复制双语全文',
  clear_btn: '清空结果',
  side_sources_title: '引用依据',
  side_toc_title: '回答目录',
  side_followups_title: '相关追问',
  source_kind_raw: '原件',
  source_kind_wiki: '百科',
  feedback_panel_title: '反馈这条回答的问题（将同步至管理员纠错看板）',
  feedback_comment_placeholder: '可选：补充说明遗漏的条款号、法规名称或具体偏差（最多 300 字）',
  feedback_submit_btn: '提交纠错',
})
const portalTextsSnapshot = ref('')
const portalTextsDirty = computed(() => JSON.stringify(portalTextsForm) !== portalTextsSnapshot.value)

function applyPortalTextsToForm(src: Partial<PortalTextsConfig>) {
  for (const key of Object.keys(portalTextsForm) as Array<keyof PortalTextsConfig>) {
    if (src[key] !== undefined && src[key] !== null) {
      portalTextsForm[key] = String(src[key])
    }
  }
}

function applyPortalTextPreset(preset: PortalTextPresetOption) {
  applyPortalTextsToForm(preset.texts)
  ElMessage.info(`已填入「${preset.name}」文案模板，点击「保存搜索页文案」后立即生效`)
}

async function handleSavePortalTexts() {
  savingPortalTexts.value = true
  try {
    const res = await api.updatePortalTexts({ ...portalTextsForm })
    if (res.portal_texts) {
      applyPortalTextsToForm(res.portal_texts)
    }
    portalTextsSnapshot.value = JSON.stringify(portalTextsForm)
    ElMessage.success('前台搜索页文案已保存并即时生效')
    emit('refresh-status')
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || err?.message || '保存搜索页文案失败')
  } finally {
    savingPortalTexts.value = false
  }
}

function applyWelcomeNoticeToForm(n: Partial<WelcomeNoticeConfig>) {
  welcomeNoticeForm.enabled = Boolean(n.enabled ?? true)
  welcomeNoticeForm.frequency =
    n.frequency === 'always' || n.frequency === 'once' ? n.frequency : 'daily'
  welcomeNoticeForm.badge = String(n.badge ?? '')
  welcomeNoticeForm.title = String(n.title ?? '')
  welcomeNoticeForm.content = String(n.content ?? '')
  welcomeNoticeForm.confirm_text = String(n.confirm_text ?? '我知道了，开始试用')
}

function resetWelcomeNoticeToDefault() {
  const def = configInfo.value?.default_welcome_notice
  if (def) {
    applyWelcomeNoticeToForm(def)
  }
}

async function handleSaveWelcomeNotice() {
  if (welcomeNoticeForm.enabled && (!welcomeNoticeForm.title.trim() || !welcomeNoticeForm.content.trim())) {
    ElMessage.warning('启用前台提示弹框时，请填写标题与正文内容')
    return
  }
  savingWelcomeNotice.value = true
  try {
    const res = await api.updateWelcomeNotice({
      enabled: welcomeNoticeForm.enabled,
      frequency: welcomeNoticeForm.frequency,
      badge: welcomeNoticeForm.badge.trim(),
      title: welcomeNoticeForm.title.trim(),
      content: welcomeNoticeForm.content.trim(),
      confirm_text: welcomeNoticeForm.confirm_text.trim() || '我知道了，开始试用',
    })
    if (res.welcome_notice) {
      applyWelcomeNoticeToForm(res.welcome_notice)
    }
    welcomeNoticeSnapshot.value = JSON.stringify(welcomeNoticeForm)
    ElMessage.success('前台进入提示弹框配置已保存并即时生效')
    emit('refresh-status')
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || err?.message || '保存提示弹框配置失败')
  } finally {
    savingWelcomeNotice.value = false
  }
}

function addRecQuery() {
  if (recQueries.value.length >= 8) return
  const tones: Array<'blue' | 'emerald' | 'violet' | 'amber'> = ['blue', 'emerald', 'violet', 'amber']
  const icons = ['§', '✓', '◷', '✎']
  const idx = recQueries.value.length
  recQueries.value.push({
    tone: tones[idx % tones.length],
    icon: icons[idx % icons.length],
    tag: '高频合规检索',
    query: '',
  })
}

function moveRecQuery(idx: number, delta: number) {
  const nextIdx = idx + delta
  if (nextIdx < 0 || nextIdx >= recQueries.value.length) return
  const copy = [...recQueries.value]
  const [moved] = copy.splice(idx, 1)
  copy.splice(nextIdx, 0, moved)
  recQueries.value = copy
}

function removeRecQuery(idx: number) {
  recQueries.value.splice(idx, 1)
}

function resetRecQueriesToDefault() {
  const defaults = configInfo.value?.default_recommended_queries || []
  if (defaults.length) {
    recQueries.value = defaults.map((it) => ({ ...it }))
  }
}

async function handleSaveRecQueries() {
  const cleaned = recQueries.value
    .map((it) => ({
      tone: it.tone || 'blue',
      icon: (it.icon || '§').trim().slice(0, 4) || '§',
      tag: (it.tag || '合规检索').trim().slice(0, 24) || '合规检索',
      query: (it.query || '').trim().slice(0, 120),
    }))
    .filter((it) => it.query.length > 0)

  savingRecQueries.value = true
  try {
    const res = await api.updateRecommendedQueries(cleaned)
    recQueries.value = (res.recommended_queries || []).map((it) => ({ ...it }))
    recQueriesSnapshot.value = JSON.stringify(recQueries.value)
    ElMessage.success(`已保存 ${recQueries.value.length} 条首页推荐搜索，前台即刻生效`)
    emit('refresh-status')
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || err?.message || '保存推荐搜索失败')
  } finally {
    savingRecQueries.value = false
  }
}

const testing = ref(false)
const rollingBack = ref(false)
const resetting = ref(false)
const testRes = ref<any>(null)

const previewVisible = ref(false)
const previewQuestion = ref('PPWR 第12条对应哪些合规义务？')
const previewLoading = ref(false)
const previewResult = ref<any>(null)

function openPreviewDialog() {
  previewResult.value = null
  previewVisible.value = true
}

async function runSandboxPreview() {
  const q = previewQuestion.value.trim()
  if (!q) {
    ElMessage.warning('请输入测试问题')
    return
  }
  previewLoading.value = true
  try {
    previewResult.value = await api.previewQueryOutput({
      question: q,
      query_style_preset: form.query_style_preset,
      query_bilingual_mode: form.query_bilingual_mode,
      query_citation_display: form.query_citation_display,
      query_temperature: form.query_temperature,
      query_max_output_tokens: form.query_max_output_tokens,
      query_nonsense_guard_enabled: form.query_nonsense_guard_enabled,
      query_min_vector_sim: form.query_min_vector_sim,
      query_refusal_message: form.query_refusal_message,
      query_custom_rules: form.query_custom_rules,
    })
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || err?.message || '沙箱试问失败')
  } finally {
    previewLoading.value = false
  }
}

async function saveFromPreview() {
  await handleSave()
  previewVisible.value = false
}

async function handleRollbackSnapshot(snapshotId: string) {
  try {
    await ElMessageBox.confirm(
      '确认将回答输出风格、随机性与拦截门槛回退到选定的历史快照吗？当前配置会先自动留档，回退后立即清缓存生效。',
      '确认回退回答输出配置',
      { confirmButtonText: '确认回退', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  rollingBack.value = true
  try {
    const res = await api.rollbackQueryOutput(snapshotId)
    ElMessage.success(`已回退回答输出配置（${res.rolled_back_summary || snapshotId}）`)
    await loadConfig()
    emit('refresh-status')
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || err?.message || '回退失败')
  } finally {
    rollingBack.value = false
  }
}

async function handleResetOutputDefaults() {
  try {
    await ElMessageBox.confirm(
      '确认将回答风格、Temperature、最大长度、相关性门槛、拒答文案与补充规则全部恢复为系统出厂默认配置吗？（当前配置会先自动留档，误点也可一键撤销）',
      '恢复系统默认回答配置',
      { confirmButtonText: '恢复默认', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  resetting.value = true
  try {
    await api.resetQueryOutput()
    ElMessage.success('已恢复系统默认回答输出配置并立即生效')
    await loadConfig()
    emit('refresh-status')
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || err?.message || '恢复默认失败')
  } finally {
    resetting.value = false
  }
}

async function handleSave() {
  saving.value = true
  try {
    await api.updateConfig({ ...form })
    ElMessage.success('系统配置已保存并立即生效')
    await loadConfig()
    emit('refresh-status')
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

async function handleTest() {
  testing.value = true
  try {
    testRes.value = await api.testModels()
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || '测试请求失败')
  } finally {
    testing.value = false
  }
}

onMounted(loadConfig)
</script>

<style scoped>
.settings-console {
  width: 100%;
  min-width: 0;
}
.mb-14 { margin-bottom: 14px; }
.mt-14 { margin-top: 14px; }
.mt-12 { margin-top: 12px; }
.mb-0 { margin-bottom: 0 !important; }

/* 1. Sticky Compact Command Bar */
.command-bar {
  position: sticky;
  top: -18px;
  z-index: 20;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding: 11px 16px;
  margin-bottom: 12px;
  border-radius: 10px;
  border: 1px solid #e2e8f0;
  background: rgba(255, 255, 255, 0.94);
  backdrop-filter: blur(8px);
  box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04);
}
.cmd-health {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 12.5px;
  color: #475569;
}
.health-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border-radius: 999px;
  font-weight: 600;
  font-size: 12px;
}
.health-pill.is-ok {
  background: #ecfdf5;
  color: #047857;
  border: 1px solid #a7f3d0;
}
.health-pill.is-danger {
  background: #fef2f2;
  color: #b91c1c;
  border: 1px solid #fecaca;
}
.pill-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: currentColor;
}
.health-metric {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  font-variant-numeric: tabular-nums;
}
.health-metric .m-k {
  color: #64748b;
  font-size: 12px;
}
.health-metric strong {
  color: #0f172a;
  font-weight: 600;
}
.health-metric .m-sub {
  color: #94a3b8;
  font-size: 11.5px;
}
.text-ok { color: #059669 !important; }
.text-warn { color: #d97706 !important; }
.health-sep {
  width: 1px;
  height: 14px;
  background: #e2e8f0;
}
.cmd-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.dirty-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border-radius: 999px;
  background: #fffbeb;
  border: 1px solid #fcd34d;
  color: #b45309;
  font-size: 12px;
  font-weight: 600;
}
.dirty-dot {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  background: #d97706;
}

/* 2. Focused 4-Tab Segmented Nav */
.tab-nav-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px;
  margin-bottom: 14px;
  border-radius: 10px;
  background: #eef2f7;
  border: 1px solid #e2e8f0;
  overflow-x: auto;
}
.tab-nav-btn {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 8px 16px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: #475569;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.16s, color 0.16s, box-shadow 0.16s;
}
.tab-nav-btn:hover {
  color: #0f172a;
  background: rgba(255, 255, 255, 0.65);
}
.tab-nav-btn.is-active {
  background: #ffffff;
  color: #1d4ed8;
  font-weight: 600;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.08);
}
.tab-icon {
  font-size: 14px;
  line-height: 1;
}
.tab-dirty-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: #f59e0b;
  flex-shrink: 0;
}

/* 3. Clean Cards & Form Grids */
.tab-panel {
  width: 100%;
  min-width: 0;
}
.clean-card {
  border-radius: 10px;
  border-color: #e5e7eb;
}
.clean-card :deep(.el-card__header) {
  padding: 13px 18px;
  border-bottom-color: #f1f5f9;
}
.clean-card :deep(.el-card__body) {
  padding: 16px 18px;
}
.card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.card-head-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.card-title {
  font-size: 14px;
  font-weight: 600;
  color: #0f172a;
}
.card-meta {
  font-size: 12px;
  color: #64748b;
}
.info-trigger {
  font-size: 12px;
  color: #2563eb;
  cursor: help;
  padding: 2px 8px;
  border-radius: 999px;
  background: #eff6ff;
  white-space: nowrap;
}
.label-with-tip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.q-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 15px;
  height: 15px;
  border-radius: 999px;
  background: #e2e8f0;
  color: #475569;
  font-size: 11px;
  font-weight: 700;
  cursor: help;
}
.settings-form-root :deep(.el-form-item) {
  margin-bottom: 14px;
}
.settings-form-root :deep(.el-form-item__label) {
  padding-bottom: 5px;
  line-height: 1.35;
  font-size: 13px;
  font-weight: 500;
  color: #334155;
}
.settings-form-root :deep(.el-form-item__content) {
  flex-direction: column;
  align-items: stretch;
  gap: 4px;
}
.short-hint {
  font-size: 12px;
  line-height: 1.5;
  color: #64748b;
}
.short-hint code,
.guard-details-box code,
.ops-notes-list code {
  padding: 1px 5px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #334155;
  font-size: 11.5px;
}
.two-col-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  align-items: stretch;
}
.three-col-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px 18px;
}
.sub-grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 16px;
}
.inline-field {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.full-num {
  width: 100%;
}
.switch-inline {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 32px;
}
.switch-label {
  font-size: 12.5px;
  color: #475569;
}

/* Tab 1 Specific */
.key-strip {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 14px;
  margin-bottom: 14px;
  border-radius: 8px;
  border: 1px solid #e2e8f0;
  border-left-width: 4px;
  background: #ffffff;
  font-size: 12.5px;
}
.key-strip.is-ok { border-left-color: #10b981; background: #f0fdf4; border-color: #bbf7d0; }
.key-strip.is-warn { border-left-color: #f59e0b; background: #fffbeb; border-color: #fde68a; }
.key-strip-left {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.key-badge {
  font-weight: 600;
  color: #0f172a;
}
.key-detail {
  color: #475569;
}
.key-sep {
  margin: 0 6px;
  color: #cbd5e1;
}
.diag-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

/* Tab 2 Specific */
.output-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.guard-shield-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.shield-badge {
  padding: 2px 9px;
  border-radius: 999px;
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  color: #047857;
  font-size: 12px;
  font-weight: 600;
}
.tool-btn-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.guard-details-box {
  margin-top: 10px;
  padding: 10px 12px;
  border-radius: 6px;
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  font-size: 12px;
  line-height: 1.6;
  color: #166534;
}
.section-row-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.sub-heading {
  font-size: 13px;
  font-weight: 600;
  color: #1e293b;
}
.section-row-ops {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.preset-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
}
.bilingual-mode-section {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px dashed #e2e8f0;
}
.bilingual-mode-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.bm-title-group {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.bm-code {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #475569;
}
.bilingual-mode-card.is-active .bm-code {
  background: #dbeafe;
  color: #1d4ed8;
}
.preset-card {
  text-align: left;
  padding: 12px 13px;
  border-radius: 9px;
  border: 1px solid #e2e8f0;
  background: #ffffff;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 6px;
  transition: border-color 0.16s, box-shadow 0.16s, background 0.16s;
}
.preset-card:hover {
  border-color: #93c5fd;
  background: #f8fbff;
}
.preset-card.is-active {
  border-color: #2563eb;
  background: #eff6ff;
  box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.14);
}
.preset-card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
}
.preset-name {
  font-size: 13px;
  color: #0f172a;
}
.preset-tag {
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 999px;
  background: #e2e8f0;
  color: #475569;
  white-space: nowrap;
}
.preset-card.is-active .preset-tag {
  background: #2563eb;
  color: #ffffff;
}
.preset-desc {
  font-size: 12px;
  line-height: 1.5;
  color: #475569;
}
.preset-sample-drawer {
  margin-top: 12px;
  padding: 10px 14px;
  border-radius: 8px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
}
.sample-drawer-cap {
  font-size: 12px;
  color: #475569;
  margin-bottom: 8px;
}
.preset-sample-body {
  padding: 10px 14px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  font-size: 12.5px;
  max-height: 220px;
  overflow-y: auto;
}
.slider-row {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
}
.pill-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 4px;
}
.mini-pill {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #334155;
  border-radius: 999px;
  padding: 2px 9px;
  font-size: 11.5px;
  cursor: pointer;
  transition: border-color 0.14s, color 0.14s, background 0.14s;
}
.mini-pill:hover,
.mini-pill.active {
  border-color: #2563eb;
  color: #1d4ed8;
  background: #eff6ff;
}
.hist-item {
  min-width: 240px;
  line-height: 1.4;
  padding: 2px 0;
}
.hist-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  font-size: 12px;
  color: #1e293b;
}
.hist-sub {
  font-size: 11px;
  color: #64748b;
}

/* Tab 3 Specific */
.usage-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}
.usage-box {
  padding: 13px 15px;
  border: 1px solid #e5e7eb;
  border-top-width: 3px;
  border-radius: 9px;
  background: #fafcff;
}
.accent-blue { border-top-color: #2563eb; }
.accent-teal { border-top-color: #0d9488; }
.accent-indigo { border-top-color: #4f46e5; }
.accent-amber { border-top-color: #d97706; }
.usage-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
}
.usage-label {
  font-size: 12.5px;
  color: #64748b;
}
.usage-pct {
  font-size: 11.5px;
  font-weight: 600;
  color: #475569;
  font-variant-numeric: tabular-nums;
}
.usage-val {
  display: flex;
  align-items: baseline;
  gap: 5px;
  margin-bottom: 8px;
  flex-wrap: wrap;
  font-variant-numeric: tabular-nums;
}
.usage-val strong {
  font-size: 21px;
  color: #0f172a;
  line-height: 1.2;
}
.usage-val span {
  font-size: 12px;
  color: #64748b;
}
.usage-sub {
  font-size: 11.5px;
  color: #64748b;
}

/* Tab 4 Specific */
.ops-notes-list {
  margin: 0;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  font-size: 12.5px;
  line-height: 1.6;
  color: #475569;
}
.ops-notes-list strong {
  color: #0f172a;
}

/* Sandbox Dialog */
.sandbox-meta-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 12px;
}
.sandbox-input-row {
  display: flex;
  gap: 8px;
  margin-bottom: 8px;
}
.sandbox-result-box {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  overflow: hidden;
}
.sandbox-res-head {
  padding: 8px 12px;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
}
.sandbox-answer {
  padding: 14px 16px;
  max-height: 360px;
  overflow-y: auto;
  font-size: 13px;
}

/* Responsive Breakpoints */
@media (max-width: 1380px) {
  .preset-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 1100px) {
  .two-col-grid {
    grid-template-columns: 1fr;
  }
  .three-col-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 960px) {
  .usage-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .preset-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 680px) {
  .command-bar {
    position: static;
  }
  .three-col-grid,
  .sub-grid-2,
  .preset-grid,
  .bilingual-mode-grid {
    grid-template-columns: 1fr;
  }
}
.rec-query-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.rec-query-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
}
.rec-idx {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #dbeafe;
  color: #1d4ed8;
  font-size: 11.5px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.rec-row-ops {
  display: flex;
  align-items: center;
  gap: 2px;
  margin-left: auto;
}
.card-head-ops {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.wn-intro-tip {
  font-size: 12.5px;
  line-height: 1.65;
  color: #475569;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 14px;
}
.wn-form {
  max-width: 780px;
}
.wn-switch-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.wn-hint {
  font-size: 12px;
  color: #64748b;
}
.pt-group {
  margin-bottom: 16px;
  padding-bottom: 14px;
  border-bottom: 1px dashed #e2e8f0;
}
.pt-group:last-child {
  margin-bottom: 0;
  padding-bottom: 0;
  border-bottom: none;
}
.pt-group-title {
  font-size: 13px;
  font-weight: 700;
  color: #1e293b;
  margin-bottom: 10px;
}
.pt-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 14px;
}
.pt-grid.pt-grid-4 {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}
.pt-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.pt-field.span-2 {
  grid-column: 1 / -1;
}
.pt-field label {
  font-size: 12px;
  color: #475569;
  font-weight: 500;
}
.pt-trust-inputs {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
.pt-inline-pair {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.pt-inline-triple {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
@media (max-width: 900px) {
  .pt-grid,
  .pt-grid.pt-grid-4,
  .pt-trust-inputs,
  .pt-inline-triple {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 480px) {
  .usage-grid {
    grid-template-columns: 1fr;
  }
}
</style>
