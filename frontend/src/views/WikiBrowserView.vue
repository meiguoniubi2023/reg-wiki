<template>
  <div class="wiki-split-workspace">
    <!-- Left Pane: Fixed Header + Filter + Virtual-Scrolled Directory Tree (1000+ pages ready) -->
    <aside class="wiki-left-pane">
      <el-card shadow="never" class="pane-card">
        <template #header>
          <div class="flex-between">
            <span class="card-title">法规百科目录 ({{ pages.length }})</span>
            <el-button size="small" @click="loadTree">刷新</el-button>
          </div>
        </template>

        <div class="left-controls">
          <div style="display: flex; gap: 6px; flex-wrap: wrap;">
            <el-button size="small" type="warning" plain :loading="lintLoading" @click="handleLint(false)">
              结构质检
            </el-button>
            <el-button size="small" type="danger" plain :loading="lintLoading" @click="handleLint(true)">
              AI 矛盾深度巡检
            </el-button>
          </div>
          <el-input
            v-model="treeFilter"
            size="small"
            clearable
            placeholder="搜百科标题或口语别名..."
          />
          <div class="status-pills">
            <el-tag
              size="small"
              :effect="statusFilter === 'all' ? 'dark' : 'plain'"
              style="cursor: pointer;"
              @click="statusFilter = 'all'"
            >全部 ({{ pages.length }})</el-tag>
            <el-tag
              v-if="staleCount > 0"
              size="small"
              type="warning"
              :effect="statusFilter === 'stale' ? 'dark' : 'plain'"
              style="cursor: pointer;"
              @click="statusFilter = 'stale'"
            >待重编 ({{ staleCount }})</el-tag>
            <el-tag
              size="small"
              type="danger"
              :effect="statusFilter === 'contested' ? 'dark' : 'plain'"
              style="cursor: pointer;"
              @click="statusFilter = 'contested'"
            >矛盾 ({{ contestedCount }})</el-tag>
            <el-tag
              size="small"
              type="info"
              :effect="statusFilter === 'repealed' ? 'dark' : 'plain'"
              style="cursor: pointer;"
              @click="statusFilter = 'repealed'"
            >废止 ({{ repealedCount }})</el-tag>
          </div>
        </div>

        <div ref="treeContainerRef" class="pane-scroll tree-scroll">
          <el-tree-v2
            ref="treeRef"
            :key="treeRenderKey"
            :data="filteredTreeData"
            :props="treeProps"
            :height="treeHeight"
            :item-size="30"
            :default-expanded-keys="activeExpandedKeys"
            highlight-current
            :current-node-key="currentPath"
            @node-click="onNodeClick"
          >
            <template #default="{ node }">
              <div class="tree-node-row">
                <span class="tree-label" :title="node.data.label">{{ node.data.label }}</span>
                <el-tag v-if="node.data.stale_source_updated" type="warning" size="small">待重编</el-tag>
                <el-tag v-else-if="node.data.contested" type="danger" size="small">矛盾</el-tag>
                <el-tag v-else-if="node.data.status === 'repealed'" type="info" size="small">废止</el-tag>
              </div>
            </template>
          </el-tree-v2>
        </div>
      </el-card>
    </aside>

    <!-- Right Pane: Pinned Header Actions + Structured Overview or Independently Scrollable Viewer/Editor -->
    <section class="wiki-right-pane">
      <el-card shadow="never" class="pane-card">
        <template #header>
          <div class="flex-between">
            <div style="min-width: 0; flex: 1;">
              <span class="card-title">
                {{ isOverviewActive ? '法规百科总览' : (currentTitle || currentPath) }}
              </span>
              <div class="path-subtitle" :title="currentPath">
                {{ currentPath }}
              </div>
            </div>
            <div style="display: flex; gap: 8px; flex-shrink: 0;">
              <el-button
                v-if="currentPath === 'wiki/index.md' && !editMode"
                size="small"
                plain
                @click="showRawIndexMd = !showRawIndexMd"
              >
                {{ showRawIndexMd ? '返回分页总览' : '查看原始 index.md' }}
              </el-button>
              <template v-if="!editMode">
                <el-button size="small" @click="enterEditMode">在线编辑</el-button>
                <el-button
                  v-if="canDeleteCurrent"
                  size="small"
                  type="danger"
                  plain
                  @click="handleDeleteWikiPage"
                >
                  删除页面
                </el-button>
              </template>
              <template v-else>
                <el-button size="small" @click="cancelEditMode">取消</el-button>
                <el-button size="small" type="primary" :loading="saving" @click="handleSave">
                  保存并刷新索引
                </el-button>
              </template>
            </div>
          </div>
        </template>

        <!-- Edit Mode: Adaptive Full-Height Editor -->
        <div v-if="editMode" class="editor-fill-wrap">
          <textarea
            v-model="rawEditorContent"
            class="full-height-editor"
            spellcheck="false"
          />
        </div>

        <!-- Structured Paginated Overview Mode for wiki/index.md (Fast even at 1,000+ wiki pages) -->
        <div v-else-if="isOverviewActive" class="overview-wrap">
          <div class="overview-toolbar">
            <div class="overview-tabs">
              <el-tag
                size="small"
                :effect="overviewCat === 'all' ? 'dark' : 'plain'"
                style="cursor: pointer;"
                @click="overviewCat = 'all'"
              >全部 ({{ pages.length }})</el-tag>
              <el-tag
                v-for="[cat, label] in Object.entries(CAT_LABELS)"
                :key="cat"
                size="small"
                type="info"
                :effect="overviewCat === cat ? 'dark' : 'plain'"
                style="cursor: pointer;"
                @click="overviewCat = cat"
              >{{ label }} ({{ categoryCounts[cat] || 0 }})</el-tag>
            </div>
            <el-input
              v-model="overviewQuery"
              size="small"
              clearable
              placeholder="按标题、别名或摘要搜索百科..."
              style="max-width: 280px;"
            />
          </div>

          <div ref="overviewScrollRef" class="pane-scroll overview-scroll">
            <el-empty v-if="filteredOverviewPages.length === 0" description="暂无符合条件的法规百科" :image-size="60" />
            <div
              v-for="p in pagedOverviewPages"
              :key="p.path"
              class="overview-card"
              @click="openFile(p.path)"
            >
              <div class="flex-between">
                <span class="overview-card-title">{{ p.title }}</span>
                <div style="display: flex; gap: 4px; flex-wrap: wrap;">
                  <el-tag size="small" type="info">{{ formatType(p.type || p.category) }}</el-tag>
                  <el-tag v-if="p.stale_source_updated" size="small" type="warning" effect="dark">待重编（原件已更新）</el-tag>
                  <el-tag v-else-if="p.contested" size="small" type="danger">口径差异</el-tag>
                  <el-tag v-else-if="p.status !== 'active'" size="small" type="warning">{{ formatStatus(p.status) }}</el-tag>
                  <el-tag size="small" type="success" effect="plain">{{ p.sources.length }} 份原件</el-tag>
                </div>
              </div>
              <div v-if="p.aliases.length" class="overview-card-aliases">
                别名：{{ p.aliases.slice(0, 6).join(' · ') }}
              </div>
              <div class="overview-card-summary">{{ p.summary }}</div>
            </div>
          </div>

          <div v-if="filteredOverviewPages.length > overviewPageSize" class="overview-pager">
            <el-pagination
              v-model:current-page="overviewPage"
              v-model:page-size="overviewPageSize"
              :page-sizes="[15, 30, 50]"
              :total="filteredOverviewPages.length"
              layout="total, sizes, prev, pager, next"
              small
              background
            />
          </div>
        </div>

        <!-- Rendered Document View: Independently Scrollable Reading Pane -->
        <div v-else ref="viewerScrollRef" class="pane-scroll viewer-scroll">
          <!-- Frontmatter Meta Bar -->
          <div v-if="Object.keys(currentMeta).length" class="meta-bar">
            <el-tag v-if="currentMeta.type" size="small" type="primary">分类：{{ formatType(currentMeta.type) }}</el-tag>
            <el-tag
              v-if="currentMeta.stale_source_updated"
              size="small"
              type="warning"
              effect="dark"
            >状态：待重编（原件已更新）</el-tag>
            <el-tag
              v-else-if="currentMeta.status"
              size="small"
              :type="currentMeta.status === 'active' ? 'success' : 'danger'"
            >状态：{{ formatStatus(currentMeta.status) }}</el-tag>
            <el-tag v-if="currentMeta.confidence" size="small" type="warning">可信度：{{ formatConfidence(currentMeta.confidence) }}</el-tag>
            <el-tag v-if="currentMeta.contested" size="small" type="danger">⚠ 存在口径差异</el-tag>
            <el-tag v-if="currentMeta.updated" size="small" type="info">更新：{{ currentMeta.updated }}</el-tag>

            <div v-if="currentMeta.aliases && currentMeta.aliases.length" class="meta-subrow">
              <strong>常见口语 / 简称：</strong>
              <el-tag v-for="a in currentMeta.aliases" :key="a" size="small" effect="plain" style="margin-right: 4px;">
                {{ a }}
              </el-tag>
            </div>
            <div v-if="currentMeta.sources && currentMeta.sources.length" class="meta-subrow">
              <strong>引用原件 ({{ currentMeta.sources.length }})：</strong>
              <el-button
                v-for="s in visibleSources"
                :key="s"
                link
                type="primary"
                size="small"
                @click="openRawSource(s)"
              >
                {{ s }}
              </el-button>
              <el-button
                v-if="currentMeta.sources.length > 5"
                link
                type="info"
                size="small"
                @click="showAllSources = !showAllSources"
              >
                {{ showAllSources ? '收起' : `展开其余 ${currentMeta.sources.length - 5} 份` }}
              </el-button>
            </div>
          </div>

          <!-- Stale Source Warning Banner (when raw file superseded but wiki not yet recompiled) -->
          <el-alert
            v-if="currentMeta.stale_source_updated"
            type="warning"
            show-icon
            :closable="false"
            style="margin-bottom: 14px;"
          >
            <template #title>
              关联原件已更新为新版（{{ currentMeta.stale_replaced_by || '最新现行版' }}），当前百科正文尚未重编
            </template>
            <div style="font-size: 12px; line-height: 1.6;">
              下方正文仍为旧版原件编译内容（可能保留旧数据）。重编完成前，员工前台与后台问答已自动跳过本页旧正文并直读新版原件；建议前往「资料导入与生成」重新编译新版原件以同步本页正文。
            </div>
          </el-alert>

          <!-- Rendered Markdown with Clickable [[Wikilink]] -->
          <div
            class="markdown-body"
            v-html="renderWikiMarkdown(displayMarkdown)"
            @click="handleMarkdownClick"
          />
        </div>
      </el-card>
    </section>

    <!-- Raw Source Inspection Drawer -->
    <el-drawer
      v-model="rawDrawerVisible"
      :title="`溯源原始资料：${rawDrawerPath}`"
      :size="rawDrawerWide ? 'min(1200px, 95vw)' : 'min(820px, 92vw)'"
    >
      <div style="margin-bottom: 12px; display: flex; gap: 8px; flex-wrap: wrap; align-items: center;">
        <a v-if="rawDrawerMeta.external_path" :href="api.rawDownloadUrl(rawDrawerMeta.external_path)" target="_blank" style="text-decoration: none;">
          <el-button type="primary" size="small">下载原始文件 ({{ rawDrawerMeta.original_filename || rawDrawerMeta.external_path }})</el-button>
        </a>
        <el-button size="small" @click="rawDrawerVisible = false; $emit('open-raw', rawDrawerPath)">
          在原始文件库中打开 ↗
        </el-button>
        <el-button size="small" plain @click="rawDrawerWide = !rawDrawerWide">
          {{ rawDrawerWide ? '还原宽度' : '↔ 宽屏阅读' }}
        </el-button>
      </div>
      <div class="markdown-body" v-html="renderWikiMarkdown(rawDrawerContent)" />
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, type WikiPageMeta } from '../api'
import { formatConfidence, formatStatus, formatType } from '../utils/labels'
import { renderWikiMarkdown } from '../utils/markdown'

