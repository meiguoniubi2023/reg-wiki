<template>
  <div class="raw-ev-root">
    <!-- Top Mode Switcher Bar (only when valid structured table rows exist) -->
    <div v-if="parsedTable.rows.length > 0" class="raw-ev-toolbar">
      <span class="raw-ev-meta">
        命中 <strong>{{ parsedTable.rows.length }}</strong> 行 · {{ parsedTable.headers.length }} 列
      </span>
      <div class="raw-ev-mode-switch" role="tablist" aria-label="表格展示方式">
        <button
          type="button"
          class="raw-ev-tab"
          :class="{ 'is-active': viewMode === 'cards' }"
          @click="viewMode = 'cards'"
        >
          逐行详情卡片
        </button>
        <button
          type="button"
          class="raw-ev-tab"
          :class="{ 'is-active': viewMode === 'table' }"
          @click="viewMode = 'table'"
        >
          原始表格
        </button>
      </div>
    </div>

    <!-- Mode A: Structured Row Detail Cards (ideal for wide Excel sheets & long narrative columns) -->
    <div v-if="viewMode === 'cards' && parsedTable.rows.length > 0" class="raw-card-list">
      <article v-for="(row, rIdx) in cardRows" :key="rIdx" class="raw-row-card">
        <header class="raw-row-head">
          <div class="raw-row-head-main">
            <span v-if="row.rowBadge" class="raw-row-badge">{{ row.rowBadge }}</span>
            <span v-else class="raw-row-badge">第 {{ rIdx + 1 }} 条</span>
            <strong v-if="row.headline" class="raw-row-title">{{ row.headline }}</strong>
            <span v-for="(tag, tIdx) in row.headTags" :key="tIdx" class="raw-row-tag">
              <span class="raw-row-tag-k">{{ tag.label }}：</span>{{ tag.plain }}
            </span>
          </div>
          <span v-if="row.emptyCount > 0" class="raw-row-empty-hint" title="切换至「原始表格」可查看全部空列">
            省略 {{ row.emptyCount }} 空列
          </span>
        </header>

        <!-- Compact Short Metadata Fields (2-col responsive grid) -->
        <div v-if="row.shortFields.length > 0" class="raw-short-grid">
          <div v-for="(f, fIdx) in row.shortFields" :key="fIdx" class="raw-short-item">
            <div class="raw-field-label">{{ f.label }}</div>
            <div class="raw-field-val" v-html="f.html" />
          </div>
        </div>

        <!-- Full-Width Long Narrative Columns (e.g. 术语概述 / 整体影响分析 / 法条原文) -->
        <div v-if="row.longFields.length > 0" class="raw-long-list">
          <div v-for="(f, fIdx) in row.longFields" :key="fIdx" class="raw-long-block">
            <div class="raw-field-label is-long">{{ f.label }}</div>
            <div
              class="raw-long-content"
              :class="{ 'is-collapsed': f.collapsible && !expandedFields[`${rIdx}-${fIdx}`] }"
              v-html="f.html"
            />
            <button
              v-if="f.collapsible"
              type="button"
              class="raw-long-toggle"
              @click="toggleLongField(`${rIdx}-${fIdx}`)"
            >
              {{ expandedFields[`${rIdx}-${fIdx}`] ? '收起内容 ▴' : '展开全部内容 ▾' }}
            </button>
          </div>
        </div>
      </article>
    </div>

    <!-- Mode B: Smart Responsive Markdown Table View -->
    <div
      v-else
      class="markdown-body raw-ev-table-pane"
      v-html="renderWikiMarkdown(effectiveMarkdown)"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { parseMarkdownTableRow, renderCellInlineHtml, renderWikiMarkdown } from '../utils/markdown'

const props = defineProps<{
  header?: string
  rows?: string[]
  tableMarkdown?: string
}>()

interface ParsedField {
  label: string
  raw: string
  plain: string
  html: string
  brCount: number
  collapsible: boolean
}

interface CardRow {
  rowBadge: string
  headline: string
  headTags: ParsedField[]
  shortFields: ParsedField[]
  longFields: ParsedField[]
  emptyCount: number
}

function stripCellPlainText(cell: string): string {
  return (cell || '')
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .trim()
}

const parsedTable = computed<{ headers: string[]; rows: string[][] }>(() => {
  let headerLine = (props.header || '').trim()
  let rowLines = Array.isArray(props.rows) ? props.rows.filter((r) => (r || '').trim().length > 0) : []

  if ((!headerLine || rowLines.length === 0) && props.tableMarkdown) {
    const lines = props.tableMarkdown
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean)
    const pipeLines = lines.filter((l) => l.includes('|'))
    if (pipeLines.length >= 3 && /^\|?\s*:?-{2,}/.test(pipeLines[1])) {
      headerLine = pipeLines[0]
      rowLines = pipeLines.slice(2)
    }
  }

  if (!headerLine || rowLines.length === 0) {
    return { headers: [], rows: [] }
  }

  const headers = parseMarkdownTableRow(headerLine)
  const rows = rowLines.map((line) => parseMarkdownTableRow(line))
  return { headers, rows }
})

const effectiveMarkdown = computed(() => {
  if (props.tableMarkdown && props.tableMarkdown.trim()) {
    return props.tableMarkdown
  }
  if (!props.header || !props.rows?.length) return ''
  const sep = props.header.replace(/[^|]+/g, ' :--- ')
  return `${props.header}\n${sep}\n${props.rows.join('\n')}`
})

const isWideOrLong = computed(() => {
  const { headers, rows } = parsedTable.value
  if (headers.length >= 4) return true
  for (const row of rows) {
    for (const cell of row) {
      if (stripCellPlainText(cell).length > 80 || /<br\s*\/?>/i.test(cell)) {
        return true
      }
    }
  }
  return false
})

