<template>
  <el-popover
    v-model:visible="popoverVisible"
    placement="bottom"
    :width="456"
    trigger="hover"
    :show-after="120"
    :hide-after="240"
    popper-class="kb-changelog-popper"
  >
    <template #reference>
      <button
        type="button"
        class="portal-corpus-badge"
        :class="{ 'is-open': popoverVisible }"
        title="悬停或点击查看知识库收录范围与更新日志"
        @click="popoverVisible = !popoverVisible"
      >
        <span class="corpus-dot" />
        <span>{{ badgeDisplayText }}</span>
        <span class="corpus-caret" aria-hidden="true">▾</span>
      </button>
    </template>

    <div class="kb-pop-wrap" v-loading="loading && !data">
      <!-- Header Summary & Scope Notice -->
      <div class="kb-pop-head">
        <div class="kb-pop-title-row">
          <div class="kb-pop-title-left">
            <strong class="kb-pop-title">知识库收录与更新动态</strong>
            <span class="kb-pop-count-pill">现行 {{ displayRawCount }} 份</span>
          </div>
          <span class="kb-pop-time" v-if="lastUpdatedShort">更新于 {{ lastUpdatedShort }}</span>
        </div>

        <div v-if="data?.scope_notice" class="kb-pop-scope">
          <span class="kb-scope-tag">范围</span>
          <span class="kb-scope-text">{{ data.scope_notice }}</span>
        </div>

        <div class="kb-pop-tabs-row">
          <div class="kb-pop-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              class="kb-tab-btn"
              :class="{ 'is-active': activeTab === 'timeline' }"
              @click="activeTab = 'timeline'"
            >
              更新动态 ({{ timelineList.length }})
            </button>
            <button
              type="button"
              role="tab"
              class="kb-tab-btn"
              :class="{ 'is-active': activeTab === 'catalog' }"
              @click="activeTab = 'catalog'"
            >
              已收录清单 ({{ catalogList.length }})
            </button>
          </div>
          <button
            type="button"
            class="kb-refresh-link"
            :disabled="loading"
            title="刷新最新收录动态"
            @click="loadChangelog(true)"
          >
            {{ loading ? '刷新中...' : '刷新' }}
          </button>
        </div>
      </div>

      <!-- Tab 1: Changelog Timeline -->
      <div v-show="activeTab === 'timeline'" class="kb-pop-body kb-timeline-body">
        <template v-if="timelineList.length">
          <div v-for="(item, idx) in timelineList" :key="item.id" class="kb-tl-row">
            <div class="kb-tl-axis">
              <span class="kb-tl-dot" :class="`is-${item.kind}`" />
              <span v-if="idx < timelineList.length - 1" class="kb-tl-line" />
            </div>
            <div class="kb-tl-content">
              <div class="kb-tl-meta">
                <span v-if="item.pinned" class="kb-pin-badge">置顶</span>
                <span class="kb-kind-badge" :class="`is-${item.kind}`">{{ kindLabel(item.kind) }}</span>
                <span class="kb-tl-ts">{{ formatShortTime(item.timestamp) }}</span>
                <span class="kb-tl-op">· {{ item.operator || '管理员' }}</span>
              </div>
              <div class="kb-tl-title">{{ item.title }}</div>
              <div v-if="item.summary" class="kb-tl-summary">{{ item.summary }}</div>

              <!-- Collapsible File List for Multi-File Batch Uploads -->
              <div v-if="item.files && item.files.length > 1" class="kb-batch-box">
                <div
                  v-for="(f, fi) in visibleBatchFiles(item)"
                  :key="`${item.id}-${fi}`"
                  class="kb-batch-file-row"
                >
                  <span
                    v-if="f.tag"
                    class="kb-file-tag"
                    :class="{ 'is-replace': f.tag.includes('替代') }"
                  >
                    {{ f.tag }}
                  </span>
                  <span class="kb-batch-fname" :title="f.name">{{ f.name }}</span>
                </div>
                <button
                  v-if="item.files.length > 3"
                  type="button"
                  class="kb-batch-toggle"
                  @click="toggleBatchExpand(item.id)"
                >
                  {{ expandedBatches[item.id] ? '收起文件列表 ▴' : `展开全部 ${item.files.length} 份文件 ▾` }}
                </button>
              </div>
            </div>
          </div>
        </template>
        <div v-else class="kb-empty">暂无公开更新动态</div>
      </div>

      <!-- Tab 2: Searchable Active Document Catalog -->
      <div v-show="activeTab === 'catalog'" class="kb-catalog-pane">
        <div class="kb-catalog-search">
          <input
            v-model="catalogKeyword"
            type="text"
            class="kb-search-input"
            placeholder="按法规名、文件名或上传人快速筛选（如 PPWR / PFAS）..."
          />
        </div>
        <div class="kb-pop-body kb-catalog-list">
          <template v-if="filteredCatalog.length">
            <div v-for="doc in filteredCatalog" :key="doc.raw_path" class="kb-cat-row">
              <div class="kb-cat-top">
                <span class="kb-type-tag" :class="`is-${doc.file_type}`">
                  {{ (doc.file_type || 'md').toUpperCase() }}
                </span>
                <span v-if="doc.version_no > 1" class="kb-ver-tag">v{{ doc.version_no }}</span>
                <span class="kb-cat-name" :title="doc.original_filename">{{ doc.original_filename }}</span>
              </div>
              <div class="kb-cat-sub">
                <span>上传人：<strong>{{ doc.uploaded_by || '管理员' }}</strong></span>
                <span class="kb-dot-sep">·</span>
                <span>{{ formatShortTime(doc.ingested_at) }}</span>
              </div>
            </div>
          </template>
          <div v-else class="kb-empty">
            {{ catalogKeyword ? '未匹配到相关已收录资料' : '当前知识库暂无现行资料' }}
          </div>
        </div>
      </div>

      <div class="kb-pop-foot">
        <span>搜索结论严格基于上述现行资料生成</span>
        <button type="button" class="kb-close-link" @click="popoverVisible = false">收起</button>
      </div>
    </div>
  </el-popover>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api, type KbChangelogEntry, type KbChangelogPublicData } from '../api'
