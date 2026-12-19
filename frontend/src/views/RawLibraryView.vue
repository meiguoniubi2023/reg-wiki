<template>
  <div class="raw-split-workspace">
    <!-- Left Column: Independently Scrollable Raw Document Catalog + Verbatim Search -->
    <aside class="raw-left-pane">
      <el-card shadow="never" class="pane-card">
        <template #header>
          <div class="flex-between">
            <span class="card-title">原始文件库 ({{ filteredList.length }})</span>
            <el-button size="small" @click="loadRawList">刷新</el-button>
          </div>
        </template>

        <div class="left-fixed-controls">
          <el-input
            v-model="globalSearch"
            size="small"
            clearable
            placeholder="搜条款号 / 原文关键词"
            style="margin-bottom: 6px;"
            @keyup.enter="runGlobalSearch"
            @clear="clearGlobalSearch"
          >
            <template #append>
              <el-button :loading="searching" @click="runGlobalSearch">搜原文</el-button>
            </template>
          </el-input>

          <el-input
            v-model="nameFilter"
            size="small"
            clearable
            placeholder="按文件名快速筛选目录..."
            style="margin-bottom: 6px;"
          />

          <div style="display: flex; gap: 6px;">
            <el-select v-model="typeFilter" size="small" style="flex: 1;">
              <el-option label="全部格式" value="all" />
              <el-option label="Excel (xlsx)" value="xlsx" />
              <el-option label="Word (docx)" value="docx" />
              <el-option label="PDF" value="pdf" />
              <el-option label="PPT (pptx)" value="pptx" />
              <el-option label="文本 / MD" value="text" />
            </el-select>
            <el-select v-model="statusFilter" size="small" style="flex: 1;">
              <el-option label="全部状态" value="all" />
              <el-option label="已生成百科" value="compiled" />
              <el-option label="待生成" value="pending" />
            </el-select>
          </div>
          <div style="margin-top: 6px;">
            <el-checkbox v-model="showSuperseded" size="small" @change="loadRawList">
              显示历史归档版本
            </el-checkbox>
          </div>
        </div>

        <!-- Global Search Results Mode -->
        <div v-if="searchResults !== null" class="pane-scroll">
          <div class="flex-between" style="font-size: 12px; color: #606266; margin-bottom: 8px;">
            <span>
              命中 <strong>{{ searchTotalFiles }}</strong> 份文件<span v-if="searchTruncated">（展示前 {{ searchResults.length }} 份）</span>
            </span>
            <el-button link type="primary" size="small" @click="clearGlobalSearch">返回目录</el-button>
          </div>
          <div v-if="searchResults.length === 0">
            <el-empty description="原始资料库未找到匹配文本" :image-size="52" />
          </div>
          <div
            v-for="m in searchResults"
            :key="m.raw_path"
            class="raw-card"
            :class="{ active: selectedPath === m.raw_path }"
            @click="selectRaw(m.raw_path, globalSearch)"
          >
            <div class="flex-between">
              <span class="raw-card-title">{{ m.original_filename }}</span>
              <el-tag size="small" type="danger">{{ m.match_count }} 处</el-tag>
            </div>
            <div v-for="sn in m.snippets.slice(0, 2)" :key="sn.line_no" class="snippet-line">
              <span v-if="sn.section" style="color: #409eff;">[{{ sn.section }}]</span>
              {{ sn.text }}
            </div>
          </div>
        </div>

        <!-- Default Raw Asset Catalog (Paginated for 200+ docs) -->
        <template v-else>
          <div ref="catalogScrollRef" class="pane-scroll">
            <el-empty v-if="filteredList.length === 0" description="暂无符合条件的原始资料" :image-size="56" />
            <div
              v-for="item in pagedFilteredList"
              :key="item.raw_path"
              class="raw-card compact"
              :class="{ active: selectedPath === item.raw_path }"
              @click="selectRaw(item.raw_path)"
            >
              <div class="raw-card-title" :title="item.original_filename">{{ item.original_filename }}</div>
              <div class="raw-card-meta">
                <el-tag size="small">{{ item.file_type }}</el-tag>
                <el-tag v-if="item.version_status === 'superseded'" size="small" type="info">
                  历史版 v{{ item.version_no || 1 }}
                </el-tag>
                <el-tag v-else size="small" :type="item.compiled ? 'success' : 'warning'">
                  {{ item.compiled ? '已生成' : '待生成' }}
                </el-tag>
                <el-tag v-if="item.version_status !== 'superseded' && (item.version_no || 1) > 1" size="small" type="primary" effect="plain">
                  v{{ item.version_no }}
                </el-tag>
                <el-tag size="small" type="info" effect="plain">
                  {{ item.derived_wiki_count ?? 0 }} 百科
                </el-tag>
              </div>
              <div class="raw-card-time">{{ formatLocalMinute(item.ingested_at) }}</div>
            </div>
          </div>
          <div v-if="filteredList.length > rawPageSize" class="left-pager">
            <el-pagination
              v-model:current-page="rawPage"
              :page-size="rawPageSize"
              :total="filteredList.length"
              layout="prev, pager, next"
              small
              :pager-count="5"
            />
          </div>
        </template>
      </el-card>
    </aside>

    <!-- Center Column: Pinned Header + Toolbar + Independently Scrollable Document Content -->
    <section class="raw-center-pane">
      <el-card shadow="never" class="pane-card" v-loading="detailLoading">
        <template #header>
          <div class="flex-between" v-if="detail">
            <div style="min-width: 0; flex: 1;">
              <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
                <span class="card-title">{{ detail.meta.original_filename || detail.meta.title }}</span>
                <el-tag size="small" type="info">只读原件</el-tag>
              </div>
              <div style="font-size: 12px; color: #909399; margin-top: 2px; display: flex; flex-wrap: wrap; gap: 2px 10px;">
                <span style="white-space: nowrap;">上传时间：{{ formatLocalDateTime(detail.meta.ingested_at) }}</span>
                <span style="white-space: nowrap;">校验指纹：{{ (detail.meta.sha256 || '').slice(0, 10) }}</span>
              </div>
            </div>
            <div style="display: flex; gap: 6px; flex-wrap: wrap; flex-shrink: 0;">
              <el-button
                size="small"
                :type="wideReading ? 'primary' : 'default'"
                plain
                :title="wideReading ? '恢复显示右侧关联百科栏' : '临时收起右侧关联栏，释放更多宽表横向空间'"
                @click="wideReading = !wideReading"
              >
                {{ wideReading ? '显示关联栏' : '↔ 宽屏看表' }}
              </el-button>
              <a
                v-if="detail.meta.external_path"
                :href="api.rawDownloadUrl(detail.meta.external_path)"
                download
                style="text-decoration: none;"
              >
                <el-button size="small" type="success" plain>下载原件</el-button>
              </a>
              <el-button
                size="small"
                type="primary"
                :loading="compiling"
                @click="handleRecompile"
              >
                {{ detail.meta.compiled ? '重新生成百科' : '生成百科' }}
              </el-button>
              <el-button size="small" type="danger" plain @click="handleDeleteCurrent">删除</el-button>
            </div>
          </div>
          <span v-else class="card-title">原始文件内容核对视图</span>
        </template>

        <div v-if="detail" class="center-body-flex">
          <div class="center-fixed-top">
            <!-- Superseded Historical Version Banner -->
            <el-alert
              v-if="detail.meta.version_status === 'superseded'"
              type="warning"
              show-icon
              :closable="false"
              style="margin-bottom: 10px;"
            >
              <template #title>
                该文件为历史归档版本（v{{ detail.meta.version_no || 1 }}，已于 {{ formatLocalMinute(detail.meta.superseded_at, '') }} 被新版替代，不参与日常检索与问答）
              </template>
              <el-button
                v-if="detail.meta.superseded_by"
                link
                type="primary"
                size="small"
                @click="selectRaw(detail.meta.superseded_by)"
              >
                点击查看最新替代版本 →
              </el-button>
            </el-alert>

            <!-- File Summary Strip -->
            <div class="info-strip">
              <span><strong>格式：</strong>{{ detail.meta.file_type }}</span>
              <span><strong>上传时间：</strong>{{ formatLocalDateTime(detail.meta.ingested_at) }}</span>
              <span v-if="detail.meta.excel_sheets">
                <strong>工作表：</strong>{{ detail.meta.excel_sheets.length }} 个 Sheet
              </span>
              <span v-if="detail.meta.page_count">
                <strong>页数：</strong>{{ detail.meta.page_count }} 页
              </span>
              <span v-if="detail.meta.slide_count">
                <strong>幻灯片：</strong>{{ detail.meta.slide_count }} 页
              </span>
            </div>

            <!-- Section / Sheet Filter + In-document Keyword Filter -->
            <div class="doc-toolbar">
              <el-input
                v-model="inDocKeyword"
                size="small"
                clearable
                placeholder="在当前原始文档内过滤关键词（如条款号/字段值）..."
                style="max-width: 340px;"
              />
              <div v-if="detail.sections.length" class="section-chips">
                <el-tag
                  size="small"
                  :effect="selectedSection === '' ? 'dark' : 'plain'"
                  style="cursor: pointer;"
                  @click="selectedSection = ''"
                >全部章节 ({{ detail.sections.length }})</el-tag>
                <el-tag
                  v-for="sec in detail.sections"
                  :key="sec"
                  size="small"
                  :effect="selectedSection === sec ? 'dark' : 'plain'"
                  style="cursor: pointer;"
                  @click="selectedSection = sec"
                >{{ sec }}</el-tag>
              </div>
            </div>
          </div>

          <!-- Rendered Raw Markdown (independent vertical & horizontal scroll) -->
          <div ref="rawContentRef" class="raw-content-box markdown-body" v-html="renderedRawBody" />
        </div>

        <el-empty v-else description="请从左侧选择一份原始文件，即可核对解析内容与关联生成的法规百科" :image-size="72" />
      </el-card>
    </section>

    <!-- Right Column: Independently Scrollable Derived Wiki Panel -->
    <aside v-if="!wideReading" class="raw-right-pane">
      <el-card shadow="never" class="pane-card">
        <template #header>
          <div class="flex-between">
            <span class="card-title">关联的法规百科</span>
            <el-tag v-if="detail" size="small" type="primary">
              {{ detail.derived_wiki_pages.length }} 篇
            </el-tag>
          </div>
        </template>

        <div v-if="detail" class="pane-scroll">
          <div style="font-size: 12px; color: #606266; margin-bottom: 10px;">
            以下法规百科基于本文件生成，点击可直接跳转核对：
          </div>
          <el-empty
            v-if="detail.derived_wiki_pages.length === 0"
            description="本文件尚未生成法规百科，可点击上方「生成百科」"
            :image-size="52"
          />
          <div
            v-for="wp in detail.derived_wiki_pages"
            :key="wp.path"
            class="lineage-card"
            @click="$emit('open-wiki', wp.path)"
          >
            <div class="lineage-title">{{ wp.title }}</div>
            <div style="display: flex; gap: 4px; flex-wrap: wrap; margin: 5px 0;">
              <el-tag size="small" type="info">{{ formatCategory(wp.category) }}</el-tag>
              <el-tag size="small" :type="wp.exclusive ? 'warning' : 'success'">
                {{ wp.exclusive ? '仅源自本文件' : `综合 ${wp.source_count} 份文件` }}
              </el-tag>
              <el-tag v-if="wp.contested" size="small" type="danger">存在口径差异</el-tag>
            </div>
            <div class="lineage-summary">{{ wp.summary }}</div>
          </div>
        </div>
        <el-empty v-else description="选择原始文件后查看关联百科列表" :image-size="56" />
      </el-card>
    </aside>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, type RawDetail, type RawItem, type RawSearchMatch } from '../api'
