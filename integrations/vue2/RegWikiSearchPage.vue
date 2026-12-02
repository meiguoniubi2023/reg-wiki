<template>
  <div class="rw-embed-shell">
    <!-- Lightweight Native Toast -->
    <transition name="rw-fade">
      <div v-if="toastMsg" class="rw-toast" :class="'rw-toast-' + toastType">
        {{ toastMsg }}
      </div>
    </transition>

    <div class="rw-portal-page" :class="{ 'rw-has-result': hasResult, 'rw-is-bilingual': isBilingualResult }">
      <!-- Hero Heading (Collapses cleanly once search starts) -->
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

      <!-- Single Persistent Search Bar -->
      <div class="rw-search-shell">
        <div class="rw-search-bar" :class="{ 'rw-focused': inputFocused }">
          <svg class="rw-search-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <circle cx="11" cy="11" r="7" />
            <line x1="20" y1="20" x2="16.65" y2="16.65" />
          </svg>
          <input
            ref="inputRef"
            v-model="question"
            class="rw-search-input"
            type="text"
            placeholder="输入业务问题、法规简称或条款号，例如：PPWR 第12条对应哪些合规义务？"
            @focus="inputFocused = true"
            @blur="inputFocused = false"
            @keydown.enter="handleSearch()"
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

        <!-- Compact Quick Chips shown only in result mode -->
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

      <!-- Landing 4-Color Scenario Guide Cards + Trust Strip -->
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
          <span class="rw-trust-item"><span class="rw-trust-dot rw-dot-blue" />仅依据企业内部法规库作答，杜绝外部臆测</span>
          <span class="rw-trust-item"><span class="rw-trust-dot rw-dot-green" />每条结论绑定可点击来源，一键穿透原文</span>
          <span class="rw-trust-item"><span class="rw-trust-dot rw-dot-indigo" />支持合规台账与官方法条精准定位</span>
        </div>
      </section>

      <!-- Loading Skeleton (Before retrieval meta arrives) -->
      <section v-if="loading && !result" class="rw-result-area">
        <div class="rw-meta-line">
          <span class="rw-status-dot rw-loading-dot" />
          <span>{{ statusText }}</span>
        </div>
        <div class="rw-skeleton">
          <div class="rw-sk-line rw-sk-w60" />
          <div class="rw-sk-line rw-sk-w100" />
          <div class="rw-sk-line rw-sk-w90" />
          <div class="rw-sk-line rw-sk-w75" />
        </div>
      </section>

      <!-- Error Notice -->
      <section v-else-if="errorMsg && !result" class="rw-result-area">
        <div class="rw-alert-error">
          <span>{{ errorMsg }}</span>
          <button type="button" class="rw-alert-close" @click="errorMsg = ''">×</button>
        </div>
      </section>

      <!-- In-Place Dual-Column Workspace (Left: Main Answer & Wide Tables | Right: Sticky Sources, TOC & Follow-ups) -->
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
                :style="streaming ? null : { background: totalEvidenceCount > 0 ? '#10b981' : '#9ca3af' }"
              />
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

          <!-- Mode A: Bilingual Side-by-Side / Stacked Comparison -->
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
              />
              <div v-else-if="streaming" class="rw-skeleton" style="margin: 12px 0;">
                <div class="rw-sk-line rw-sk-w80" />
                <div class="rw-sk-line rw-sk-w100" />
                <div class="rw-sk-line rw-sk-w70" />
              </div>
            </div>

            <div class="rw-bilingual-pane rw-pane-en">
              <div class="rw-pane-head">
                <div class="rw-pane-head-left">
                  <span class="rw-pane-lang-tag rw-tag-en">EN</span>
                  <span class="rw-pane-lang-title">English Answer</span>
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
              />
              <div v-else-if="streaming" class="rw-pane-en-waiting">
                <div class="rw-pane-en-wait-note">
                  {{ (result.phase === 'streaming_bilingual' || result.phase === 'translating_en') ? '首段中文已就绪，正在 1:1 镜像流式译为英文...' : '中文首段生成中，首段就绪后立即同步镜像英译...' }}
                </div>
                <div class="rw-skeleton" style="margin: 10px 0;">
                  <div class="rw-sk-line rw-sk-w80" />
                  <div class="rw-sk-line rw-sk-w100" />
                  <div class="rw-sk-line rw-sk-w70" />
                </div>
              </div>
            </div>
          </div>

          <!-- Mode B: Standard Single-Language Answer -->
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
            />
            <div v-else-if="streaming" class="rw-skeleton" style="margin: 12px 0;">
              <div class="rw-sk-line rw-sk-w80" />
              <div class="rw-sk-line rw-sk-w100" />
              <div class="rw-sk-line rw-sk-w70" />
            </div>
          </template>

          <!-- Footer Actions -->
          <div v-if="!streaming" class="rw-quiet-actions">
            <span>严格基于企业内部法规库生成，重大决策请复核法务意见</span>
            <div style="display: flex; gap: 4px;">
              <button type="button" class="rw-quiet-btn" @click="copyAnswer">
                {{ isBilingualResult ? '复制双语全文' : '复制结论' }}
              </button>
              <button type="button" class="rw-quiet-btn" @click="resetToHome">清空结果</button>
            </div>
          </div>
        </section>

        <!-- Sticky Right Rail: Sources, TOC Outline & Follow-ups -->
        <aside v-if="hasSideContent" class="rw-result-side-rail">
          <!-- Card 1: Citations & Provenance Sources -->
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

          <!-- Card 2: Answer Headings Outline (TOC) -->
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
                <span class="rw-toc-dot" />
                <span class="rw-toc-text">{{ h.text }}</span>
              </button>
            </div>
          </div>

          <!-- Card 3: Related Follow-up Questions -->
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

    <!-- Pure Native Right Slide-Over Provenance Drawer (Zero UI Library Dependency) -->
    <transition name="rw-fade">
      <div v-if="drawerVisible" class="rw-drawer-backdrop" @click.self="closeDrawer">
        <div class="rw-drawer-panel" role="dialog" aria-modal="true">
          <div class="rw-drawer-header">
            <div class="rw-drawer-head-wrap">
              <div class="rw-drawer-head-top">
                <div class="rw-drawer-head-title">{{ drawerTitle }}</div>
                <button type="button" class="rw-drawer-close" title="关闭 (ESC)" @click="closeDrawer">×</button>
              </div>
              <!-- Pinned Back + Breadcrumb Bar -->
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
              <div class="rw-sk-line rw-sk-w60" />
              <div class="rw-sk-line rw-sk-w100" />
              <div class="rw-sk-line rw-sk-w90" />
              <div class="rw-sk-line rw-sk-w80" />
            </div>

            <div v-else-if="activePill">
              <div class="rw-drawer-sub">{{ activePill.sub }}</div>

              <!-- Raw Table / Passage Evidence -->
              <template v-if="activePill.kind === 'raw'">
                <div
                  class="rw-markdown-body rw-drawer-table-wrap"
                  v-html="renderMarkdown(activePill.tableMarkdown || '')"
                />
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

              <!-- Wiki Page Content -->
              <template v-else-if="activePill.kind === 'wiki'">
                <div
                  v-if="activePill.resolvedSources && activePill.resolvedSources.length"
                  class="rw-drawer-source-box"
                >
                  <div style="font-size: 12px; font-weight: 600; color: #1d4ed8; margin-bottom: 6px;">
                    支撑原始文件
                  </div>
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
                      style="color: #2563eb; text-decoration: none; font-weight: 500;"
                    >下载原件 ↗</a>
                  </div>
                </div>
                <div
                  class="rw-markdown-body"
                  style="margin-top: 14px;"
                  v-html="renderMarkdown(drawerWikiBody)"
                  @click="handleDrawerProseClick"
                />
              </template>
            </div>
          </div>
        </div>
      </div>
    </transition>
  </div>
</template>

