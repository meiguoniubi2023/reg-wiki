<template>
  <div class="portal-page" :class="{ 'has-result': hasResult, 'is-bilingual': isBilingualResult, 'is-embed': embedMode }">
    <!-- Centered Hero Heading (collapses cleanly once search starts) -->
    <div v-if="!hasResult" class="hero-head">
      <div v-if="pt.hero_eyebrow" class="hero-eyebrow">
        <span class="eyebrow-star">✦</span>
        <span>{{ pt.hero_eyebrow }}</span>
      </div>
      <h1 class="hero-title">
        {{ pt.hero_title }}<span v-if="pt.hero_title_accent" class="hero-title-accent">{{ pt.hero_title_accent }}</span>
      </h1>
      <p v-if="pt.hero_subtitle" class="hero-sub">
        <span>{{ pt.hero_subtitle }}</span>
      </p>
      <div class="hero-corpus-row">
        <KbChangelogPopover
          :raw-count="rawCount"
          :refresh-key="changelogRefreshKey"
          :badge-template="pt.corpus_badge_template"
        />
      </div>
    </div>

    <!-- Single Persistent Search Bar (Never jumps away from current page) -->
    <div class="search-shell">
      <div class="search-row-flex">
        <button
          v-if="hasResult"
          type="button"
          class="top-home-btn"
          title="清空当前搜索并返回初始主页"
          @click="resetToHome"
        >
          ← {{ pt.back_home_short }}
        </button>
        <div class="search-bar" :class="{ focused: inputFocused }">
        <el-icon class="search-icon"><Search /></el-icon>
        <input
          ref="inputRef"
          v-model="question"
          class="search-input"
          :placeholder="pt.search_placeholder"
          @focus="inputFocused = true"
          @blur="inputFocused = false"
          @keydown.enter="onInputEnter"
        />
        <button
          v-if="question.trim()"
          class="clear-btn"
          title="清空"
          @click="clearInput"
        >×</button>
        <button
          v-if="loading || streaming"
          class="search-btn stop-btn"
          @click="stopStreaming"
        >
          {{ pt.stop_btn }}
        </button>
        <div v-else class="search-btn-group">
          <button
            class="search-btn"
            @click="handleSearch(undefined, false)"
          >
            {{ pt.search_btn }}
          </button>
          <button
            class="search-btn-bilingual"
            :class="{ 'is-active': bilingualMode }"
            title="同源并行生成中文与英文结论，便于左右对照调试"
            @click="handleSearch(undefined, true)"
          >
            <span class="bi-badge">中/EN</span>
            <span>{{ pt.bilingual_btn }}</span>
          </button>
        </div>
        </div>
      </div>

      <!-- Compact Example Chips shown ONLY in standalone result mode; embedded mode keeps a slim single-row bar (follow-ups live in the right rail) -->
      <div v-if="hasResult && !embedMode && quickChips.length > 0" class="chips-row">
        <button
          v-for="chip in quickChips"
          :key="chip"
          class="chip"
          :class="{ active: activeQuery === chip }"
          @click="runChip(chip)"
        >
          {{ chip }}
        </button>
      </div>
    </div>

    <!-- Landing Scenario Cards + Trust Strip (Visible on initial homepage, collapses cleanly once search starts) -->
    <section v-if="!hasResult" class="landing-scenarios">
      <template v-if="scenarioCards.length > 0">
        <div v-if="pt.scenarios_label" class="scenarios-label">{{ pt.scenarios_label }}</div>
        <div class="scenario-grid">
          <button
            v-for="card in scenarioCards"
            :key="card.query"
            class="scenario-card"
            :class="`tone-${card.tone}`"
            @click="runChip(card.query)"
          >
            <div class="scenario-top">
              <span class="scenario-icon">{{ card.icon }}</span>
              <span class="scenario-tag">{{ card.tag }}</span>
              <span class="scenario-arrow">→</span>
            </div>
            <div class="scenario-q">{{ card.query }}</div>
          </button>
        </div>
      </template>

      <div v-if="visibleTrustItems.length > 0" class="trust-strip">
        <span v-for="(ti, idx) in visibleTrustItems" :key="idx" class="trust-item">
          <span class="trust-dot" :class="ti.dotClass" />{{ ti.text }}
        </span>
      </div>
    </section>

    <!-- Loading Skeleton (In-place, shown only before retrieval meta arrives) -->
    <section v-if="loading && !result" class="result-area">
      <div class="meta-line">
        <span class="status-dot loading-dot" />
        <span>{{ statusText }}</span>
      </div>
      <el-skeleton :rows="5" animated />
    </section>

    <!-- Error Notice (In-place) -->
    <section v-else-if="errorMsg && !result" class="result-area">
      <el-alert
        type="error"
        :closable="true"
        :title="errorMsg"
        show-icon
        @close="errorMsg = ''"
      />
    </section>

    <!-- In-Place Dual-Column Workspace (Left: Main Answer & Wide Tables | Right: Sticky Sources, TOC & Follow-ups) -->
    <div
      v-else-if="result"
      class="result-layout"
      :class="{ 'is-single-col': !hasSideContent }"
    >
      <section class="result-area result-main-card">
        <div class="meta-line">
          <div class="meta-line-left">
            <span
              class="status-dot"
              :class="{ 'loading-dot': streaming }"
              :style="streaming ? undefined : { background: totalEvidenceCount > 0 ? '#10b981' : '#9ca3af' }"
            />
            <span>{{ metaSummaryText }}</span>
          </div>
          <div v-if="isBilingualResult" class="bilingual-layout-toggle">
            <button
              class="bi-toggle-btn"
              :class="{ active: bilingualLayout === 'side' }"
              @click="bilingualLayout = 'side'"
            >
              并排对照
            </button>
            <button
              class="bi-toggle-btn"
              :class="{ active: bilingualLayout === 'stack' }"
              @click="bilingualLayout = 'stack'"
            >
              上下对照
            </button>
          </div>
        </div>

        <el-alert
          v-if="errorMsg"
          type="error"
          :closable="true"
          :title="errorMsg"
          show-icon
          style="margin-bottom: 12px;"
          @close="errorMsg = ''"
        />

        <!-- Mode A: Bilingual Side-by-Side / Stacked Comparison -->
        <div
          v-if="isBilingualResult"
          class="bilingual-grid"
          :class="bilingualLayout === 'side' ? 'is-side' : 'is-stack'"
        >
          <div class="bilingual-pane pane-zh">
            <div class="pane-head">
              <div class="pane-head-left">
                <span class="pane-lang-tag tag-zh">ZH</span>
                <span class="pane-lang-title">中文解答</span>
              </div>
              <button
                v-if="result.answer && !streaming"
                class="pane-copy-btn"
                @click="copyText(formatTextForCopy(result.answer), '已复制中文结论')"
              >
                复制
              </button>
            </div>
            <div
              v-if="result.answer"
              ref="proseRef"
              class="prose markdown-body"
              :class="{ 'is-streaming': streaming && result.phase !== 'translating_en' }"
              v-html="renderWikiMarkdown(result.answer, citationIndexMap, zhCiteRenderMode)"
              @click="handleProseClick"
              @mouseover="handleProseMouseOver"
              @mouseleave="hoveredCiteIdx = null"
            />
            <el-skeleton v-else-if="streaming" :rows="5" animated style="margin: 12px 0;" />
          </div>

          <div class="bilingual-pane pane-en">
            <div class="pane-head">
              <div class="pane-head-left">
                <span class="pane-lang-tag tag-en">EN</span>
                <span class="pane-lang-title">English Answer</span>
                <span
                  v-if="result?.bilingual_mode"
                  class="pane-mode-badge"
                  :title="
                    result.bilingual_mode === 'parallel'
                      ? '独立同源英文生成：基于同一批内部法规依据并行直出'
                      : 'Translated from the Chinese answer with aligned paragraphs and tables'
                  "
                >
                  {{ result.bilingual_mode === 'parallel' ? '同源直出' : 'Translate from Chinese' }}
                </span>
              </div>
              <button
                v-if="result.answer_en && !streaming"
                class="pane-copy-btn"
                @click="copyText(formatTextForCopy(result.answer_en), 'Copied English answer')"
              >
                Copy
              </button>
            </div>
            <div
              v-if="result.answer_en"
              ref="proseEnRef"
              class="prose prose-en markdown-body"
              :class="{ 'is-streaming': streaming }"
              v-html="renderWikiMarkdown(result.answer_en, citationIndexMap, enCiteRenderMode)"
              @click="handleProseClick"
              @mouseover="handleProseMouseOver"
              @mouseleave="hoveredCiteIdx = null"
            />
            <div v-else-if="streaming" class="pane-en-waiting">
              <div class="pane-en-wait-note">
                {{
                  result.bilingual_mode === 'parallel'
                    ? '正在基于内部法规库并行生成英文合规解答...'
                    : (result.phase === 'streaming_bilingual' || result.phase === 'translating_en')
                      ? 'Translating from Chinese...'
                      : '中文首段生成中，首段就绪后立即同步译为英文...'
                }}
              </div>
              <el-skeleton :rows="4" animated style="margin: 10px 0;" />
            </div>
          </div>
        </div>

        <!-- Mode B: Standard Single-Language Answer -->
        <template v-else>
          <div
            v-if="result.answer"
            ref="proseRef"
            class="prose markdown-body"
            :class="{ 'is-streaming': streaming }"
            v-html="renderWikiMarkdown(result.answer, citationIndexMap, zhCiteRenderMode)"
            @click="handleProseClick"
            @mouseover="handleProseMouseOver"
            @mouseleave="hoveredCiteIdx = null"
          />
          <el-skeleton v-else-if="streaming" :rows="5" animated style="margin: 12px 0;" />
        </template>

        <!-- Quiet Footer Actions + 👍/👎 Feedback Closed-Loop -->
        <div v-if="!streaming" class="quiet-actions">
          <div class="quiet-feedback-group">
            <template v-if="feedbackState === 'idle'">
              <span class="feedback-prompt">{{ pt.feedback_prompt }}</span>
              <button
                type="button"
                class="fb-btn fb-up"
                :disabled="feedbackSubmitting"
                @click="submitPositiveFeedback"
              >
                👍 {{ pt.feedback_up }}
              </button>
              <button
                type="button"
                class="fb-btn fb-down"
                :class="{ 'is-open': feedbackPanelOpen }"
                :disabled="feedbackSubmitting"
                @click="toggleCorrectionPanel"
              >
                👎 {{ pt.feedback_down }}
              </button>
            </template>
            <span v-else-if="feedbackState === 'up'" class="fb-done-pill is-up">
              ✓ 感谢反馈，已记录本次检索质量
            </span>
            <span v-else class="fb-done-pill is-down">
              ✓ 已提交纠错，管理员将在后台核实完善
            </span>
            <span v-if="pt.disclaimer" class="quiet-disclaimer">{{ pt.disclaimer }}</span>
          </div>
          <div style="display: flex; gap: 4px; flex-shrink: 0;">
            <button class="quiet-btn" @click="copyAnswer">
              {{ isBilingualResult ? pt.copy_bilingual_btn : pt.copy_btn }}
            </button>
            <button class="quiet-btn" @click="resetToHome">{{ pt.clear_btn }}</button>
          </div>
        </div>

        <!-- Compact Inline Correction Micro-Card (Expands cleanly only when user clicks 👎) -->
        <div v-if="!streaming && feedbackPanelOpen && feedbackState === 'idle'" class="feedback-drawer-card">
          <div class="fb-card-head">
            <span class="fb-card-title">{{ pt.feedback_panel_title }}</span>
            <button type="button" class="fb-card-close" @click="feedbackPanelOpen = false">×</button>
          </div>
          <div class="fb-reason-row">
            <button
              v-for="opt in feedbackReasonOptions"
              :key="opt.value"
              type="button"
              class="fb-reason-chip"
              :class="{ active: feedbackReason === opt.value }"
              @click="feedbackReason = feedbackReason === opt.value ? '' : opt.value"
            >
              {{ opt.label }}
            </button>
          </div>
          <div class="fb-comment-row">
            <input
              v-model="feedbackComment"
              type="text"
              maxlength="300"
              class="fb-comment-input"
              :placeholder="pt.feedback_comment_placeholder"
              @keydown.enter.prevent="submitCorrectionFeedback"
            />
            <button
              type="button"
              class="fb-submit-btn"
              :disabled="feedbackSubmitting"
              @click="submitCorrectionFeedback"
            >
              {{ feedbackSubmitting ? '...' : pt.feedback_submit_btn }}
            </button>
          </div>
        </div>
      </section>

      <!-- Sticky Right Rail: Sources, TOC Outline & Follow-ups -->
      <aside v-if="hasSideContent" class="result-side-rail">
        <!-- Card 1: Citations & Provenance Sources -->
        <div v-if="sourcePills.length" class="side-card">
          <div class="side-card-head">
            <span class="side-card-title">{{ pt.side_sources_title }}</span>
            <span class="side-count-badge">{{ sourcePills.length }}</span>
          </div>
          <div class="side-source-list">
            <button
              v-for="(pill, idx) in visibleSourcePills"
              :key="pill.key"
              class="side-source-item"
              :class="{ 'is-linked-hover': hoveredCiteIdx === idx + 1 }"
              @click="openSourceSheet(pill)"
              @mouseenter="hoveredCiteIdx = idx + 1"
              @mouseleave="hoveredCiteIdx = null"
            >
              <span class="side-source-idx">{{ idx + 1 }}</span>
              <div class="side-source-body">
                <div class="side-source-top">
                  <span class="side-source-label" :title="pill.label">{{ pill.label }}</span>
                  <span class="side-source-kind" :class="`kind-${pill.kind}`">
                    {{ pill.kind === 'raw' ? pt.source_kind_raw : pt.source_kind_wiki }}
                  </span>
                </div>
                <div class="side-source-sub" :title="pill.sub">{{ pill.sub }}</div>
              </div>
              <span class="side-source-arrow">›</span>
            </button>
            <button
              v-if="sourceCollapseLimit > 0 && sourcePills.length > sourceCollapseLimit"
              type="button"
              class="side-source-more-btn"
              @click="sourcesExpanded = !sourcesExpanded"
            >
              {{ sourcesExpanded ? '收起次要依据 ▴' : `展开其余 ${sourcePills.length - sourceCollapseLimit} 条依据 ▾` }}
            </button>
          </div>
        </div>

        <!-- Card 2: Answer Headings Outline (TOC) -->
        <div v-if="answerHeadings.length >= 2" class="side-card side-toc-card">
          <div class="side-card-head">
            <span class="side-card-title">{{ pt.side_toc_title }}</span>
            <span class="side-card-hint">点击快速定位</span>
          </div>
          <div class="side-toc-list">
            <button
              v-for="(h, idx) in answerHeadings"
              :key="`${idx}-${h.text}`"
              class="side-toc-item"
              :class="{ 'is-sub': h.level >= 3 }"
              :title="h.text"
              @click="scrollToHeading(idx)"
            >
              <span class="toc-dot" />
              <span class="toc-text">{{ h.text }}</span>
            </button>
          </div>
        </div>

        <!-- Card 3: Related Follow-up Questions -->
        <div v-if="!streaming && followups.length" class="side-card">
          <div class="side-card-head">
            <span class="side-card-title">{{ pt.side_followups_title }}</span>
          </div>
          <div class="side-followup-list">
            <button
              v-for="fq in followups"
              :key="fq"
              class="side-followup-btn"
              @click="runChip(fq)"
            >
              <span>{{ fq }}</span>
              <span class="side-followup-arrow">→</span>
            </button>
          </div>
        </div>
      </aside>
    </div>

    <!-- On-Demand Slide-Over Provenance Drawer (Hidden until user clicks a citation!) -->
    <el-drawer
      v-model="drawerVisible"
      :size="drawerWide ? 'min(1180px, 95vw)' : 'min(760px, 92vw)'"
      append-to-body
      @closed="onDrawerClosed"
    >
      <template #header>
        <div class="drawer-head-wrap">
          <div class="drawer-head-top">
            <div class="drawer-head-title" :title="drawerTitle">{{ drawerTitle }}</div>
            <button
              type="button"
              class="drawer-width-btn"
              :title="drawerWide ? '还原默认抽屉宽度' : '拉宽抽屉，方便查看宽表格或长法规正文'"
              @click="drawerWide = !drawerWide"
            >
              {{ drawerWide ? '还原宽度' : '↔ 宽屏阅读' }}
            </button>
          </div>
          <!-- Fixed Header Back & Breadcrumb Bar (Pinned at top, visible when depth >= 2) -->
          <div v-if="drawerStack.length > 1" class="drawer-nav-bar">
            <button class="drawer-back-btn" @click="goBackInDrawer">
              ← 返回
            </button>
            <span class="drawer-nav-sep">|</span>
            <div class="drawer-breadcrumbs">
              <template v-for="(item, idx) in drawerStack" :key="`${item.key}-${idx}`">
                <span v-if="idx > 0" class="crumb-arrow">/</span>
                <button
                  v-if="idx < drawerStack.length - 1"
                  class="crumb-btn"
                  :title="item.label"
                  @click="jumpDrawerTo(idx)"
                >{{ item.label }}</button>
                <span v-else class="crumb-current" :title="item.label">{{ item.label }}</span>
              </template>
            </div>
          </div>
        </div>
      </template>

      <div v-if="activePill" ref="drawerInnerRef" class="drawer-inner">
        <div class="drawer-sub">{{ activePill.sub }}</div>

        <!-- Type A: Layer 1 Raw Structured Table Hit or Verbatim Passage -->
        <template v-if="activePill.kind === 'raw'">
          <RawTableEvidenceViewer
            v-if="activePill.rawKind === 'table' && activePill.rawHeader && activePill.rawRows?.length"
            :header="activePill.rawHeader"
            :rows="activePill.rawRows"
            :table-markdown="activePill.tableMarkdown"
          />
          <div
            v-else
            class="markdown-body drawer-table-wrap"
            v-html="renderWikiMarkdown(activePill.tableMarkdown || '')"
          />
          <div v-if="activePill.externalPath" class="drawer-actions">
            <el-button
              type="primary"
              size="small"
              :loading="downloadingPath === activePill.externalPath"
              @click="downloadRawWithAudit(activePill.externalPath)"
            >
              下载原始文件
            </el-button>
          </div>
        </template>

        <!-- Type B: Layer 2 Compiled Wiki Page -->
        <template v-else>
          <div v-if="activePill.resolvedSources?.length" class="drawer-source-box">
            <div style="font-size: 12px; font-weight: 600; margin-bottom: 6px;">关联原始文件：</div>
            <div
              v-for="s in activePill.resolvedSources"
              :key="s.raw_path"
              class="drawer-src-row"
            >
              <span>📄 {{ s.original_filename }}</span>
              <el-button
                v-if="s.external_path"
                link
                type="primary"
                size="small"
                :loading="downloadingPath === s.external_path"
                @click="downloadRawWithAudit(s.external_path)"
              >
                下载原件
              </el-button>
            </div>
          </div>

          <div
            v-loading="drawerLoading"
            class="markdown-body"
            style="margin-top: 12px;"
            v-html="renderWikiMarkdown(drawerWikiBody)"
            @click="handleDrawerProseClick"
          />
        </template>
      </div>
    </el-drawer>

    <!-- Bottom-Right Floating Action Dock: Welcome Guide + Admin on Landing, Back-to-Home after Search -->
    <div class="portal-floating-dock" :class="{ 'is-embed-dock': embedMode }">
      <template v-if="!hasResult">
        <button
          v-if="welcomeNotice?.enabled"
          type="button"
          class="dock-btn dock-notice-btn"
          title="重新查看当前系统试用说明"
          @click="welcomeModalVisible = true"
        >
          {{ pt.welcome_btn }}
        </button>
        <button
          type="button"
          class="dock-btn dock-admin-btn"
          :title="embedMode ? '验证口令后在新标签页独立打开管理后台' : '进入法规知识库管理后台'"
          @click="emit('open-admin')"
        >
          {{ pt.admin_btn }} ↗
        </button>
      </template>
      <button
        v-else
        type="button"
        class="dock-btn dock-home-btn"
        title="清空当前结果并返回搜索主页"
        @click="resetToHome"
      >
        ← {{ pt.back_home_float }}
      </button>
    </div>

    <!-- Configurable Friendly Welcome / Trial Notice Modal -->
    <PortalWelcomeModal
      v-model="welcomeModalVisible"
      :notice="welcomeNotice"
      @dismiss="recordWelcomeNoticeDismissed"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  api,
  type CitationDisplayMode,
  type PortalTextsConfig,
  type RecommendedQueryItem,
  type WelcomeNoticeConfig,
} from '../api'
import KbChangelogPopover from '../components/KbChangelogPopover.vue'
import PortalWelcomeModal from '../components/PortalWelcomeModal.vue'
import RawTableEvidenceViewer from '../components/RawTableEvidenceViewer.vue'
import { formatCategory, formatStatus } from '../utils/labels'
import { formatMarkdownForCopy, normalizeWikiTitleKey, renderWikiMarkdown } from '../utils/markdown'