import { formatLocalMinute, formatLocalMonthMinute } from '../utils/time'

const props = defineProps<{
  rawCount: number
  refreshKey?: number
  badgeTemplate?: string
}>()

const popoverVisible = ref(false)
const activeTab = ref<'timeline' | 'catalog'>('timeline')
const loading = ref(false)
const data = ref<KbChangelogPublicData | null>(null)
const catalogKeyword = ref('')
const expandedBatches = reactive<Record<string, boolean>>({})

const displayRawCount = computed(() => {
  if (typeof props.rawCount === 'number' && props.rawCount >= 0) return props.rawCount
  return data.value?.raw_count ?? 0
})

const badgeDisplayText = computed(() => {
  const tpl = (props.badgeTemplate || '').trim()
  if (!tpl) return `已收录 ${displayRawCount.value} 份资料`
  return tpl.includes('{count}')
    ? tpl.replace(/\{count\}/g, String(displayRawCount.value))
    : `${tpl} ${displayRawCount.value}`
})

const timelineList = computed(() => data.value?.changelog || [])
const catalogList = computed(() => data.value?.catalog || [])

const lastUpdatedShort = computed(() => {
  const ts = data.value?.last_updated_at || ''
  return formatLocalMonthMinute(ts, '')
})

const filteredCatalog = computed(() => {
  const q = catalogKeyword.value.trim().toLowerCase()
  if (!q) return catalogList.value
  return catalogList.value.filter(
    (doc) =>
      doc.original_filename.toLowerCase().includes(q) ||
      doc.title.toLowerCase().includes(q) ||
      (doc.uploaded_by || '').toLowerCase().includes(q) ||
      (doc.file_type || '').toLowerCase().includes(q)
  )
})

function kindLabel(kind: string): string {
  const map: Record<string, string> = {
    manual: '更新公告',
    supersede: '版本更新',
    ingest: '新增资料',
    delete: '下架移除',
  }
  return map[kind] || '更新动态'
}

function formatShortTime(ts: string): string {
  return formatLocalMinute(ts)
}

function visibleBatchFiles(item: KbChangelogEntry) {
  const files = item.files || []
  return expandedBatches[item.id] ? files : files.slice(0, 3)
}

function toggleBatchExpand(id: string) {
  expandedBatches[id] = !expandedBatches[id]
}

async function loadChangelog(force = false) {
  if (loading.value) return
  if (!force && data.value && data.value.raw_count === props.rawCount) return
  loading.value = true
  try {
    data.value = await api.getPublicChangelog(60)
  } catch {
    // keep previous cached data silently on transient errors
  } finally {
    loading.value = false
  }
}

watch(popoverVisible, (vis) => {
  if (vis) {
    void loadChangelog(!data.value)
  }
})