interface WikiTreeNode {
  label: string
  path: string
  isFile: boolean
  status?: string
  contested?: boolean
  stale_source_updated?: boolean
  children?: WikiTreeNode[]
}

const props = defineProps<{ initialPath?: string }>()
const emit = defineEmits<{
  (e: 'refresh-status'): void
  (e: 'open-raw', path: string): void
}>()

const treeRef = ref<any>(null)
const treeContainerRef = ref<HTMLElement | null>(null)
const viewerScrollRef = ref<HTMLElement | null>(null)
const overviewScrollRef = ref<HTMLElement | null>(null)
const treeHeight = ref(520)
let resizeObserver: ResizeObserver | null = null

const treeProps = {
  value: 'path',
  label: 'label',
  children: 'children',
}

const treeFilter = ref('')
const statusFilter = ref<'all' | 'stale' | 'contested' | 'repealed'>('all')
const pages = ref<WikiPageMeta[]>([])
const logs = ref<Array<{ name: string; path: string; content: string }>>([])

const currentPath = ref('wiki/index.md')
const currentTitle = ref('wiki/index.md')
const currentMeta = ref<Record<string, any>>({})
const currentBody = ref('')
const savedFileContent = ref('')
const rawEditorContent = ref('')
const editMode = ref(false)
const showRawIndexMd = ref(false)
const showAllSources = ref(false)
const saving = ref(false)
const lintLoading = ref(false)