interface SourcePill {
  key: string
  kind: 'raw' | 'wiki'
  rawKind?: 'table' | 'passage'
  label: string
  sub: string
  rawPath?: string
  externalPath?: string
  rawHeader?: string
  rawRows?: string[]
  tableMarkdown?: string
  wikiPath?: string
  wikiTitle?: string
  wikiAliases?: string[]
  resolvedSources?: Array<{ raw_path: string; original_filename: string; external_path: string }>
  scrollTop?: number
}

const props = withDefaults(
  defineProps<{
    embedMode?: boolean
    userLabel?: string
    suppressAutoWelcome?: boolean
    rawCount?: number
    changelogRefreshKey?: number
    recommendedQueries?: RecommendedQueryItem[]
    citationDisplay?: CitationDisplayMode
    welcomeNotice?: WelcomeNoticeConfig | null
    portalTexts?: Partial<PortalTextsConfig> | null
  }>(),
  {
    embedMode: false,
    userLabel: '',
    suppressAutoWelcome: false,
    rawCount: 0,
    changelogRefreshKey: 0,
    recommendedQueries: undefined,
    citationDisplay: 'full',
    welcomeNotice: null,
    portalTexts: null,
  }
)

const DEFAULT_PORTAL_TEXTS: PortalTextsConfig = {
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
}

