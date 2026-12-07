<template>
  <div class="rw-embed-shell">
    <div v-if="toastMsg" class="rw-toast" :class="'rw-toast-' + toastType">
      {{ toastMsg }}
    </div>

    <div class="rw-portal-page" :class="{ 'rw-has-result': hasResult, 'rw-is-bilingual': isBilingualResult }">
      <div v-if="!hasResult" class="rw-hero-head">
        <div class="rw-hero-eyebrow">
          <span class="rw-eyebrow-star">✦</span>
          <span>企业内部合规智能检索 · 严格依据法规原文溯源</span>
        </div>
        <h1 class="rw-hero-title">
          企业法规<span class="rw-hero-title-accent">智能搜索</span>
        </h1>
        <p class="rw-hero-sub">
          <span>查法规</span>
          <span class="rw-sub-dot">·</span>
          <span>问条款</span>
          <span class="rw-sub-dot">·</span>
          <span>溯原文</span>
        </p>
      </div>

      <div class="rw-search-shell">
        <div class="rw-search-bar" :class="{ 'rw-focused': inputFocused }">
          <span class="rw-search-icon" aria-hidden="true"></span>
          <input
            ref="inputRef"
            v-model="question"
            class="rw-search-input"
            type="text"
            placeholder="输入业务问题、法规简称或条款号，例如：PPWR 第12条对应哪些合规义务？"
            @focus="inputFocused = true"
            @blur="inputFocused = false"
            @keydown="onInputKeydown"
          />
          <button
            v-if="question.trim()"
            type="button"
            class="rw-clear-btn"
            title="清空"
            @click="clearInput"
          >×</button>
          <button
            v-if="loading || streaming"
            type="button"
            class="rw-search-btn rw-stop-btn"
            @click="stopStreaming"
          >
            停止
          </button>
          <div v-else class="rw-search-btn-group">
            <button
              type="button"
              class="rw-search-btn"
              @click="handleSearch(undefined, false)"
            >
              智能搜索
            </button>
            <button
              type="button"
              class="rw-search-btn-bilingual"
              :class="{ 'rw-is-active': bilingualMode }"
              title="同源并行生成中文与英文结论，便于左右对照调试"
              @click="handleSearch(undefined, true)"
            >
              <span class="rw-bi-badge">中/EN</span>
              <span>双语搜索</span>
            </button>
          </div>
        </div>

        <div v-if="hasResult" class="rw-chips-row">
          <button
            v-for="chip in quickChips"
            :key="chip"
            type="button"
            class="rw-chip"
            :class="{ 'rw-active': activeQuery === chip }"
            @click="runChip(chip)"
          >
            {{ chip }}
          </button>
        </div>
      </div>

      <section v-if="!hasResult" class="rw-landing-scenarios">
        <div class="rw-scenarios-label">常见合规检索场景 · 点击直接体验</div>
        <div class="rw-scenario-grid">
          <button
            v-for="card in scenarioCards"
            :key="card.query"
            type="button"
            class="rw-scenario-card"
            :class="'rw-tone-' + card.tone"
            @click="runChip(card.query)"
          >
            <div class="rw-scenario-top">
              <span class="rw-scenario-icon">{{ card.icon }}</span>
              <span class="rw-scenario-tag">{{ card.tag }}</span>
              <span class="rw-scenario-arrow">→</span>
            </div>
            <div class="rw-scenario-q">{{ card.query }}</div>
          </button>
        </div>

        <div class="rw-trust-strip">
          <span class="rw-trust-item"><span class="rw-trust-dot rw-dot-blue"></span>仅依据企业内部法规库作答，杜绝外部臆测</span>
          <span class="rw-trust-item"><span class="rw-trust-dot rw-dot-green"></span>每条结论绑定可点击来源，一键穿透原文</span>
          <span class="rw-trust-item"><span class="rw-trust-dot rw-dot-indigo"></span>支持合规台账与官方法条精准定位</span>
        </div>
      </section>

      <section v-if="loading && !result" class="rw-result-area">
        <div class="rw-meta-line">
          <span class="rw-status-dot rw-loading-dot"></span>
          <span>{{ statusText }}</span>
        </div>
        <div class="rw-skeleton">
          <div class="rw-sk-line rw-sk-w60"></div>
          <div class="rw-sk-line rw-sk-w100"></div>
          <div class="rw-sk-line rw-sk-w90"></div>
          <div class="rw-sk-line rw-sk-w75"></div>
        </div>
      </section>

      <section v-else-if="errorMsg && !result" class="rw-result-area">
        <div class="rw-alert-error">
          <span>{{ errorMsg }}</span>
          <button type="button" class="rw-alert-close" @click="errorMsg = ''">×</button>
        </div>
      </section>

      <div
        v-else-if="result"
        class="rw-result-layout"
        :class="{ 'rw-is-single-col': !hasSideContent }"
      >
        <section class="rw-result-area rw-result-main-card">
          <div class="rw-meta-line">
            <div class="rw-meta-line-left">
              <span
                class="rw-status-dot"
                :class="{ 'rw-loading-dot': streaming }"
                :style="statusDotStyle"
              ></span>
              <span>{{ metaSummaryText }}</span>
            </div>
            <div v-if="isBilingualResult" class="rw-bilingual-layout-toggle">
              <button
                type="button"
                class="rw-bi-toggle-btn"
                :class="{ 'rw-active': bilingualLayout === 'side' }"
                @click="bilingualLayout = 'side'"
              >
                并排对照
              </button>
              <button
                type="button"
                class="rw-bi-toggle-btn"
                :class="{ 'rw-active': bilingualLayout === 'stack' }"
                @click="bilingualLayout = 'stack'"
              >
                上下对照
              </button>
            </div>
          </div>

          <div v-if="errorMsg" class="rw-alert-error" style="margin-bottom: 12px;">
            <span>{{ errorMsg }}</span>
            <button type="button" class="rw-alert-close" @click="errorMsg = ''">×</button>
          </div>

          <div
            v-if="isBilingualResult"
            class="rw-bilingual-grid"
            :class="bilingualLayout === 'side' ? 'rw-is-side' : 'rw-is-stack'"
          >
            <div class="rw-bilingual-pane rw-pane-zh">
              <div class="rw-pane-head">
                <div class="rw-pane-head-left">
                  <span class="rw-pane-lang-tag rw-tag-zh">ZH</span>
                  <span class="rw-pane-lang-title">中文解答</span>
                </div>
                <button
                  v-if="result.answer && !streaming"
                  type="button"
                  class="rw-pane-copy-btn"
                  @click="copyText(result.answer, '已复制中文结论')"
                >
                  复制中文
                </button>
              </div>
              <div
                v-if="result.answer"
                ref="proseRef"
                class="rw-prose rw-markdown-body"
                :class="{ 'rw-is-streaming': streaming && result.phase !== 'translating_en' }"
                v-html="renderMarkdown(result.answer, citationIndexMap)"
                @click="handleProseClick"
                @mouseover="handleProseMouseOver"
                @mouseleave="hoveredCiteIdx = null"
              ></div>
              <div v-else-if="streaming" class="rw-skeleton" style="margin: 12px 0;">
                <div class="rw-sk-line rw-sk-w80"></div>
                <div class="rw-sk-line rw-sk-w100"></div>
                <div class="rw-sk-line rw-sk-w70"></div>
              </div>
            </div>

            <div class="rw-bilingual-pane rw-pane-en">
              <div class="rw-pane-head">
                <div class="rw-pane-head-left">
                  <span class="rw-pane-lang-tag rw-tag-en">EN</span>
                  <span class="rw-pane-lang-title">English Answer</span>
                  <span
                    v-if="enModeBadgeLabel"
                    class="rw-pane-mode-badge"
                    :title="enModeBadgeTitle"
                  >
                    {{ enModeBadgeLabel }}
                  </span>
                </div>
                <button
                  v-if="result.answer_en && !streaming"
                  type="button"
                  class="rw-pane-copy-btn"
                  @click="copyText(result.answer_en, 'Copied English answer')"
                >
                  Copy EN
                </button>
              </div>
              <div
                v-if="result.answer_en"
                ref="proseEnRef"
                class="rw-prose rw-prose-en rw-markdown-body"
                :class="{ 'rw-is-streaming': streaming }"
                v-html="renderMarkdown(result.answer_en, citationIndexMap, 'ref')"
                @click="handleProseClick"
                @mouseover="handleProseMouseOver"
                @mouseleave="hoveredCiteIdx = null"
              ></div>
              <div v-else-if="streaming" class="rw-pane-en-waiting">
                <div class="rw-pane-en-wait-note">{{ enWaitingNote }}</div>
                <div class="rw-skeleton" style="margin: 10px 0;">
                  <div class="rw-sk-line rw-sk-w80"></div>
                  <div class="rw-sk-line rw-sk-w100"></div>
                  <div class="rw-sk-line rw-sk-w70"></div>
                </div>
              </div>
            </div>
          </div>

          <template v-else>
            <div
              v-if="result.answer"
              ref="proseRef"
              class="rw-prose rw-markdown-body"
              :class="{ 'rw-is-streaming': streaming }"
              v-html="renderMarkdown(result.answer, citationIndexMap)"
              @click="handleProseClick"
              @mouseover="handleProseMouseOver"
              @mouseleave="hoveredCiteIdx = null"
            ></div>
            <div v-else-if="streaming" class="rw-skeleton" style="margin: 12px 0;">
              <div class="rw-sk-line rw-sk-w80"></div>
              <div class="rw-sk-line rw-sk-w100"></div>
              <div class="rw-sk-line rw-sk-w70"></div>
            </div>
          </template>

          <div v-if="!streaming" class="rw-quiet-actions">
            <div class="rw-quiet-feedback-group">
              <template v-if="feedbackState === 'idle'">
                <span class="rw-feedback-prompt">回答有帮助吗？</span>
                <button
                  type="button"
                  class="rw-fb-btn rw-fb-up"
                  :disabled="feedbackSubmitting"
                  @click="submitPositiveFeedback"
                >
                  👍 有帮助
                </button>
                <button
                  type="button"
                  class="rw-fb-btn rw-fb-down"
                  :class="{ 'rw-is-open': feedbackPanelOpen }"
                  :disabled="feedbackSubmitting"
                  @click="toggleCorrectionPanel"
                >
                  👎 需纠错
                </button>
              </template>
              <span v-else-if="feedbackState === 'up'" class="rw-fb-done-pill rw-is-up">
                ✓ 感谢反馈，已记录本次检索质量
              </span>
              <span v-else class="rw-fb-done-pill rw-is-down">
                ✓ 已提交纠错，管理员将在后台核实完善
              </span>
              <span class="rw-quiet-disclaimer">严格基于企业内部法规库生成，重大决策请复核法务意见</span>
            </div>
            <div class="rw-quiet-btn-group">
              <button type="button" class="rw-quiet-btn" @click="copyAnswer">
                {{ isBilingualResult ? '复制双语全文' : '复制结论' }}
              </button>
              <button type="button" class="rw-quiet-btn" @click="resetToHome">清空结果</button>
            </div>
          </div>

          <div v-if="!streaming && feedbackPanelOpen && feedbackState === 'idle'" class="rw-feedback-drawer-card">
            <div class="rw-fb-card-head">
              <span class="rw-fb-card-title">反馈这条回答的问题（将同步至管理员纠错看板）</span>
              <button type="button" class="rw-fb-card-close" @click="feedbackPanelOpen = false">×</button>
            </div>
            <div class="rw-fb-reason-row">
              <button
                v-for="opt in feedbackReasonOptions"
                :key="opt.value"
                type="button"
                class="rw-fb-reason-chip"
                :class="{ 'rw-active': feedbackReason === opt.value }"
                @click="toggleFeedbackReason(opt.value)"
              >
                {{ opt.label }}
              </button>
            </div>
            <div class="rw-fb-comment-row">
              <input
                v-model="feedbackComment"
                type="text"
                maxlength="300"
                class="rw-fb-comment-input"
                placeholder="可选：补充说明遗漏的条款号、法规名称或具体偏差（最多 300 字）"
                @keydown="onCommentKeydown"
              />
              <button
                type="button"
                class="rw-fb-submit-btn"
                :disabled="feedbackSubmitting"
                @click="submitCorrectionFeedback"
              >
                {{ feedbackSubmitting ? '提交中...' : '提交纠错' }}
              </button>
            </div>
          </div>
        </section>

        <aside v-if="hasSideContent" class="rw-result-side-rail">
          <div v-if="sourcePills.length" class="rw-side-card">
            <div class="rw-side-card-head">
              <span class="rw-side-card-title">引用依据</span>
              <span class="rw-side-count-badge">{{ sourcePills.length }}</span>
            </div>
            <div class="rw-side-source-list">
              <button
                v-for="(pill, idx) in sourcePills"
                :key="pill.key"
                type="button"
                class="rw-side-source-item"
                :class="{ 'rw-is-linked-hover': hoveredCiteIdx === idx + 1 }"
                @click="openSourceSheet(pill, false)"
                @mouseenter="hoveredCiteIdx = idx + 1"
                @mouseleave="hoveredCiteIdx = null"
              >
                <span class="rw-side-source-idx">{{ idx + 1 }}</span>
                <div class="rw-side-source-body">
                  <div class="rw-side-source-top">
                    <span class="rw-side-source-label" :title="pill.label">{{ pill.label }}</span>
                    <span class="rw-side-source-kind" :class="'rw-kind-' + pill.kind">
                      {{ pill.kind === 'raw' ? '原件' : '百科' }}
                    </span>
                  </div>
                  <div class="rw-side-source-sub" :title="pill.sub">{{ pill.sub }}</div>
                </div>
                <span class="rw-side-source-arrow">›</span>
              </button>
            </div>
          </div>

          <div v-if="answerHeadings.length >= 2" class="rw-side-card rw-side-toc-card">
            <div class="rw-side-card-head">
              <span class="rw-side-card-title">回答目录</span>
              <span class="rw-side-card-hint">点击快速定位</span>
            </div>
            <div class="rw-side-toc-list">
              <button
                v-for="(h, idx) in answerHeadings"
                :key="idx + '-' + h.text"
                type="button"
                class="rw-side-toc-item"
                :class="{ 'rw-is-sub': h.level >= 3 }"
                :title="h.text"
                @click="scrollToHeading(idx)"
              >
                <span class="rw-toc-dot"></span>
                <span class="rw-toc-text">{{ h.text }}</span>
              </button>
            </div>
          </div>

          <div v-if="!streaming && followups.length" class="rw-side-card">
            <div class="rw-side-card-head">
              <span class="rw-side-card-title">相关追问</span>
            </div>
            <div class="rw-side-followup-list">
              <button
                v-for="fq in followups"
                :key="fq"
                type="button"
                class="rw-side-followup-btn"
                @click="runChip(fq)"
              >
                <span>{{ fq }}</span>
                <span class="rw-side-followup-arrow">→</span>
              </button>
            </div>
          </div>
        </aside>
      </div>
    </div>

    <div v-if="drawerVisible" class="rw-drawer-backdrop" @click="onDrawerMaskClick">
      <div class="rw-drawer-panel" role="dialog" aria-modal="true">
        <div class="rw-drawer-header">
          <div class="rw-drawer-head-wrap">
            <div class="rw-drawer-head-top">
              <div class="rw-drawer-head-title">{{ drawerTitle }}</div>
              <button type="button" class="rw-drawer-close" title="关闭 (ESC)" @click="closeDrawer">×</button>
            </div>
            <div v-if="drawerStack.length > 1" class="rw-drawer-nav-bar">
              <button type="button" class="rw-drawer-back-btn" @click="goBackInDrawer">
                ← 返回
              </button>
              <span class="rw-drawer-nav-sep">|</span>
              <div class="rw-drawer-breadcrumbs">
                <span
                  v-for="(item, idx) in drawerStack"
                  :key="item.key + '-' + idx"
                  class="rw-crumb-wrap"
                >
                  <span v-if="idx > 0" class="rw-crumb-arrow">/</span>
                  <button
                    v-if="idx < drawerStack.length - 1"
                    type="button"
                    class="rw-crumb-btn"
                    :title="item.label"
                    @click="jumpDrawerTo(idx)"
                  >{{ item.label }}</button>
                  <span v-else class="rw-crumb-current" :title="item.label">{{ item.label }}</span>
                </span>
              </div>
            </div>
          </div>
        </div>

        <div ref="drawerBodyRef" class="rw-drawer-body">
          <div v-if="drawerLoading" class="rw-skeleton" style="padding: 8px 0;">
            <div class="rw-sk-line rw-sk-w60"></div>
            <div class="rw-sk-line rw-sk-w100"></div>
            <div class="rw-sk-line rw-sk-w90"></div>
            <div class="rw-sk-line rw-sk-w80"></div>
          </div>

          <div v-else-if="activePill">
            <div class="rw-drawer-sub">{{ activePill.sub }}</div>

            <template v-if="activePill.kind === 'raw'">
              <div
                class="rw-markdown-body rw-drawer-table-wrap"
                v-html="renderMarkdown(activePill.tableMarkdown || '')"
              ></div>
              <div class="rw-drawer-actions">
                <a
                  v-if="activePill.externalPath"
                  :href="rawDownloadUrl(activePill.externalPath)"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="rw-btn-primary"
                >
                  下载原始文件 ↗
                </a>
              </div>
            </template>

            <template v-else-if="activePill.kind === 'wiki'">
              <div
                v-if="activePill.resolvedSources && activePill.resolvedSources.length"
                class="rw-drawer-source-box"
              >
                <div class="rw-drawer-source-cap">支撑原始文件</div>
                <div
                  v-for="src in activePill.resolvedSources"
                  :key="src.raw_path"
                  class="rw-drawer-src-row"
                >
                  <span>{{ src.original_filename }}</span>
                  <a
                    v-if="src.external_path"
                    :href="rawDownloadUrl(src.external_path)"
                    target="_blank"
                    rel="noopener noreferrer"
                    class="rw-drawer-dl-link"
                  >下载原件 ↗</a>
                </div>
              </div>
              <div
                class="rw-markdown-body"
                style="margin-top: 14px;"
                v-html="renderMarkdown(drawerWikiBody)"
                @click="handleDrawerProseClick"
              ></div>
            </template>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