// Structured overview state for wiki/index.md
const overviewCat = ref('all')
const overviewQuery = ref('')
const overviewPage = ref(1)
const overviewPageSize = ref(15)

const rawDrawerVisible = ref(false)
const rawDrawerWide = ref(false)
const rawDrawerPath = ref('')
const rawDrawerContent = ref('')
const rawDrawerMeta = ref<Record<string, any>>({})

const CAT_LABELS: Record<string, string> = {
  summaries: '📄 来源摘要',
  entities: '📘 法规与主体',
  concepts: '💡 合规概念',
  comparisons: '⚖️ 条款对比',
  syntheses: '🧩 实操指南',
}

const isOverviewActive = computed(
  () => currentPath.value === 'wiki/index.md' && !editMode.value && !showRawIndexMd.value
)

const staleCount = computed(() => pages.value.filter((p) => p.stale_source_updated).length)
const contestedCount = computed(() => pages.value.filter((p) => p.contested).length)
const repealedCount = computed(() => pages.value.filter((p) => p.status === 'repealed').length)

const categoryCounts = computed(() => {
  const counts: Record<string, number> = {}
  for (const p of pages.value) {
    counts[p.category] = (counts[p.category] || 0) + 1
  }
  return counts
})

const displayMarkdown = computed(() =>
  Object.keys(currentMeta.value).length ? currentBody.value : rawEditorContent.value
)