const viewMode = ref<'cards' | 'table'>(isWideOrLong.value ? 'cards' : 'table')
const expandedFields = reactive<Record<string, boolean>>({})

watch(
  () => [props.header, props.rows, props.tableMarkdown],
  () => {
    viewMode.value = isWideOrLong.value && parsedTable.value.rows.length > 0 ? 'cards' : 'table'
    Object.keys(expandedFields).forEach((k) => delete expandedFields[k])
  },
  { immediate: true }
)

function toggleLongField(key: string) {
  expandedFields[key] = !expandedFields[key]
}

const cardRows = computed<CardRow[]>(() => {
  const { headers, rows } = parsedTable.value
  return rows.map((cells) => {
    let rowBadge = ''
    let headline = ''
    const headTags: ParsedField[] = []
    const shortFields: ParsedField[] = []
    const longFields: ParsedField[] = []
    let emptyCount = 0

    for (let i = 0; i < headers.length; i++) {
      const label = headers[i] || `列${i + 1}`
      const raw = (cells[i] || '').trim()
      const plain = stripCellPlainText(raw)
      if (!plain || plain === '-' || plain === '—') {
        emptyCount++
        continue
      }

      const brCount = (raw.match(/<br\s*\/?>/gi) || []).length
      const field: ParsedField = {
        label,
        raw,
        plain,
        html: renderCellInlineHtml(raw),
        brCount,
        collapsible: plain.length > 560 || brCount >= 10,
      }

      if (
        !rowBadge &&
        i === 0 &&
        (/^(行号|序号|Row)$/i.test(label) || /^Row\s+\d+$/i.test(plain))
      ) {
        rowBadge = plain
        continue
      }

      const isShort = plain.length <= 36 && brCount === 0
      if (!headline && isShort) {
        headline = plain
        continue
      }
      if (isShort && headTags.length < 2 && plain.length <= 24) {
        headTags.push(field)
        continue
      }

      if (plain.length > 36 || brCount > 0) {
        longFields.push(field)
      } else {
        shortFields.push(field)
      }
    }

    return {
      rowBadge,
      headline,
      headTags,
      shortFields,
      longFields,
      emptyCount,
    }
  })
})
</script>

<style scoped>
.raw-ev-root {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.raw-ev-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.raw-ev-meta {
  font-size: 12px;
  color: #64748b;
}

.raw-ev-meta strong {
  color: #1e293b;
}

.raw-ev-mode-switch {
  display: inline-flex;
  align-items: center;
  padding: 2px;
  border-radius: 7px;
  background: #f1f5f9;
  border: 1px solid #e2e8f0;
  gap: 2px;
}

.raw-ev-tab {
  border: none;
  background: transparent;
  color: #475569;
  font-size: 12px;
  font-weight: 500;
  padding: 4px 10px;
  border-radius: 5px;
  cursor: pointer;
  transition: all 0.14s ease;
}

.raw-ev-tab:hover {
  color: #1e293b;
}

.raw-ev-tab.is-active {
  background: #ffffff;
  color: #2563eb;
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
}

.raw-card-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.raw-row-card {
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #ffffff;
  overflow: hidden;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
}

.raw-row-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 14px;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
}

.raw-row-head-main {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
}

.raw-row-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #1d4ed8;
  font-size: 11.5px;
  font-weight: 700;
  white-space: nowrap;
}

.raw-row-title {
  font-size: 14px;
  color: #0f172a;
  line-height: 1.45;
  word-break: break-word;
}

.raw-row-tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 6px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  font-size: 12px;
  color: #334155;
  max-width: 100%;
  word-break: break-word;
}

.raw-row-tag-k {
  color: #64748b;
  font-weight: 500;
}

.raw-row-empty-hint {
  font-size: 11px;
  color: #94a3b8;
  white-space: nowrap;
  flex-shrink: 0;
  margin-top: 2px;
}

.raw-short-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
  gap: 10px 14px;
  padding: 10px 14px;
  border-bottom: 1px solid #f1f5f9;
  background: #fcfdff;
}

.raw-short-item {
  min-width: 0;
}

.raw-long-list {
  display: flex;
  flex-direction: column;
}

.raw-long-block {
  padding: 11px 14px;
  border-bottom: 1px solid #f1f5f9;
}

.raw-long-block:last-child {
  border-bottom: none;
}

.raw-field-label {
  font-size: 11.5px;
  font-weight: 600;
  color: #64748b;
  margin-bottom: 3px;
}

.raw-field-label.is-long {
  color: #334155;
  margin-bottom: 6px;
  display: flex;
  align-items: center;
  gap: 6px;
}

.raw-field-label.is-long::before {
  content: "";
  display: inline-block;
  width: 3px;
  height: 12px;
  border-radius: 2px;
  background: #3b82f6;
}

.raw-field-val {
  font-size: 13px;
  color: #1e293b;
  line-height: 1.55;
  word-break: break-word;
}

.raw-long-content {
  font-size: 13.5px;
  color: #1e293b;
  line-height: 1.75;
  word-break: break-word;
}

.raw-long-content.is-collapsed {
  max-height: 220px;
  overflow: hidden;
  position: relative;
}

.raw-long-content.is-collapsed::after {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 44px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0) 0%, rgba(255, 255, 255, 0.96) 92%);
  pointer-events: none;
}

.raw-long-toggle {
  margin-top: 6px;
  padding: 2px 10px;
  border: 1px solid #dbeafe;
  border-radius: 5px;
  background: #eff6ff;
  color: #2563eb;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}

.raw-long-toggle:hover {
  background: #dbeafe;
  color: #1d4ed8;
}

.raw-ev-table-pane {
  width: 100%;
}
</style>