export default {
  name: 'RegWikiSearchPage',
  props: {
    apiBase: {
      type: String,
      default: '/regwiki-api',
    },
    userLabel: {
      type: String,
      default: '',
    },
  },
  data: function () {
    var scenarioCards = [
      {
        tone: 'blue',
        icon: '§',
        tag: '条款明细精查',
        query: 'PPWR 第12条对应哪些合规义务？',
      },
      {
        tone: 'emerald',
        icon: '✓',
        tag: '红线与限值核查',
        query: '包装中 PFAS 的限值与生效要求是什么？',
      },
      {
        tone: 'violet',
        icon: '◷',
        tag: '时间节点与里程碑',
        query: '欧盟 PPWR 法规对包装有哪些核心合规要求和里程碑？',
      },
      {
        tone: 'amber',
        icon: '✎',
        tag: '包装标签与自查',
        query: '欧盟包装标签和分类回收有哪些具体要求？',
      },
    ]
    var quickChips = []
    for (var i = 0; i < scenarioCards.length; i++) {
      quickChips.push(scenarioCards[i].query)
    }
    return {
      categoryLabels: {
        summaries: '资料摘要',
        entities: '法规与主体',
        concepts: '合规概念',
        comparisons: '条款对比',
        syntheses: '实操指南',
      },
      statusLabels: {
        active: '现行有效',
        upcoming: '即将生效',
        revised: '已修订',
        repealed: '已废止',
        draft: '征求意见',
      },
      question: '',
      activeQuery: '',
      inputFocused: false,
      bilingualMode: false,
      bilingualLayout: 'side',
      loading: false,
      streaming: false,
      statusText: '正在检索企业内部法规库并核对原件条款...',
      errorMsg: '',
      result: null,
      activeAbortController: null,

      feedbackState: 'idle',
      feedbackPanelOpen: false,
      feedbackReason: '',
      feedbackComment: '',
      feedbackSubmitting: false,
      feedbackReasonOptions: [
        { value: 'missing_clause', label: '遗漏条款/义务' },
        { value: 'inaccurate', label: '解读有偏差' },
        { value: 'outdated', label: '法规已过时' },
        { value: 'irrelevant', label: '答非所问' },
      ],

      drawerVisible: false,
      drawerLoading: false,
      drawerStack: [],
      drawerWikiBody: '',
      wikiBodyCache: {},
      allWikiPagesCache: null,
      hoveredCiteIdx: null,

      toastMsg: '',
      toastType: 'info',
      toastTimer: null,

      scenarioCards: scenarioCards,
      quickChips: quickChips,
    }
  },
  computed: {
    normalizedApiBase: function () {
      var s = String(this.apiBase || '')
      var slash = String.fromCharCode(47)
      while (s.length > 0 && s.charAt(s.length - 1) === slash) {
        s = s.slice(0, s.length - 1)
      }
      return s
    },
    hasResult: function () {
      return Boolean(this.loading || this.result || this.errorMsg)
    },
    isBilingualResult: function () {
      return Boolean(this.result ? this.result.bilingual : this.bilingualMode)
    },
    statusDotStyle: function () {
      if (this.streaming) return {}
      return {
        background: this.totalEvidenceCount > 0 ? '#10b981' : '#9ca3af',
      }
    },
    enModeBadgeLabel: function () {
      if (!this.result || !this.result.bilingual_mode) return ''
      return this.result.bilingual_mode === 'parallel' ? '同源直出' : '1:1 镜像'
    },
    enModeBadgeTitle: function () {
      if (!this.result || !this.result.bilingual_mode) return ''
      if (this.result.bilingual_mode === 'parallel') {
        return '独立同源英文生成：基于同一批内部法规依据并行直出'
      }
      return '中文 1:1 镜像翻译：与中文段落及表格严格一一对齐'
    },
    enWaitingNote: function () {
      if (this.result && this.result.bilingual_mode === 'parallel') {
        return '正在基于内部法规库并行生成英文合规解答...'
      }
      if (
        this.result &&
        (this.result.phase === 'streaming_bilingual' || this.result.phase === 'translating_en')
      ) {
        return '首段中文已就绪，正在 1:1 镜像流式译为英文...'
      }
      return '中文首段生成中，首段就绪后立即同步镜像英译...'
    },
    activePill: function () {
      return this.drawerStack.length > 0 ? this.drawerStack[this.drawerStack.length - 1] : null
    },
    drawerTitle: function () {
      return this.activePill ? this.activePill.label : '引用来源'
    },
    sourcePills: function () {
      if (!this.result) return []
      var pills = []
      var rawHits = (this.result.raw_drilldown && this.result.raw_drilldown.hits) || []
      for (var i = 0; i < rawHits.length; i++) {
        var h = rawHits[i]
        var secName = this.stripSheetPrefix(h.section)
        if (h.kind === 'passage' || (!h.header && h.content)) {
          var truncNoteP = h.truncated ? '（原文较长，已展示核心前段）' : ''
          pills.push({
            key: 'raw-psg-' + i + '-' + h.section,
            kind: 'raw',
            label: '原文 · ' + secName,
            sub: '官方法规原文段落 · ' + h.original_filename + ' · ' + secName + truncNoteP,
            rawPath: h.raw_path,
            externalPath: h.external_path,
            tableMarkdown: h.content || '',
          })
        } else {
          var sep = this.buildTableSepLine(h.header)
          var rowLabel = h.truncated
            ? '前 ' + h.row_count + '/' + h.total_matched + ' 行'
            : h.row_count + ' 行'
          var truncNoteR = h.truncated
            ? '（共命中 ' + h.total_matched + ' 行，当前展示最相关的前 ' + h.row_count + ' 行）'
            : ''
          pills.push({
            key: 'raw-' + i + '-' + h.section,
            kind: 'raw',
            label: secName + ' · ' + rowLabel,
            sub: '原始台账精准定位 · ' + h.original_filename + ' · ' + secName + truncNoteR,
            rawPath: h.raw_path,
            externalPath: h.external_path,
            tableMarkdown: (h.header || '') + '\n' + sep + '\n' + (h.rows || []).join('\n'),
          })
        }
      }

      var cited = this.result.cited_pages || []
      var retrieved = this.result.retrieved_pages || []
      var wikiPages = cited.length > 0 ? cited : retrieved.slice(0, 4)
      for (var j = 0; j < wikiPages.length; j++) {
        var p = wikiPages[j]
        pills.push({
          key: 'wiki-' + p.path,
          kind: 'wiki',
          label: p.title,
          sub:
            '法规百科 · ' +
            (this.categoryLabels[p.category] || p.category) +
            ' · ' +
            (this.statusLabels[p.status] || p.status),
          wikiPath: p.path,
          wikiTitle: p.title,
          wikiAliases: Array.isArray(p.aliases) ? p.aliases : [],
          resolvedSources: p.resolved_sources || [],
        })
      }
      return pills
    },
    totalEvidenceCount: function () {
      return this.sourcePills.length
    },
    citationIndexMap: function () {
      var map = {}
      var list = this.sourcePills || []
      for (var i = 0; i < list.length; i++) {
        var pill = list[i]
        if (!pill || pill.kind !== 'wiki' || !pill.wikiTitle) continue
        var num = i + 1
        var mainKey = this.normalizeWikiTitleKey(pill.wikiTitle)
        if (mainKey && !map[mainKey]) map[mainKey] = num
        var stem = this.stripParensContent(mainKey)
        if (stem.length >= 4 && !map[stem]) map[stem] = num
        var aliases = pill.wikiAliases || []
        for (var j = 0; j < aliases.length; j++) {
          var aKey = this.normalizeWikiTitleKey(aliases[j])
          if (aKey && !map[aKey]) map[aKey] = num
        }
      }
      return map
    },
    metaSummaryText: function () {
      if (!this.result) return ''
      var hits = (this.result.raw_drilldown && this.result.raw_drilldown.hits) || []
      var rawRows = 0
      for (var i = 0; i < hits.length; i++) {
        rawRows += hits[i].row_count || 0
      }
      var wikiCount = (this.result.retrieved_pages || []).length
      if (rawRows === 0 && wikiCount === 0) {
        return '内部法规库暂未收录相关依据'
      }
      var parts = ['基于企业内部法规库']
      var clauses =
        (this.result.raw_drilldown &&
          this.result.raw_drilldown.anchors &&
          this.result.raw_drilldown.anchors.clauses) ||
        []
      if (clauses.length) {
        var clauseTexts = []
        for (var c = 0; c < clauses.length; c++) {
          clauseTexts.push('第' + clauses[c] + '条 / Art.' + clauses[c])
        }
        parts.push('已定位 ' + clauseTexts.join('、'))
      }
      if (rawRows > 0) parts.push('核对原始资料 ' + rawRows + ' 处')
      if (wikiCount > 0) parts.push('参考 ' + wikiCount + ' 篇法规百科')
      if (this.streaming) {
        parts.push(
          this.result.phase === 'translating_en'
            ? '中文已定稿，正在 1:1 镜像英译...'
            : '正在实时生成解答...'
        )
      } else if (this.result.cached) {
        parts.push('极速缓存命中')
      } else if (this.result.timings && this.result.timings.total_ms) {
        parts.push('耗时 ' + (this.result.timings.total_ms / 1000).toFixed(1) + 's')
      }
      return parts.join(' · ')
    },
    followups: function () {
      if (!this.result) return []
      var out = []
      for (var i = 0; i < this.quickChips.length; i++) {
        if (this.quickChips[i] !== this.activeQuery) {
          out.push(this.quickChips[i])
          if (out.length >= 2) break
        }
      }
      return out
    },
    answerHeadings: function () {
      var md = this.result && this.result.answer ? String(this.result.answer) : ''
      if (!md) return []
      var fenceMark = this.getFenceMark()
      var items = []
      var inCode = false
      var lines = this.replaceAllStr(md, '\r\n', '\n').split('\n')
      for (var i = 0; i < lines.length; i++) {
        var line = lines[i].trim()
        if (line.indexOf(fenceMark) === 0) {
          inCode = !inCode
          continue
        }
        if (inCode) continue
        var hInfo = this.parseHeadingLine(line)
        if (!hInfo || hInfo.level < 2 || hInfo.level > 3) continue
        var clean = this.cleanHeadingText(hInfo.text)
        if (clean) {
          items.push({ level: hInfo.level, text: clean })
          if (items.length >= 18) break
        }
      }
      return items
    },
    hasSideContent: function () {
      if (!this.result) return false
      return (
        this.sourcePills.length > 0 ||
        this.answerHeadings.length >= 2 ||
        (!this.streaming && this.followups.length > 0)
      )
    },
  },
  watch: {
    hoveredCiteIdx: function (val) {
      var roots = [this.$refs.proseRef, this.$refs.proseEnRef]
      for (var r = 0; r < roots.length; r++) {
        var root = roots[r]
        if (!root) continue
        var chips = root.querySelectorAll('.rw-wikilink-chip[data-cite-idx]')
        for (var i = 0; i < chips.length; i++) {
          var node = chips[i]
          var idxVal = Number(node.getAttribute('data-cite-idx') || 0)
          if (val !== null && idxVal === val) {
            node.classList.add('rw-is-cite-active')
          } else {
            node.classList.remove('rw-is-cite-active')
          }
        }
      }
    },
  },
  created: function () {
    this._activeSearchSeq = 0
  },
  mounted: function () {
    window.addEventListener('keydown', this.handleKeydown)
  },
  beforeDestroy: function () {
    window.removeEventListener('keydown', this.handleKeydown)
    this.stopStreaming()
    if (this.toastTimer) clearTimeout(this.toastTimer)
  },
  methods: {
    /* -------------------- Pure-String Low-Code Safe Utilities (0 Regex Literals) -------------------- */
    getBacktickChar: function () {
      return String.fromCharCode(96)
    },
    getFenceMark: function () {
      var bt = String.fromCharCode(96)
      return bt + bt + bt
    },
    replaceAllStr: function (str, from, to) {
      var s = String(str == null ? '' : str)
      if (!from) return s
      return s.split(from).join(to)
    },
    isWhitespaceChar: function (ch) {
      return ch === ' ' || ch === '\t' || ch === '\n' || ch === '\r' || ch === '\f' || ch === '\v' || ch === '\u3000'
    },
    stripAllWhitespace: function (str) {
      var s = String(str || '')
      var out = ''
      for (var i = 0; i < s.length; i++) {
        var ch = s.charAt(i)
        if (!this.isWhitespaceChar(ch)) out += ch
      }
      return out
    },
    collapseWhitespace: function (str) {
      var s = String(str || '')
      var out = ''
      var prevSpace = false
      for (var i = 0; i < s.length; i++) {
        var ch = s.charAt(i)
        if (this.isWhitespaceChar(ch)) {
          if (!prevSpace) {
            out += ' '
            prevSpace = true
          }
        } else {
          out += ch
          prevSpace = false
        }
      }
      return out.trim()
    },
    countChar: function (str, targetCh) {
      var n = 0
      for (var i = 0; i < str.length; i++) {
        if (str.charAt(i) === targetCh) n++
      }
      return n
    },
    stripParensContent: function (str) {
      var s = String(str || '')
      var out = ''
      var inParen = false
      for (var i = 0; i < s.length; i++) {
        var ch = s.charAt(i)
        if (ch === '(') {
          inParen = true
        } else if (ch === ')' && inParen) {
          inParen = false
        } else if (!inParen) {
          out += ch
        }
      }
      return out
    },
    stripSheetPrefix: function (section) {
      var s = String(section || '')
      if (s.indexOf('Sheet:') === 0) {
        return s.slice(6).trim()
      }
      return s
    },
    buildTableSepLine: function (header) {
      var h = String(header || '')
      var parts = h.split('|')
      var out = []
      for (var i = 0; i < parts.length; i++) {
        if (parts[i].trim() === '') {
          out.push('')
        } else {
          out.push(' :--- ')
        }
      }
      return out.join('|')
    },
    escapeHtml: function (str) {
      var s = String(str == null ? '' : str)
      s = this.replaceAllStr(s, '&', '&amp;')
      s = this.replaceAllStr(s, '<', '&lt;')
      s = this.replaceAllStr(s, '>', '&gt;')
      s = this.replaceAllStr(s, '"', '&quot;')
      s = this.replaceAllStr(s, "'", '&#39;')
      return s
    },
    unescapeBasicEntities: function (str) {
      var s = String(str || '')
      s = this.replaceAllStr(s, '&amp;', '&')
      s = this.replaceAllStr(s, '&quot;', '"')
      s = this.replaceAllStr(s, '&#39;', "'")
      s = this.replaceAllStr(s, '&lt;', '<')
      s = this.replaceAllStr(s, '&gt;', '>')
      return s
    },
    isSafeUrl: function (url) {
      var s = String(url || '').trim().toLowerCase()
      var slash = String.fromCharCode(47)
      var httpPrefix = 'http:' + slash + slash
      var httpsPrefix = 'https:' + slash + slash
      return s.indexOf(httpPrefix) === 0 || s.indexOf(httpsPrefix) === 0 || s.indexOf('mailto:') === 0
    },
    isAsciiUrlChar: function (ch) {
      var code = ch.charCodeAt(0)
      if (code >= 65 && code <= 90) return true
      if (code >= 97 && code <= 122) return true
      if (code >= 48 && code <= 57) return true
      var allowed = '-._~:?#[]@!$&()*+,;=%' + "'" + String.fromCharCode(47)
      return allowed.indexOf(ch) >= 0
    },
    trimTrailingUrlPunct: function (url) {
      var u = String(url || '')
      while (u.length > 0) {
        var ch = u.charAt(u.length - 1)
        if (
          ch === '.' ||
          ch === ',' ||
          ch === ';' ||
          ch === ':' ||
          ch === '!' ||
          ch === '?' ||
          ch === "'" ||
          ch === '"'
        ) {
          u = u.slice(0, -1)
        } else if (ch === ')') {
          if (this.countChar(u, ')') > this.countChar(u, '(')) {
            u = u.slice(0, -1)
          } else {
            break
          }
        } else if (ch === ']') {
          if (this.countChar(u, ']') > this.countChar(u, '[')) {
            u = u.slice(0, -1)
          } else {
            break
          }
        } else {
          break
        }
      }
      return u
    },
    normalizeWikiTitleKey: function (text) {
      var s = String(text || '').trim().toLowerCase()
      s = this.replaceAllStr(s, '（', '(')
      s = this.replaceAllStr(s, '）', ')')
      s = this.replaceAllStr(s, '【', '[')
      s = this.replaceAllStr(s, '】', ']')
      return this.stripAllWhitespace(s)
    },
    isAsciiDigit: function (ch) {
      var c = ch.charCodeAt(0)
      return c >= 48 && c <= 57
    },
    parseHeadingLine: function (trimmed) {
      var lvl = 0
      while (lvl < trimmed.length && lvl < 4 && trimmed.charAt(lvl) === '#') {
        lvl++
      }
      if (lvl === 0 || lvl >= trimmed.length) return null
      if (!this.isWhitespaceChar(trimmed.charAt(lvl))) return null
      var rest = trimmed.slice(lvl).trim()
      if (!rest) return null
      return { level: lvl, text: rest }
    },
    isHrLine: function (trimmed) {
      if (trimmed.length < 3) return false
      var first = trimmed.charAt(0)
      if (first !== '-' && first !== '*' && first !== '_') return false
      for (var i = 1; i < trimmed.length; i++) {
        if (trimmed.charAt(i) !== first) return false
      }
      return true
    },
    stripUnorderedListPrefix: function (line) {
      var i = 0
      while (i < line.length && this.isWhitespaceChar(line.charAt(i))) i++
      if (i + 1 >= line.length) return null
      var marker = line.charAt(i)
      if (marker !== '-' && marker !== '*' && marker !== '•') return null
      if (!this.isWhitespaceChar(line.charAt(i + 1))) return null
      var j = i + 1
      while (j < line.length && this.isWhitespaceChar(line.charAt(j))) j++
      return line.slice(j)
    },
    stripOrderedListPrefix: function (line) {
      var i = 0
      while (i < line.length && this.isWhitespaceChar(line.charAt(i))) i++
      var start = i
      while (i < line.length && this.isAsciiDigit(line.charAt(i))) i++
      if (i === start || i + 1 >= line.length) return null
      if (line.charAt(i) !== '.') return null
      if (!this.isWhitespaceChar(line.charAt(i + 1))) return null
      var j = i + 1
      while (j < line.length && this.isWhitespaceChar(line.charAt(j))) j++
      return line.slice(j)
    },
    stripBlockquotePrefix: function (trimmed) {
      if (trimmed.charAt(0) !== '>') return trimmed
      var rest = trimmed.slice(1)
      if (rest.length > 0 && this.isWhitespaceChar(rest.charAt(0))) {
        rest = rest.slice(1)
      }
      return rest
    },
    splitTableRow: function (line) {
      var l = String(line || '').trim()
      if (l.charAt(0) === '|') l = l.slice(1)
      if (l.length > 0 && l.charAt(l.length - 1) === '|') l = l.slice(0, -1)
      var cells = []
      var buf = ''
      var inWiki = false
      var inCode = false
      var bt = this.getBacktickChar()
      for (var i = 0; i < l.length; i++) {
        var ch = l.charAt(i)
        var next = i + 1 < l.length ? l.charAt(i + 1) : ''
        if (ch === bt) {
          inCode = !inCode
          buf += ch
        } else if (!inCode && ch === '[' && next === '[') {
          inWiki = true
          buf += '[['
          i++
        } else if (!inCode && inWiki && ch === ']' && next === ']') {
          inWiki = false
          buf += ']]'
          i++
        } else if (!inCode && !inWiki && ch === '|') {
          cells.push(buf.trim())
          buf = ''
        } else {
          buf += ch
        }
      }
      cells.push(buf.trim())
      return cells
    },
    isTableSepCell: function (cell) {
      var c = String(cell || '').trim()
      if (c.length < 3) return false
      var start = c.charAt(0) === ':' ? 1 : 0
      var end = c.charAt(c.length - 1) === ':' ? c.length - 1 : c.length
      if (end - start < 3) return false
      for (var i = start; i < end; i++) {
        if (c.charAt(i) !== '-') return false
      }
      return true
    },
    isTableSepLine: function (line) {
      var trimmed = String(line || '').trim()
      if (trimmed.indexOf('|') < 0) return false
      var cells = this.splitTableRow(trimmed)
      if (cells.length === 0) return false
      for (var i = 0; i < cells.length; i++) {
        if (!this.isTableSepCell(cells[i])) return false
      }
      return true
    },
    replaceBrTags: function (raw, stashFn) {
      var s = String(raw || '')
      var low = s.toLowerCase()
      var slash = String.fromCharCode(47)
      var out = ''
      var pos = 0
      while (pos < s.length) {
        var idx = low.indexOf('<br', pos)
        if (idx < 0) {
          out += s.slice(pos)
          break
        }
        var j = idx + 3
        while (j < s.length && this.isWhitespaceChar(s.charAt(j))) j++
        if (j < s.length && s.charAt(j) === slash) j++
        if (j < s.length && s.charAt(j) === '>') {
          out += s.slice(pos, idx) + stashFn('<br/>')
          pos = j + 1
        } else {
          out += s.slice(pos, idx + 3)
          pos = idx + 3
        }
      }
      return out
    },
    replaceInlineCodeSpans: function (raw, stashFn) {
      var bt = this.getBacktickChar()
      var out = ''
      var pos = 0
      while (pos < raw.length) {
        var open = raw.indexOf(bt, pos)
        if (open < 0) {
          out += raw.slice(pos)
          break
        }
        var close = raw.indexOf(bt, open + 1)
        if (close < 0) {
          out += raw.slice(pos)
          break
        }
        var inner = raw.slice(open + 1, close)
        if (!inner || inner.indexOf('\n') >= 0) {
          out += raw.slice(pos, open + 1)
          pos = open + 1
        } else {
          out += raw.slice(pos, open) + stashFn('<code class="rw-inline-code">' + this.escapeHtml(inner) + '</code>')
          pos = close + 1
        }
      }
      return out
    },
    replaceWikilinkTokens: function (escapedStr, stashFn, lookupCiteIdxFn, displayMode) {
      var out = ''
      var pos = 0
      while (pos < escapedStr.length) {
        var open = escapedStr.indexOf('[[', pos)
        if (open < 0) {
          out += escapedStr.slice(pos)
          break
        }
        var close = escapedStr.indexOf(']]', open + 2)
        if (close < 0) {
          out += escapedStr.slice(pos)
          break
        }
        var inner = escapedStr.slice(open + 2, close)
        if (!inner || inner.indexOf('[') >= 0 || inner.indexOf(']') >= 0) {
          out += escapedStr.slice(pos, open + 2)
          pos = open + 2
          continue
        }
        var pipeIdx = inner.indexOf('|')
        var target = (pipeIdx >= 0 ? inner.slice(0, pipeIdx) : inner).trim()
        var label = (pipeIdx >= 0 ? inner.slice(pipeIdx + 1) : target).trim()
        if (!target) {
          out += escapedStr.slice(pos, close + 2)
          pos = close + 2
          continue
        }
        var citeIdx = lookupCiteIdxFn(target, label)
        var chipHtml = ''
        if (displayMode === 'ref') {
          if (citeIdx !== null) {
            chipHtml =
              '<a href="javascript:void(0)" class="rw-wikilink-chip rw-has-cite-idx rw-is-ref-chip" data-wikilink="' +
              target +
              '" data-cite-idx="' +
              citeIdx +
              '" title="' +
              target +
              '"><span class="rw-wikilink-idx">' +
              citeIdx +
              '</span>Ref.' +
              citeIdx +
              '</a>'
          } else {
            chipHtml =
              '<a href="javascript:void(0)" class="rw-wikilink-chip rw-is-ref-chip" data-wikilink="' +
              target +
              '" title="' +
              target +
              '">Ref</a>'
          }
        } else if (citeIdx !== null) {
          chipHtml =
            '<a href="javascript:void(0)" class="rw-wikilink-chip rw-has-cite-idx" data-wikilink="' +
            target +
            '" data-cite-idx="' +
            citeIdx +
            '"><span class="rw-wikilink-idx">' +
            citeIdx +
            '</span>' +
            label +
            '</a>'
        } else {
          chipHtml =
            '<a href="javascript:void(0)" class="rw-wikilink-chip" data-wikilink="' +
            target +
            '">' +
            label +
            '</a>'
        }
        out += escapedStr.slice(pos, open) + stashFn(chipHtml)
        pos = close + 2
      }
      return out
    },
    replaceMarkdownLinks: function (escapedStr, stashFn) {
      var out = ''
      var pos = 0
      while (pos < escapedStr.length) {
        var open = escapedStr.indexOf('[', pos)
        if (open < 0) {
          out += escapedStr.slice(pos)
          break
        }
        var mid = escapedStr.indexOf('](', open + 1)
        if (mid < 0) {
          out += escapedStr.slice(pos)
          break
        }
        var label = escapedStr.slice(open + 1, mid)
        if (!label || label.indexOf(']') >= 0 || label.indexOf('\n') >= 0) {
          out += escapedStr.slice(pos, open + 1)
          pos = open + 1
          continue
        }
        var close = escapedStr.indexOf(')', mid + 2)
        if (close < 0) {
          out += escapedStr.slice(pos, open + 1)
          pos = open + 1
          continue
        }
        var rawUrl = escapedStr.slice(mid + 2, close)
        if (!rawUrl || rawUrl.indexOf(' ') >= 0 || rawUrl.indexOf('\n') >= 0) {
          out += escapedStr.slice(pos, open + 1)
          pos = open + 1
          continue
        }
        var unescapedUrl = this.replaceAllStr(rawUrl, '&amp;', '&')
        if (!this.isSafeUrl(unescapedUrl)) {
          out += escapedStr.slice(pos, open) + label
          pos = close + 1
          continue
        }
        out +=
          escapedStr.slice(pos, open) +
          stashFn(
            '<a href="' +
              this.escapeHtml(unescapedUrl) +
              '" target="_blank" rel="noopener noreferrer" class="rw-ext-link">' +
              label +
              '</a>'
          )
        pos = close + 1
      }
      return out
    },
    replaceBareUrls: function (escapedStr, stashFn) {
      var slash = String.fromCharCode(47)
      var httpProto = 'http:' + slash + slash
      var httpsProto = 'https:' + slash + slash
      var out = ''
      var pos = 0
      while (pos < escapedStr.length) {
        var iHttp = escapedStr.indexOf(httpProto, pos)
        var iHttps = escapedStr.indexOf(httpsProto, pos)
        var start = -1
        if (iHttp >= 0 && iHttps >= 0) start = iHttp < iHttps ? iHttp : iHttps
        else if (iHttp >= 0) start = iHttp
        else if (iHttps >= 0) start = iHttps
        if (start < 0) {
          out += escapedStr.slice(pos)
          break
        }
        var end = start
        while (end < escapedStr.length && this.isAsciiUrlChar(escapedStr.charAt(end))) {
          end++
        }
        var match = escapedStr.slice(start, end)
        var clean = this.trimTrailingUrlPunct(match)
        var tail = match.slice(clean.length)
        var unescaped = this.replaceAllStr(clean, '&amp;', '&')
        if (clean && this.isSafeUrl(unescaped)) {
          out +=
            escapedStr.slice(pos, start) +
            stashFn(
              '<a href="' +
                this.escapeHtml(unescaped) +
                '" target="_blank" rel="noopener noreferrer" class="rw-ext-link">' +
                clean +
                '</a>'
            ) +
            tail
        } else {
          out += escapedStr.slice(pos, end)
        }
        pos = end
      }
      return out
    },
    replaceDelimitedTag: function (str, marker, tagName) {
      var out = ''
      var pos = 0
      var mLen = marker.length
      while (pos < str.length) {
        var open = str.indexOf(marker, pos)
        if (open < 0) {
          out += str.slice(pos)
          break
        }
        var close = str.indexOf(marker, open + mLen)
        if (close < 0) {
          out += str.slice(pos)
          break
        }
        var inner = str.slice(open + mLen, close)
        if (!inner || inner.indexOf('\n') >= 0 || inner.indexOf('*') >= 0) {
          out += str.slice(pos, open + mLen)
          pos = open + mLen
        } else {
          out += str.slice(pos, open) + '<' + tagName + '>' + inner + '</' + tagName + '>'
          pos = close + mLen
        }
      }
      return out
    },
    restoreSentinels: function (str, prefix, suffix, list) {
      var out = ''
      var pos = 0
      while (pos < str.length) {
        var idx = str.indexOf(prefix, pos)
        if (idx < 0) {
          out += str.slice(pos)
          break
        }
        var end = str.indexOf(suffix, idx + prefix.length)
        if (end < 0) {
          out += str.slice(pos)
          break
        }
        var numStr = str.slice(idx + prefix.length, end)
        var num = Number(numStr)
        if (!isNaN(num) && num >= 0 && num < list.length) {
          out += str.slice(pos, idx) + list[num]
          pos = end + suffix.length
        } else {
          out += str.slice(pos, idx + prefix.length)
          pos = idx + prefix.length
        }
      }
      return out
    },
    cleanHeadingText: function (raw) {
      var s = String(raw || '')
      var out = ''
      var pos = 0
      while (pos < s.length) {
        var open = s.indexOf('[[', pos)
        if (open < 0) {
          out += s.slice(pos)
          break
        }
        var close = s.indexOf(']]', open + 2)
        if (close < 0) {
          out += s.slice(pos)
          break
        }
        var inner = s.slice(open + 2, close)
        var pipe = inner.indexOf('|')
        out += s.slice(pos, open) + (pipe >= 0 ? inner.slice(pipe + 1) : inner)
        pos = close + 2
      }
      var stripped = ''
      var bt = this.getBacktickChar()
      for (var i = 0; i < out.length; i++) {
        var ch = out.charAt(i)
        if (ch !== '*' && ch !== '_' && ch !== bt && ch !== '~') {
          stripped += ch
        }
      }
      stripped = stripped.trim()
      while (stripped.length > 0 && stripped.charAt(stripped.length - 1) === '#') {
        stripped = stripped.slice(0, -1).trim()
      }
      return stripped
    },
    renderMarkdown: function (src, citationIndexMap, citeDisplayMode) {
      if (!src) return ''
      var self = this
      var text = this.replaceAllStr(String(src), '\r\n', '\n')
      var fenceMark = this.getFenceMark()
      var codeBlocks = []
      var displayMode = citeDisplayMode === 'ref' ? 'ref' : 'full'

      var lookupCiteIdx = function (escapedTarget, escapedLabel) {
        if (!citationIndexMap) return null
        var rawTarget = self.unescapeBasicEntities(escapedTarget)
        var rawLabel = self.unescapeBasicEntities(escapedLabel)
        var mainKey = self.normalizeWikiTitleKey(rawTarget)
        var keys = [mainKey]
        var stem = self.stripParensContent(mainKey)
        if (stem.length >= 4) keys.push(stem)
        if (rawLabel && rawLabel !== rawTarget) {
          var lKey = self.normalizeWikiTitleKey(rawLabel)
          if (lKey) keys.push(lKey)
        }
        for (var k = 0; k < keys.length; k++) {
          var val = citationIndexMap[keys[k]]
          if (typeof val === 'number' && val > 0) return val
        }
        return null
      }

      var renderInline = function (raw) {
        var placeholders = []
        var stash = function (html) {
          var id = placeholders.length
          placeholders.push(html)
          return '__RW_INL_' + id + '__'
        }
        var s = self.replaceBrTags(raw, stash)
        s = self.replaceInlineCodeSpans(s, stash)
        s = self.escapeHtml(s)
        s = self.replaceWikilinkTokens(s, stash, lookupCiteIdx, displayMode)
        s = self.replaceMarkdownLinks(s, stash)
        s = self.replaceBareUrls(s, stash)
        s = self.replaceDelimitedTag(s, '**', 'strong')
        s = self.replaceDelimitedTag(s, '*', 'em')
        return self.restoreSentinels(s, '__RW_INL_', '__', placeholders)
      }

      // 1) Extract fenced code blocks line-by-line (zero regex, zero NUL chars)
      var rawLines = text.split('\n')
      var lines = []
      var idxLine = 0
      while (idxLine < rawLines.length) {
        var curTrim = rawLines[idxLine].trim()
        if (curTrim.indexOf(fenceMark) === 0) {
          var lang = curTrim.slice(3).trim()
          var codeLines = []
          idxLine++
          while (idxLine < rawLines.length && rawLines[idxLine].trim().indexOf(fenceMark) !== 0) {
            codeLines.push(rawLines[idxLine])
            idxLine++
          }
          if (idxLine < rawLines.length) idxLine++
          var cbIdx = codeBlocks.length
          var cls = lang ? ' class="rw-lang-' + this.escapeHtml(lang) + '"' : ''
          codeBlocks.push('<pre class="rw-pre"><code' + cls + '>' + this.escapeHtml(codeLines.join('\n')) + '</code></pre>')
          lines.push('__RW_CB_' + cbIdx + '__')
        } else {
          lines.push(rawLines[idxLine])
          idxLine++
        }
      }

      var out = []
      var i = 0
      while (i < lines.length) {
        var line = lines[i]
        var trimmed = line.trim()

        if (!trimmed) {
          i++
          continue
        }

        if (trimmed.indexOf('__RW_CB_') === 0 && trimmed.slice(trimmed.length - 2) === '__') {
          var cbNum = Number(trimmed.slice(8, trimmed.length - 2))
          if (!isNaN(cbNum) && cbNum >= 0 && cbNum < codeBlocks.length) {
            out.push(codeBlocks[cbNum])
            i++
            continue
          }
        }

        if (this.isHrLine(trimmed)) {
          out.push('<hr class="rw-hr" />')
          i++
          continue
        }

        var hInfo = this.parseHeadingLine(trimmed)
        if (hInfo) {
          out.push('<h' + hInfo.level + '>' + renderInline(hInfo.text) + '</h' + hInfo.level + '>')
          i++
          continue
        }

        if (trimmed.indexOf('|') >= 0 && i + 1 < lines.length && this.isTableSepLine(lines[i + 1])) {
          var headers = this.splitTableRow(trimmed)
          i += 2
          var rows = []
          while (i < lines.length && lines[i].trim().indexOf('|') >= 0) {
            rows.push(this.splitTableRow(lines[i]))
            i++
          }
          var tbl = '<div class="rw-table-scroll"><table><thead><tr>'
          for (var h = 0; h < headers.length; h++) {
            tbl += '<th>' + renderInline(headers[h]) + '</th>'
          }
          tbl += '</tr></thead><tbody>'
          for (var r = 0; r < rows.length; r++) {
            tbl += '<tr>'
            for (var c = 0; c < headers.length; c++) {
              tbl += '<td>' + renderInline(rows[r][c] || '') + '</td>'
            }
            tbl += '</tr>'
          }
          tbl += '</tbody></table></div>'
          out.push(tbl)
          continue
        }

        if (trimmed.charAt(0) === '>') {
          var bqLines = []
          while (i < lines.length && lines[i].trim().charAt(0) === '>') {
            bqLines.push(this.stripBlockquotePrefix(lines[i].trim()))
            i++
          }
          out.push('<blockquote>' + renderInline(bqLines.join('\n')).split('\n').join('<br/>') + '</blockquote>')
          continue
        }

        var ulFirst = this.stripUnorderedListPrefix(line)
        if (ulFirst !== null) {
          var ulItems = []
          while (i < lines.length) {
            var ulRest = this.stripUnorderedListPrefix(lines[i])
            if (ulRest === null) break
            ulItems.push('<li>' + renderInline(ulRest) + '</li>')
            i++
          }
          out.push('<ul>' + ulItems.join('') + '</ul>')
          continue
        }

        var olFirst = this.stripOrderedListPrefix(line)
        if (olFirst !== null) {
          var olItems = []
          while (i < lines.length) {
            var olRest = this.stripOrderedListPrefix(lines[i])
            if (olRest === null) break
            olItems.push('<li>' + renderInline(olRest) + '</li>')
            i++
          }
          out.push('<ol>' + olItems.join('') + '</ol>')
          continue
        }

        var pLines = []
        while (i < lines.length) {
          var curT = lines[i].trim()
          if (!curT) break
          if (curT.indexOf('__RW_CB_') === 0) break
          if (this.isHrLine(curT)) break
          if (this.parseHeadingLine(curT)) break
          if (curT.charAt(0) === '>') break
          if (this.stripUnorderedListPrefix(lines[i]) !== null) break
          if (this.stripOrderedListPrefix(lines[i]) !== null) break
          if (curT.indexOf('|') >= 0 && i + 1 < lines.length && this.isTableSepLine(lines[i + 1])) break
          pLines.push(lines[i])
          i++
        }
        if (pLines.length > 0) {
          out.push('<p>' + renderInline(pLines.join('\n')).split('\n').join('<br/>') + '</p>')
        } else {
          i++
        }
      }
      return out.join('\n')
    },

    /* -------------------- Networking & Interactions (Pure ES5 Promises) -------------------- */
    apiUrl: function (path) {
      return this.normalizedApiBase + '/api' + path
    },
    rawDownloadUrl: function (externalPath) {
      return this.apiUrl('/raw-download?path=' + encodeURIComponent(externalPath || ''))
    },
    handleProseMouseOver: function (e) {
      var target = e && e.target
      var chip = target && target.closest ? target.closest('.rw-wikilink-chip[data-cite-idx]') : null
      if (chip) {
        var num = Number(chip.getAttribute('data-cite-idx') || 0)
        this.hoveredCiteIdx = num > 0 ? num : null
      } else if (this.hoveredCiteIdx !== null) {
        this.hoveredCiteIdx = null
      }
    },
    scrollToHeading: function (idx) {
      var root = this.$refs.proseRef
      if (!root) return
      var nodes = root.querySelectorAll('h2, h3')
      var el = nodes[idx]
      if (!el || !el.scrollIntoView) return
      el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    },
    showToast: function (msg, type) {
      this.toastMsg = msg
      this.toastType = type || 'info'
      if (this.toastTimer) clearTimeout(this.toastTimer)
      var self = this
      this.toastTimer = setTimeout(function () {
        self.toastMsg = ''
      }, 2400)
    },
    handleKeydown: function (e) {
      if (e && e.key === 'Escape' && this.drawerVisible) {
        this.closeDrawer()
      }
    },
    onInputKeydown: function (e) {
      if (!e) return
      var isEnter = e.key === 'Enter' || e.keyCode === 13
      if (!isEnter) return
      if (e.isComposing || e.keyCode === 229) return
      var q = String(this.question || '').trim()
      if ((this.loading || this.streaming) && q && q === this.activeQuery) {
        return
      }
      this.handleSearch()
    },
    onCommentKeydown: function (e) {
      if (!e) return
      var isEnter = e.key === 'Enter' || e.keyCode === 13
      if (!isEnter || e.isComposing || e.keyCode === 229) return
      if (e.preventDefault) e.preventDefault()
      this.submitCorrectionFeedback()
    },
    onDrawerMaskClick: function (e) {
      if (e && e.target === e.currentTarget) {
        this.closeDrawer()
      }
    },
    clearInput: function () {
      this.question = ''
      if (this.$refs.inputRef) this.$refs.inputRef.focus()
    },
    stopStreaming: function () {
      this._activeSearchSeq = (this._activeSearchSeq || 0) + 1
      if (this.activeAbortController) {
        try {
          this.activeAbortController.abort()
        } catch (_e) {
          // ignore
        }
        this.activeAbortController = null
      }
      this.loading = false
      this.streaming = false
    },
    stripMarkdownForSummary: function (md, maxChars) {
      var limit = maxChars || 360
      var s = this.cleanHeadingText(md)
      var cleaned = ''
      var bt = this.getBacktickChar()
      for (var i = 0; i < s.length; i++) {
        var ch = s.charAt(i)
        if (ch === '#' || ch === '>' || ch === '*' || ch === bt || ch === '_' || ch === '|') {
          cleaned += ' '
        } else {
          cleaned += ch
        }
      }
      cleaned = this.collapseWhitespace(cleaned)
      return cleaned.length > limit ? cleaned.slice(0, limit) : cleaned
    },
    resetFeedbackState: function () {
      this.feedbackState = 'idle'
      this.feedbackPanelOpen = false
      this.feedbackReason = ''
      this.feedbackComment = ''
      this.feedbackSubmitting = false
    },
    toggleCorrectionPanel: function () {
      this.feedbackPanelOpen = !this.feedbackPanelOpen
    },
    toggleFeedbackReason: function (val) {
      this.feedbackReason = this.feedbackReason === val ? '' : val
    },
    postFeedbackPayload: function (payload) {
      return window
        .fetch(this.apiUrl('/query/feedback'), {
          method: 'POST',
          mode: 'cors',
          credentials: 'omit',
          headers: this.buildAuditHeaders({
            'Content-Type': 'application/json',
          }),
          body: JSON.stringify(payload),
        })
        .then(function (resp) {
          if (!resp.ok) {
            return resp
              .json()
              .then(
                function (j) {
                  throw new Error((j && j.detail) || '提交失败 (' + resp.status + ')')
                },
                function () {
                  throw new Error('提交失败 (' + resp.status + ')')
                }
              )
          }
          return resp.json()
        })
    },
    collectCitedTitles: function () {
      var pages = this.result && Array.isArray(this.result.cited_pages) ? this.result.cited_pages : []
      var out = []
      for (var i = 0; i < pages.length && out.length < 8; i++) {
        var t = String((pages[i] && pages[i].title) || '').trim()
        if (t) out.push(t)
      }
      return out
    },
    submitPositiveFeedback: function () {
      var self = this
      if (this.feedbackSubmitting || this.feedbackState !== 'idle' || !this.result) return
      this.feedbackSubmitting = true
      this.postFeedbackPayload({
        rating: 'up',
        question: this.activeQuery || this.result.question || this.question,
        answer_preview: this.stripMarkdownForSummary(this.result.answer || '', 260),
        cited_titles: this.collectCitedTitles(),
        bilingual: Boolean(this.result.bilingual),
      })
        .then(function () {
          self.feedbackState = 'up'
          self.feedbackPanelOpen = false
        })
        .catch(function (e) {
          self.showToast((e && e.message) || '反馈提交失败，请稍后重试', 'warning')
        })
        .then(function () {
          self.feedbackSubmitting = false
        })
    },
    submitCorrectionFeedback: function () {
      var self = this
      if (this.feedbackSubmitting || this.feedbackState !== 'idle' || !this.result) return
      var comment = String(this.feedbackComment || '').trim()
      if (!this.feedbackReason && !comment) {
        this.showToast('请至少选择一个问题原因，或在输入框中简要说明纠错内容', 'warning')
        return
      }
      this.feedbackSubmitting = true
      this.postFeedbackPayload({
        rating: 'down',
        question: this.activeQuery || this.result.question || this.question,
        answer_preview: this.stripMarkdownForSummary(this.result.answer || '', 260),
        cited_titles: this.collectCitedTitles(),
        bilingual: Boolean(this.result.bilingual),
        reason_tag: this.feedbackReason || 'other',
        comment: comment.slice(0, 300),
      })
        .then(function () {
          self.feedbackState = 'down'
          self.feedbackPanelOpen = false
          self.showToast('感谢纠错，已同步至管理员质量看板', 'success')
        })
        .catch(function (e) {
          self.showToast((e && e.message) || '纠错提交失败，请稍后重试', 'warning')
        })
        .then(function () {
          self.feedbackSubmitting = false
        })
    },
    resetToHome: function () {
      this.stopStreaming()
      this.question = ''
      this.activeQuery = ''
      this.result = null
      this.errorMsg = ''
      this.hoveredCiteIdx = null
      this.closeDrawer()
      this.resetFeedbackState()
    },
    runChip: function (text) {
      this.question = text
      this.handleSearch(text, this.bilingualMode)
    },
    buildAuditHeaders: function (extra) {
      var headers = Object.assign({}, extra || {}, {
        'X-RegWiki-Source': 'vue2_embed',
      })
      var u = String(this.userLabel || '').trim()
      if (u) {
        headers['X-RegWiki-User'] = encodeURIComponent(u.slice(0, 64))
      }
      return headers
    },
    nativeFetchJson: function (path) {
      return window
        .fetch(this.apiUrl(path), {
          method: 'GET',
          mode: 'cors',
          credentials: 'omit',
        })
        .then(function (resp) {
          if (!resp.ok) {
            return resp
              .json()
              .then(
                function (j) {
                  throw new Error((j && j.detail) || '请求失败 (' + resp.status + ')')
                },
                function () {
                  throw new Error('请求失败 (' + resp.status + ')')
                }
              )
          }
          return resp.json()
        })
    },
    handleSearch: function (overrideQuery, overrideBilingual) {
      var self = this
      var q = String(overrideQuery !== undefined ? overrideQuery : this.question).trim()
      if (!q) {
        this.showToast('请输入要查询的法规问题或条款号', 'warning')
        return
      }
      var useBilingual = overrideBilingual !== undefined ? Boolean(overrideBilingual) : this.bilingualMode
      this.bilingualMode = useBilingual

      this.stopStreaming()
      var reqSeq = (this._activeSearchSeq = (this._activeSearchSeq || 0) + 1)
      var controller = typeof AbortController !== 'undefined' ? new AbortController() : null
      this.activeAbortController = controller

      this.activeQuery = q
      this.loading = true
      this.streaming = true
      this.statusText = useBilingual
        ? '正在检索企业内部法规库并准备中英文同步流式解答...'
        : '正在检索企业内部法规库并核对原件条款...'
      this.errorMsg = ''
      this.result = null
      this.hoveredCiteIdx = null
      this.drawerVisible = false
      this.resetFeedbackState()

      var reader = null
      var isAborted = function () {
        return Boolean(
          (controller && controller.signal && controller.signal.aborted) ||
            reqSeq !== self._activeSearchSeq
        )
      }

      var processBlock = function (rawBlock) {
        if (isAborted()) return
        var block = rawBlock.trim()
        if (!block) return
        var eventName = 'message'
        var dataLines = []
        var blockLines = block.split('\n')
        for (var i = 0; i < blockLines.length; i++) {
          var line = blockLines[i]
          if (line.indexOf('event:') === 0) {
            eventName = line.slice(6).trim()
          } else if (line.indexOf('data:') === 0) {
            dataLines.push(line.slice(5).trim())
          }
        }
        if (!dataLines.length) return
        var payload = null
        try {
          payload = JSON.parse(dataLines.join('\n'))
        } catch (_e) {
          return
        }
        if (isAborted()) return

        if (eventName === 'status') {
          if (payload && payload.message) self.statusText = payload.message
        } else if (eventName === 'meta') {
          self.loading = false
          var prevAns = self.result && self.result.answer ? self.result.answer : ''
          var prevAnsEn = self.result && self.result.answer_en ? self.result.answer_en : ''
          var prevCited = self.result && Array.isArray(self.result.cited_pages) ? self.result.cited_pages : []
          var prevMode = self.result && self.result.bilingual_mode ? self.result.bilingual_mode : ''
          self.result = Object.assign({}, payload, {
            bilingual: payload && payload.bilingual !== undefined ? Boolean(payload.bilingual) : useBilingual,
            bilingual_mode:
              payload && typeof payload.bilingual_mode === 'string' && payload.bilingual_mode
                ? payload.bilingual_mode
                : prevMode,
            answer: payload && typeof payload.answer === 'string' ? payload.answer : prevAns,
            answer_en: payload && typeof payload.answer_en === 'string' ? payload.answer_en : prevAnsEn,
            cited_pages: payload && Array.isArray(payload.cited_pages) ? payload.cited_pages : prevCited,
          })
        } else if (eventName === 'delta') {
          if (!self.result) {
            self.result = {
              bilingual: useBilingual,
              bilingual_mode: '',
              answer: '',
              answer_en: '',
              retrieved_pages: [],
              cited_pages: [],
              raw_drilldown: { hits: [] },
            }
          }
          var chunkText = String((payload && payload.text) || '')
          if (payload && payload.lang === 'en') {
            self.result.answer_en = (self.result.answer_en || '') + chunkText
          } else {
            self.result.answer = (self.result.answer || '') + chunkText
          }
        } else if (eventName === 'done') {
          self.result = payload
          self.streaming = false
          self.loading = false
        } else if (eventName === 'error') {
          self.errorMsg = (payload && payload.detail) || '检索服务调用失败，请检查接口连通性'
          self.streaming = false
          self.loading = false
        }
      }

      var finalize = function () {
        if (reader && isAborted()) {
          try {
            reader.cancel().catch(function () {})
          } catch (_e) {
            // ignore
          }
        }
        if (reqSeq === self._activeSearchSeq) {
          if (self.activeAbortController === controller) {
            self.activeAbortController = null
          }
          self.loading = false
          self.streaming = false
        }
      }

      window
        .fetch(this.apiUrl('/query/stream'), {
          method: 'POST',
          mode: 'cors',
          credentials: 'omit',
          headers: this.buildAuditHeaders({
            'Content-Type': 'application/json',
            Accept: 'text/event-stream',
          }),
          body: JSON.stringify({
            question: q,
            include_repealed: false,
            bilingual: useBilingual,
          }),
          signal: controller ? controller.signal : undefined,
        })
        .then(function (resp) {
          if (isAborted()) return null
          if (!resp.ok) {
            return resp
              .json()
              .then(
                function (errJson) {
                  throw new Error((errJson && errJson.detail) || '检索服务调用失败 (' + resp.status + ')')
                },
                function () {
                  throw new Error('检索服务调用失败 (' + resp.status + ')')
                }
              )
          }
          if (!resp.body || !resp.body.getReader) {
            throw new Error('当前浏览器不支持流式响应，请升级至现代浏览器')
          }
          reader = resp.body.getReader()
          var decoder = new TextDecoder('utf-8')
          var buffer = ''

          var readNext = function () {
            if (isAborted()) return Promise.resolve()
            return reader.read().then(function (chunk) {
              if (!chunk || chunk.done || isAborted()) {
                if (!isAborted() && buffer.trim()) {
                  processBlock(buffer)
                }
                return
              }
              buffer += decoder.decode(chunk.value, { stream: true })
              buffer = self.replaceAllStr(buffer, '\r\n', '\n')
              var sepIdx = buffer.indexOf('\n\n')
              while (sepIdx >= 0) {
                if (isAborted()) break
                var rawBlock = buffer.slice(0, sepIdx)
                buffer = buffer.slice(sepIdx + 2)
                processBlock(rawBlock)
                sepIdx = buffer.indexOf('\n\n')
              }
              return readNext()
            })
          }
          return readNext()
        })
        .catch(function (err) {
          if (reqSeq !== self._activeSearchSeq) return
          if (!err || err.name !== 'AbortError') {
            self.errorMsg = (err && err.message) || '检索服务调用失败，请检查后端运行状态与跨域配置'
          }
        })
        .then(finalize)
    },
    loadPillContent: function (pill) {
      var self = this
      if (!pill || pill.kind !== 'wiki' || !pill.wikiPath) return Promise.resolve()
      if (Object.prototype.hasOwnProperty.call(this.wikiBodyCache, pill.wikiPath)) {
        this.drawerWikiBody = this.wikiBodyCache[pill.wikiPath]
        this.drawerLoading = false
        return Promise.resolve()
      }
      this.drawerLoading = true
      this.drawerWikiBody = ''
      return this.nativeFetchJson('/file?path=' + encodeURIComponent(pill.wikiPath))
        .then(function (data) {
          var body = (data && (data.body || data.content)) || ''
          self.wikiBodyCache[pill.wikiPath] = body
          if (self.activePill && self.activePill.wikiPath === pill.wikiPath) {
            self.drawerWikiBody = body
          }
        })
        .catch(function () {
          self.drawerWikiBody = '_读取百科正文失败_'
        })
        .then(function () {
          self.drawerLoading = false
        })
    },
    saveCurrentDrawerScroll: function () {
      if (this.drawerStack.length === 0) return
      var el = this.$refs.drawerBodyRef
      if (el) {
        this.drawerStack[this.drawerStack.length - 1].scrollTop = el.scrollTop
      }
    },
    setDrawerScroll: function (top) {
      var self = this
      this.$nextTick(function () {
        var el = self.$refs.drawerBodyRef
        if (el) {
          el.scrollTop = Math.max(0, top || 0)
        }
      })
    },
    closeDrawer: function () {
      this.drawerVisible = false
      this.drawerStack = []
    },
    openSourceSheet: function (pill, push) {
      var self = this
      var targetScrollTop = 0
      if (push && this.drawerStack.length > 0) {
        var current = this.drawerStack[this.drawerStack.length - 1]
        if (current.key === pill.key) return Promise.resolve()
        this.saveCurrentDrawerScroll()
        var existingIdx = -1
        for (var i = 0; i < this.drawerStack.length; i++) {
          if (this.drawerStack[i].key === pill.key) {
            existingIdx = i
            break
          }
        }
        if (existingIdx >= 0) {
          this.drawerStack = this.drawerStack.slice(0, existingIdx + 1)
          targetScrollTop = this.drawerStack[existingIdx].scrollTop || 0
        } else {
          this.drawerStack = this.drawerStack.concat([Object.assign({}, pill, { scrollTop: 0 })])
          targetScrollTop = 0
        }
      } else {
        this.drawerStack = [Object.assign({}, pill, { scrollTop: 0 })]
        targetScrollTop = 0
      }
      this.drawerVisible = true
      return this.loadPillContent(this.activePill || pill).then(function () {
        self.setDrawerScroll(targetScrollTop)
      })
    },
    goBackInDrawer: function () {
      var self = this
      if (this.drawerStack.length <= 1) return Promise.resolve()
      this.drawerStack = this.drawerStack.slice(0, -1)
      var prev = this.activePill
      if (prev) {
        return this.loadPillContent(prev).then(function () {
          self.setDrawerScroll(prev.scrollTop || 0)
        })
      }
      return Promise.resolve()
    },
    jumpDrawerTo: function (idx) {
      var self = this
      if (idx < 0 || idx >= this.drawerStack.length - 1) return Promise.resolve()
      this.drawerStack = this.drawerStack.slice(0, idx + 1)
      var target = this.activePill
      if (target) {
        return this.loadPillContent(target).then(function () {
          self.setDrawerScroll(target.scrollTop || 0)
        })
      }
      return Promise.resolve()
    },
    resolveAndOpenWikilink: function (e, pushToStack) {
      var self = this
      var target = e && e.target
      var el = target && target.closest ? target.closest('[data-wikilink]') : null
      if (!el) return
      var title = el.getAttribute('data-wikilink')
      if (!title) return

      var tNorm = this.normalizeWikiTitleKey(title)
      var tStem = this.stripParensContent(tNorm)

      var matched = null
      for (var i = 0; i < this.sourcePills.length; i++) {
        var sp = this.sourcePills[i]
        if (sp.kind === 'wiki' && sp.wikiTitle) {
          var sNorm = this.normalizeWikiTitleKey(sp.wikiTitle)
          if (sp.wikiTitle === title || sNorm === tNorm || (tStem.length >= 4 && this.stripParensContent(sNorm) === tStem)) {
            matched = sp
            break
          }
        }
      }
      if (matched) {
        this.openSourceSheet(matched, pushToStack)
        return
      }

      var retrieved = (this.result && this.result.retrieved_pages) || []
      var fallback = null
      for (var r = 0; r < retrieved.length; r++) {
        var rp = retrieved[r]
        var rNorm = this.normalizeWikiTitleKey(rp.title)
        var rStem = this.stripParensContent(rNorm)
        var rAliases = rp.aliases || []
        var aliasHit = false
        for (var a = 0; a < rAliases.length; a++) {
          if (this.normalizeWikiTitleKey(rAliases[a]) === tNorm) {
            aliasHit = true
            break
          }
        }
        if (rp.title === title || rNorm === tNorm || aliasHit || (tStem.length >= 4 && rStem === tStem)) {
          fallback = rp
          break
        }
      }
      if (fallback) {
        this.openSourceSheet(
          {
            key: 'wiki-' + fallback.path,
            kind: 'wiki',
            label: fallback.title,
            sub:
              '法规百科 · ' +
              (this.categoryLabels[fallback.category] || fallback.category) +
              ' · ' +
              (this.statusLabels[fallback.status] || fallback.status),
            wikiPath: fallback.path,
            wikiTitle: fallback.title,
            resolvedSources: fallback.resolved_sources || [],
          },
          pushToStack
        )
        return
      }

      var ensurePages = this.allWikiPagesCache
        ? Promise.resolve(this.allWikiPagesCache)
        : this.nativeFetchJson('/wiki/pages').then(function (res) {
            self.allWikiPagesCache = (res && res.pages) || []
            return self.allWikiPagesCache
          })

      ensurePages
        .then(function (pages) {
          var globalHit = null
          for (var g = 0; g < pages.length; g++) {
            var gp = pages[g]
            var gNorm = self.normalizeWikiTitleKey(gp.title)
            var gStem = self.stripParensContent(gNorm)
            var gAliases = gp.aliases || []
            var gAliasHit = false
            for (var k = 0; k < gAliases.length; k++) {
              if (self.normalizeWikiTitleKey(gAliases[k]) === tNorm) {
                gAliasHit = true
                break
              }
            }
            if (gp.title === title || gNorm === tNorm || gAliasHit || (tStem.length >= 4 && gStem === tStem)) {
              globalHit = gp
              break
            }
          }
          if (globalHit) {
            self.openSourceSheet(
              {
                key: 'wiki-' + globalHit.path,
                kind: 'wiki',
                label: globalHit.title,
                sub:
                  '法规百科 · ' +
                  (self.categoryLabels[globalHit.category] || globalHit.category) +
                  ' · ' +
                  (self.statusLabels[globalHit.status] || globalHit.status),
                wikiPath: globalHit.path,
                wikiTitle: globalHit.title,
                resolvedSources: [],
              },
              pushToStack
            )
            return
          }
          self.showToast('未在当前法规库找到「' + title + '」', 'warning')
        })
        .catch(function () {
          self.showToast('未在当前法规库找到「' + title + '」', 'warning')
        })
    },
    handleProseClick: function (e) {
      this.resolveAndOpenWikilink(e, false)
    },
    handleDrawerProseClick: function (e) {
      this.resolveAndOpenWikilink(e, true)
    },
    fallbackExecCopy: function (text, okMsg) {
      try {
        var ta = document.createElement('textarea')
        ta.value = text
        ta.style.position = 'fixed'
        ta.style.opacity = '0'
        document.body.appendChild(ta)
        ta.select()
        document.execCommand('copy')
        document.body.removeChild(ta)
        this.showToast(okMsg || '已复制内容', 'success')
      } catch (_e) {
        this.showToast('请手动选中正文复制', 'info')
      }
    },
    copyText: function (text, okMsg) {
      var self = this
      if (!text) return
      if (navigator && navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard
          .writeText(text)
          .then(function () {
            self.showToast(okMsg || '已复制内容', 'success')
          })
          .catch(function () {
            self.fallbackExecCopy(text, okMsg)
          })
        return
      }
      this.fallbackExecCopy(text, okMsg)
    },
    copyAnswer: function () {
      if (!this.result || !this.result.answer) return
      if (this.isBilingualResult && this.result.answer_en) {
        var merged =
          '【中文解答】\n' +
          this.result.answer +
          '\n\n---\n\n【English Answer】\n' +
          this.result.answer_en
        this.copyText(merged, '已复制中英文双语结论')
        return
      }
      this.copyText(this.result.answer, '已复制回答内容')
    },
  },
}
</script>