import { formatCategory } from '../utils/labels'
import { renderWikiMarkdown } from '../utils/markdown'
import { formatLocalDateTime, formatLocalMinute } from '../utils/time'

const props = defineProps<{ initialRawPath?: string }>()
const emit = defineEmits<{
  (e: 'refresh-status'): void
  (e: 'open-wiki', path: string): void
}>()

const rawContentRef = ref<HTMLElement | null>(null)
const catalogScrollRef = ref<HTMLElement | null>(null)
const rawList = ref<RawItem[]>([])
const nameFilter = ref('')
const typeFilter = ref('all')
const statusFilter = ref('all')
const showSuperseded = ref(false)
const rawPage = ref(1)
const rawPageSize = 20
const globalSearch = ref('')
const searching = ref(false)
const searchResults = ref<RawSearchMatch[] | null>(null)
const searchTotalFiles = ref(0)
const searchTruncated = ref(false)

const selectedPath = ref('')
const detail = ref<RawDetail | null>(null)
const detailLoading = ref(false)
const compiling = ref(false)
const selectedSection = ref('')
const inDocKeyword = ref('')
const wideReading = ref(false)

const filteredList = computed(() => {
  const kw = nameFilter.value.trim().toLowerCase()
  return rawList.value.filter((item) => {
    if (typeFilter.value !== 'all') {
      if (typeFilter.value === 'text') {
        if (!['md', 'txt'].includes(item.file_type)) return false
      } else if (item.file_type !== typeFilter.value) {
        return false
      }
    }
    if (statusFilter.value === 'compiled' && !item.compiled) return false
    if (statusFilter.value === 'pending' && item.compiled) return false
    if (kw) {
      const hay = `${item.original_filename} ${item.title} ${item.raw_path}`.toLowerCase()
      if (!hay.includes(kw)) return false
    }
    return true
  })
})