watch(
  () => [props.rawCount, props.refreshKey],
  () => {
    if (popoverVisible.value) {
      void loadChangelog(true)
    } else {
      data.value = null
    }
  }
)
</script>

<style scoped>
.portal-corpus-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  font-weight: 500;
  color: #1e40af;
  padding: 5px 12px;
  border-radius: 999px;
  background: #eff6ff;
  border: 1px solid #dbeafe;
  user-select: none;
  cursor: pointer;
  transition: all 0.15s ease;
}
.portal-corpus-badge:hover,
.portal-corpus-badge.is-open {
  background: #dbeafe;
  border-color: #93c5fd;
  color: #1d4ed8;
}
.corpus-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #10b981;
  box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.18);
  flex-shrink: 0;
}
.corpus-caret {
  font-size: 11px;
  color: #3b82f6;
  margin-left: 1px;
}

.kb-pop-wrap {
  display: flex;
  flex-direction: column;
  background: #ffffff;
  border-radius: 14px;
  overflow: hidden;
  color: #0f172a;
}
.kb-pop-head {
  padding: 14px 16px 12px;
  background: linear-gradient(180deg, rgba(239, 246, 255, 0.78) 0%, #ffffff 100%);
  border-bottom: 1px solid #eef2f7;
}
.kb-pop-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.kb-pop-title-left {
  display: flex;
  align-items: center;
  gap: 8px;
}
.kb-pop-title {
  font-size: 14px;
  font-weight: 700;
  color: #0f172a;
}
.kb-pop-count-pill {
  font-size: 11.5px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  background: #dbeafe;
  color: #1d4ed8;
}
.kb-pop-time {
  font-size: 11.5px;
  color: #64748b;
  white-space: nowrap;
}
.kb-pop-scope {
  margin-top: 10px;
  padding: 8px 10px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  font-size: 12px;
  line-height: 1.55;
  color: #475569;
  display: flex;
  align-items: flex-start;
  gap: 7px;
}
.kb-scope-tag {
  flex-shrink: 0;
  font-weight: 700;
  color: #2563eb;
}
.kb-scope-text {
  word-break: break-word;
}
.kb-pop-tabs-row {
  margin-top: 10px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.kb-pop-tabs {
  display: inline-flex;
  padding: 2px;
  border-radius: 8px;
  background: #f1f5f9;
}
.kb-tab-btn {
  border: 0;
  background: transparent;
  padding: 4px 11px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 500;
  color: #475569;
  cursor: pointer;
  transition: all 0.15s;
}
.kb-tab-btn.is-active {
  background: #ffffff;
  color: #1d4ed8;
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
}
.kb-refresh-link {
  border: 0;
  background: transparent;
  font-size: 12px;
  color: #2563eb;
  cursor: pointer;
  padding: 2px 4px;
}
.kb-refresh-link:hover {
  text-decoration: underline;
}
.kb-refresh-link:disabled {
  color: #94a3b8;
  cursor: default;
}

.kb-pop-body {
  max-height: 330px;
  overflow-y: auto;
  padding: 12px 16px;
}
.kb-tl-row {
  display: flex;
  gap: 11px;
}
.kb-tl-row + .kb-tl-row {
  margin-top: 10px;
}
.kb-tl-axis {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding-top: 5px;
  flex-shrink: 0;
}
.kb-tl-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: #10b981;
  box-shadow: 0 0 0 3px #f8fafc;
}
.kb-tl-dot.is-manual {
  background: #6366f1;
}
.kb-tl-dot.is-supersede {
  background: #f59e0b;
}
.kb-tl-dot.is-delete {
  background: #94a3b8;
}
.kb-tl-line {
  width: 1px;
  flex: 1;
  background: #e2e8f0;
  margin-top: 4px;
}
.kb-tl-content {
  flex: 1;
  min-width: 0;
  padding-bottom: 4px;
}
.kb-tl-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
}
.kb-pin-badge {
  padding: 1px 6px;
  border-radius: 4px;
  background: #fef3c7;
  color: #92400e;
  font-weight: 700;
}
.kb-kind-badge {
  padding: 1px 6px;
  border-radius: 4px;
  border: 1px solid #bbf7d0;
  background: #ecfdf5;
  color: #047857;
  font-weight: 600;
}
.kb-kind-badge.is-manual {
  border-color: #c7d2fe;
  background: #eef2ff;
  color: #4338ca;
}
.kb-kind-badge.is-supersede {
  border-color: #fde68a;
  background: #fffbeb;
  color: #b45309;
}
.kb-kind-badge.is-delete {
  border-color: #e2e8f0;
  background: #f1f5f9;
  color: #475569;
}
.kb-tl-ts {
  color: #94a3b8;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.kb-tl-op {
  color: #64748b;
}
.kb-tl-title {
  margin-top: 4px;
  font-size: 12.5px;
  font-weight: 600;
  color: #1e293b;
  word-break: break-all;
  line-height: 1.45;
}
.kb-tl-summary {
  margin-top: 3px;
  font-size: 12px;
  color: #64748b;
  line-height: 1.5;
  word-break: break-word;
}
.kb-batch-box {
  margin-top: 6px;
  padding: 6px 9px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}