const pt = computed<PortalTextsConfig>(() => ({
  ...DEFAULT_PORTAL_TEXTS,
  ...(props.portalTexts || {}),
}))

const visibleTrustItems = computed(() => {
  const items = [
    { text: pt.value.trust_item_1, dotClass: 'dot-blue' },
    { text: pt.value.trust_item_2, dotClass: 'dot-green' },
    { text: pt.value.trust_item_3, dotClass: 'dot-indigo' },
  ]
  return items.filter((it) => Boolean(String(it.text || '').trim()))
})

const emit = defineEmits<{
  (e: 'open-admin'): void
}>()

const WELCOME_STORAGE_KEY = 'regwiki_portal_welcome_dismissed_v1'
const welcomeModalVisible = ref(false)
let lastEvaluatedNoticeSig = ''
let memoryDismissed: { date: string; version: string } | null = null

function getTodayLocalDateKey(): string {
  const d = new Date()
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function readWelcomeDismissed(): { date: string; version: string } | null {
  try {
    const raw = window.localStorage.getItem(WELCOME_STORAGE_KEY)
    if (raw) {
      const parsed = JSON.parse(raw)
      if (parsed && typeof parsed === 'object') {
        return { date: String(parsed.date || ''), version: String(parsed.version || '') }
      }
    }
  } catch {
    try {
      const raw = window.sessionStorage.getItem(WELCOME_STORAGE_KEY)
      if (raw) {
        const parsed = JSON.parse(raw)
        if (parsed && typeof parsed === 'object') {
          return { date: String(parsed.date || ''), version: String(parsed.version || '') }
        }
      }
    } catch {
      // ignore sandbox storage restrictions
    }
  }
  return memoryDismissed
}

function recordWelcomeNoticeDismissed() {
  const n = props.welcomeNotice
  if (!n) return
  const payload = { date: getTodayLocalDateKey(), version: String(n.updated_at || '') }
  memoryDismissed = payload
  try {
    window.localStorage.setItem(WELCOME_STORAGE_KEY, JSON.stringify(payload))
  } catch {
    try {
      window.sessionStorage.setItem(WELCOME_STORAGE_KEY, JSON.stringify(payload))
    } catch {
      // ignore
    }
  }
}

function shouldAutoShowWelcomeNotice(n: WelcomeNoticeConfig): boolean {
  if (!n.enabled || !String(n.content || '').trim()) return false
  const freq = n.frequency || 'daily'
  if (freq === 'always') return true
  const prev = readWelcomeDismissed()
  const curVersion = String(n.updated_at || '')
  if (!prev) return true
  if (prev.version !== curVersion) return true
  return prev.date !== getTodayLocalDateKey()
}

watch(
  () => props.welcomeNotice,
  (notice) => {
    if (!notice || props.suppressAutoWelcome) return
    const sig = `${notice.enabled}|${notice.frequency}|${notice.updated_at || ''}`
    if (sig === lastEvaluatedNoticeSig) return
    lastEvaluatedNoticeSig = sig
    if (shouldAutoShowWelcomeNotice(notice)) {
      welcomeModalVisible.value = true
    }
  },
  { immediate: true }
)

const isCompactCitations = computed(() => props.citationDisplay === 'compact')
const zhCiteRenderMode = computed<'full' | 'compact'>(() => (isCompactCitations.value ? 'compact' : 'full'))
const enCiteRenderMode = computed<'ref' | 'compact'>(() => (isCompactCitations.value ? 'compact' : 'ref'))
const sourcesExpanded = ref(false)

const inputRef = ref<HTMLInputElement | null>(null)
const proseRef = ref<HTMLElement | null>(null)
const proseEnRef = ref<HTMLElement | null>(null)
const drawerInnerRef = ref<HTMLElement | null>(null)
const drawerWide = ref(false)
const downloadingPath = ref('')
const question = ref('')
const activeQuery = ref('')
const inputFocused = ref(false)
const bilingualMode = ref(false)
const bilingualLayout = ref<'side' | 'stack'>('side')
const loading = ref(false)
const streaming = ref(false)
const statusText = ref(pt.value.loading_status)
const errorMsg = ref('')
const result = ref<any>(null)
let activeAbortController: AbortController | null = null
let activeSearchSeq = 0

// 👍/👎 回答反馈与纠错状态
const feedbackState = ref<'idle' | 'up' | 'down'>('idle')
const feedbackPanelOpen = ref(false)
const feedbackReason = ref('')
const feedbackComment = ref('')
const feedbackSubmitting = ref(false)
const feedbackReasonOptions = [
  { value: 'missing_clause', label: '遗漏条款/义务' },
  { value: 'inaccurate', label: '解读有偏差' },
  { value: 'outdated', label: '法规已过时' },
  { value: 'irrelevant', label: '答非所问' },
]

function stripMarkdownForSummary(md: string, maxChars = 360): string {
  const clean = (md || '')
    .replace(/\[\[([^\]|]+)\|([^\]]+)\]\]/g, '$2')
    .replace(/\[\[([^\]]+)\]\]/g, '$1')
    .replace(/[#>*`_|]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  return clean.length > maxChars ? clean.slice(0, maxChars) : clean
}

function resetFeedbackState() {
  feedbackState.value = 'idle'
  feedbackPanelOpen.value = false
  feedbackReason.value = ''
  feedbackComment.value = ''
  feedbackSubmitting.value = false
}

function toggleCorrectionPanel() {
  feedbackPanelOpen.value = !feedbackPanelOpen.value
}

async function submitPositiveFeedback() {
  if (feedbackSubmitting.value || feedbackState.value !== 'idle' || !result.value) return
  feedbackSubmitting.value = true
  try {
    const citedTitles = (result.value.cited_pages || [])
      .map((p: any) => String(p?.title || '').trim())
      .filter(Boolean)
      .slice(0, 8)
    await api.submitQueryFeedback(
      {
        rating: 'up',
        question: activeQuery.value || result.value.question || question.value,
        answer_preview: stripMarkdownForSummary(result.value.answer || '', 260),
        cited_titles: citedTitles,
        bilingual: Boolean(result.value.bilingual),
      },
      props.embedMode ? 'vue2_embed' : 'portal',
      props.userLabel
    )
    feedbackState.value = 'up'
    feedbackPanelOpen.value = false
  } catch (e: any) {
    ElMessage.error(e?.message || '反馈提交失败，请稍后重试')
  } finally {
    feedbackSubmitting.value = false
  }
}

async function submitCorrectionFeedback() {
  if (feedbackSubmitting.value || feedbackState.value !== 'idle' || !result.value) return
  if (!feedbackReason.value && !feedbackComment.value.trim()) {
    ElMessage.warning('请至少选择一个问题原因，或在输入框中简要说明纠错内容')
    return
  }
  feedbackSubmitting.value = true
  try {
    const citedTitles = (result.value.cited_pages || [])
      .map((p: any) => String(p?.title || '').trim())
      .filter(Boolean)
      .slice(0, 8)
    await api.submitQueryFeedback(
      {
        rating: 'down',
        question: activeQuery.value || result.value.question || question.value,
        answer_preview: stripMarkdownForSummary(result.value.answer || '', 260),
        cited_titles: citedTitles,
        bilingual: Boolean(result.value.bilingual),
        reason_tag: feedbackReason.value || 'other',
        comment: feedbackComment.value.trim().slice(0, 300),
      },
      props.embedMode ? 'vue2_embed' : 'portal',
      props.userLabel
    )
    feedbackState.value = 'down'
    feedbackPanelOpen.value = false
    ElMessage.success('感谢纠错，已同步至管理员质量看板')
  } catch (e: any) {
    ElMessage.error(e?.message || '纠错提交失败，请稍后重试')
  } finally {
    feedbackSubmitting.value = false
  }
}

const drawerVisible = ref(false)
const drawerLoading = ref(false)
const drawerStack = ref<SourcePill[]>([])
const activePill = computed<SourcePill | null>(() =>
  drawerStack.value.length > 0 ? drawerStack.value[drawerStack.value.length - 1] : null
)
const drawerWikiBody = ref('')
const wikiBodyCache = new Map<string, string>()

const DEFAULT_SCENARIO_CARDS: RecommendedQueryItem[] = [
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

const scenarioCards = computed<RecommendedQueryItem[]>(() =>
  Array.isArray(props.recommendedQueries) ? props.recommendedQueries : DEFAULT_SCENARIO_CARDS
)

const quickChips = computed<string[]>(() => scenarioCards.value.map((c) => c.query))

const hasResult = computed(() => Boolean(loading.value || result.value || errorMsg.value))
const isBilingualResult = computed(() =>
  Boolean(result.value ? result.value.bilingual : bilingualMode.value)
)

const sourcePills = computed<SourcePill[]>(() => {
  if (!result.value) return []
  const pills: SourcePill[] = []

  const rawHits = result.value.raw_drilldown?.hits || []
  for (let i = 0; i < rawHits.length; i++) {
    const h = rawHits[i]
    const secName = h.section.replace(/^Sheet:\s*/, '')
    if (h.kind === 'passage' || (!h.header && h.content)) {
      const truncNote = h.truncated ? '（原文较长，已展示核心前段）' : ''
      pills.push({
        key: `raw-psg-${i}-${h.section}`,
        kind: 'raw',
        rawKind: 'passage',
        label: `原文 · ${secName}`,
        sub: `官方法规原文段落 · ${h.original_filename} · ${secName}${truncNote}`,
        rawPath: h.raw_path,
        externalPath: h.external_path,
        tableMarkdown: h.content || '',
      })
    } else {
      const sep = (h.header || '').replace(/[^|]+/g, ' :--- ')
      const rowLabel = h.truncated
        ? `前 ${h.row_count}/${h.total_matched} 行`
        : `${h.row_count} 行`
      const truncNote = h.truncated
        ? `（共命中 ${h.total_matched} 行，当前展示最相关的前 ${h.row_count} 行）`
        : ''
      pills.push({
        key: `raw-${i}-${h.section}`,
        kind: 'raw',
        rawKind: 'table',
        label: `${secName} · ${rowLabel}`,
        sub: `原始台账精准定位 · ${h.original_filename} · ${secName}${truncNote}`,
        rawPath: h.raw_path,
        externalPath: h.external_path,
        rawHeader: h.header || '',
        rawRows: h.rows || [],
        tableMarkdown: `${h.header}\n${sep}\n${(h.rows || []).join('\n')}`,
      })
    }
  }

  const wikiPages =
    result.value.cited_pages?.length > 0
      ? result.value.cited_pages
      : (result.value.retrieved_pages || []).slice(0, 4)

  for (const p of wikiPages) {
    pills.push({
      key: `wiki-${p.path}`,
      kind: 'wiki',
      label: p.title,
      sub: `法规百科 · ${formatCategory(p.category)} · ${formatStatus(p.status)}`,
      wikiPath: p.path,
      wikiTitle: p.title,
      wikiAliases: Array.isArray(p.aliases) ? p.aliases : [],
      resolvedSources: p.resolved_sources || [],
    })
  }
  return pills
})

const totalEvidenceCount = computed(() => sourcePills.value.length)

const sourceCollapseLimit = computed(() => {
  if (isCompactCitations.value) return 4
  if (props.embedMode) return 5
  return 0
})

const visibleSourcePills = computed(() => {
  const limit = sourceCollapseLimit.value
  if (limit > 0 && !sourcesExpanded.value && sourcePills.value.length > limit) {
    return sourcePills.value.slice(0, limit)
  }
  return sourcePills.value
})

watch(
  () => result.value?.question,
  () => {
    sourcesExpanded.value = false
  }
)

const citationIndexMap = computed<Record<string, number>>(() => {
  const map: Record<string, number> = {}
  sourcePills.value.forEach((pill, idx) => {
    if (pill.kind !== 'wiki' || !pill.wikiTitle) return
    const num = idx + 1
    const mainKey = normalizeWikiTitleKey(pill.wikiTitle)
    if (mainKey && !map[mainKey]) map[mainKey] = num
    const stem = mainKey.replace(/\([^)]*\)/g, '')
    if (stem.length >= 4 && !map[stem]) map[stem] = num
    for (const a of pill.wikiAliases || []) {
      const aKey = normalizeWikiTitleKey(a)
      if (aKey && !map[aKey]) map[aKey] = num
    }
  })
  return map
})

const hoveredCiteIdx = ref<number | null>(null)

watch(hoveredCiteIdx, (val) => {
  for (const root of [proseRef.value, proseEnRef.value]) {
    if (!root) continue
    const chips = root.querySelectorAll('.wikilink-chip[data-cite-idx]')
    chips.forEach((node) => {
      const idxVal = Number(node.getAttribute('data-cite-idx') || 0)
      if (val !== null && idxVal === val) {
        node.classList.add('is-cite-active')
      } else {
        node.classList.remove('is-cite-active')
      }
    })
  }
})

function handleProseMouseOver(e: MouseEvent) {
  const target = e.target as HTMLElement | null
  const chip = target?.closest('.wikilink-chip[data-cite-idx]') as HTMLElement | null
  if (chip) {
    const num = Number(chip.getAttribute('data-cite-idx') || 0)
    hoveredCiteIdx.value = num > 0 ? num : null
  } else if (hoveredCiteIdx.value !== null) {
    hoveredCiteIdx.value = null
  }
}

const answerHeadings = computed<Array<{ level: number; text: string }>>(() => {
  const md = String(result.value?.answer || '')
  if (!md) return []
  const items: Array<{ level: number; text: string }> = []
  let inCode = false
  for (const rawLine of md.replace(/\r\n/g, '\n').split('\n')) {
    const line = rawLine.trim()
    if (line.startsWith('```')) {
      inCode = !inCode
      continue
    }
    if (inCode) continue
    const m = /^(#{2,3})\s+(.+)$/.exec(line)
    if (!m) continue
    const clean = m[2]
      .replace(/\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g, (_all, t, alias) => alias || t)
      .replace(/[*_`~]/g, '')
      .replace(/\s+#*$/, '')
      .trim()
    if (clean) {
      items.push({ level: m[1].length, text: clean })
    }
  }
  return items.slice(0, 18)
})

const hasSideContent = computed(() => {
  if (!result.value) return false
  return (
    sourcePills.value.length > 0 ||
    answerHeadings.value.length >= 2 ||
    (!streaming.value && followups.value.length > 0)
  )
})

function scrollToHeading(idx: number) {
  const root = proseRef.value
  if (!root) return
  const nodes = root.querySelectorAll('h2, h3')
  const el = nodes[idx] as HTMLElement | undefined
  if (!el) return
  const scrollPane = el.closest('.result-main-card') as HTMLElement | null
  if (scrollPane) {
    const oy = window.getComputedStyle(scrollPane).overflowY
    if ((oy === 'auto' || oy === 'scroll') && scrollPane.scrollHeight > scrollPane.clientHeight + 2) {
      const paneRect = scrollPane.getBoundingClientRect()
      const elRect = el.getBoundingClientRect()
      const targetTop = Math.max(0, scrollPane.scrollTop + (elRect.top - paneRect.top) - 16)
      scrollPane.scrollTo({ top: targetTop, behavior: 'smooth' })
      return
    }
  }
  el.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

const metaSummaryText = computed(() => {
  if (!result.value) return ''
  const rawRows = (result.value.raw_drilldown?.hits || []).reduce(
    (sum: number, h: any) => sum + (h.row_count || 0),
    0
  )
  const wikiCount = result.value.retrieved_pages?.length || 0
  if (rawRows === 0 && wikiCount === 0) {
    return '内部法规库暂未收录相关依据'
  }
  if (isCompactCitations.value) {
    const compactParts: string[] = ['内部法规库已核验']
    const clauses = result.value.raw_drilldown?.anchors?.clauses || []
    if (clauses.length) {
      compactParts.push(clauses.map((c: string) => `第${c}条`).join('、'))
    }
    if (totalEvidenceCount.value > 0) {
      compactParts.push(`${totalEvidenceCount.value} 处依据`)
    }
    if (streaming.value) {
      compactParts.push(
        result.value.phase === 'translating_en'
          ? '正在翻译英文...'
          : '正在生成结论...'
      )
    } else if (result.value.cached) {
      compactParts.push('极速命中')
    } else if (result.value.timings?.total_ms) {
      compactParts.push(`${(result.value.timings.total_ms / 1000).toFixed(1)}s`)
    }
    return compactParts.join(' · ')
  }
  const parts: string[] = ['基于企业内部法规库']
  const clauses = result.value.raw_drilldown?.anchors?.clauses || []
  if (clauses.length) {
    parts.push(`已定位 ${clauses.map((c: string) => `第${c}条 / Art.${c}`).join('、')}`)
  }
  if (rawRows > 0) parts.push(`核对原始资料 ${rawRows} 处`)
  if (wikiCount > 0) parts.push(`参考 ${wikiCount} 篇法规百科`)
  if (streaming.value) {
    parts.push(
      result.value.phase === 'translating_en'
        ? '中文已定稿，正在翻译为英文...'
        : '正在实时生成解答...'
    )
  } else if (result.value.cached) {
    parts.push('极速缓存命中')
  } else if (result.value.timings?.total_ms) {
    parts.push(`耗时 ${(result.value.timings.total_ms / 1000).toFixed(1)}s`)
  }
  return parts.join(' · ')
})

const followups = computed(() => {
  if (!result.value) return []
  return quickChips.value.filter((c) => c !== activeQuery.value).slice(0, 2)
})

const drawerTitle = computed(() => {
  if (!activePill.value) return '引用来源'
  return activePill.value.label
})

function clearInput() {
  question.value = ''
  inputRef.value?.focus()
}

function stopStreaming() {
  activeSearchSeq += 1
  if (activeAbortController) {
    activeAbortController.abort()
    activeAbortController = null
  }
  loading.value = false
  streaming.value = false
}

function onInputEnter(e: KeyboardEvent) {
  if (e && (e.isComposing || e.keyCode === 229)) return
  const q = question.value.trim()
  // 若正在检索完全相同的当前问题，避免误按回车重复中断重搜；修改问题后回车则平滑切换为新检索
  if ((loading.value || streaming.value) && q && q === activeQuery.value) {
    return
  }
  handleSearch()
}

function resetToHome() {
  stopStreaming()
  question.value = ''
  activeQuery.value = ''
  result.value = null
  errorMsg.value = ''
  hoveredCiteIdx.value = null
  drawerVisible.value = false
  resetFeedbackState()
}

function runChip(text: string) {
  question.value = text
  handleSearch(text, bilingualMode.value)
}

async function handleSearch(overrideQuery?: string, overrideBilingual?: boolean) {
  const q = (overrideQuery ?? question.value).trim()
  if (!q) {
    ElMessage.warning('请输入要查询的法规问题或条款号')
    return
  }
  const useBilingual = overrideBilingual !== undefined ? overrideBilingual : bilingualMode.value
  bilingualMode.value = useBilingual

  // 取消前一次尚未结束的流式请求，并递增请求代际编号防止旧请求 finally 覆盖新状态
  stopStreaming()
  const reqSeq = ++activeSearchSeq
  const controller = new AbortController()
  activeAbortController = controller

  activeQuery.value = q
  loading.value = true
  streaming.value = true
  statusText.value = pt.value.loading_status
  errorMsg.value = ''
  result.value = null
  hoveredCiteIdx.value = null
  drawerVisible.value = false
  resetFeedbackState()

  try {
    await api.queryWikiStream(
      q,
      false,
      {
        onStatus: (s) => {
          if (reqSeq !== activeSearchSeq) return
          if (s.message) statusText.value = s.message
        },
        onMeta: (meta) => {
          if (reqSeq !== activeSearchSeq) return
          loading.value = false
          const prevAnswer = result.value?.answer || ''
          const prevAnswerEn = result.value?.answer_en || ''
          const prevCited = Array.isArray(result.value?.cited_pages) ? result.value.cited_pages : []
          const prevMode = result.value?.bilingual_mode || ''
          result.value = {
            ...meta,
            bilingual: Boolean(meta?.bilingual ?? useBilingual),
            bilingual_mode: typeof meta?.bilingual_mode === 'string' && meta.bilingual_mode ? meta.bilingual_mode : prevMode,
            answer: typeof meta?.answer === 'string' ? meta.answer : prevAnswer,
            answer_en: typeof meta?.answer_en === 'string' ? meta.answer_en : prevAnswerEn,
            cited_pages: Array.isArray(meta?.cited_pages) ? meta.cited_pages : prevCited,
          }
        },
        onDelta: (chunk, lang) => {
          if (reqSeq !== activeSearchSeq) return
          if (!result.value) {
            result.value = {
              bilingual: useBilingual,
              answer: '',
              answer_en: '',
              retrieved_pages: [],
              cited_pages: [],
              raw_drilldown: { hits: [] },
            }
          }
          if (lang === 'en') {
            result.value.answer_en = (result.value.answer_en || '') + chunk
          } else {
            result.value.answer = (result.value.answer || '') + chunk
          }
        },
        onDone: (finalData) => {
          if (reqSeq !== activeSearchSeq) return
          result.value = finalData
          streaming.value = false
          loading.value = false
        },
        onError: (msg) => {
          if (reqSeq !== activeSearchSeq) return
          errorMsg.value = msg || '检索服务调用失败，请检查后端运行状态与模型额度'
          streaming.value = false
          loading.value = false
        },
      },
      controller.signal,
      useBilingual,
      props.embedMode ? 'vue2_embed' : 'portal',
      props.userLabel
    )
  } catch (err: any) {
    if (reqSeq !== activeSearchSeq) return
    if (err?.name !== 'AbortError') {
      errorMsg.value = err?.message || '检索服务调用失败，请检查后端运行状态与模型额度'
    }
  } finally {
    // 严格仅由当前活跃代际请求收尾，绝不允许已中止的旧请求把新请求的 loading/streaming 置为 false！
    if (reqSeq === activeSearchSeq) {
      if (activeAbortController === controller) {
        activeAbortController = null
      }
      loading.value = false
      streaming.value = false
    }
  }
}

async function loadPillContent(pill: SourcePill) {
  if (pill.kind === 'wiki' && pill.wikiPath) {
    const cached = wikiBodyCache.get(pill.wikiPath)
    if (cached !== undefined) {
      drawerWikiBody.value = cached
      drawerLoading.value = false
      return
    }
    drawerLoading.value = true
    drawerWikiBody.value = ''
    try {
      const data = await api.readFile(pill.wikiPath)
      const body = data.body || data.content
      wikiBodyCache.set(pill.wikiPath, body)
      if (activePill.value?.wikiPath === pill.wikiPath) {
        drawerWikiBody.value = body
      }
    } catch {
      drawerWikiBody.value = '_读取百科正文失败_'
    } finally {
      drawerLoading.value = false
    }
  }
}

function getDrawerScrollEl(): HTMLElement | null {
  return (drawerInnerRef.value?.closest('.el-drawer__body') as HTMLElement | null) || null
}

function saveCurrentDrawerScroll() {
  if (drawerStack.value.length === 0) return
  const scrollEl = getDrawerScrollEl()
  if (scrollEl) {
    drawerStack.value[drawerStack.value.length - 1].scrollTop = scrollEl.scrollTop
  }
}

async function setDrawerScroll(top: number) {
  await nextTick()
  const scrollEl = getDrawerScrollEl()
  if (scrollEl) {
    scrollEl.scrollTop = Math.max(0, top)
  }
}

function onDrawerClosed() {
  drawerStack.value = []
}

async function openSourceSheet(pill: SourcePill, push = false) {
  let targetScrollTop = 0
  if (push && drawerStack.value.length > 0) {
    const current = drawerStack.value[drawerStack.value.length - 1]
    if (current.key === pill.key) return
    // 先记录当前页阅读滚动位置，方便返回时精准还原
    saveCurrentDrawerScroll()
    const existingIdx = drawerStack.value.findIndex((x) => x.key === pill.key)
    if (existingIdx >= 0) {
      drawerStack.value = drawerStack.value.slice(0, existingIdx + 1)
      targetScrollTop = drawerStack.value[existingIdx].scrollTop ?? 0
    } else {
      drawerStack.value = [...drawerStack.value, { ...pill, scrollTop: 0 }]
      targetScrollTop = 0
    }
  } else {
    drawerStack.value = [{ ...pill, scrollTop: 0 }]
    targetScrollTop = 0
  }
  drawerVisible.value = true
  await loadPillContent(activePill.value || pill)
  await setDrawerScroll(targetScrollTop)
}

async function goBackInDrawer() {
  if (drawerStack.value.length <= 1) return
  drawerStack.value = drawerStack.value.slice(0, -1)
  const prev = activePill.value
  if (prev) {
    await loadPillContent(prev)
    await setDrawerScroll(prev.scrollTop ?? 0)
  }
}

async function jumpDrawerTo(idx: number) {
  if (idx < 0 || idx >= drawerStack.value.length - 1) return
  drawerStack.value = drawerStack.value.slice(0, idx + 1)
  const target = activePill.value
  if (target) {
    await loadPillContent(target)
    await setDrawerScroll(target.scrollTop ?? 0)
  }
}

function normalizeTitleKey(s: string): string {
  return s
    .trim()
    .toLowerCase()
    .replace(/（/g, '(')
    .replace(/）/g, ')')
    .replace(/\s+/g, '')
}

async function resolveAndOpenWikilink(e: MouseEvent, pushToStack: boolean) {
  const target = e.target as HTMLElement | null
  const linkEl = target?.closest('[data-wikilink]') as HTMLElement | null
  if (!linkEl) return
  const title = (linkEl.getAttribute('data-wikilink') || '').trim()
  if (!title) return

  const tNorm = normalizeTitleKey(title)
  const tStem = tNorm.replace(/\([^)]*\)/g, '')

  // 1) 优先匹配当前依据胶囊（精确或归一化匹配）
  const matched = sourcePills.value.find(
    (p) =>
      p.kind === 'wiki' &&
      (p.wikiTitle === title || normalizeTitleKey(p.wikiTitle || '') === tNorm)
  )
  if (matched) {
    openSourceSheet(matched, pushToStack)
    return
  }

  // 2) 匹配本次召回页面（精确 / 归一化 / 别名 / 主干前缀）
  const retrieved: any[] = [
    ...(result.value?.cited_pages || []),
    ...(result.value?.retrieved_pages || []),
  ]
  const fallback = retrieved.find((p) => {
    const pNorm = normalizeTitleKey(p.title || '')
    if (pNorm === tNorm) return true
    if ((p.aliases || []).some((a: string) => normalizeTitleKey(a) === tNorm)) return true
    const pStem = pNorm.replace(/\([^)]*\)/g, '')
    return tStem.length >= 4 && pStem === tStem
  })
  if (fallback) {
    openSourceSheet(
      {
        key: `wiki-${fallback.path}`,
        kind: 'wiki',
        label: fallback.title,
        sub: `法规百科 · ${formatCategory(fallback.category)} · ${formatStatus(fallback.status)}`,
        wikiPath: fallback.path,
        wikiTitle: fallback.title,
        resolvedSources: fallback.resolved_sources || [],
      },
      pushToStack
    )
    return
  }

  // 3) 兜底全库查找（例如抽屉内跨页跳转）
  try {
    const allPages = await api.listWikiPages()
    const found = allPages.find((p) => {
      const pNorm = normalizeTitleKey(p.title || '')
      if (pNorm === tNorm) return true
      if ((p.aliases || []).some((a) => normalizeTitleKey(a) === tNorm)) return true
      const pStem = pNorm.replace(/\([^)]*\)/g, '')
      return tStem.length >= 4 && pStem === tStem
    })
    if (found) {
      openSourceSheet(
        {
          key: `wiki-${found.path}`,
          kind: 'wiki',
          label: found.title,
          sub: `法规百科 · ${formatCategory(found.category)} · ${formatStatus(found.status)}`,
          wikiPath: found.path,
          wikiTitle: found.title,
          resolvedSources: [],
        },
        pushToStack
      )
      return
    }
  } catch {
    // ignore network error
  }

  ElMessage.info(`暂未在知识库中找到「${title}」对应的详情页`)
}

function handleProseClick(e: MouseEvent) {
  resolveAndOpenWikilink(e, false)
}

async function downloadRawWithAudit(externalPath: string) {
  if (!externalPath) return
  downloadingPath.value = externalPath
  let url = ''
  try {
    const res = await api.createRawDownloadTicket(externalPath)
    if (res?.ticket) {
      url = api.rawDownloadTicketUrl(res.ticket)
    }
  } catch {
    url = ''
  } finally {
    downloadingPath.value = ''
  }
  if (!url) {
    ElMessage.error('下载凭证申请失败，请稍后重试')
    return
  }
  const a = document.createElement('a')
  a.href = url
  a.setAttribute('download', '')
  a.style.display = 'none'
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
}

function handleDrawerProseClick(e: MouseEvent) {
  resolveAndOpenWikilink(e, true)
}

function fallbackExecCommandCopy(text: string): boolean {
  if (typeof document === 'undefined' || !document.body) return false
  const ta = document.createElement('textarea')
  ta.value = text
  ta.setAttribute('aria-hidden', 'true')
  ta.style.position = 'fixed'
  ta.style.top = '0'
  ta.style.left = '0'
  ta.style.width = '1px'
  ta.style.height = '1px'
  ta.style.padding = '0'
  ta.style.border = '0'
  ta.style.opacity = '0'
  const prevActive = document.activeElement as HTMLElement | null
  document.body.appendChild(ta)
  let copied = false
  try {
    ta.focus({ preventScroll: true })
    ta.select()
    ta.setSelectionRange(0, text.length)
    copied = typeof document.execCommand === 'function' && document.execCommand('copy')
  } catch {
    copied = false
  } finally {
    document.body.removeChild(ta)
    if (prevActive && typeof prevActive.focus === 'function') {
      try {
        prevActive.focus({ preventScroll: true })
      } catch {
        // ignore focus restore failure
      }
    }
  }
  return copied
}

function requestHostClipboardCopy(text: string): Promise<boolean> {
  if (typeof window === 'undefined' || !window.parent || window.parent === window) {
    return Promise.resolve(false)
  }
  return new Promise((resolve) => {
    const requestId = `rw_cp_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
    let settled = false
    const finish = (ok: boolean) => {
      if (settled) return
      settled = true
      window.removeEventListener('message', onMsg)
      clearTimeout(timer)
      resolve(ok)
    }
    const onMsg = (e: MessageEvent) => {
      if (!e || !e.data || typeof e.data !== 'object') return
      const data = e.data as Record<string, unknown>
      if (data.type === 'regwiki:copy-result' && data.requestId === requestId) {
        finish(Boolean(data.ok))
      }
    }
    const timer = window.setTimeout(() => finish(false), 450)
    window.addEventListener('message', onMsg)
    try {
      window.parent.postMessage({ type: 'regwiki:copy', requestId, text }, '*')
    } catch {
      finish(false)
    }
  })
}

async function copyText(text: string, okMsg: string) {
  if (!text) return
  const isInIframe = typeof window !== 'undefined' && window.self !== window.top
  const canUseAsyncClipboard =
    typeof window !== 'undefined' &&
    Boolean(window.isSecureContext) &&
    typeof navigator !== 'undefined' &&
    Boolean(navigator.clipboard?.writeText)

  // Inside cross-origin iframes, awaiting a rejected navigator.clipboard.writeText breaks
  // synchronous user activation before execCommand can run; prefer synchronous execCommand first.
  if (isInIframe && fallbackExecCommandCopy(text)) {
    ElMessage.success(okMsg)
    return
  }

  if (canUseAsyncClipboard) {
    try {
      await navigator.clipboard.writeText(text)
      ElMessage.success(okMsg)
      return
    } catch {
      // Fall through to execCommand / host postMessage clipboard bridge
    }
  }

  if (!isInIframe && fallbackExecCommandCopy(text)) {
    ElMessage.success(okMsg)
    return
  }

  if (isInIframe && (await requestHostClipboardCopy(text))) {
    ElMessage.success(okMsg)
    return
  }

  ElMessage.info('当前浏览器限制自动复制，请手动选中正文复制')
}

function formatTextForCopy(md: string): string {
  return formatMarkdownForCopy(md, isCompactCitations.value)
}

async function copyAnswer() {
  if (!result.value?.answer) return
  if (isBilingualResult.value && result.value?.answer_en) {
    const merged = `【中文解答】\n${formatTextForCopy(result.value.answer)}\n\n---\n\n【English Answer】\n${formatTextForCopy(result.value.answer_en)}`
    await copyText(merged, '已复制中英文双语结论')
    return
  }
  await copyText(formatTextForCopy(result.value.answer), '已复制回答内容')
}

defineExpose({ resetToHome })
</script>

<style scoped>
.portal-page {
  box-sizing: border-box;
  max-width: 860px;
  width: 100%;
  margin: 0 auto;
  padding: 8vh 24px 84px;
  transition: max-width 0.24s ease, padding-top 0.24s ease;
}
.portal-page.has-result {
  max-width: 1440px;
  padding: 14px 24px 84px;
}
.portal-page.has-result.is-bilingual {
  max-width: 1600px;
}
/* Embedded in business system's right content pane:
 * - Default landing homepage stays centered so it doesn't hug the host's left sidebar
 * - Search result view expands left-aligned across the content pane to avoid wasted space */
.portal-page.is-embed {
  max-width: 860px;
  margin: 0 auto;
  padding: 6vh 24px 84px;
}
.portal-page.is-embed.has-result,
.portal-page.is-embed.has-result.is-bilingual {
  max-width: 100%;
  margin: 0;
  padding: 12px 20px 84px;
}

.hero-head {
  text-align: center;
  margin-bottom: 28px;
}
.hero-eyebrow {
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
.eyebrow-star {
  font-size: 12px;
  color: #2563eb;
}
.hero-title {
  font-size: 34px;
  font-weight: 800;
  letter-spacing: -0.025em;
  color: #0f172a;
  margin: 0 0 10px;
  line-height: 1.25;
}
.hero-title-accent {
  background: linear-gradient(135deg, #2563eb 0%, #4f46e5 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.hero-sub {
  font-size: 14.5px;
  color: #64748b;
  margin: 0;
  display: inline-flex;
  align-items: center;
  gap: 10px;
}
.sub-dot {
  color: #93c5fd;
  font-weight: 700;
}
.hero-corpus-row {
  margin-top: 14px;
  display: flex;
  justify-content: center;
}

.search-shell {
  position: sticky;
  top: 0;
  z-index: 10;
  background: transparent;
  padding: 10px 0 10px;
}
.search-row-flex {
  display: flex;
  align-items: center;
  gap: 10px;
}
.search-row-flex .search-bar {
  flex: 1;
  min-width: 0;
}
.top-home-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 46px;
  padding: 0 15px;
  border-radius: 999px;
  border: 1.5px solid #bfdbfe;
  background: #ffffff;
  color: #1d4ed8;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
  flex-shrink: 0;
  box-shadow: 0 4px 12px -4px rgba(37, 99, 235, 0.16);
  transition: all 0.15s ease;
}
.top-home-btn:hover {
  background: #eff6ff;
  border-color: #2563eb;
  color: #1e40af;
  transform: translateY(-1px);
}
.portal-page.has-result .result-side-rail {
  top: 104px;
}
.portal-page.has-result .search-shell {
  background: rgba(248, 250, 252, 0.92);
  backdrop-filter: blur(10px);
}

/* Bottom-Right Floating Dock */
.portal-floating-dock {
  position: fixed;
  right: 24px;
  bottom: 24px;
  z-index: 40;
  display: flex;
  align-items: center;
  gap: 8px;
}
.portal-floating-dock.is-embed-dock {
  right: 18px;
  bottom: 14px;
}
.portal-floating-dock.is-embed-dock .dock-btn {
  padding: 7px 14px;
  font-size: 12.5px;
}
.dock-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 9px 16px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.2;
  box-sizing: border-box;
  text-decoration: none;
  cursor: pointer;
  backdrop-filter: blur(10px);
  transition: all 0.16s ease;
}
.dock-notice-btn {
  border: 1px solid #dbeafe;
  background: rgba(239, 246, 255, 0.94);
  color: #1d4ed8;
  box-shadow: 0 6px 18px -4px rgba(37, 99, 235, 0.16);
}
.dock-notice-btn:hover {
  border-color: #2563eb;
  background: #dbeafe;
  transform: translateY(-1px);
}
.dock-admin-btn {
  border: 1px solid #cbd5e1;
  background: rgba(255, 255, 255, 0.94);
  color: #334155;
  box-shadow: 0 6px 20px -4px rgba(15, 23, 42, 0.14);
}
.dock-admin-btn:hover {
  border-color: #2563eb;
  color: #1d4ed8;
  background: #eff6ff;
  transform: translateY(-1px);
}
.dock-home-btn {
  border: 1.5px solid #2563eb;
  background: rgba(37, 99, 235, 0.94);
  color: #ffffff;
  box-shadow: 0 8px 22px -4px rgba(37, 99, 235, 0.42);
}
.dock-home-btn:hover {
  background: #1d4ed8;
  border-color: #1d4ed8;
  transform: translateY(-1px);
  box-shadow: 0 10px 26px -4px rgba(29, 78, 216, 0.50);
}
.search-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 8px 8px 20px;
  border-radius: 999px;
  background: #ffffff;
  border: 1.5px solid #cbd5e1;
  box-shadow: 0 10px 30px -8px rgba(37, 99, 235, 0.14), 0 2px 6px rgba(15, 23, 42, 0.04);
  transition: border-color 0.18s, box-shadow 0.18s, transform 0.18s;
}
.search-bar.focused {
  background: #ffffff;
  border-color: #2563eb;
  box-shadow: 0 0 0 4px rgba(37, 99, 235, 0.12), 0 12px 32px -8px rgba(37, 99, 235, 0.22);
}
.search-icon {
  color: #64748b;
  font-size: 17px;
  flex-shrink: 0;
  transition: color 0.16s;
}
.search-bar.focused .search-icon {
  color: #2563eb;
}
.search-input {
  flex: 1;
  border: none;
  outline: none;
  background: transparent;
  font-size: 15px;
  color: #0f172a;
  min-width: 0;
}
.search-input::placeholder {
  color: #94a3b8;
}
.clear-btn {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: none;
  background: transparent;
  color: #94a3b8;
  font-size: 16px;
  cursor: pointer;
}
.clear-btn:hover {
  background: #eff6ff;
  color: #2563eb;
}
.search-btn-group {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.search-btn {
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
  transition: transform 0.14s, box-shadow 0.14s, opacity 0.14s;
}
.search-btn-bilingual {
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
.search-btn-bilingual:hover,
.search-btn-bilingual.is-active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #1e40af;
  box-shadow: 0 4px 12px -4px rgba(37, 99, 235, 0.28);
  transform: translateY(-1px);
}
.bi-badge {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 999px;
  background: #dbeafe;
  color: #1d4ed8;
}
.search-btn:hover:not(:disabled) {
  transform: translateY(-1px);
  box-shadow: 0 6px 16px rgba(37, 99, 235, 0.36);
}
.search-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.search-btn.stop-btn {
  background: linear-gradient(135deg, #ef4444 0%, #dc2626 100%);
  box-shadow: 0 4px 12px rgba(220, 38, 38, 0.25);
}
.search-btn.stop-btn:hover {
  box-shadow: 0 6px 16px rgba(220, 38, 38, 0.35);
}

/* Landing 4-Color Scenario Cards */
.landing-scenarios {
  margin-top: 30px;
}
.scenarios-label {
  text-align: center;
  font-size: 12.5px;
  font-weight: 500;
  color: #64748b;
  margin-bottom: 14px;
}
.scenario-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.scenario-card {
  text-align: left;
  padding: 14px 16px;
  border-radius: 14px;
  border: 1px solid #e2e8f0;
  background: rgba(255, 255, 255, 0.92);
  cursor: pointer;
  transition: all 0.18s ease;
  box-shadow: 0 2px 8px rgba(15, 23, 42, 0.03);
}
.scenario-card:hover {
  transform: translateY(-2px);
  border-color: #93c5fd;
  background: #ffffff;
  box-shadow: 0 10px 24px -8px rgba(37, 99, 235, 0.16);
}
.scenario-top {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.scenario-icon {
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
.scenario-tag {
  font-size: 12px;
  font-weight: 600;
}
.scenario-arrow {
  margin-left: auto;
  font-size: 13px;
  color: #94a3b8;
  transition: transform 0.16s, color 0.16s;
}
.scenario-card:hover .scenario-arrow {
  transform: translateX(3px);
  color: #2563eb;
}
.scenario-q {
  font-size: 13.5px;
  line-height: 1.5;
  color: #334155;
  font-weight: 500;
}

.scenario-card.tone-blue .scenario-icon { background: #eff6ff; color: #2563eb; }
.scenario-card.tone-blue .scenario-tag { color: #1d4ed8; }
.scenario-card.tone-emerald .scenario-icon { background: #ecfdf5; color: #059669; }
.scenario-card.tone-emerald .scenario-tag { color: #047857; }
.scenario-card.tone-violet .scenario-icon { background: #f5f3ff; color: #7c3aed; }
.scenario-card.tone-violet .scenario-tag { color: #6d28d9; }
.scenario-card.tone-amber .scenario-icon { background: #fffbeb; color: #d97706; }
.scenario-card.tone-amber .scenario-tag { color: #b45309; }

.trust-strip {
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
.trust-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.trust-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  display: inline-block;
}
.dot-blue { background: #2563eb; }
.dot-green { background: #10b981; }
.dot-indigo { background: #6366f1; }

@media (max-width: 780px) {
  .search-bar { padding: 6px 6px 6px 14px; gap: 6px; }
  .search-btn { padding: 8px 14px; font-size: 12.5px; }
  .search-btn-bilingual { padding: 7px 10px; font-size: 12px; }
}
@media (max-width: 640px) {
  .portal-page,
  .portal-page.is-embed { padding: 4vh 14px 76px; }
  .portal-page.has-result,
  .portal-page.is-embed.has-result { padding: 10px 12px 76px; }
  .search-row-flex { flex-wrap: wrap; }
  .top-home-btn { height: 34px; padding: 0 12px; font-size: 12px; }
  .portal-floating-dock { right: 14px; bottom: 14px; }
  .portal-floating-dock.is-embed-dock {
  right: 18px;
  bottom: 14px;
}
.portal-floating-dock.is-embed-dock .dock-btn {
  padding: 7px 14px;
  font-size: 12.5px;
}
.dock-btn { padding: 8px 13px; font-size: 12.5px; }
  .hero-title { font-size: 26px; }
  .scenario-grid { grid-template-columns: 1fr; }
  .search-bar { border-radius: 18px; flex-wrap: wrap; padding: 8px 10px; gap: 8px; }
  .search-input { flex: 1 1 180px; font-size: 14px; }
  .search-btn-group { margin-left: auto; }
  .search-btn { padding: 7px 13px; font-size: 12.5px; }
  .search-btn-bilingual { padding: 6px 10px; font-size: 12px; }
  .bi-badge { display: none; }
  .result-area { padding: 14px 12px; border-radius: 12px; }
  .bilingual-pane { padding: 12px 12px 14px; }
  .quiet-actions { flex-wrap: wrap; gap: 8px; }
}
@media (max-height: 620px) {
  .search-shell { position: static; }
  .result-side-rail { position: static; max-height: none; overflow: visible; }
}
.prose.is-streaming::after {
  content: '▍';
  display: inline-block;
  margin-left: 2px;
  color: #2563eb;
  animation: regwiki-blink 0.9s infinite;
}
@keyframes regwiki-blink {
  0%, 49% { opacity: 1; }
  50%, 100% { opacity: 0; }
}

.chips-row {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 14px;
}
.portal-page.has-result .chips-row {
  justify-content: flex-start;
  margin-top: 10px;
}
.chip {
  padding: 5px 12px;
  border-radius: 99px;
  border: 1px solid #eaecf0;
  background: #ffffff;
  font-size: 12px;
  color: #4b5563;
  cursor: pointer;
  transition: all 0.14s;
}
.chip:hover,
.chip.active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #2563eb;
}

.result-layout {
  margin-top: 14px;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 336px;
  gap: 20px;
  align-items: start;
}
.result-layout.is-single-col {
  grid-template-columns: minmax(0, 1fr);
  max-width: 960px;
  margin-left: auto;
  margin-right: auto;
}
.portal-page.is-embed.has-result .result-layout.is-single-col {
  max-width: 1080px;
  margin-left: 0;
  margin-right: auto;
}
.result-area {
  margin-top: 14px;
  padding: 24px 30px;
  border-radius: 16px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  box-shadow: 0 4px 20px rgba(15, 23, 42, 0.05);
}
.result-layout .result-area {
  margin-top: 0;
  min-width: 0;
}
.meta-line {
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
.meta-line-left {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.bilingual-layout-toggle {
  display: inline-flex;
  align-items: center;
  padding: 2px;
  border-radius: 8px;
  background: #f1f5f9;
  border: 1px solid #e2e8f0;
  flex-shrink: 0;
}
.bi-toggle-btn {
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
.bi-toggle-btn.active {
  background: #ffffff;
  color: #1d4ed8;
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
}

/* Bilingual Comparison Grid */
.bilingual-grid {
  display: grid;
  gap: 16px;
}
.bilingual-grid.is-side {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: start;
}
.bilingual-grid.is-stack {
  grid-template-columns: minmax(0, 1fr);
}
.bilingual-pane {
  min-width: 0;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 14px 18px 16px;
  background: #fcfdff;
}
.bilingual-pane.pane-en {
  background: #fafaff;
  border-color: #e0e7ff;
}
.pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-bottom: 10px;
  margin-bottom: 12px;
  border-bottom: 1px solid #eef2f7;
}
.pane-head-left {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}
.pane-lang-tag {
  font-size: 10.5px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 999px;
}
.pane-lang-tag.tag-zh {
  background: #dbeafe;
  color: #1d4ed8;
}
.pane-lang-tag.tag-en {
  background: #e0e7ff;
  color: #4338ca;
}
.pane-lang-title {
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
}
.pane-mode-badge {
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
.pane-copy-btn {
  border: 1px solid #e2e8f0;
  background: #ffffff;
  color: #475569;
  font-size: 11.5px;
  padding: 3px 9px;
  border-radius: 6px;
  cursor: pointer;
  transition: all 0.14s;
}
.pane-copy-btn:hover {
  border-color: #93c5fd;
  color: #1d4ed8;
  background: #eff6ff;
}
.prose-en {
  font-size: 14.5px;
  line-height: 1.76;
}
.pane-en-waiting {
  padding: 6px 2px;
}
.pane-en-wait-note {
  font-size: 12.5px;
  color: #6366f1;
  background: #eef2ff;
  border: 1px solid #e0e7ff;
  border-radius: 8px;
  padding: 8px 12px;
  margin-bottom: 10px;
}
@media (max-width: 1120px) {
  .bilingual-grid.is-side {
    grid-template-columns: minmax(0, 1fr);
  }
}
.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #10b981;
  display: inline-block;
  box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.16);
}
.loading-dot {
  background: #2563eb;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.18);
}

.prose {
  font-size: 15px;
  line-height: 1.82;
  color: #1e293b;
  overflow-x: auto;
}
.prose :deep(h2),
.prose :deep(h3) {
  scroll-margin-top: 164px;
}
/* Let answer tables flow naturally with the main page scroll (no nested vertical scrollbar),
 * while keeping horizontal scrolling for wide Excel tables. */
.result-area .markdown-body :deep(.md-table-scroll) {
  max-height: none;
  overflow-y: visible;
  overflow-x: auto;
  scrollbar-gutter: auto;
}

/* Sticky Right Rail (Sources, TOC, Follow-ups) */
.result-side-rail {
  position: sticky;
  top: 150px;
  max-height: calc(100vh - 170px);
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-bottom: 68px;
}

/* Embedded desktop split-pane workbench (Scheme A):
 * Lock the outer iframe page height (0 page scrollbar), pin the search header on top,
 * and let the left answer pane and right sources/TOC rail scroll independently side-by-side. */
@media (min-width: 1041px) {
  .portal-page.is-embed.has-result,
  .portal-page.is-embed.has-result.is-bilingual {
    flex: 1;
    height: 100%;
    max-height: 100%;
    min-height: 0;
    overflow: hidden;
    overscroll-behavior: none;
    display: flex;
    flex-direction: column;
    padding: 6px 14px 12px;
  }
  .portal-page.is-embed.has-result .search-shell {
    position: static;
    flex-shrink: 0;
    padding: 2px 0 8px;
    background: transparent;
    backdrop-filter: none;
  }
  .portal-page.is-embed.has-result .top-home-btn {
    height: 40px;
    padding: 0 14px;
    font-size: 12.5px;
  }
  .portal-page.is-embed.has-result .search-bar {
    padding: 4px 5px 4px 14px;
  }
  .portal-page.is-embed.has-result .search-btn {
    padding: 7px 15px;
    font-size: 13px;
  }
  .portal-page.is-embed.has-result .search-btn-bilingual {
    padding: 6px 11px;
    font-size: 12.5px;
  }
  .portal-page.is-embed.has-result .result-layout {
    flex: 1;
    min-height: 0;
    margin-top: 2px;
    gap: 14px;
    grid-template-rows: minmax(0, 1fr);
    align-items: stretch;
    overflow: hidden;
  }
  .portal-page.is-embed.has-result > .result-area {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    overscroll-behavior: contain;
    padding-bottom: 84px;
  }
  .portal-page.is-embed.has-result .result-main-card {
    height: 100%;
    min-height: 0;
    overflow-y: auto;
    overflow-x: hidden;
    overscroll-behavior: contain;
    padding: 18px 24px 84px;
    scrollbar-width: thin;
    scrollbar-color: rgba(148, 163, 184, 0.32) transparent;
  }
  .portal-page.is-embed.has-result .result-side-rail {
    position: static;
    top: auto;
    height: 100%;
    max-height: 100%;
    min-height: 0;
    overflow-y: auto;
    overflow-x: hidden;
    overscroll-behavior: contain;
    padding: 0 4px 84px 0;
    scrollbar-width: thin;
    scrollbar-color: rgba(148, 163, 184, 0.32) transparent;
  }
  .portal-page.is-embed.has-result .result-main-card:hover,
  .portal-page.is-embed.has-result .result-side-rail:hover {
    scrollbar-color: rgba(148, 163, 184, 0.58) transparent;
  }
  .portal-page.is-embed.has-result .result-main-card::-webkit-scrollbar,
  .portal-page.is-embed.has-result .result-side-rail::-webkit-scrollbar {
    width: 6px;
    height: 6px;
  }
  .portal-page.is-embed.has-result .result-main-card::-webkit-scrollbar-track,
  .portal-page.is-embed.has-result .result-side-rail::-webkit-scrollbar-track {
    background: transparent;
  }
  .portal-page.is-embed.has-result .result-main-card::-webkit-scrollbar-thumb,
  .portal-page.is-embed.has-result .result-side-rail::-webkit-scrollbar-thumb {
    background: rgba(148, 163, 184, 0.24);
    border-radius: 999px;
  }
  .portal-page.is-embed.has-result .result-main-card:hover::-webkit-scrollbar-thumb,
  .portal-page.is-embed.has-result .result-side-rail:hover::-webkit-scrollbar-thumb {
    background: rgba(148, 163, 184, 0.52);
  }
  .portal-page.is-embed.has-result .result-main-card::-webkit-scrollbar-thumb:hover,
  .portal-page.is-embed.has-result .result-side-rail::-webkit-scrollbar-thumb:hover {
    background: rgba(100, 116, 139, 0.78);
  }
  .portal-page.is-embed.has-result .prose :deep(h2),
  .portal-page.is-embed.has-result .prose :deep(h3) {
    scroll-margin-top: 16px;
  }
}
.side-card {
  padding: 15px 16px;
  border-radius: 14px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  box-shadow: 0 4px 16px rgba(15, 23, 42, 0.04);
}
.side-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
  padding-bottom: 8px;
  border-bottom: 1px solid #f1f5f9;
}
.side-card-title {
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
}
.side-card-hint {
  font-size: 11.5px;
  color: #94a3b8;
}
.side-count-badge {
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
.side-source-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.side-source-item {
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
.side-source-item:hover,
.side-source-item.is-linked-hover {
  border-color: #3b82f6;
  background: #eff6ff;
  transform: translateY(-1px);
  box-shadow: 0 4px 14px -4px rgba(37, 99, 235, 0.24);
}
.side-source-item.is-linked-hover .side-source-idx {
  background: #2563eb;
  color: #ffffff;
}
.side-source-idx {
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
.side-source-body {
  flex: 1;
  min-width: 0;
}
.side-source-top {
  display: flex;
  align-items: center;
  gap: 6px;
}
.side-source-label {
  font-size: 12.5px;
  font-weight: 600;
  color: #1e293b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}
.side-source-kind {
  font-size: 10.5px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 4px;
  flex-shrink: 0;
}
.side-source-kind.kind-raw {
  background: #ecfdf5;
  color: #047857;
}
.side-source-kind.kind-wiki {
  background: #eff6ff;
  color: #1d4ed8;
}
.side-source-sub {
  margin-top: 3px;
  font-size: 11.5px;
  color: #64748b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.side-source-arrow {
  color: #94a3b8;
  font-size: 16px;
  line-height: 1;
  flex-shrink: 0;
  margin-top: 2px;
}
.side-source-item:hover .side-source-arrow {
  color: #2563eb;
}
.side-source-more-btn {
  width: 100%;
  margin-top: 4px;
  padding: 6px 10px;
  border: 1px dashed #cbd5e1;
  border-radius: 8px;
  background: #f8fafc;
  color: #475569;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.14s ease;
}
.side-source-more-btn:hover {
  border-color: #93c5fd;
  background: #eff6ff;
  color: #1d4ed8;
}

.side-toc-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.side-toc-item {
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
.side-toc-item.is-sub {
  padding-left: 20px;
  font-size: 12px;
  color: #64748b;
}
.side-toc-item:hover {
  background: #eff6ff;
  color: #1d4ed8;
}
.toc-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #93c5fd;
  flex-shrink: 0;
}
.side-toc-item.is-sub .toc-dot {
  width: 4px;
  height: 4px;
  background: #cbd5e1;
}
.toc-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.side-followup-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.side-followup-btn {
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
.side-followup-btn:hover {
  border-color: #bfdbfe;
  background: #eff6ff;
  color: #1d4ed8;
}
.side-followup-arrow {
  color: #94a3b8;
  flex-shrink: 0;
}
.side-followup-btn:hover .side-followup-arrow {
  color: #2563eb;
}

@media (max-width: 1040px) {
  .result-layout {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
  }
  .result-side-rail {
    position: static;
    max-height: none;
    overflow: visible;
  }
  .side-toc-card {
    display: none;
  }
  .result-area {
    padding: 20px 20px;
  }
}

.sources-row {
  margin-top: 22px;
  padding-top: 14px;
  border-top: 1px solid #f1f5f9;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.sources-label {
  font-size: 12px;
  font-weight: 500;
  color: #64748b;
}
.source-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 12px 4px 6px;
  border-radius: 999px;
  border: 1px solid #dbeafe;
  background: #f8fbff;
  font-size: 12px;
  color: #1e3a8a;
  cursor: pointer;
  transition: all 0.15s;
}
.source-pill:hover {
  border-color: #2563eb;
  color: #1d4ed8;
  background: #eff6ff;
  transform: translateY(-1px);
}
.source-idx {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #dbeafe;
  font-size: 11px;
  font-weight: 700;
  color: #1d4ed8;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.quiet-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 12px;
  font-size: 12px;
  color: #9ca3af;
}
.quiet-btn {
  padding: 4px 10px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: #6b7280;
  font-size: 12px;
  cursor: pointer;
}
.quiet-btn:hover {
  background: #f3f4f6;
  color: #111827;
}

.followups {
  margin-top: 22px;
  padding-top: 14px;
  border-top: 1px dashed #eaecf0;
}
.followups-label {
  font-size: 12px;
  color: #9ca3af;
  margin-bottom: 6px;
}
.followup-link {
  width: 100%;
  text-align: left;
  padding: 7px 10px;
  margin: 0 -10px;
  border: none;
  border-radius: 8px;
  background: transparent;
  font-size: 14px;
  color: #4b5563;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.followup-link:hover {
  background: #f6f7f9;
  color: #111827;
}

.drawer-head-wrap {
  flex: 1;
  min-width: 0;
  padding-right: 12px;
}
.drawer-head-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.drawer-head-title {
  font-size: 16px;
  font-weight: 600;
  color: #111827;
  line-height: 1.4;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.drawer-width-btn {
  flex-shrink: 0;
  border: 1px solid #d8dde6;
  background: #ffffff;
  border-radius: 6px;
  padding: 3px 9px;
  font-size: 12px;
  font-weight: 500;
  color: #374151;
  cursor: pointer;
  transition: all 0.14s ease;
}
.drawer-width-btn:hover {
  border-color: #2563eb;
  color: #2563eb;
  background: #eff6ff;
}
.drawer-nav-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 10px;
  margin-top: 8px;
  border-radius: 8px;
  background: #f6f8fa;
  border: 1px solid #eaecf0;
  font-size: 12.5px;
}
.drawer-back-btn {
  flex-shrink: 0;
  border: none;
  background: #ffffff;
  border: 1px solid #d8dde6;
  border-radius: 6px;
  padding: 3px 9px;
  font-size: 12px;
  font-weight: 500;
  color: #374151;
  cursor: pointer;
  transition: all 0.14s;
}
.drawer-back-btn:hover {
  border-color: #2563eb;
  color: #2563eb;
  background: #eff6ff;
}
.drawer-nav-sep {
  color: #d1d5db;
  flex-shrink: 0;
}
.drawer-breadcrumbs {
  display: flex;
  align-items: center;
  gap: 5px;
  overflow-x: auto;
  white-space: nowrap;
  min-width: 0;
}
.crumb-arrow {
  color: #9ca3af;
  font-size: 11px;
}
.crumb-btn {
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
.crumb-btn:hover {
  text-decoration: underline;
}
.crumb-current {
  font-size: 12px;
  font-weight: 600;
  color: #111827;
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.drawer-sub {
  font-size: 12px;
  color: #6b7280;
  margin-bottom: 12px;
}
.drawer-table-wrap {
  overflow-x: auto;
  border: 1px solid #eaecf0;
  border-radius: 8px;
  padding: 10px;
  background: #fafbfc;
}
.drawer-source-box {
  padding: 10px 12px;
  border-radius: 8px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
}
.drawer-src-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  padding: 3px 0;
}
.drawer-actions {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid #eaecf0;
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

/* 👍/👎 Feedback Bar & Inline Correction Micro-Card */
.quiet-feedback-group {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.feedback-prompt {
  font-size: 12px;
  color: #475569;
  font-weight: 500;
}
.fb-btn {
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
.fb-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.fb-btn.fb-up:hover {
  border-color: #10b981;
  color: #047857;
  background: #ecfdf5;
}
.fb-btn.fb-down:hover,
.fb-btn.fb-down.is-open {
  border-color: #f59e0b;
  color: #b45309;
  background: #fffbeb;
}
.fb-done-pill {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 500;
}
.fb-done-pill.is-up {
  background: #ecfdf5;
  color: #047857;
  border: 1px solid #a7f3d0;
}
.fb-done-pill.is-down {
  background: #fffbeb;
  color: #b45309;
  border: 1px solid #fde68a;
}
.quiet-disclaimer {
  font-size: 12px;
  color: #94a3b8;
}
.feedback-drawer-card {
  margin-top: 10px;
  padding: 12px 14px;
  border-radius: 10px;
  background: #fffbeb;
  border: 1px solid #fde68a;
}
.fb-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.fb-card-title {
  font-size: 12.5px;
  font-weight: 600;
  color: #92400e;
}
.fb-card-close {
  border: none;
  background: transparent;
  font-size: 16px;
  color: #b45309;
  cursor: pointer;
  padding: 0 4px;
  line-height: 1;
}
.fb-reason-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}
.fb-reason-chip {
  border: 1px solid #fcd34d;
  background: #ffffff;
  color: #78350f;
  font-size: 12px;
  padding: 4px 10px;
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.15s ease;
}
.fb-reason-chip:hover {
  background: #fef3c7;
}
.fb-reason-chip.active {
  background: #d97706;
  border-color: #d97706;
  color: #ffffff;
  font-weight: 500;
}
.fb-comment-row {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.fb-comment-input {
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
.fb-comment-input:focus {
  border-color: #d97706;
  box-shadow: 0 0 0 2px rgba(217, 119, 6, 0.14);
}
.fb-submit-btn {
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
.fb-submit-btn:hover:not(:disabled) {
  background: #b45309;
}
.fb-submit-btn:disabled {
  opacity: 0.65;
  cursor: not-allowed;
}
</style>