const pagedFilteredList = computed(() => {
  const start = (rawPage.value - 1) * rawPageSize
  return filteredList.value.slice(start, start + rawPageSize)
})

watch([nameFilter, typeFilter, statusFilter], () => {
  rawPage.value = 1
})

watch(rawPage, async () => {
  await nextTick()
  if (catalogScrollRef.value) catalogScrollRef.value.scrollTop = 0
})

watch(filteredList, (list) => {
  const maxPage = Math.max(1, Math.ceil(list.length / rawPageSize))
  if (rawPage.value > maxPage) rawPage.value = maxPage
})

const renderedRawBody = computed(() => {
  if (!detail.value) return ''
  let md = detail.value.body

  // Slice to selected ## section if chosen
  if (selectedSection.value) {
    const lines = md.split('\n')
    const out: string[] = []
    let capturing = false
    for (const line of lines) {
      if (line.trim().startsWith('## ')) {
        const heading = line.trim().slice(3).trim()
        if (heading === selectedSection.value) {
          capturing = true
          out.push(line)
        } else if (capturing) {
          break
        }
      } else if (capturing) {
        out.push(line)
      }
    }
    md = out.join('\n') || md
  }

  // Filter lines by in-document keyword while keeping table headers and section headings intact
  const kw = inDocKeyword.value.trim().toLowerCase()
  if (kw) {
    const lines = md.split('\n')
    const filtered: string[] = []
    for (let i = 0; i < lines.length; i++) {
      const l = lines[i]
      const trimmed = l.trim()
      const isHeading = trimmed.startsWith('#')
      const isTableHeader =
        trimmed.startsWith('|') && i + 1 < lines.length && lines[i + 1].trim().startsWith('| :')
      const isTableSep = trimmed.startsWith('| :') || trimmed.startsWith('|---')
      if (isHeading || isTableHeader || isTableSep || trimmed.toLowerCase().includes(kw)) {
        filtered.push(l)
      }
    }
    md = filtered.join('\n') || `_当前文档中未匹配到「${inDocKeyword.value}」_`
  }

  return renderWikiMarkdown(md)
})