<script>
// ============================================================================
// 【接入配置】复制本单文件到 Vue 2 业务系统后，请按部署环境修改此处接口地址：
// - 若业务系统为 https://，推荐由业务系统 Nginx 透传代理（如 '/regwiki-api' -> http://192.168.0.108:8000）
//   以避免浏览器拦截 HTTPS 页面直连 HTTP 接口（Mixed Content）
// - 若业务系统为 http://，可直接填写 RegWiki 内网地址，如 'http://192.168.0.108:8000'
// - 也支持父组件传参覆盖：<RegWikiSearchPage api-base="https://your-gateway/regwiki-api" />
// ============================================================================
const DEFAULT_API_BASE = 'https://your-biz-domain/regwiki-api'

const CATEGORY_LABELS = {
  summaries: '资料摘要',
  entities: '法规与主体',
  concepts: '合规概念',
  comparisons: '条款对比',
  syntheses: '实操指南',
}

const STATUS_LABELS = {
  active: '现行有效',
  upcoming: '即将生效',
  revised: '已修订',
  repealed: '已废止',
  draft: '征求意见',
}

function escapeHtml(str) {
  return String(str == null ? '' : str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function isSafeUrl(url) {
  const s = String(url || '').trim().toLowerCase()
  return s.indexOf('http://') === 0 || s.indexOf('https://') === 0 || s.indexOf('mailto:') === 0
}

function trimTrailingUrlPunct(url) {
  let u = url
  while (u.length > 0) {
    const ch = u.charAt(u.length - 1)
    if (ch === '.' || ch === ',' || ch === ';' || ch === ':' || ch === '!' || ch === '?' || ch === '\'' || ch === '"') {
      u = u.slice(0, -1)
    } else if (ch === ')') {
      const opens = (u.match(/\(/g) || []).length
      const closes = (u.match(/\)/g) || []).length
      if (closes > opens) u = u.slice(0, -1)
      else break
    } else if (ch === ']') {
      const opens = (u.match(/\[/g) || []).length
      const closes = (u.match(/\]/g) || []).length
      if (closes > opens) u = u.slice(0, -1)
      else break
    } else {
      break
    }
  }
  return u
}

function normalizeWikiTitleKey(text) {
  return String(text || '')
    .trim()
    .toLowerCase()
    .replace(/（/g, '(')
    .replace(/）/g, ')')
    .replace(/【/g, '[')
    .replace(/】/g, ']')
    .replace(/\s+/g, '')
}

function unescapeBasicEntities(str) {
  return String(str || '')
    .replace(/&amp;/g, '&')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
}

/**
 * 零依赖安全 Markdown 渲染器（含 XSS 净化、[[Wikilink]] 蓝字胶囊与可选右侧序号徽章、CJK 安全裸链接、GFM 表格）
 */
function renderSafeMarkdown(src, citationIndexMap, citeDisplayMode) {
  if (!src) return ''
  const text = String(src).replace(/\r\n/g, '\n')
  const codeBlocks = []
  const displayMode = citeDisplayMode === 'ref' ? 'ref' : 'full'

  function lookupCiteIdx(escapedTarget, escapedLabel) {
    if (!citationIndexMap) return null
    const rawTarget = unescapeBasicEntities(escapedTarget)
    const rawLabel = unescapeBasicEntities(escapedLabel)
    const mainKey = normalizeWikiTitleKey(rawTarget)
    const keys = [mainKey]
    const stem = mainKey.replace(/\([^)]*\)/g, '')
    if (stem.length >= 4) keys.push(stem)
    if (rawLabel && rawLabel !== rawTarget) {
      const lKey = normalizeWikiTitleKey(rawLabel)
      if (lKey) keys.push(lKey)
    }
    for (let k = 0; k < keys.length; k++) {
      const val = citationIndexMap[keys[k]]
      if (typeof val === 'number' && val > 0) return val
    }
    return null
  }

  // 1) 提取 fenced 代码块，防止内部被误解析
  const withoutFences = text.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, function (_m, lang, code) {
    const idx = codeBlocks.length
    const safeCode = escapeHtml(code.replace(/\n$/, ''))
    const cls = lang ? ' class="rw-lang-' + escapeHtml(lang) + '"' : ''
    codeBlocks.push('<pre class="rw-pre"><code' + cls + '>' + safeCode + '</code></pre>')
    return '\u0000CODEBLOCK_' + idx + '\u0000'
  })

  function renderInline(raw) {
    const placeholders = []
    function stash(html) {
      const id = placeholders.length
      placeholders.push(html)
      return '\u0001INL_' + id + '\u0001'
    }

    // 先保留安全 <br/> 换行标签（常用于 Excel 单元格内多行展示）
    let s = String(raw).replace(/<br\s*\/?>/gi, function () {
      return stash('<br/>')
    })

    // 保护行内代码 `...`
    s = s.replace(/`([^`\n]+)`/g, function (_m, code) {
      return stash('<code class="rw-inline-code">' + escapeHtml(code) + '</code>')
    })

    // 全部 HTML 转义（彻底阻断 XSS）
    s = escapeHtml(s)

    // [[RealTitle|Label]] 或 [[Title]] 转为可点击蓝字引用胶囊（英文栏 ref 模式统一显示 Ref.N 纯英文编号）
    s = s.replace(/\[\[([^\[\]|]+?)(?:\|([^\[\]]+?))?\]\]/g, function (_m, target, label) {
      const t = target.trim()
      const display = (label || target).trim()
      const citeIdx = lookupCiteIdx(t, display)
      if (displayMode === 'ref') {
        if (citeIdx !== null) {
          return stash(
            '<a href="javascript:void(0)" class="rw-wikilink-chip rw-has-cite-idx rw-is-ref-chip" data-wikilink="' +
              t +
              '" data-cite-idx="' +
              citeIdx +
              '" title="' +
              t +
              '"><span class="rw-wikilink-idx">' +
              citeIdx +
              '</span>Ref.' +
              citeIdx +
              '</a>'
          )
        }
        return stash(
          '<a href="javascript:void(0)" class="rw-wikilink-chip rw-is-ref-chip" data-wikilink="' +
            t +
            '" title="' +
            t +
            '">Ref</a>'
        )
      }
      if (citeIdx !== null) {
        return stash(
          '<a href="javascript:void(0)" class="rw-wikilink-chip rw-has-cite-idx" data-wikilink="' +
            t +
            '" data-cite-idx="' +
            citeIdx +
            '"><span class="rw-wikilink-idx">' +
            citeIdx +
            '</span>' +
            display +
            '</a>'
        )
      }
      return stash(
        '<a href="javascript:void(0)" class="rw-wikilink-chip" data-wikilink="' +
          t +
          '">' +
          display +
          '</a>'
      )
    })

    // 标准 Markdown 链接 [text](url)
    s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, function (_m, label, url) {
      const unescapedUrl = url.replace(/&amp;/g, '&')
      if (!isSafeUrl(unescapedUrl)) return label
      return stash(
        '<a href="' +
          escapeHtml(unescapedUrl) +
          '" target="_blank" rel="noopener noreferrer" class="rw-ext-link">' +
          label +
          '</a>'
      )
    })

    // CJK 安全裸链接（仅匹配 ASCII URL 字符，绝不吞掉紧邻中文括号/句号）
    s = s.replace(/https?:\/\/[A-Za-z0-9\-._~:/?#[\]@!$&'()*+,;=%]+/g, function (match) {
      const clean = trimTrailingUrlPunct(match)
      const tail = match.slice(clean.length)
      const unescaped = clean.replace(/&amp;/g, '&')
      if (!isSafeUrl(unescaped)) return match
      return (
        stash(
          '<a href="' +
            escapeHtml(unescaped) +
            '" target="_blank" rel="noopener noreferrer" class="rw-ext-link">' +
            clean +
            '</a>'
        ) + tail
      )
    })

    // 粗体与斜体
    s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
    s = s.replace(/\*([^*\n]+)\*/g, '<em>$1</em>')

    // 还原占位符
    s = s.replace(/\u0001INL_(\d+)\u0001/g, function (_m, idx) {
      return placeholders[Number(idx)] || ''
    })
    return s
  }

  function splitTableRow(line) {
    let l = line.trim()
    if (l.charAt(0) === '|') l = l.slice(1)
    if (l.charAt(l.length - 1) === '|') l = l.slice(0, -1)
    return l.split('|').map(function (c) {
      return c.trim()
    })
  }

  function isTableSep(line) {
    const trimmed = line.trim()
    if (trimmed.indexOf('|') < 0) return false
    const cells = splitTableRow(trimmed)
    return (
      cells.length > 0 &&
      cells.every(function (c) {
        return /^:?-{3,}:?$/.test(c)
      })
    )
  }

  const lines = withoutFences.split('\n')
  const out = []
  let i = 0

  while (i < lines.length) {
    const line = lines[i]
    const trimmed = line.trim()

    if (!trimmed) {
      i++
      continue
    }

    // 代码块占位符
    const cbMatch = trimmed.match(/^\u0000CODEBLOCK_(\d+)\u0000$/)
    if (cbMatch) {
      out.push(codeBlocks[Number(cbMatch[1])] || '')
      i++
      continue
    }

    // 水平分割线
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      out.push('<hr class="rw-hr" />')
      i++
      continue
    }

    // 标题 #..####
    const hMatch = trimmed.match(/^(#{1,4})\s+(.+)$/)
    if (hMatch) {
      const level = hMatch[1].length
      out.push('<h' + level + '>' + renderInline(hMatch[2]) + '</h' + level + '>')
      i++
      continue
    }

    // GFM 表格
    if (trimmed.indexOf('|') >= 0 && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const headers = splitTableRow(trimmed)
      i += 2
      const rows = []
      while (i < lines.length && lines[i].trim().indexOf('|') >= 0) {
        rows.push(splitTableRow(lines[i]))
        i++
      }
      let tbl = '<div class="rw-table-scroll"><table><thead><tr>'
      for (let h = 0; h < headers.length; h++) {
        tbl += '<th>' + renderInline(headers[h]) + '</th>'
      }
      tbl += '</tr></thead><tbody>'
      for (let r = 0; r < rows.length; r++) {
        tbl += '<tr>'
        for (let c = 0; c < headers.length; c++) {
          tbl += '<td>' + renderInline(rows[r][c] || '') + '</td>'
        }
        tbl += '</tr>'
      }
      tbl += '</tbody></table></div>'
      out.push(tbl)
      continue
    }

    // 引用块 >
    if (trimmed.indexOf('>') === 0) {
      const bqLines = []
      while (i < lines.length && lines[i].trim().indexOf('>') === 0) {
        bqLines.push(lines[i].trim().replace(/^>\s?/, ''))
        i++
      }
      out.push('<blockquote>' + bqLines.map(renderInline).join('<br/>') + '</blockquote>')
      continue
    }

    // 无序列表 - / * / •
    if (/^[-*•]\s+/.test(trimmed)) {
      const items = []
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
        items.push('<li>' + renderInline(lines[i].replace(/^\s*[-*•]\s+/, '')) + '</li>')
        i++
      }
      out.push('<ul>' + items.join('') + '</ul>')
      continue
    }

    // 有序列表 1.
    if (/^\d+\.\s+/.test(trimmed)) {
      const items = []
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push('<li>' + renderInline(lines[i].replace(/^\s*\d+\.\s+/, '')) + '</li>')
        i++
      }
      out.push('<ol>' + items.join('') + '</ol>')
      continue
    }

    // 普通段落
    const pLines = []
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{1,4}\s+|[-*•]\s+|\d+\.\s+|>\s?|\u0000CODEBLOCK_)/.test(lines[i].trim()) &&
      !(lines[i].trim().indexOf('|') >= 0 && i + 1 < lines.length && isTableSep(lines[i + 1]))
    ) {
      pLines.push(renderInline(lines[i].trim()))
      i++
    }
    if (pLines.length) {
      out.push('<p>' + pLines.join('<br/>') + '</p>')
    }
  }

  return out.join('\n')
}

export default {
  name: 'RegWikiSearchPage',
  props: {
    // 支持父组件动态覆盖后端地址；不传时使用顶部 DEFAULT_API_BASE
    apiBase: {
      type: String,
      default: DEFAULT_API_BASE,
    },
    // 可选：透传当前登录人姓名/工号/部门给使用审计日志（不传时仅记录客户端 IP，100% 兼容旧接入）
    userLabel: {
      type: String,
      default: '',
    },
  },
  data() {
    const scenarioCards = [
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
    return {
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
      quickChips: scenarioCards.map(function (c) {
        return c.query
      }),
    }
  },
  computed: {
    normalizedApiBase() {
      return String(this.apiBase || '').replace(/\/+$/, '')
    },
    hasResult() {
      return Boolean(this.loading || this.result || this.errorMsg)
    },
    isBilingualResult() {
      return Boolean(this.result ? this.result.bilingual : this.bilingualMode)
    },
    activePill() {
      return this.drawerStack.length > 0 ? this.drawerStack[this.drawerStack.length - 1] : null
    },
    drawerTitle() {
      return this.activePill ? this.activePill.label : '引用来源'
    },
    sourcePills() {
      if (!this.result) return []
      const pills = []
      const rawHits = (this.result.raw_drilldown && this.result.raw_drilldown.hits) || []
      for (let i = 0; i < rawHits.length; i++) {
        const h = rawHits[i]
        const secName = String(h.section || '').replace(/^Sheet:\s*/, '')
        if (h.kind === 'passage' || (!h.header && h.content)) {
          const truncNote = h.truncated ? '（原文较长，已展示核心前段）' : ''
          pills.push({
            key: 'raw-psg-' + i + '-' + h.section,
            kind: 'raw',
            label: '原文 · ' + secName,
            sub: '官方法规原文段落 · ' + h.original_filename + ' · ' + secName + truncNote,
            rawPath: h.raw_path,
            externalPath: h.external_path,
            tableMarkdown: h.content || '',
          })
        } else {
          const sep = String(h.header || '').replace(/[^|]+/g, ' :--- ')
          const rowLabel = h.truncated
            ? '前 ' + h.row_count + '/' + h.total_matched + ' 行'
            : h.row_count + ' 行'
          const truncNote = h.truncated
            ? '（共命中 ' + h.total_matched + ' 行，当前展示最相关的前 ' + h.row_count + ' 行）'
            : ''
          pills.push({
            key: 'raw-' + i + '-' + h.section,
            kind: 'raw',
            label: secName + ' · ' + rowLabel,
            sub: '原始台账精准定位 · ' + h.original_filename + ' · ' + secName + truncNote,
            rawPath: h.raw_path,
            externalPath: h.external_path,
            tableMarkdown: h.header + '\n' + sep + '\n' + (h.rows || []).join('\n'),
          })
        }
      }

      const cited = this.result.cited_pages || []
      const retrieved = this.result.retrieved_pages || []
      const wikiPages = cited.length > 0 ? cited : retrieved.slice(0, 4)
      for (let j = 0; j < wikiPages.length; j++) {
        const p = wikiPages[j]
        pills.push({
          key: 'wiki-' + p.path,
          kind: 'wiki',
          label: p.title,
          sub:
            '法规百科 · ' +
            (CATEGORY_LABELS[p.category] || p.category) +
            ' · ' +
            (STATUS_LABELS[p.status] || p.status),
          wikiPath: p.path,
          wikiTitle: p.title,
          wikiAliases: Array.isArray(p.aliases) ? p.aliases : [],
          resolvedSources: p.resolved_sources || [],
        })
      }
      return pills
    },
    totalEvidenceCount() {
      return this.sourcePills.length
    },
    citationIndexMap() {
      const map = {}
      const list = this.sourcePills || []
      for (let i = 0; i < list.length; i++) {
        const pill = list[i]
        if (!pill || pill.kind !== 'wiki' || !pill.wikiTitle) continue
        const num = i + 1
        const mainKey = normalizeWikiTitleKey(pill.wikiTitle)
        if (mainKey && !map[mainKey]) map[mainKey] = num
        const stem = mainKey.replace(/\([^)]*\)/g, '')
        if (stem.length >= 4 && !map[stem]) map[stem] = num
        const aliases = pill.wikiAliases || []
        for (let j = 0; j < aliases.length; j++) {
          const aKey = normalizeWikiTitleKey(aliases[j])
          if (aKey && !map[aKey]) map[aKey] = num
        }
      }
      return map
    },
    metaSummaryText() {
      if (!this.result) return ''
      const hits = (this.result.raw_drilldown && this.result.raw_drilldown.hits) || []
      let rawRows = 0
      for (let i = 0; i < hits.length; i++) {
        rawRows += hits[i].row_count || 0
      }
      const wikiCount = (this.result.retrieved_pages || []).length
      if (rawRows === 0 && wikiCount === 0) {
        return '内部法规库暂未收录相关依据'
      }
      const parts = ['基于企业内部法规库']
      const clauses =
        (this.result.raw_drilldown &&
          this.result.raw_drilldown.anchors &&
          this.result.raw_drilldown.anchors.clauses) ||
        []
      if (clauses.length) {
        parts.push(
          '已定位 ' +
            clauses
              .map(function (c) {
                return '第' + c + '条 / Art.' + c
              })
              .join('、')
        )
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
    followups() {
      if (!this.result) return []
      const self = this
      return this.quickChips
        .filter(function (c) {
          return c !== self.activeQuery
        })
        .slice(0, 2)
    },
    answerHeadings() {
      const md = this.result && this.result.answer ? String(this.result.answer) : ''
      if (!md) return []
      const items = []
      let inCode = false
      const lines = md.replace(/\r\n/g, '\n').split('\n')
      for (let i = 0; i < lines.length; i++) {
        const line = lines[i].trim()
        if (line.indexOf('```') === 0) {
          inCode = !inCode
          continue
        }
        if (inCode) continue
        const m = /^(#{2,3})\s+(.+)$/.exec(line)
        if (!m) continue
        const clean = m[2]
          .replace(/\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g, function (_all, t, alias) {
            return alias || t
          })
          .replace(/[*_`~]/g, '')
          .replace(/\s+#*$/, '')
          .trim()
        if (clean) {
          items.push({ level: m[1].length, text: clean })
        }
      }
      return items.slice(0, 18)
    },
    hasSideContent() {
      if (!this.result) return false
      return (
        this.sourcePills.length > 0 ||
        this.answerHeadings.length >= 2 ||
        (!this.streaming && this.followups.length > 0)
      )
    },
  },
  watch: {
    hoveredCiteIdx(val) {
      const roots = [this.$refs.proseRef, this.$refs.proseEnRef]
      for (let r = 0; r < roots.length; r++) {
        const root = roots[r]
        if (!root) continue
        const chips = root.querySelectorAll('.rw-wikilink-chip[data-cite-idx]')
        for (let i = 0; i < chips.length; i++) {
          const node = chips[i]
          const idxVal = Number(node.getAttribute('data-cite-idx') || 0)
          if (val !== null && idxVal === val) {
            node.classList.add('rw-is-cite-active')
          } else {
            node.classList.remove('rw-is-cite-active')
          }
        }
      }
    },
  },
  mounted() {
    window.addEventListener('keydown', this.handleKeydown)
  },
  beforeDestroy() {
    window.removeEventListener('keydown', this.handleKeydown)
    this.stopStreaming()
    if (this.toastTimer) clearTimeout(this.toastTimer)
  },
  methods: {
    apiUrl(path) {
      return this.normalizedApiBase + '/api' + path
    },
    rawDownloadUrl(externalPath) {
      return this.apiUrl('/raw-download?path=' + encodeURIComponent(externalPath || ''))
    },
    renderMarkdown(md, citationIndexMap, citeDisplayMode) {
      return renderSafeMarkdown(md, citationIndexMap, citeDisplayMode)
    },
    handleProseMouseOver(e) {
      const target = e && e.target
      const chip = target && target.closest ? target.closest('.rw-wikilink-chip[data-cite-idx]') : null
      if (chip) {
        const num = Number(chip.getAttribute('data-cite-idx') || 0)
        this.hoveredCiteIdx = num > 0 ? num : null
      } else if (this.hoveredCiteIdx !== null) {
        this.hoveredCiteIdx = null
      }
    },
    scrollToHeading(idx) {
      const root = this.$refs.proseRef
      if (!root) return
      const nodes = root.querySelectorAll('h2, h3')
      const el = nodes[idx]
      if (!el || !el.scrollIntoView) return
      el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    },
    showToast(msg, type) {
      this.toastMsg = msg
      this.toastType = type || 'info'
      if (this.toastTimer) clearTimeout(this.toastTimer)
      const self = this
      this.toastTimer = setTimeout(function () {
        self.toastMsg = ''
      }, 2400)
    },
    handleKeydown(e) {
      if (e.key === 'Escape' && this.drawerVisible) {
        this.closeDrawer()
      }
    },
    clearInput() {
      this.question = ''
      if (this.$refs.inputRef) this.$refs.inputRef.focus()
    },
    stopStreaming() {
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
    resetToHome() {
      this.stopStreaming()
      this.question = ''
      this.activeQuery = ''
      this.result = null
      this.errorMsg = ''
      this.hoveredCiteIdx = null
      this.closeDrawer()
    },
    runChip(text) {
      this.question = text
      this.handleSearch(text, this.bilingualMode)
    },
    buildAuditHeaders(extra) {
      const headers = Object.assign({}, extra || {}, {
        'X-RegWiki-Source': 'vue2_embed',
      })
      const u = String(this.userLabel || '').trim()
      if (u) {
        headers['X-RegWiki-User'] = encodeURIComponent(u.slice(0, 64))
      }
      return headers
    },
    async nativeFetchJson(path) {
      const resp = await window.fetch(this.apiUrl(path), {
        method: 'GET',
        mode: 'cors',
        credentials: 'omit',
      })
      if (!resp.ok) {
        let msg = '请求失败 (' + resp.status + ')'
        try {
          const j = await resp.json()
          if (j && j.detail) msg = j.detail
        } catch (_e) {
          // ignore
        }
        throw new Error(msg)
      }
      return resp.json()
    },
    async handleSearch(overrideQuery, overrideBilingual) {
      const q = String(overrideQuery !== undefined ? overrideQuery : this.question).trim()
      if (!q) {
        this.showToast('请输入要查询的法规问题或条款号', 'warning')
        return
      }
      const useBilingual = overrideBilingual !== undefined ? Boolean(overrideBilingual) : this.bilingualMode
      this.bilingualMode = useBilingual

      this.stopStreaming()
      const controller = typeof AbortController !== 'undefined' ? new AbortController() : null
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

      try {
        const resp = await window.fetch(this.apiUrl('/query/stream'), {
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

        if (!resp.ok) {
          let detail = '检索服务调用失败 (' + resp.status + ')'
          try {
            const errJson = await resp.json()
            if (errJson && errJson.detail) detail = errJson.detail
          } catch (_e) {
            // ignore
          }
          throw new Error(detail)
        }

        if (!resp.body || !resp.body.getReader) {
          throw new Error('当前浏览器不支持流式响应，请升级至现代浏览器')
        }

        const reader = resp.body.getReader()
        const decoder = new TextDecoder('utf-8')
        let buffer = ''

        const processBlock = (rawBlock) => {
          const block = rawBlock.trim()
          if (!block) return
          let eventName = 'message'
          const dataLines = []
          const blockLines = block.split('\n')
          for (let i = 0; i < blockLines.length; i++) {
            const line = blockLines[i]
            if (line.indexOf('event:') === 0) {
              eventName = line.slice(6).trim()
            } else if (line.indexOf('data:') === 0) {
              dataLines.push(line.slice(5).trim())
            }
          }
          if (!dataLines.length) return
          let payload = null
          try {
            payload = JSON.parse(dataLines.join('\n'))
          } catch (_e) {
            return
          }

          if (eventName === 'status') {
            if (payload && payload.message) this.statusText = payload.message
          } else if (eventName === 'meta') {
            this.loading = false
            const prevAns = this.result && this.result.answer ? this.result.answer : ''
            const prevAnsEn = this.result && this.result.answer_en ? this.result.answer_en : ''
            const prevCited = this.result && Array.isArray(this.result.cited_pages) ? this.result.cited_pages : []
            this.result = Object.assign({}, payload, {
              bilingual: payload && payload.bilingual !== undefined ? Boolean(payload.bilingual) : useBilingual,
              answer: payload && typeof payload.answer === 'string' ? payload.answer : prevAns,
              answer_en: payload && typeof payload.answer_en === 'string' ? payload.answer_en : prevAnsEn,
              cited_pages: payload && Array.isArray(payload.cited_pages) ? payload.cited_pages : prevCited,
            })
          } else if (eventName === 'delta') {
            if (!this.result) {
              this.result = {
                bilingual: useBilingual,
                answer: '',
                answer_en: '',
                retrieved_pages: [],
                cited_pages: [],
                raw_drilldown: { hits: [] },
              }
            }
            const chunkText = String((payload && payload.text) || '')
            if (payload && payload.lang === 'en') {
              this.result.answer_en = (this.result.answer_en || '') + chunkText
            } else {
              this.result.answer = (this.result.answer || '') + chunkText
            }
          } else if (eventName === 'done') {
            this.result = payload
            this.streaming = false
            this.loading = false
          } else if (eventName === 'error') {
            this.errorMsg = (payload && payload.detail) || '检索服务调用失败，请检查接口连通性'
            this.streaming = false
            this.loading = false
          }
        }

        while (true) {
          const chunk = await reader.read()
          if (chunk.done) break
          buffer += decoder.decode(chunk.value, { stream: true })
          buffer = buffer.replace(/\r\n/g, '\n')
          let sepIdx = buffer.indexOf('\n\n')
          while (sepIdx >= 0) {
            const rawBlock = buffer.slice(0, sepIdx)
            buffer = buffer.slice(sepIdx + 2)
            processBlock(rawBlock)
            sepIdx = buffer.indexOf('\n\n')
          }
        }
        if (buffer.trim()) {
          processBlock(buffer)
        }
      } catch (err) {
        if (!err || err.name !== 'AbortError') {
          this.errorMsg = (err && err.message) || '检索服务调用失败，请检查后端运行状态与跨域配置'
        }
      } finally {
        if (this.activeAbortController === controller) {
          this.activeAbortController = null
        }
        this.loading = false
        this.streaming = false
      }
    },
    async loadPillContent(pill) {
      if (!pill || pill.kind !== 'wiki' || !pill.wikiPath) return
      if (Object.prototype.hasOwnProperty.call(this.wikiBodyCache, pill.wikiPath)) {
        this.drawerWikiBody = this.wikiBodyCache[pill.wikiPath]
        this.drawerLoading = false
        return
      }
      this.drawerLoading = true
      this.drawerWikiBody = ''
      try {
        const data = await this.nativeFetchJson('/file?path=' + encodeURIComponent(pill.wikiPath))
        const body = data.body || data.content || ''
        this.wikiBodyCache[pill.wikiPath] = body
        if (this.activePill && this.activePill.wikiPath === pill.wikiPath) {
          this.drawerWikiBody = body
        }
      } catch (_e) {
        this.drawerWikiBody = '_读取百科正文失败_'
      } finally {
        this.drawerLoading = false
      }
    },
    saveCurrentDrawerScroll() {
      if (this.drawerStack.length === 0) return
      const el = this.$refs.drawerBodyRef
      if (el) {
        this.drawerStack[this.drawerStack.length - 1].scrollTop = el.scrollTop
      }
    },
    setDrawerScroll(top) {
      this.$nextTick(() => {
        const el = this.$refs.drawerBodyRef
        if (el) {
          el.scrollTop = Math.max(0, top || 0)
        }
      })
    },
    closeDrawer() {
      this.drawerVisible = false
      this.drawerStack = []
    },
    async openSourceSheet(pill, push) {
      let targetScrollTop = 0
      if (push && this.drawerStack.length > 0) {
        const current = this.drawerStack[this.drawerStack.length - 1]
        if (current.key === pill.key) return
        this.saveCurrentDrawerScroll()
        const existingIdx = this.drawerStack.findIndex(function (x) {
          return x.key === pill.key
        })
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
      await this.loadPillContent(this.activePill || pill)
      this.setDrawerScroll(targetScrollTop)
    },
    async goBackInDrawer() {
      if (this.drawerStack.length <= 1) return
      this.drawerStack = this.drawerStack.slice(0, -1)
      if (this.activePill) {
        await this.loadPillContent(this.activePill)
        this.setDrawerScroll(this.activePill.scrollTop || 0)
      }
    },
    async jumpDrawerTo(idx) {
      if (idx < 0 || idx >= this.drawerStack.length - 1) return
      this.drawerStack = this.drawerStack.slice(0, idx + 1)
      if (this.activePill) {
        await this.loadPillContent(this.activePill)
        this.setDrawerScroll(this.activePill.scrollTop || 0)
      }
    },
    normalizeTitleKey(s) {
      return String(s || '')
        .trim()
        .toLowerCase()
        .replace(/（/g, '(')
        .replace(/）/g, ')')
        .replace(/\s+/g, '')
    },
    async resolveAndOpenWikilink(e, pushToStack) {
      const target = e.target
      const linkEl = target && target.closest ? target.closest('[data-wikilink]') : null
      if (!linkEl) return
      const title = String(linkEl.getAttribute('data-wikilink') || '').trim()
      if (!title) return

      const tNorm = this.normalizeTitleKey(title)
      const tStem = tNorm.replace(/\([^)]*\)/g, '')

      // 1) 优先匹配当前依据胶囊
      const matched = this.sourcePills.find((p) => {
        return p.kind === 'wiki' && (p.wikiTitle === title || this.normalizeTitleKey(p.wikiTitle) === tNorm)
      })
      if (matched) {
        this.openSourceSheet(matched, pushToStack)
        return
      }

      // 2) 匹配本次召回页面（精确 / 归一化 / 别名 / 主干）
      const retrieved = []
        .concat((this.result && this.result.cited_pages) || [])
        .concat((this.result && this.result.retrieved_pages) || [])
      const fallback = retrieved.find((p) => {
        const pNorm = this.normalizeTitleKey(p.title)
        if (pNorm === tNorm) return true
        const aliases = p.aliases || []
        for (let i = 0; i < aliases.length; i++) {
          if (this.normalizeTitleKey(aliases[i]) === tNorm) return true
        }
        const pStem = pNorm.replace(/\([^)]*\)/g, '')
        return tStem.length >= 4 && pStem === tStem
      })
      if (fallback) {
        this.openSourceSheet(
          {
            key: 'wiki-' + fallback.path,
            kind: 'wiki',
            label: fallback.title,
            sub:
              '法规百科 · ' +
              (CATEGORY_LABELS[fallback.category] || fallback.category) +
              ' · ' +
              (STATUS_LABELS[fallback.status] || fallback.status),
            wikiPath: fallback.path,
            wikiTitle: fallback.title,
            resolvedSources: fallback.resolved_sources || [],
          },
          pushToStack
        )
        return
      }

      // 3) 全库兜底匹配
      try {
        if (!this.allWikiPagesCache) {
          const res = await this.nativeFetchJson('/wiki/pages')
          this.allWikiPagesCache = (res && res.pages) || []
        }
        const globalHit = this.allWikiPagesCache.find((p) => {
          const pNorm = this.normalizeTitleKey(p.title)
          if (pNorm === tNorm) return true
          const aliases = p.aliases || []
          for (let i = 0; i < aliases.length; i++) {
            if (this.normalizeTitleKey(aliases[i]) === tNorm) return true
          }
          const pStem = pNorm.replace(/\([^)]*\)/g, '')
          return tStem.length >= 4 && pStem === tStem
        })
        if (globalHit) {
          this.openSourceSheet(
            {
              key: 'wiki-' + globalHit.path,
              kind: 'wiki',
              label: globalHit.title,
              sub:
                '法规百科 · ' +
                (CATEGORY_LABELS[globalHit.category] || globalHit.category) +
                ' · ' +
                (STATUS_LABELS[globalHit.status] || globalHit.status),
              wikiPath: globalHit.path,
              wikiTitle: globalHit.title,
              resolvedSources: [],
            },
            pushToStack
          )
          return
        }
      } catch (_e) {
        // ignore fallback fetch error
      }

      this.showToast('未在当前法规库找到「' + title + '」', 'warning')
    },
    handleProseClick(e) {
      this.resolveAndOpenWikilink(e, false)
    },
    handleDrawerProseClick(e) {
      this.resolveAndOpenWikilink(e, true)
    },
    async copyText(text, okMsg) {
      if (!text) return
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(text)
          this.showToast(okMsg || '已复制内容', 'success')
          return
        }
      } catch (_e) {
        // fallback below
      }
      try {
        const ta = document.createElement('textarea')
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
    async copyAnswer() {
      if (!this.result || !this.result.answer) return
      if (this.isBilingualResult && this.result.answer_en) {
        const merged =
          '【中文解答】\n' + this.result.answer + '\n\n---\n\n【English Answer】\n' + this.result.answer_en
        await this.copyText(merged, '已复制中英文双语结论')
        return
      }
      await this.copyText(this.result.answer, '已复制回答内容')
    },
  },
}
</script>

<style scoped>
.rw-embed-shell {
  min-height: 100%;
  width: 100%;
  box-sizing: border-box;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif;
  color: #0f172a;
  background:
    radial-gradient(ellipse 75% 44% at 50% -8%, rgba(59, 130, 246, 0.14), rgba(99, 102, 241, 0.05) 54%, transparent 82%),
    linear-gradient(180deg, #f5f9ff 0%, #f8fafc 48%, #ffffff 100%);
}
.rw-embed-shell *,
.rw-embed-shell *::before,
.rw-embed-shell *::after {
  box-sizing: border-box;
}

.rw-toast {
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
.rw-toast-success { background: #059669; }
.rw-toast-warning { background: #d97706; }

.rw-portal-page {
  max-width: 820px;
  width: 100%;
  margin: 0 auto;
  padding: 9vh 24px 72px;
  transition: max-width 0.24s ease, padding-top 0.24s ease;
}
.rw-portal-page.rw-has-result {
  max-width: 1320px;
  padding-top: 18px;
}
.rw-portal-page.rw-has-result.rw-is-bilingual {
  max-width: 1520px;
}

.rw-hero-head {
  text-align: center;
  margin-bottom: 28px;
}
.rw-hero-eyebrow {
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
.rw-eyebrow-star {
  font-size: 12px;
  color: #2563eb;
}
.rw-hero-title {
  font-size: 34px;
  font-weight: 800;
  letter-spacing: -0.025em;
  color: #0f172a;
  margin: 0 0 10px;
  line-height: 1.25;
}
.rw-hero-title-accent {
  background: linear-gradient(135deg, #2563eb 0%, #4f46e5 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.rw-hero-sub {
  font-size: 14.5px;
  color: #64748b;
  margin: 0;
  display: inline-flex;
  align-items: center;
  gap: 10px;
}
.rw-sub-dot {
  color: #93c5fd;
  font-weight: 700;
}

.rw-search-shell {
  position: sticky;
  top: 0;
  z-index: 10;
  background: transparent;
  padding: 8px 0 10px;
}
.rw-portal-page.rw-has-result .rw-search-shell {
  background: rgba(248, 250, 252, 0.92);
  backdrop-filter: blur(10px);
}
.rw-search-bar {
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
.rw-search-bar.rw-focused {
  border-color: #2563eb;
  box-shadow: 0 0 0 4px rgba(37, 99, 235, 0.12), 0 12px 32px -8px rgba(37, 99, 235, 0.22);
}
.rw-search-icon {
  width: 18px;
  height: 18px;
  color: #64748b;
  flex-shrink: 0;
  transition: color 0.16s;
}
.rw-search-bar.rw-focused .rw-search-icon {
  color: #2563eb;
}
.rw-search-input {
  flex: 1;
  border: none;
  outline: none;
  background: transparent;
  font-size: 15px;
  color: #0f172a;
  min-width: 0;
}
.rw-search-input::placeholder {
  color: #94a3b8;
}
.rw-clear-btn {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: none;
  background: transparent;
  color: #94a3b8;
  font-size: 16px;
  cursor: pointer;
}
.rw-clear-btn:hover {
  background: #eff6ff;
  color: #2563eb;
}
.rw-search-btn-group {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.rw-search-btn {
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
.rw-search-btn-bilingual {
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
.rw-search-btn-bilingual:hover,
.rw-search-btn-bilingual.rw-is-active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #1e40af;
  box-shadow: 0 4px 12px -4px rgba(37, 99, 235, 0.28);
  transform: translateY(-1px);
}
.rw-bi-badge {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 999px;
  background: #dbeafe;
  color: #1d4ed8;
}
.rw-search-btn:hover {
  transform: translateY(-1px);
  box-shadow: 0 6px 16px rgba(37, 99, 235, 0.36);
}
.rw-search-btn.rw-stop-btn {
  background: linear-gradient(135deg, #ef4444 0%, #dc2626 100%);
  box-shadow: 0 4px 12px rgba(220, 38, 38, 0.25);
}

/* Scenario Cards */
.rw-landing-scenarios {
  margin-top: 30px;
}
.rw-scenarios-label {
  text-align: center;
  font-size: 12.5px;
  font-weight: 500;
  color: #64748b;
  margin-bottom: 14px;
}
.rw-scenario-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.rw-scenario-card {
  text-align: left;
  padding: 14px 16px;
  border-radius: 14px;
  border: 1px solid #e2e8f0;
  background: rgba(255, 255, 255, 0.92);
  cursor: pointer;
  transition: all 0.18s ease;
  box-shadow: 0 2px 8px rgba(15, 23, 42, 0.03);
}
.rw-scenario-card:hover {
  transform: translateY(-2px);
  border-color: #93c5fd;
  background: #ffffff;
  box-shadow: 0 10px 24px -8px rgba(37, 99, 235, 0.16);
}
.rw-scenario-top {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.rw-scenario-icon {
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
.rw-scenario-tag {
  font-size: 12px;
  font-weight: 600;
}
.rw-scenario-arrow {
  margin-left: auto;
  font-size: 13px;
  color: #94a3b8;
  transition: transform 0.16s, color 0.16s;
}
.rw-scenario-card:hover .rw-scenario-arrow {
  transform: translateX(3px);
  color: #2563eb;
}
.rw-scenario-q {
  font-size: 13.5px;
  line-height: 1.5;
  color: #334155;
  font-weight: 500;
}
.rw-scenario-card.rw-tone-blue .rw-scenario-icon { background: #eff6ff; color: #2563eb; }
.rw-scenario-card.rw-tone-blue .rw-scenario-tag { color: #1d4ed8; }
.rw-scenario-card.rw-tone-emerald .rw-scenario-icon { background: #ecfdf5; color: #059669; }
.rw-scenario-card.rw-tone-emerald .rw-scenario-tag { color: #047857; }
.rw-scenario-card.rw-tone-violet .rw-scenario-icon { background: #f5f3ff; color: #7c3aed; }
.rw-scenario-card.rw-tone-violet .rw-scenario-tag { color: #6d28d9; }
.rw-scenario-card.rw-tone-amber .rw-scenario-icon { background: #fffbeb; color: #d97706; }
.rw-scenario-card.rw-tone-amber .rw-scenario-tag { color: #b45309; }

.rw-trust-strip {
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
.rw-trust-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.rw-trust-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  display: inline-block;
}
.rw-dot-blue { background: #2563eb; }
.rw-dot-green { background: #10b981; }
.rw-dot-indigo { background: #6366f1; }

.rw-chips-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}
.rw-chip {
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid #e2e8f0;
  background: #ffffff;
  font-size: 12px;
  color: #475569;
  cursor: pointer;
  transition: all 0.14s;
}
.rw-chip:hover,
.rw-chip.rw-active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #2563eb;
}

/* Dual-Column Result Workspace */
.rw-result-layout {
  margin-top: 14px;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 336px;
  gap: 20px;
  align-items: start;
}
.rw-result-layout.rw-is-single-col {
  grid-template-columns: minmax(0, 1fr);
  max-width: 960px;
  margin-left: auto;
  margin-right: auto;
}
.rw-result-area {
  margin-top: 14px;
  padding: 24px 30px;
  border-radius: 16px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  box-shadow: 0 4px 20px rgba(15, 23, 42, 0.05);
}
.rw-result-layout .rw-result-area {
  margin-top: 0;
  min-width: 0;
}
.rw-prose {
  font-size: 15px;
  line-height: 1.82;
  color: #1e293b;
  overflow-x: auto;
}
.rw-prose >>> h2,
.rw-prose >>> h3 {
  scroll-margin-top: 124px;
}
.rw-prose >>> table {
  display: block;
  width: max-content;
  max-width: 100%;
  overflow-x: auto;
  border-radius: 8px;
}

/* Sticky Right Rail */
.rw-result-side-rail {
  position: sticky;
  top: 108px;
  max-height: calc(100vh - 128px);
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-bottom: 6px;
}
.rw-side-card {
  padding: 15px 16px;
  border-radius: 14px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  box-shadow: 0 4px 16px rgba(15, 23, 42, 0.04);
}
.rw-side-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
  padding-bottom: 8px;
  border-bottom: 1px solid #f1f5f9;
}
.rw-side-card-title {
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
}
.rw-side-card-hint {
  font-size: 11.5px;
  color: #94a3b8;
}
.rw-side-count-badge {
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
.rw-side-source-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.rw-side-source-item {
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
.rw-side-source-item:hover,
.rw-side-source-item.rw-is-linked-hover {
  border-color: #3b82f6;
  background: #eff6ff;
  transform: translateY(-1px);
  box-shadow: 0 4px 14px -4px rgba(37, 99, 235, 0.24);
}
.rw-side-source-item.rw-is-linked-hover .rw-side-source-idx {
  background: #2563eb;
  color: #ffffff;
}
.rw-side-source-idx {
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
.rw-side-source-body {
  flex: 1;
  min-width: 0;
}
.rw-side-source-top {
  display: flex;
  align-items: center;
  gap: 6px;
}
.rw-side-source-label {
  font-size: 12.5px;
  font-weight: 600;
  color: #1e293b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}
.rw-side-source-kind {
  font-size: 10.5px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 4px;
  flex-shrink: 0;
}
.rw-side-source-kind.rw-kind-raw {
  background: #ecfdf5;
  color: #047857;
}
.rw-side-source-kind.rw-kind-wiki {
  background: #eff6ff;
  color: #1d4ed8;
}
.rw-side-source-sub {
  margin-top: 3px;
  font-size: 11.5px;
  color: #64748b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rw-side-source-arrow {
  color: #94a3b8;
  font-size: 16px;
  line-height: 1;
  flex-shrink: 0;
  margin-top: 2px;
}
.rw-side-source-item:hover .rw-side-source-arrow {
  color: #2563eb;
}

.rw-side-toc-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.rw-side-toc-item {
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
.rw-side-toc-item.rw-is-sub {
  padding-left: 20px;
  font-size: 12px;
  color: #64748b;
}
.rw-side-toc-item:hover {
  background: #eff6ff;
  color: #1d4ed8;
}
.rw-toc-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #93c5fd;
  flex-shrink: 0;
}
.rw-side-toc-item.rw-is-sub .rw-toc-dot {
  width: 4px;
  height: 4px;
  background: #cbd5e1;
}
.rw-toc-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rw-side-followup-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.rw-side-followup-btn {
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
.rw-side-followup-btn:hover {
  border-color: #bfdbfe;
  background: #eff6ff;
  color: #1d4ed8;
}
.rw-side-followup-arrow {
  color: #94a3b8;
  flex-shrink: 0;
}
.rw-side-followup-btn:hover .rw-side-followup-arrow {
  color: #2563eb;
}

@media (max-width: 1040px) {
  .rw-result-layout {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
  }
  .rw-result-side-rail {
    position: static;
    max-height: none;
    overflow: visible;
  }
  .rw-side-toc-card {
    display: none;
  }
  .rw-result-area {
    padding: 20px 20px;
  }
}
.rw-meta-line {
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
.rw-meta-line-left {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.rw-bilingual-layout-toggle {
  display: inline-flex;
  align-items: center;
  padding: 2px;
  border-radius: 8px;
  background: #f1f5f9;
  border: 1px solid #e2e8f0;
  flex-shrink: 0;
}
.rw-bi-toggle-btn {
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
.rw-bi-toggle-btn.rw-active {
  background: #ffffff;
  color: #1d4ed8;
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
}
.rw-bilingual-grid {
  display: grid;
  gap: 16px;
}
.rw-bilingual-grid.rw-is-side {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: start;
}
.rw-bilingual-grid.rw-is-stack {
  grid-template-columns: minmax(0, 1fr);
}
.rw-bilingual-pane {
  min-width: 0;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 14px 18px 16px;
  background: #fcfdff;
}
.rw-bilingual-pane.rw-pane-en {
  background: #fafaff;
  border-color: #e0e7ff;
}
.rw-pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-bottom: 10px;
  margin-bottom: 12px;
  border-bottom: 1px solid #eef2f7;
}
.rw-pane-head-left {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}
.rw-pane-lang-tag {
  font-size: 10.5px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 999px;
}
.rw-pane-lang-tag.rw-tag-zh {
  background: #dbeafe;
  color: #1d4ed8;
}
.rw-pane-lang-tag.rw-tag-en {
  background: #e0e7ff;
  color: #4338ca;
}
.rw-pane-lang-title {
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
}
.rw-pane-copy-btn {
  border: 1px solid #e2e8f0;
  background: #ffffff;
  color: #475569;
  font-size: 11.5px;
  padding: 3px 9px;
  border-radius: 6px;
  cursor: pointer;
  transition: all 0.14s;
}
.rw-pane-copy-btn:hover {
  border-color: #93c5fd;
  color: #1d4ed8;
  background: #eff6ff;
}
.rw-prose-en {
  font-size: 14.5px;
  line-height: 1.76;
}
.rw-pane-en-waiting {
  padding: 6px 2px;
}
.rw-pane-en-wait-note {
  font-size: 12.5px;
  color: #6366f1;
  background: #eef2ff;
  border: 1px solid #e0e7ff;
  border-radius: 8px;
  padding: 8px 12px;
  margin-bottom: 10px;
}
@media (max-width: 1120px) {
  .rw-bilingual-grid.rw-is-side {
    grid-template-columns: minmax(0, 1fr);
  }
}
.rw-status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #10b981;
  display: inline-block;
  box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.16);
}
.rw-loading-dot {
  background: #2563eb;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.18);
}

.rw-alert-error {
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
.rw-alert-close {
  border: none;
  background: transparent;
  color: #b91c1c;
  font-size: 16px;
  cursor: pointer;
}

/* Native Shimmer Skeleton */
.rw-skeleton {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.rw-sk-line {
  height: 14px;
  border-radius: 6px;
  background: linear-gradient(90deg, #f1f5f9 25%, #e2e8f0 50%, #f1f5f9 75%);
  background-size: 200% 100%;
  animation: rw-shimmer 1.3s infinite;
}
.rw-sk-w60 { width: 60%; }
.rw-sk-w70 { width: 70%; }
.rw-sk-w75 { width: 75%; }
.rw-sk-w80 { width: 80%; }
.rw-sk-w90 { width: 90%; }
.rw-sk-w100 { width: 100%; }
@keyframes rw-shimmer {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}

.rw-prose {
  font-size: 15px;
  line-height: 1.82;
  color: #1e293b;
}
.rw-prose.rw-is-streaming::after {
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

.rw-sources-row {
  margin-top: 22px;
  padding-top: 14px;
  border-top: 1px solid #f1f5f9;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.rw-sources-label {
  font-size: 12px;
  font-weight: 500;
  color: #64748b;
}
.rw-source-pill {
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
.rw-source-pill:hover {
  border-color: #2563eb;
  color: #1d4ed8;
  background: #eff6ff;
  transform: translateY(-1px);
}
.rw-source-idx {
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

.rw-quiet-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
  font-size: 12px;
  color: #94a3b8;
}
.rw-quiet-btn {
  padding: 4px 10px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: #64748b;
  font-size: 12px;
  cursor: pointer;
}
.rw-quiet-btn:hover {
  background: #f1f5f9;
  color: #0f172a;
}

.rw-followups {
  margin-top: 20px;
  padding-top: 14px;
  border-top: 1px dashed #e2e8f0;
}
.rw-followups-label {
  font-size: 12px;
  color: #94a3b8;
  margin-bottom: 6px;
}
.rw-followup-link {
  width: 100%;
  text-align: left;
  padding: 8px 10px;
  margin: 0 -10px;
  border: none;
  border-radius: 8px;
  background: transparent;
  font-size: 14px;
  color: #475569;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.rw-followup-link:hover {
  background: #f8fafc;
  color: #1d4ed8;
}

/* Native Slide-Over Drawer */
.rw-drawer-backdrop {
  position: fixed;
  inset: 0;
  z-index: 2000;
  background: rgba(15, 23, 42, 0.42);
  display: flex;
  justify-content: flex-end;
}
.rw-drawer-panel {
  width: min(720px, 92vw);
  height: 100%;
  background: #ffffff;
  box-shadow: -8px 0 32px rgba(15, 23, 42, 0.16);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.rw-drawer-header {
  flex-shrink: 0;
  padding: 16px 20px 12px;
  border-bottom: 1px solid #e2e8f0;
  background: #ffffff;
}
.rw-drawer-head-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.rw-drawer-head-title {
  font-size: 16px;
  font-weight: 700;
  color: #0f172a;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rw-drawer-close {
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
.rw-drawer-close:hover {
  background: #f1f5f9;
  color: #0f172a;
}
.rw-drawer-nav-bar {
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
.rw-drawer-back-btn {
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
.rw-drawer-back-btn:hover {
  border-color: #2563eb;
  color: #2563eb;
  background: #eff6ff;
}
.rw-drawer-nav-sep { color: #cbd5e1; }
.rw-drawer-breadcrumbs {
  display: flex;
  align-items: center;
  gap: 5px;
  overflow-x: auto;
  white-space: nowrap;
  min-width: 0;
}
.rw-crumb-wrap {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.rw-crumb-arrow { color: #94a3b8; font-size: 11px; }
.rw-crumb-btn {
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
.rw-crumb-btn:hover { text-decoration: underline; }
.rw-crumb-current {
  font-size: 12px;
  font-weight: 600;
  color: #0f172a;
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.rw-drawer-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 18px 20px 28px;
}
.rw-drawer-sub {
  font-size: 12px;
  color: #64748b;
  margin-bottom: 12px;
}
.rw-drawer-table-wrap {
  overflow-x: auto;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 10px;
  background: #fafbfc;
}
.rw-drawer-source-box {
  padding: 10px 12px;
  border-radius: 8px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
}
.rw-drawer-src-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  padding: 3px 0;
}
.rw-drawer-actions {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid #e2e8f0;
  display: flex;
  gap: 8px;
}
.rw-btn-primary {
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
.rw-btn-primary:hover { background: #1d4ed8; }

/* Built-in Scoped Markdown Typography */
.rw-markdown-body >>> h1,
.rw-markdown-body >>> h2,
.rw-markdown-body >>> h3,
.rw-markdown-body >>> h4 {
  color: #0f172a;
  font-weight: 700;
  margin: 14px 0 8px;
  line-height: 1.4;
}
.rw-markdown-body >>> h1 { font-size: 19px; }
.rw-markdown-body >>> h2 { font-size: 16.5px; }
.rw-markdown-body >>> h3 { font-size: 15px; }
.rw-markdown-body >>> p { margin: 8px 0; }
.rw-markdown-body >>> ul,
.rw-markdown-body >>> ol {
  margin: 8px 0;
  padding-left: 22px;
}
.rw-markdown-body >>> li { margin: 4px 0; }
.rw-markdown-body >>> blockquote {
  margin: 10px 0;
  padding: 8px 12px;
  border-left: 3px solid #93c5fd;
  background: #f8fbff;
  color: #334155;
  border-radius: 0 6px 6px 0;
}
.rw-markdown-body >>> .rw-table-scroll {
  overflow-x: auto;
  margin: 10px 0;
}
.rw-markdown-body >>> table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.rw-markdown-body >>> th,
.rw-markdown-body >>> td {
  border: 1px solid #e2e8f0;
  padding: 7px 10px;
  text-align: left;
  vertical-align: top;
}
.rw-markdown-body >>> th {
  background: #f8fafc;
  font-weight: 600;
  color: #1e293b;
}
.rw-markdown-body >>> .rw-inline-code {
  padding: 1px 5px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #be123c;
  font-family: ui-monospace, Menlo, Consolas, monospace;
  font-size: 0.9em;
}
.rw-markdown-body >>> .rw-pre {
  padding: 10px 12px;
  border-radius: 8px;
  background: #0f172a;
  color: #e2e8f0;
  overflow-x: auto;
  font-size: 12.5px;
  line-height: 1.55;
}
.rw-markdown-body >>> .rw-hr {
  border: none;
  border-top: 1px solid #e2e8f0;
  margin: 14px 0;
}
.rw-markdown-body >>> .rw-wikilink-chip {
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
.rw-markdown-body >>> .rw-wikilink-chip.rw-has-cite-idx {
  padding-left: 4px;
}
.rw-markdown-body >>> .rw-wikilink-idx {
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
.rw-markdown-body >>> .rw-wikilink-chip:hover,
.rw-markdown-body >>> .rw-wikilink-chip.rw-is-cite-active {
  background: #2563eb;
  color: #ffffff;
  border-color: #2563eb;
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.28);
}
.rw-markdown-body >>> .rw-wikilink-chip:hover .rw-wikilink-idx,
.rw-markdown-body >>> .rw-wikilink-chip.rw-is-cite-active .rw-wikilink-idx {
  background: #ffffff;
  color: #1d4ed8;
}
.rw-markdown-body >>> .rw-ext-link {
  color: #2563eb;
  text-decoration: underline;
  word-break: break-all;
}

.rw-fade-enter-active,
.rw-fade-leave-active {
  transition: opacity 0.18s ease;
}
.rw-fade-enter,
.rw-fade-leave-to {
  opacity: 0;
}

@media (max-width: 640px) {
  .rw-hero-title { font-size: 26px; }
  .rw-scenario-grid { grid-template-columns: 1fr; }
  .rw-result-area { padding: 16px; }
  .rw-search-btn { padding: 8px 13px; font-size: 12.5px; }
  .rw-search-btn-bilingual { padding: 7px 10px; font-size: 12px; }
  .rw-bi-badge { display: none; }
}
</style>