<style>
/* Strongly namespaced under .rw-embed-shell for low-code JSON compiler safety */
.rw-embed-shell {
  min-height: 100%;
  width: 100%;
  box-sizing: border-box;
  overflow-x: hidden;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif;
  color: #0f172a;
  background: linear-gradient(180deg, #f5f9ff 0%, #f8fafc 48%, #ffffff 100%);
}
.rw-embed-shell *,
.rw-embed-shell *::before,
.rw-embed-shell *::after {
  box-sizing: border-box;
}

.rw-embed-shell .rw-toast {
  position: fixed;
  top: 20px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 9999;
  padding: 9px 18px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 500;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.14);
  background: #1e293b;
  color: #ffffff;
}
.rw-embed-shell .rw-toast-success { background: #059669; }
.rw-embed-shell .rw-toast-warning { background: #d97706; }

.rw-embed-shell .rw-portal-page {
  box-sizing: border-box;
  max-width: 820px;
  width: 100%;
  margin: 0 auto;
  padding: 9vh 24px 72px;
  transition: max-width 0.24s ease, padding-top 0.24s ease;
}
.rw-embed-shell .rw-portal-page.rw-has-result {
  max-width: 1320px;
  padding-top: 18px;
}
.rw-embed-shell .rw-portal-page.rw-has-result.rw-is-bilingual {
  max-width: 1520px;
}

.rw-embed-shell .rw-hero-head {
  text-align: center;
  margin-bottom: 28px;
}
.rw-embed-shell .rw-hero-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 14px;
  border-radius: 999px;
  background: rgba(239, 246, 255, 0.92);
  border: 1px solid #bfdbfe;
  color: #1d4ed8;
  font-size: 12.5px;
  font-weight: 500;
  margin-bottom: 16px;
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.08);
}
.rw-embed-shell .rw-eyebrow-star {
  font-size: 12px;
  color: #2563eb;
}
.rw-embed-shell .rw-hero-title {
  font-size: 34px;
  font-weight: 800;
  letter-spacing: -0.025em;
  color: #0f172a;
  margin: 0 0 10px;
  line-height: 1.25;
}
.rw-embed-shell .rw-hero-title-accent {
  background: linear-gradient(135deg, #2563eb 0%, #4f46e5 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.rw-embed-shell .rw-hero-sub {
  font-size: 14.5px;
  color: #64748b;
  margin: 0;
  display: inline-flex;
  align-items: center;
  gap: 10px;
}
.rw-embed-shell .rw-sub-dot {
  color: #93c5fd;
  font-weight: 700;
}

.rw-embed-shell .rw-search-shell {
  position: sticky;
  top: 0;
  z-index: 10;
  background: transparent;
  padding: 8px 0 10px;
}
.rw-embed-shell .rw-portal-page.rw-has-result .rw-search-shell {
  background: rgba(248, 250, 252, 0.94);
}
.rw-embed-shell .rw-search-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 8px 8px 20px;
  border-radius: 999px;
  background: #ffffff;
  border: 1.5px solid #cbd5e1;
  box-shadow: 0 10px 30px -8px rgba(37, 99, 235, 0.14), 0 2px 6px rgba(15, 23, 42, 0.04);
  transition: border-color 0.18s, box-shadow 0.18s;
}
.rw-embed-shell .rw-search-bar.rw-focused {
  border-color: #2563eb;
  box-shadow: 0 0 0 4px rgba(37, 99, 235, 0.12), 0 12px 32px -8px rgba(37, 99, 235, 0.22);
}
/* Pure CSS magnifying glass icon (0 <svg> tags) */
.rw-embed-shell .rw-search-icon {
  position: relative;
  display: inline-block;
  width: 15px;
  height: 15px;
  border: 2px solid #64748b;
  border-radius: 50%;
  flex-shrink: 0;
  margin-right: 2px;
  transition: border-color 0.16s;
}
.rw-embed-shell .rw-search-icon::after {
  content: '';
  position: absolute;
  width: 6px;
  height: 2px;
  background: #64748b;
  border-radius: 2px;
  right: -4px;
  bottom: -2px;
  transform: rotate(45deg);
  transition: background 0.16s;
}
.rw-embed-shell .rw-search-bar.rw-focused .rw-search-icon {
  border-color: #2563eb;
}
.rw-embed-shell .rw-search-bar.rw-focused .rw-search-icon::after {
  background: #2563eb;
}
.rw-embed-shell .rw-search-input {
  flex: 1;
  border: none;
  outline: none;
  background: transparent;
  font-size: 15px;
  color: #0f172a;
  min-width: 0;
}
.rw-embed-shell .rw-search-input::placeholder {
  color: #94a3b8;
}
.rw-embed-shell .rw-clear-btn {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: none;
  background: transparent;
  color: #94a3b8;
  font-size: 16px;
  cursor: pointer;
}
.rw-embed-shell .rw-clear-btn:hover {
  background: #eff6ff;
  color: #2563eb;
}
.rw-embed-shell .rw-search-btn-group {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.rw-embed-shell .rw-search-btn {
  padding: 9px 20px;
  border-radius: 999px;
  border: none;
  background: linear-gradient(135deg, #2563eb 0%, #4f46e5 100%);
  color: #ffffff;
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
  flex-shrink: 0;
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.28);
  transition: transform 0.14s, box-shadow 0.14s;
}
.rw-embed-shell .rw-search-btn-bilingual {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 8px 14px;
  border-radius: 999px;
  border: 1.5px solid #bfdbfe;
  background: #f8fbff;
  color: #1d4ed8;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  flex-shrink: 0;
  transition: all 0.15s ease;
}
.rw-embed-shell .rw-search-btn-bilingual:hover,
.rw-embed-shell .rw-search-btn-bilingual.rw-is-active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #1e40af;
  box-shadow: 0 4px 12px -4px rgba(37, 99, 235, 0.28);
  transform: translateY(-1px);
}
.rw-embed-shell .rw-bi-badge {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 999px;
  background: #dbeafe;
  color: #1d4ed8;
}
.rw-embed-shell .rw-search-btn:hover {
  transform: translateY(-1px);
  box-shadow: 0 6px 16px rgba(37, 99, 235, 0.36);
}
.rw-embed-shell .rw-search-btn.rw-stop-btn {
  background: linear-gradient(135deg, #ef4444 0%, #dc2626 100%);
  box-shadow: 0 4px 12px rgba(220, 38, 38, 0.25);
}

.rw-embed-shell .rw-landing-scenarios {
  margin-top: 30px;
}
.rw-embed-shell .rw-scenarios-label {
  text-align: center;
  font-size: 12.5px;
  font-weight: 500;
  color: #64748b;
  margin-bottom: 14px;
}
.rw-embed-shell .rw-scenario-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.rw-embed-shell .rw-scenario-card {
  text-align: left;
  padding: 14px 16px;
  border-radius: 14px;
  border: 1px solid #e2e8f0;
  background: rgba(255, 255, 255, 0.92);
  cursor: pointer;
  transition: all 0.18s ease;
  box-shadow: 0 2px 8px rgba(15, 23, 42, 0.03);
}
.rw-embed-shell .rw-scenario-card:hover {
  transform: translateY(-2px);
  border-color: #93c5fd;
  background: #ffffff;
  box-shadow: 0 10px 24px -8px rgba(37, 99, 235, 0.16);
}
.rw-embed-shell .rw-scenario-top {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.rw-embed-shell .rw-scenario-icon {
  width: 24px;
  height: 24px;
  border-radius: 7px;
  font-size: 13px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.rw-embed-shell .rw-scenario-tag {
  font-size: 12px;
  font-weight: 600;
}
.rw-embed-shell .rw-scenario-arrow {
  margin-left: auto;
  font-size: 13px;
  color: #94a3b8;
  transition: transform 0.16s, color 0.16s;
}
.rw-embed-shell .rw-scenario-card:hover .rw-scenario-arrow {
  transform: translateX(3px);
  color: #2563eb;
}
.rw-embed-shell .rw-scenario-q {
  font-size: 13.5px;
  line-height: 1.5;
  color: #334155;
  font-weight: 500;
}
.rw-embed-shell .rw-scenario-card.rw-tone-blue .rw-scenario-icon { background: #eff6ff; color: #2563eb; }
.rw-embed-shell .rw-scenario-card.rw-tone-blue .rw-scenario-tag { color: #1d4ed8; }
.rw-embed-shell .rw-scenario-card.rw-tone-emerald .rw-scenario-icon { background: #ecfdf5; color: #059669; }
.rw-embed-shell .rw-scenario-card.rw-tone-emerald .rw-scenario-tag { color: #047857; }
.rw-embed-shell .rw-scenario-card.rw-tone-violet .rw-scenario-icon { background: #f5f3ff; color: #7c3aed; }
.rw-embed-shell .rw-scenario-card.rw-tone-violet .rw-scenario-tag { color: #6d28d9; }
.rw-embed-shell .rw-scenario-card.rw-tone-amber .rw-scenario-icon { background: #fffbeb; color: #d97706; }
.rw-embed-shell .rw-scenario-card.rw-tone-amber .rw-scenario-tag { color: #b45309; }

.rw-embed-shell .rw-trust-strip {
  margin-top: 28px;
  padding-top: 18px;
  border-top: 1px solid rgba(226, 232, 240, 0.8);
  display: flex;
  justify-content: center;
  flex-wrap: wrap;
  gap: 10px 22px;
  font-size: 12px;
  color: #64748b;
}
.rw-embed-shell .rw-trust-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.rw-embed-shell .rw-trust-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  display: inline-block;
}
.rw-embed-shell .rw-dot-blue { background: #2563eb; }
.rw-embed-shell .rw-dot-green { background: #10b981; }
.rw-embed-shell .rw-dot-indigo { background: #6366f1; }

.rw-embed-shell .rw-chips-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}
.rw-embed-shell .rw-chip {
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid #e2e8f0;
  background: #ffffff;
  font-size: 12px;
  color: #475569;
  cursor: pointer;
  transition: all 0.14s;
}
.rw-embed-shell .rw-chip:hover,
.rw-embed-shell .rw-chip.rw-active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #2563eb;
}

.rw-embed-shell .rw-result-layout {
  margin-top: 14px;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 336px;
  gap: 20px;
  align-items: start;
}
.rw-embed-shell .rw-result-layout.rw-is-single-col {
  grid-template-columns: minmax(0, 1fr);
  max-width: 960px;
  margin-left: auto;
  margin-right: auto;
}
.rw-embed-shell .rw-result-area {
  margin-top: 14px;
  padding: 24px 30px;
  border-radius: 16px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  box-shadow: 0 4px 20px rgba(15, 23, 42, 0.05);
}
.rw-embed-shell .rw-result-layout .rw-result-area {
  margin-top: 0;
  min-width: 0;
}
.rw-embed-shell .rw-prose {
  font-size: 15px;
  line-height: 1.82;
  color: #1e293b;
  overflow-x: auto;
}
.rw-embed-shell .rw-prose.rw-is-streaming::after {
  content: '▍';
  display: inline-block;
  margin-left: 2px;
  color: #2563eb;
  animation: rw-blink 0.9s infinite;
}
@keyframes rw-blink {
  0%, 49% { opacity: 1; }
  50%, 100% { opacity: 0; }
}

.rw-embed-shell .rw-result-side-rail {
  position: sticky;
  top: 108px;
  max-height: calc(100vh - 128px);
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-bottom: 6px;
}
.rw-embed-shell .rw-side-card {
  padding: 15px 16px;
  border-radius: 14px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  box-shadow: 0 4px 16px rgba(15, 23, 42, 0.04);
}
.rw-embed-shell .rw-side-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
  padding-bottom: 8px;
  border-bottom: 1px solid #f1f5f9;
}
.rw-embed-shell .rw-side-card-title {
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
}
.rw-embed-shell .rw-side-card-hint {
  font-size: 11.5px;
  color: #94a3b8;
}
.rw-embed-shell .rw-side-count-badge {
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  border-radius: 999px;
  background: #eff6ff;
  color: #2563eb;
  font-size: 11.5px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.rw-embed-shell .rw-side-source-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.rw-embed-shell .rw-side-source-item {
  width: 100%;
  text-align: left;
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 9px 10px;
  border-radius: 10px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
  cursor: pointer;
  transition: all 0.15s ease;
}
.rw-embed-shell .rw-side-source-item:hover,
.rw-embed-shell .rw-side-source-item.rw-is-linked-hover {
  border-color: #3b82f6;
  background: #eff6ff;
  transform: translateY(-1px);
  box-shadow: 0 4px 14px -4px rgba(37, 99, 235, 0.24);
}
.rw-embed-shell .rw-side-source-item.rw-is-linked-hover .rw-side-source-idx {
  background: #2563eb;
  color: #ffffff;
}
.rw-embed-shell .rw-side-source-idx {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: #dbeafe;
  color: #1d4ed8;
  font-size: 11px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  margin-top: 1px;
}
.rw-embed-shell .rw-side-source-body {
  flex: 1;
  min-width: 0;
}
.rw-embed-shell .rw-side-source-top {
  display: flex;
  align-items: center;
  gap: 6px;
}
.rw-embed-shell .rw-side-source-label {
  font-size: 12.5px;
  font-weight: 600;
  color: #1e293b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}
.rw-embed-shell .rw-side-source-kind {
  font-size: 10.5px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 4px;
  flex-shrink: 0;
}
.rw-embed-shell .rw-side-source-kind.rw-kind-raw {
  background: #ecfdf5;
  color: #047857;
}
.rw-embed-shell .rw-side-source-kind.rw-kind-wiki {
  background: #eff6ff;
  color: #1d4ed8;
}
.rw-embed-shell .rw-side-source-sub {
  margin-top: 3px;
  font-size: 11.5px;
  color: #64748b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rw-embed-shell .rw-side-source-arrow {
  color: #94a3b8;
  font-size: 16px;
  line-height: 1;
  flex-shrink: 0;
  margin-top: 2px;
}
.rw-embed-shell .rw-side-source-item:hover .rw-side-source-arrow {
  color: #2563eb;
}

.rw-embed-shell .rw-side-toc-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.rw-embed-shell .rw-side-toc-item {
  width: 100%;
  text-align: left;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: #334155;
  font-size: 12.5px;
  line-height: 1.4;
  cursor: pointer;
  transition: background 0.14s, color 0.14s;
}
.rw-embed-shell .rw-side-toc-item.rw-is-sub {
  padding-left: 20px;
  font-size: 12px;
  color: #64748b;
}
.rw-embed-shell .rw-side-toc-item:hover {
  background: #eff6ff;
  color: #1d4ed8;
}
.rw-embed-shell .rw-toc-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #93c5fd;
  flex-shrink: 0;
}
.rw-embed-shell .rw-side-toc-item.rw-is-sub .rw-toc-dot {
  width: 4px;
  height: 4px;
  background: #cbd5e1;
}
.rw-embed-shell .rw-toc-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rw-embed-shell .rw-side-followup-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.rw-embed-shell .rw-side-followup-btn {
  width: 100%;
  text-align: left;
  padding: 8px 10px;
  border: 1px solid #f1f5f9;
  border-radius: 8px;
  background: #f8fafc;
  font-size: 12.5px;
  line-height: 1.45;
  color: #334155;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  transition: all 0.14s;
}
.rw-embed-shell .rw-side-followup-btn:hover {
  border-color: #bfdbfe;
  background: #eff6ff;
  color: #1d4ed8;
}
.rw-embed-shell .rw-side-followup-arrow {
  color: #94a3b8;
  flex-shrink: 0;
}
.rw-embed-shell .rw-side-followup-btn:hover .rw-side-followup-arrow {
  color: #2563eb;
}

.rw-embed-shell .rw-meta-line {
  font-size: 12.5px;
  color: #475569;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  padding-bottom: 12px;
  margin-bottom: 16px;
  border-bottom: 1px solid #f1f5f9;
}
.rw-embed-shell .rw-meta-line-left {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.rw-embed-shell .rw-bilingual-layout-toggle {
  display: inline-flex;
  align-items: center;
  padding: 2px;
  border-radius: 8px;
  background: #f1f5f9;
  border: 1px solid #e2e8f0;
  flex-shrink: 0;
}
.rw-embed-shell .rw-bi-toggle-btn {
  border: none;
  background: transparent;
  padding: 3px 10px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 500;
  color: #64748b;
  cursor: pointer;
  transition: all 0.14s;
}
.rw-embed-shell .rw-bi-toggle-btn.rw-active {
  background: #ffffff;
  color: #1d4ed8;
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
}
.rw-embed-shell .rw-bilingual-grid {
  display: grid;
  gap: 16px;
}
.rw-embed-shell .rw-bilingual-grid.rw-is-side {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: start;
}
.rw-embed-shell .rw-bilingual-grid.rw-is-stack {
  grid-template-columns: minmax(0, 1fr);
}
.rw-embed-shell .rw-bilingual-pane {
  min-width: 0;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 14px 18px 16px;
  background: #fcfdff;
}
.rw-embed-shell .rw-bilingual-pane.rw-pane-en {
  background: #fafaff;
  border-color: #e0e7ff;
}
.rw-embed-shell .rw-pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-bottom: 10px;
  margin-bottom: 12px;
  border-bottom: 1px solid #eef2f7;
}
.rw-embed-shell .rw-pane-head-left {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}
.rw-embed-shell .rw-pane-lang-tag {
  font-size: 10.5px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 999px;
}
.rw-embed-shell .rw-pane-lang-tag.rw-tag-zh {
  background: #dbeafe;
  color: #1d4ed8;
}
.rw-embed-shell .rw-pane-lang-tag.rw-tag-en {
  background: #e0e7ff;
  color: #4338ca;
}
.rw-embed-shell .rw-pane-lang-title {
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
}
.rw-embed-shell .rw-pane-mode-badge {
  font-size: 10.5px;
  font-weight: 500;
  padding: 1px 7px;
  border-radius: 999px;
  background: #f1f5f9;
  border: 1px solid #e2e8f0;
  color: #64748b;
  letter-spacing: 0.01em;
  cursor: default;
}
.rw-embed-shell .rw-pane-copy-btn {
  border: 1px solid #e2e8f0;
  background: #ffffff;
  color: #475569;
  font-size: 11.5px;
  padding: 3px 9px;
  border-radius: 6px;
  cursor: pointer;
  transition: all 0.14s;
}
.rw-embed-shell .rw-pane-copy-btn:hover {
  border-color: #93c5fd;
  color: #1d4ed8;
  background: #eff6ff;
}
.rw-embed-shell .rw-prose-en {
  font-size: 14.5px;
  line-height: 1.76;
}
.rw-embed-shell .rw-pane-en-waiting {
  padding: 6px 2px;
}
.rw-embed-shell .rw-pane-en-wait-note {
  font-size: 12.5px;
  color: #6366f1;
  background: #eef2ff;
  border: 1px solid #e0e7ff;
  border-radius: 8px;
  padding: 8px 12px;
  margin-bottom: 10px;
}
.rw-embed-shell .rw-status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #10b981;
  display: inline-block;
  box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.16);
}
.rw-embed-shell .rw-loading-dot {
  background: #2563eb;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.18);
}

.rw-embed-shell .rw-alert-error {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  border-radius: 8px;
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #b91c1c;
  font-size: 13px;
}
.rw-embed-shell .rw-alert-close {
  border: none;
  background: transparent;
  color: #b91c1c;
  font-size: 16px;
  cursor: pointer;
}

.rw-embed-shell .rw-skeleton {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.rw-embed-shell .rw-sk-line {
  height: 14px;
  border-radius: 6px;
  background: linear-gradient(90deg, #f1f5f9 25%, #e2e8f0 50%, #f1f5f9 75%);
  background-size: 200% 100%;
  animation: rw-shimmer 1.3s infinite;
}
.rw-embed-shell .rw-sk-w60 { width: 60%; }
.rw-embed-shell .rw-sk-w70 { width: 70%; }
.rw-embed-shell .rw-sk-w75 { width: 75%; }
.rw-embed-shell .rw-sk-w80 { width: 80%; }
.rw-embed-shell .rw-sk-w90 { width: 90%; }
.rw-embed-shell .rw-sk-w100 { width: 100%; }
@keyframes rw-shimmer {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}

.rw-embed-shell .rw-quiet-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
  font-size: 12px;
  color: #94a3b8;
}
.rw-embed-shell .rw-quiet-btn-group {
  display: flex;
  gap: 4px;
  flex-shrink: 0;
}
.rw-embed-shell .rw-quiet-btn {
  padding: 4px 10px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: #64748b;
  font-size: 12px;
  cursor: pointer;
}
.rw-embed-shell .rw-quiet-btn:hover {
  background: #f1f5f9;
  color: #0f172a;
}

.rw-embed-shell .rw-quiet-feedback-group {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.rw-embed-shell .rw-feedback-prompt {
  font-size: 12px;
  color: #475569;
  font-weight: 500;
}
.rw-embed-shell .rw-fb-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid #e2e8f0;
  background: #ffffff;
  color: #475569;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.15s ease;
}
.rw-embed-shell .rw-fb-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.rw-embed-shell .rw-fb-btn.rw-fb-up:hover {
  border-color: #10b981;
  color: #047857;
  background: #ecfdf5;
}
.rw-embed-shell .rw-fb-btn.rw-fb-down:hover,
.rw-embed-shell .rw-fb-btn.rw-fb-down.rw-is-open {
  border-color: #f59e0b;
  color: #b45309;
  background: #fffbeb;
}
.rw-embed-shell .rw-fb-done-pill {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 500;
}
.rw-embed-shell .rw-fb-done-pill.rw-is-up {
  background: #ecfdf5;
  color: #047857;
  border: 1px solid #a7f3d0;
}
.rw-embed-shell .rw-fb-done-pill.rw-is-down {
  background: #fffbeb;
  color: #b45309;
  border: 1px solid #fde68a;
}
.rw-embed-shell .rw-quiet-disclaimer {
  font-size: 12px;
  color: #94a3b8;
}
.rw-embed-shell .rw-feedback-drawer-card {
  margin-top: 10px;
  padding: 12px 14px;
  border-radius: 10px;
  background: #fffbeb;
  border: 1px solid #fde68a;
}
.rw-embed-shell .rw-fb-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.rw-embed-shell .rw-fb-card-title {
  font-size: 12.5px;
  font-weight: 600;
  color: #92400e;
}
.rw-embed-shell .rw-fb-card-close {
  border: none;
  background: transparent;
  font-size: 16px;
  color: #b45309;
  cursor: pointer;
  padding: 0 4px;
  line-height: 1;
}
.rw-embed-shell .rw-fb-reason-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}
.rw-embed-shell .rw-fb-reason-chip {
  border: 1px solid #fcd34d;
  background: #ffffff;
  color: #78350f;
  font-size: 12px;
  padding: 4px 10px;
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.15s ease;
}
.rw-embed-shell .rw-fb-reason-chip:hover {
  background: #fef3c7;
}
.rw-embed-shell .rw-fb-reason-chip.rw-active {
  background: #d97706;
  border-color: #d97706;
  color: #ffffff;
  font-weight: 500;
}
.rw-embed-shell .rw-fb-comment-row {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.rw-embed-shell .rw-fb-comment-input {
  flex: 1;
  min-width: 220px;
  height: 32px;
  padding: 0 10px;
  border-radius: 8px;
  border: 1px solid #fcd34d;
  background: #ffffff;
  font-size: 12.5px;
  color: #1f2937;
  outline: none;
}
.rw-embed-shell .rw-fb-comment-input:focus {
  border-color: #d97706;
  box-shadow: 0 0 0 2px rgba(217, 119, 6, 0.14);
}
.rw-embed-shell .rw-fb-submit-btn {
  height: 32px;
  padding: 0 14px;
  border-radius: 8px;
  border: none;
  background: #d97706;
  color: #ffffff;
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.15s ease;
  flex-shrink: 0;
}
.rw-embed-shell .rw-fb-submit-btn:hover:not(:disabled) {
  background: #b45309;
}
.rw-embed-shell .rw-fb-submit-btn:disabled {
  opacity: 0.65;
  cursor: not-allowed;
}

/* Native Slide-Over Drawer */
.rw-embed-shell .rw-drawer-backdrop {
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  left: 0;
  z-index: 2000;
  background: rgba(15, 23, 42, 0.42);
  display: flex;
  justify-content: flex-end;
}
.rw-embed-shell .rw-drawer-panel {
  width: 720px;
  max-width: 92vw;
  height: 100%;
  background: #ffffff;
  box-shadow: -8px 0 32px rgba(15, 23, 42, 0.16);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.rw-embed-shell .rw-drawer-header {
  flex-shrink: 0;
  padding: 16px 20px 12px;
  border-bottom: 1px solid #e2e8f0;
  background: #ffffff;
}
.rw-embed-shell .rw-drawer-head-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.rw-embed-shell .rw-drawer-head-title {
  font-size: 16px;
  font-weight: 700;
  color: #0f172a;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rw-embed-shell .rw-drawer-close {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  border: none;
  background: transparent;
  font-size: 20px;
  color: #64748b;
  cursor: pointer;
  flex-shrink: 0;
}
.rw-embed-shell .rw-drawer-close:hover {
  background: #f1f5f9;
  color: #0f172a;
}
.rw-embed-shell .rw-drawer-nav-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 10px;
  margin-top: 10px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  font-size: 12.5px;
}
.rw-embed-shell .rw-drawer-back-btn {
  flex-shrink: 0;
  background: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  padding: 3px 9px;
  font-size: 12px;
  font-weight: 500;
  color: #334155;
  cursor: pointer;
}
.rw-embed-shell .rw-drawer-back-btn:hover {
  border-color: #2563eb;
  color: #2563eb;
  background: #eff6ff;
}
.rw-embed-shell .rw-drawer-nav-sep { color: #cbd5e1; }
.rw-embed-shell .rw-drawer-breadcrumbs {
  display: flex;
  align-items: center;
  gap: 5px;
  overflow-x: auto;
  white-space: nowrap;
  min-width: 0;
}
.rw-embed-shell .rw-crumb-wrap {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.rw-embed-shell .rw-crumb-arrow { color: #94a3b8; font-size: 11px; }
.rw-embed-shell .rw-crumb-btn {
  border: none;
  background: transparent;
  padding: 0;
  font-size: 12px;
  color: #2563eb;
  cursor: pointer;
  max-width: 170px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.rw-embed-shell .rw-crumb-btn:hover { text-decoration: underline; }
.rw-embed-shell .rw-crumb-current {
  font-size: 12px;
  font-weight: 600;
  color: #0f172a;
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.rw-embed-shell .rw-drawer-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 18px 20px 28px;
}
.rw-embed-shell .rw-drawer-sub {
  font-size: 12px;
  color: #64748b;
  margin-bottom: 12px;
}
.rw-embed-shell .rw-drawer-table-wrap {
  overflow-x: auto;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 10px;
  background: #fafbfc;
}
.rw-embed-shell .rw-drawer-source-box {
  padding: 10px 12px;
  border-radius: 8px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
}
.rw-embed-shell .rw-drawer-source-cap {
  font-size: 12px;
  font-weight: 600;
  color: #1d4ed8;
  margin-bottom: 6px;
}
.rw-embed-shell .rw-drawer-src-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  padding: 3px 0;
}
.rw-embed-shell .rw-drawer-dl-link {
  color: #2563eb;
  text-decoration: none;
  font-weight: 500;
}
.rw-embed-shell .rw-drawer-actions {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid #e2e8f0;
  display: flex;
  gap: 8px;
}
.rw-embed-shell .rw-btn-primary {
  display: inline-flex;
  align-items: center;
  padding: 7px 14px;
  border-radius: 8px;
  background: #2563eb;
  color: #ffffff;
  font-size: 12.5px;
  font-weight: 500;
  text-decoration: none;
}
.rw-embed-shell .rw-btn-primary:hover { background: #1d4ed8; }

/* Built-in Markdown Typography (Direct descendant selectors under .rw-embed-shell) */
.rw-embed-shell .rw-markdown-body h1,
.rw-embed-shell .rw-markdown-body h2,
.rw-embed-shell .rw-markdown-body h3,
.rw-embed-shell .rw-markdown-body h4 {
  margin: 16px 0 8px;
  color: #0f172a;
  font-weight: 700;
  line-height: 1.4;
}
.rw-embed-shell .rw-markdown-body h1 { font-size: 19px; }
.rw-embed-shell .rw-markdown-body h2 { font-size: 16.5px; }
.rw-embed-shell .rw-markdown-body h3 { font-size: 15px; }
.rw-embed-shell .rw-markdown-body p { margin: 8px 0; }
.rw-embed-shell .rw-markdown-body ul,
.rw-embed-shell .rw-markdown-body ol {
  margin: 8px 0;
  padding-left: 22px;
}
.rw-embed-shell .rw-markdown-body li { margin: 4px 0; }
.rw-embed-shell .rw-markdown-body blockquote {
  margin: 10px 0;
  padding: 8px 12px;
  border-left: 3px solid #93c5fd;
  background: #f8fafc;
  color: #475569;
  border-radius: 0 6px 6px 0;
}
.rw-embed-shell .rw-markdown-body .rw-table-scroll {
  overflow-x: auto;
  margin: 10px 0;
}
.rw-embed-shell .rw-markdown-body table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.rw-embed-shell .rw-markdown-body th,
.rw-embed-shell .rw-markdown-body td {
  border: 1px solid #e2e8f0;
  padding: 7px 10px;
  text-align: left;
  vertical-align: top;
}
.rw-embed-shell .rw-markdown-body th {
  background: #f8fafc;
  font-weight: 600;
  color: #1e293b;
}
.rw-embed-shell .rw-markdown-body .rw-inline-code {
  padding: 1px 5px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #be123c;
  font-family: ui-monospace, Menlo, Consolas, monospace;
  font-size: 0.9em;
}
.rw-embed-shell .rw-markdown-body .rw-pre {
  padding: 10px 12px;
  border-radius: 8px;
  background: #0f172a;
  color: #e2e8f0;
  overflow-x: auto;
  font-size: 12.5px;
  line-height: 1.55;
}
.rw-embed-shell .rw-markdown-body .rw-hr {
  border: none;
  border-top: 1px solid #e2e8f0;
  margin: 14px 0;
}
.rw-embed-shell .rw-markdown-body .rw-wikilink-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 1px 8px;
  margin: 0 2px;
  border-radius: 6px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #1d4ed8;
  font-size: 0.92em;
  font-weight: 500;
  text-decoration: none;
  vertical-align: baseline;
  cursor: pointer;
  transition: all 0.15s ease;
}
.rw-embed-shell .rw-markdown-body .rw-wikilink-chip.rw-has-cite-idx {
  padding-left: 4px;
}
.rw-embed-shell .rw-markdown-body .rw-wikilink-idx {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 17px;
  height: 17px;
  padding: 0 4px;
  border-radius: 999px;
  background: #2563eb;
  color: #ffffff;
  font-size: 11px;
  font-weight: 700;
  line-height: 1;
  flex-shrink: 0;
  transition: all 0.15s ease;
}
.rw-embed-shell .rw-markdown-body .rw-wikilink-chip:hover,
.rw-embed-shell .rw-markdown-body .rw-wikilink-chip.rw-is-cite-active {
  background: #2563eb;
  color: #ffffff;
  border-color: #2563eb;
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.28);
}
.rw-embed-shell .rw-markdown-body .rw-wikilink-chip:hover .rw-wikilink-idx,
.rw-embed-shell .rw-markdown-body .rw-wikilink-chip.rw-is-cite-active .rw-wikilink-idx {
  background: #ffffff;
  color: #1d4ed8;
}
.rw-embed-shell .rw-markdown-body .rw-ext-link {
  color: #2563eb;
  text-decoration: underline;
  word-break: break-all;
}

@media (max-width: 1120px) {
  .rw-embed-shell .rw-bilingual-grid.rw-is-side {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 1040px) {
  .rw-embed-shell .rw-result-layout {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
  }
  .rw-embed-shell .rw-result-side-rail {
    position: static;
    max-height: none;
    overflow: visible;
  }
  .rw-embed-shell .rw-side-toc-card {
    display: none;
  }
  .rw-embed-shell .rw-result-area {
    padding: 20px;
  }
}
@media (max-width: 780px) {
  .rw-embed-shell .rw-search-bar { padding: 6px 6px 6px 14px; gap: 6px; }
  .rw-embed-shell .rw-search-btn { padding: 8px 14px; font-size: 12.5px; }
  .rw-embed-shell .rw-search-btn-bilingual { padding: 7px 10px; font-size: 12px; }
}
@media (max-width: 640px) {
  .rw-embed-shell .rw-portal-page { padding: 5vh 14px 48px; }
  .rw-embed-shell .rw-portal-page.rw-has-result { padding: 14px 12px 48px; }
  .rw-embed-shell .rw-hero-title { font-size: 26px; }
  .rw-embed-shell .rw-scenario-grid { grid-template-columns: 1fr; }
  .rw-embed-shell .rw-search-bar { border-radius: 18px; flex-wrap: wrap; padding: 8px 10px; gap: 8px; }
  .rw-embed-shell .rw-search-input { flex: 1 1 180px; font-size: 14px; }
  .rw-embed-shell .rw-search-btn-group { margin-left: auto; }
  .rw-embed-shell .rw-search-btn { padding: 7px 13px; font-size: 12.5px; }
  .rw-embed-shell .rw-search-btn-bilingual { padding: 6px 10px; font-size: 12px; }
  .rw-embed-shell .rw-bi-badge { display: none; }
  .rw-embed-shell .rw-result-area { padding: 14px 12px; border-radius: 12px; }
  .rw-embed-shell .rw-bilingual-pane { padding: 12px 12px 14px; }
  .rw-embed-shell .rw-quiet-actions { flex-wrap: wrap; gap: 8px; }
}
@media (max-height: 620px) {
  .rw-embed-shell .rw-search-shell { position: static; }
  .rw-embed-shell .rw-result-side-rail { position: static; max-height: none; overflow: visible; }
}
</style>