async function loadRawList() {
  rawList.value = await api.listRaw(showSuperseded.value)
  if (!selectedPath.value && rawList.value.length > 0) {
    await selectRaw(props.initialRawPath || rawList.value[0].raw_path)
  }
}

async function selectRaw(rawPath: string, prefillKeyword = '') {
  selectedPath.value = rawPath
  selectedSection.value = ''
  inDocKeyword.value = prefillKeyword
  detailLoading.value = true
  try {
    detail.value = await api.getRawDetail(rawPath)
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || '读取原始资料详情失败')
  } finally {
    detailLoading.value = false
  }
}

async function runGlobalSearch() {
  const q = globalSearch.value.trim()
  if (!q) {
    clearGlobalSearch()
    return
  }
  searching.value = true
  try {
    const res = await api.searchRaw(q, 50, showSuperseded.value)
    searchResults.value = res.matches
    searchTotalFiles.value = res.total_matched_files ?? res.matches.length
    searchTruncated.value = Boolean(res.truncated)
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || '检索失败')
  } finally {
    searching.value = false
  }
}

function clearGlobalSearch() {
  globalSearch.value = ''
  searchResults.value = null
  searchTotalFiles.value = 0
  searchTruncated.value = false
}

async function handleRecompile() {
  if (!detail.value) return
  compiling.value = true
  try {
    const res = await api.compileSource(detail.value.raw_path)
    ElMessage.success(`百科生成完成，共写入 ${res.written_pages.length} 篇法规百科`)
    await loadRawList()
    await selectRaw(detail.value.raw_path)
    emit('refresh-status')
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || '百科生成失败')
  } finally {
    compiling.value = false
  }
}