.kb-batch-file-row {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: #334155;
  padding: 2px 0;
}
.kb-file-tag {
  flex-shrink: 0;
  padding: 0 5px;
  border-radius: 4px;
  border: 1px solid #e2e8f0;
  background: #f1f5f9;
  color: #475569;
  font-size: 11px;
}
.kb-file-tag.is-replace {
  border-color: #fde68a;
  background: #fffbeb;
  color: #b45309;
}
.kb-batch-fname {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kb-batch-toggle {
  margin-top: 4px;
  border: 0;
  background: transparent;
  padding: 0;
  font-size: 11.5px;
  color: #2563eb;
  cursor: pointer;
}
.kb-batch-toggle:hover {
  text-decoration: underline;
}

.kb-catalog-search {
  padding: 10px 16px 8px;
  border-bottom: 1px solid #f1f5f9;
}
.kb-search-input {
  width: 100%;
  box-sizing: border-box;
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid #cbd5e1;
  font-size: 12px;
  color: #0f172a;
  outline: none;
  transition: border-color 0.15s;
}
.kb-search-input:focus {
  border-color: #2563eb;
}
.kb-catalog-list {
  max-height: 280px;
  padding: 4px 16px 10px;
}
.kb-cat-row {
  padding: 9px 0;
  border-bottom: 1px solid #f1f5f9;
}
.kb-cat-row:last-child {
  border-bottom: 0;
}
.kb-cat-top {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.kb-type-tag {
  flex-shrink: 0;
  padding: 1px 5px;
  border-radius: 4px;
  border: 1px solid #e2e8f0;
  background: #f1f5f9;
  color: #475569;
  font-size: 10.5px;
  font-weight: 600;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.kb-type-tag.is-xlsx {
  border-color: #bbf7d0;
  background: #ecfdf5;
  color: #047857;
}
.kb-type-tag.is-pdf {
  border-color: #fecdd3;
  background: #fff1f2;
  color: #be123c;
}
.kb-type-tag.is-docx {
  border-color: #bfdbfe;
  background: #eff6ff;
  color: #1d4ed8;
}
.kb-type-tag.is-pptx {
  border-color: #fed7aa;
  background: #fff7ed;
  color: #c2410c;
}
.kb-ver-tag {
  flex-shrink: 0;
  padding: 1px 5px;
  border-radius: 4px;
  background: #dbeafe;
  color: #1d4ed8;
  font-size: 10.5px;
  font-weight: 600;
}
.kb-cat-name {
  font-size: 12.5px;
  font-weight: 500;
  color: #1e293b;
  word-break: break-all;
}
.kb-cat-sub {
  margin-top: 4px;
  font-size: 11.5px;
  color: #94a3b8;
}
.kb-cat-sub strong {
  font-weight: 500;
  color: #475569;
}
.kb-dot-sep {
  margin: 0 5px;
}
.kb-empty {
  padding: 28px 0;
  text-align: center;
  font-size: 12px;
  color: #94a3b8;
}
.kb-pop-foot {
  padding: 8px 16px;
  background: #f8fafc;
  border-top: 1px solid #f1f5f9;
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11.5px;
  color: #94a3b8;
}
.kb-close-link {
  border: 0;
  background: transparent;
  color: #64748b;
  font-size: 11.5px;
  cursor: pointer;
}
.kb-close-link:hover {
  color: #0f172a;
}
</style>

<style>
.kb-changelog-popper.el-popper {
  padding: 0 !important;
  border-radius: 14px !important;
  border: 1px solid #dbe4f0 !important;
  box-shadow: 0 18px 42px -12px rgba(15, 23, 42, 0.18), 0 4px 12px rgba(37, 99, 235, 0.08) !important;
  max-width: calc(100vw - 24px) !important;
}
</style>