const visibleSources = computed(() => {
  const list = (currentMeta.value.sources || []) as string[]
  return showAllSources.value ? list : list.slice(0, 5)
})

const canDeleteCurrent = computed(() =>
  ['summaries', 'entities', 'concepts', 'comparisons', 'syntheses'].some((c) =>
    currentPath.value.startsWith(`wiki/${c}/`)
  )
)

const hasActiveTreeFilter = computed(
  () => Boolean(treeFilter.value.trim()) || statusFilter.value !== 'all'
)

const filteredTreeData = computed<WikiTreeNode[]>(() => {
  const kw = treeFilter.value.trim().toLowerCase()
  const st = statusFilter.value

  const controlNodes: WikiTreeNode[] = [
    { label: '🗂️ 百科总目录', path: 'wiki/index.md', isFile: true },
    { label: '🛡️ 质检问题清单', path: 'wiki/error_book.md', isFile: true },
    { label: '📐 AI 整理规范', path: 'SCHEMA.md', isFile: true },
  ].filter((n) => st === 'all' && (!kw || n.label.toLowerCase().includes(kw)))

  const catNodes: WikiTreeNode[] = []
  for (const [cat, label] of Object.entries(CAT_LABELS)) {
    const children: WikiTreeNode[] = pages.value
      .filter((p) => {
        if (p.category !== cat) return false
        if (st === 'stale' && !p.stale_source_updated) return false
        if (st === 'contested' && !p.contested) return false
        if (st === 'repealed' && p.status !== 'repealed') return false
        if (kw) {
          const hay = `${p.title} ${(p.aliases || []).join(' ')}`.toLowerCase()
          if (!hay.includes(kw)) return false
        }
        return true
      })
      .map((p) => ({
        label: p.title,
        path: p.path,
        isFile: true,
        status: p.status,
        contested: p.contested,
        stale_source_updated: p.stale_source_updated,
      }))
    if (hasActiveTreeFilter.value && children.length === 0) continue
    catNodes.push({
      label: `${label} (${children.length})`,
      path: `dir:${cat}`,
      isFile: false,
      children,
    })
  }

  const out: WikiTreeNode[] = []
  if (controlNodes.length > 0) {
    out.push({ label: '总览与质检规则', path: 'dir:control', isFile: false, children: controlNodes })
  }
  out.push(...catNodes)

  if (st === 'all') {
    const logChildren: WikiTreeNode[] = logs.value
      .filter((l) => !kw || l.name.toLowerCase().includes(kw))
      .map((l) => ({ label: l.name, path: l.path, isFile: true }))
    if (!kw || logChildren.length > 0) {
      out.push({
        label: `🕒 操作记录 (${logChildren.length})`,
        path: 'dir:log',
        isFile: false,
        children: logChildren,
      })
    }
  }
  return out
})