async function handleDeleteCurrent() {
  if (!detail.value) return
  const targetPath = detail.value.raw_path
  const fname = detail.value.meta.original_filename || targetPath
  try {
    await ElMessageBox.confirm(
      `确认删除文件「${fname}」及对应原件吗？\n选择「删除并清理关联百科」将同时移除仅源自该文件的百科页面。`,
      '删除文件确认',
      {
        distinguishCancelAndClose: true,
        confirmButtonText: '删除并清理关联百科',
        cancelButtonText: '仅删原件',
        type: 'warning',
      }
    )
    const res = await api.deleteRaw(targetPath, true)
    ElMessage.success(`已删除原件并清理 ${res.removed_wiki.length} 篇关联百科（建议至「资料上传」刷新搜索索引）`)
    selectedPath.value = ''
    detail.value = null
    await loadRawList()
    emit('refresh-status')
  } catch (action: any) {
    if (action === 'cancel') {
      try {
        await api.deleteRaw(targetPath, false)
        ElMessage.success('已删除原始文件（保留既有法规百科）')
        selectedPath.value = ''
        detail.value = null
        await loadRawList()
        emit('refresh-status')
      } catch (err: any) {
        ElMessage.error(err?.response?.data?.detail || '删除失败')
      }
    }
  }
}

watch(selectedSection, async () => {
  await nextTick()
  if (rawContentRef.value) rawContentRef.value.scrollTop = 0
})

watch(
  () => props.initialRawPath,
  (val) => {
    if (val) selectRaw(val)
  }
)

onMounted(loadRawList)
</script>

<style scoped>
.raw-split-workspace {
  display: flex;
  gap: 16px;
  height: calc(100vh - 94px);
  overflow: hidden;
}
.raw-left-pane {
  width: 280px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.raw-center-pane {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.raw-right-pane {
  width: 270px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.pane-card {
  height: 100%;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.pane-card :deep(.el-card__header) {
  flex-shrink: 0;
  padding: 12px 14px;
}
.pane-card :deep(.el-card__body) {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding: 14px;
}
.left-fixed-controls {
  flex-shrink: 0;
  margin-bottom: 10px;
  padding-bottom: 10px;
  border-bottom: 1px solid #f0f2f5;
}
.pane-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding-right: 4px;
}
.center-body-flex {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.center-fixed-top {
  flex-shrink: 0;
}
.flex-between { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
.card-title { font-size: 14px; font-weight: 600; }
.raw-card {
  padding: 10px;
  border-radius: 8px;
  border: 1px solid #ebeef5;
  margin-bottom: 8px;
  cursor: pointer;
  background: #ffffff;
  transition: all 0.15s;
}
.raw-card:hover { border-color: #b3d8ff; background: #fafcff; }
.raw-card.active { border-color: #409eff; background: #ecf5ff; }
.raw-card.compact { padding: 8px 10px; margin-bottom: 6px; }
.left-pager {
  flex-shrink: 0;
  padding-top: 8px;
  border-top: 1px solid #f0f2f5;
  display: flex;
  justify-content: center;
}
.raw-card-title {
  font-size: 13px;
  font-weight: 600;
  color: #303133;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.raw-card-meta { display: flex; gap: 4px; flex-wrap: wrap; margin-top: 6px; }
.raw-card-time { font-size: 11px; color: #909399; margin-top: 4px; white-space: nowrap; }
.snippet-line {
  font-size: 12px;
  color: #606266;
  margin-top: 4px;
  line-height: 1.45;
  overflow: hidden;
  text-overflow: ellipsis;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}
.info-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  padding: 8px 12px;
  background: #f5f7fa;
  border-radius: 6px;
  font-size: 12px;
  color: #606266;
  margin-bottom: 10px;
}
.doc-toolbar {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 10px;
}
.section-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  max-height: 74px;
  overflow-y: auto;
}
.raw-content-box {
  flex: 1;
  min-height: 0;
  overflow: auto;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  padding: 14px;
  background: #ffffff;
}
.lineage-card {
  padding: 10px;
  border-radius: 8px;
  border: 1px solid #ebeef5;
  background: #fafcff;
  margin-bottom: 8px;
  cursor: pointer;
  transition: all 0.15s;
}
.lineage-card:hover { border-color: #409eff; background: #ecf5ff; }
.lineage-title { font-size: 13px; font-weight: 600; color: #409eff; }
.lineage-summary { font-size: 12px; color: #606266; line-height: 1.5; }

@media (max-width: 1380px) {
  .raw-left-pane {
    width: 248px;
  }
  .raw-right-pane {
    width: 230px;
  }
}

@media (max-width: 1200px), (max-height: 620px) {
  .raw-split-workspace {
    flex-direction: column;
    height: auto;
    overflow: visible;
  }
  .raw-left-pane,
  .raw-right-pane {
    width: 100%;
  }
  .pane-card {
    height: auto;
  }
  .raw-left-pane .pane-scroll {
    max-height: 320px;
  }
  .raw-content-box {
    max-height: 520px;
  }
}
</style>