// Default collapsed for 5 categories; auto-expand matching categories when filtering
const activeExpandedKeys = computed(() => {
  if (hasActiveTreeFilter.value) {
    return filteredTreeData.value.map((n) => n.path)
  }
  return ['dir:control']
})

const treeRenderKey = computed(() =>
  hasActiveTreeFilter.value
    ? `filter:${statusFilter.value}:${treeFilter.value.trim().toLowerCase()}:${pages.value.length}`
    : `default:${pages.value.length}`
)

const filteredOverviewPages = computed(() => {
  const kw = overviewQuery.value.trim().toLowerCase()
  return pages.value.filter((p) => {
    if (overviewCat.value !== 'all' && p.category !== overviewCat.value) return false
    if (kw) {
      const hay = `${p.title} ${(p.aliases || []).join(' ')} ${p.summary || ''}`.toLowerCase()
      if (!hay.includes(kw)) return false
    }
    return true
  })
})

const pagedOverviewPages = computed(() => {
  const start = (overviewPage.value - 1) * overviewPageSize.value
  return filteredOverviewPages.value.slice(start, start + overviewPageSize.value)
})

watch([overviewCat, overviewQuery], () => {
  overviewPage.value = 1
})

watch(overviewPage, async () => {
  await nextTick()
  if (overviewScrollRef.value) overviewScrollRef.value.scrollTop = 0
})

async function loadTree() {
  const [p, l] = await Promise.all([api.listWikiPages(), api.listLogs()])
  pages.value = p
  logs.value = l
}

async function openFile(path: string) {
  try {
    const data = await api.readFile(path)
    currentPath.value = data.path
    currentMeta.value = data.meta || {}
    currentBody.value = data.body || ''
    savedFileContent.value = data.content || ''
    rawEditorContent.value = data.content || ''
    currentTitle.value = data.meta?.title || data.path
    editMode.value = false
    showAllSources.value = false
    if (path === 'wiki/index.md') {
      showRawIndexMd.value = false
    }
    await nextTick()
    if (viewerScrollRef.value) {
      viewerScrollRef.value.scrollTop = 0
    }
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || `无法打开文件：${path}`)
  }
}

function enterEditMode() {
  rawEditorContent.value = savedFileContent.value
  editMode.value = true
}

function cancelEditMode() {
  rawEditorContent.value = savedFileContent.value
  editMode.value = false
}

async function confirmLeaveDirtyEditor(): Promise<boolean> {
  if (!editMode.value || rawEditorContent.value === savedFileContent.value) {
    return true
  }
  try {
    await ElMessageBox.confirm(
      '当前页面有未保存的编辑内容，切换页面将放弃修改，是否继续？',
      '放弃未保存修改',
      { type: 'warning', confirmButtonText: '放弃并切换', cancelButtonText: '继续编辑' }
    )
    rawEditorContent.value = savedFileContent.value
    editMode.value = false
    return true
  } catch {
    return false
  }
}

async function onNodeClick(data: WikiTreeNode) {
  if (data.isFile && data.path !== currentPath.value) {
    if (!(await confirmLeaveDirtyEditor())) return
    openFile(data.path)
  }
}

function handleMarkdownClick(e: MouseEvent) {
  const target = e.target as HTMLElement | null
  const linkEl = target?.closest('[data-wikilink]') as HTMLElement | null
  if (!linkEl) return
  const title = linkEl.getAttribute('data-wikilink')
  if (!title) return
  const found = pages.value.find((p) => p.title === title)
  if (found) {
    openFile(found.path)
  } else {
    ElMessage.warning(`未找到百科「${title}」（可能链接已失效，可点击上方「结构质检」排查）`)
  }
}

async function openRawSource(rawPath: string) {
  try {
    const data = await api.readFile(rawPath)
    rawDrawerPath.value = data.path
    rawDrawerMeta.value = data.meta || {}
    rawDrawerContent.value = data.body || data.content
    rawDrawerVisible.value = true
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || `无法打开原始文件：${rawPath}`)
  }
}

async function handleSave() {
  saving.value = true
  try {
    await api.saveFile(currentPath.value, rawEditorContent.value)
    ElMessage.success('已保存修改')
    editMode.value = false
    await loadTree()
    await openFile(currentPath.value)
    emit('refresh-status')
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

async function handleDeleteWikiPage() {
  try {
    await ElMessageBox.confirm(
      `确认删除百科页面「${currentTitle.value}」吗？删除后系统将自动更新目录索引并重新质检。`,
      '删除百科确认',
      { confirmButtonText: '确认删除', cancelButtonText: '取消', type: 'warning' }
    )
    const res = await api.deleteWikiPage(currentPath.value)
    ElMessage.success(`已删除「${res.title}」（当前待核查质检问题 ${res.lint_issue_count} 项）`)
    await loadTree()
    await openFile('wiki/index.md')
    emit('refresh-status')
  } catch (err: any) {
    if (err !== 'cancel' && err !== 'close') {
      ElMessage.error(err?.response?.data?.detail || '删除失败')
    }
  }
}

async function handleLint(useLlm: boolean) {
  lintLoading.value = true
  try {
    const res = await api.runLint(useLlm)
    ElMessage.success(`质检完成：基础结构问题 ${res.issue_count} 项，AI 内容核查发现 ${res.semantic_notes.length} 项`)
    await loadTree()
    await openFile('wiki/error_book.md')
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || '质检失败')
  } finally {
    lintLoading.value = false
  }
}

function measureTreeHeight() {
  if (treeContainerRef.value) {
    const h = treeContainerRef.value.clientHeight
    if (h >= 180) treeHeight.value = h
  }
}

watch(
  () => props.initialPath,
  (val) => {
    if (val) openFile(val)
  }
)

onMounted(async () => {
  await nextTick()
  measureTreeHeight()
  if (typeof ResizeObserver !== 'undefined' && treeContainerRef.value) {
    resizeObserver = new ResizeObserver(measureTreeHeight)
    resizeObserver.observe(treeContainerRef.value)
  }
  await loadTree()
  await openFile(props.initialPath || 'wiki/index.md')
})

onUnmounted(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
})
</script>

<style scoped>
.wiki-split-workspace {
  display: flex;
  gap: 16px;
  height: calc(100vh - 94px);
  overflow: hidden;
}
.wiki-left-pane {
  width: 310px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.wiki-right-pane {
  flex: 1;
  min-width: 0;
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
  padding: 12px 16px;
}
.pane-card :deep(.el-card__body) {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding: 14px 16px;
}
.left-controls {
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 10px;
  padding-bottom: 10px;
  border-bottom: 1px solid #f0f2f5;
}
.status-pills {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}
.status-pills :deep(.el-tag) {
  padding: 0 6px;
}
.pane-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}
.tree-scroll {
  overflow: hidden;
}
.viewer-scroll {
  padding-right: 6px;
}
.overview-wrap {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.overview-toolbar {
  flex-shrink: 0;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
  padding-bottom: 10px;
  border-bottom: 1px solid #f0f2f5;
}
.overview-tabs {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.overview-scroll {
  padding-right: 4px;
}
.overview-card {
  padding: 11px 14px;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  margin-bottom: 8px;
  background: #ffffff;
  cursor: pointer;
  transition: all 0.14s;
}
.overview-card:hover {
  border-color: #409eff;
  background: #fafcff;
}
.overview-card-title {
  font-size: 14px;
  font-weight: 600;
  color: #1f2937;
}
.overview-card-aliases {
  font-size: 12px;
  color: #409eff;
  margin-top: 4px;
}
.overview-card-summary {
  font-size: 12.5px;
  color: #606266;
  margin-top: 4px;
  line-height: 1.55;
}
.overview-pager {
  flex-shrink: 0;
  padding-top: 10px;
  border-top: 1px solid #f0f2f5;
  display: flex;
  justify-content: flex-end;
}
.editor-fill-wrap {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.full-height-editor {
  flex: 1;
  width: 100%;
  min-height: 240px;
  resize: none;
  padding: 12px 14px;
  border: 1px solid #dcdfe6;
  border-radius: 6px;
  font-family: ui-monospace, Menlo, Consolas, monospace;
  font-size: 13px;
  line-height: 1.65;
  color: #303133;
  outline: none;
  box-sizing: border-box;
}
.full-height-editor:focus {
  border-color: #409eff;
}
.path-subtitle {
  font-size: 12px;
  color: #909399;
  font-family: monospace;
  margin-top: 2px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.flex-between { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
.card-title { font-size: 14px; font-weight: 600; }
.tree-node-row { display: flex; align-items: center; gap: 6px; width: 100%; overflow: hidden; }
.tree-label { font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.meta-bar {
  padding: 10px 12px;
  background: #f5f7fa;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  margin-bottom: 14px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
.meta-bar :deep(.el-tag) {
  font-weight: 500;
}
.meta-bar :deep(.el-tag--info) {
  color: #475569;
  border-color: #cbd5e1;
}
.meta-bar :deep(.el-tag--plain) {
  background: #ffffff;
  color: #334155;
  border-color: #cbd5e1;
}
.meta-subrow { width: 100%; font-size: 12px; color: #606266; margin-top: 4px; }

@media (max-width: 1320px) {
  .wiki-left-pane {
    width: 268px;
  }
}

@media (max-width: 1100px), (max-height: 620px) {
  .wiki-split-workspace {
    flex-direction: column;
    height: auto;
    overflow: visible;
  }
  .wiki-left-pane {
    width: 100%;
  }
  .pane-card {
    height: auto;
  }
  .tree-scroll {
    height: 340px;
  }
  .full-height-editor {
    min-height: 360px;
  }
}
</style>
