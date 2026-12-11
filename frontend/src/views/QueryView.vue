<template>
  <el-row :gutter="16">
    <!-- Left: Colloquial Query Input & Grounded Answer -->
    <el-col :xs="24" :lg="15">
      <el-card shadow="never" class="mb-16">
        <template #header>
          <div class="flex-between">
            <span class="card-title">问答效果测试（管理员诊断视图）</span>
            <el-checkbox v-model="includeRepealed">包含已废止法规</el-checkbox>
          </div>
        </template>

        <el-input
          v-model="question"
          type="textarea"
          :rows="3"
          placeholder="请输入业务口语化问题，例如：给外包测试环境导一份脱敏客户手机号能直接发吗？"
          @keydown.ctrl.enter="handleQuery"
        />

        <div class="flex-between" style="margin-top: 10px;">
          <span style="font-size: 12px; color: #909399;">
            Ctrl + Enter 发送 · 严格以内部 Wiki 为主依据，输出可点击 [[Wikilink]] 引用
          </span>
          <el-button type="primary" :loading="loading" @click="handleQuery">
            智能检索分析
          </el-button>
        </div>
      </el-card>

      <!-- Query Result -->
      <el-card v-if="result" shadow="never" class="mb-16">
        <template #header>
          <div class="flex-between">
            <span class="card-title">问答结果（点击正文蓝色引用标签可查看依据与原件）</span>
            <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
              <el-tag size="small" type="info">
                参考上下文：{{ result.used_tokens }} / {{ result.token_budget }} 词元
              </el-tag>
              <el-button
                v-if="canWriteback"
                size="small"
                type="success"
                plain
                @click="writebackVisible = true"
              >
                沉淀为专题百科 ↗
              </el-button>
            </div>
          </div>
        </template>

        <!-- Colloquial Rewrite Summary -->
        <div class="rewrite-box">
          <div><strong>口语规范化意图：</strong>{{ result.rewrite?.normalized_intent }}</div>
          <div style="margin-top: 4px;">
            <strong>扩展检索词：</strong>
            <el-tag v-for="q in (result.rewrite?.search_queries || [])" :key="q" size="small" effect="plain" style="margin-right: 4px;">
              {{ q }}
            </el-tag>
          </div>
        </div>

        <!-- Answer Markdown -->
        <div
          class="markdown-body"
          v-html="renderWikiMarkdown(result.answer)"
          @click="handleAnswerClick"
        />
      </el-card>

      <!-- Layer 1 Raw Structured Drill-Down Evidence (Exact Excel / Table Rows) -->
      <el-card v-if="result && result.raw_drilldown?.hits?.length" shadow="never" class="mb-16">
        <template #header>
          <div class="flex-between">
            <span class="card-title">原始台账精准匹配行（跨表核对）</span>
            <div style="display: flex; gap: 6px; flex-wrap: wrap;">
              <el-tag
                v-for="c in (result.raw_drilldown.anchors?.clauses || [])"
                :key="'c-' + c"
                size="small"
                type="success"
              >条款锚点：Art.{{ c }} / 第{{ c }}条</el-tag>
              <el-tag
                v-for="cid in (result.raw_drilldown.anchors?.code_ids || [])"
                :key="'id-' + cid"
                size="small"
                type="warning"
              >编号锚点：{{ cid }}</el-tag>
            </div>
          </div>
        </template>

        <div v-for="(hit, idx) in result.raw_drilldown.hits" :key="idx" style="margin-bottom: 14px;">
          <div class="flex-between" style="font-size: 12px; margin-bottom: 6px;">
            <span>
              <strong>{{ hit.original_filename }}</strong> ·
              <el-tag size="small" type="primary">{{ hit.section }}</el-tag>
              <template v-if="hit.kind === 'passage' || (!hit.header && hit.content)">
                （原文法条段落{{ hit.truncated ? '，已截断' : '' }}）
              </template>
              <template v-else>
                （{{ hit.truncated ? `共命中 ${hit.total_matched} 行，已展示前 ${hit.row_count} 行` : `命中 ${hit.row_count} 行` }}）
              </template>
            </span>
            <a
              v-if="hit.external_path"
              :href="api.rawDownloadUrl(hit.external_path)"
              target="_blank"
              style="color: #409eff; text-decoration: none;"
            >下载原件 ↗</a>
          </div>
          <div
            v-if="hit.kind === 'passage' || (!hit.header && hit.content)"
            class="markdown-body"
            style="overflow: auto; max-height: 360px; border: 1px solid #ebeef5; border-radius: 6px; padding: 10px;"
            v-html="renderWikiMarkdown(hit.content || '')"
          />
          <RawTableEvidenceViewer
            v-else
            :header="hit.header"
            :rows="hit.rows"
          />
        </div>
      </el-card>

      <!-- Retrieval Diagnostics Table -->
      <el-card v-if="result && result.retrieved_pages?.length" shadow="never">
        <template #header>
          <span class="card-title">检索引擎命中明细（关键词 + 语义向量 + 关联扩展）</span>
        </template>

        <el-table :data="result.retrieved_pages" size="small" stripe>
          <el-table-column prop="title" label="法规百科" min-width="160">
            <template #default="{ row }">
              <el-button link type="primary" @click="inspectPage(row)">{{ row.title }}</el-button>
            </template>
          </el-table-column>
          <el-table-column prop="category" label="分类" width="110">
            <template #default="{ row }">
              <el-tag size="small" type="info">{{ formatCategory(row.category) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="关键词排名" width="84">
            <template #default="{ row }">{{ row.diagnostics?.bm25_rank ?? '-' }}</template>
          </el-table-column>
          <el-table-column label="语义排名" width="76">
            <template #default="{ row }">{{ row.diagnostics?.vector_rank ?? '-' }}</template>
          </el-table-column>
          <el-table-column label="目录直达" width="76">
            <template #default="{ row }">
              <el-tag v-if="row.diagnostics?.index_routed" size="small" type="success">命中</el-tag>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column label="关联扩展" width="82">
            <template #default="{ row }">
              <el-tag v-if="row.diagnostics?.graph_hop > 0" size="small" type="warning">
                {{ row.diagnostics.graph_hop }} 跳关联
              </el-tag>
              <span v-else>直接命中</span>
            </template>
          </el-table-column>
          <el-table-column prop="rrf_score" label="综合分" width="80" />
        </el-table>
      </el-card>
    </el-col>

    <!-- Right: Citation Provenance Panel -->
    <el-col :xs="24" :lg="9">
      <el-card shadow="never" style="position: sticky; top: 16px;">
        <template #header>
          <div class="flex-between">
            <span class="card-title">引用依据核对</span>
            <el-button v-if="inspectedPage" link type="primary" size="small" @click="$emit('open-wiki', inspectedPage.path)">
              查看百科详情 ↗
            </el-button>
          </div>
        </template>

        <div v-if="inspectedPage">
          <div style="margin-bottom: 10px;">
            <strong style="font-size: 15px;">{{ inspectedPage.title }}</strong>
            <div style="margin-top: 6px; display: flex; gap: 6px; flex-wrap: wrap;">
              <el-tag size="small">{{ formatCategory(inspectedPage.category) }}</el-tag>
              <el-tag size="small" :type="inspectedPage.status === 'active' ? 'success' : 'danger'">
                {{ formatStatus(inspectedPage.status) }}
              </el-tag>
              <el-tag size="small" type="warning">可信度：{{ formatConfidence(inspectedPage.confidence) }}</el-tag>
              <el-tag v-if="inspectedPage.contested" size="small" type="danger">⚠ 存在口径差异</el-tag>
            </div>
          </div>

          <!-- Raw Original Sources -->
          <div v-if="inspectedPage.resolved_sources?.length" class="source-box">
            <div style="font-size: 12px; font-weight: 600; margin-bottom: 6px;">溯源原始文件：</div>
            <div v-for="s in inspectedPage.resolved_sources" :key="s.raw_path" class="source-item">
              <span>📄 {{ s.original_filename }}</span>
              <a
                v-if="s.external_path"
                :href="api.rawDownloadUrl(s.external_path)"
                target="_blank"
                style="color: #409eff; text-decoration: none; font-size: 12px;"
              >下载原件 ↗</a>
            </div>
          </div>

          <el-divider style="margin: 12px 0;" />
          <div class="markdown-body" style="max-height: 460px; overflow-y: auto;" v-html="renderWikiMarkdown(inspectedBody)" />
        </div>

        <el-empty v-else description="提交测试提问后，点击左侧正文中的蓝色引用标签或命中明细行，即可在此核对百科正文与原始文件" :image-size="68" />
      </el-card>
    </el-col>
  </el-row>

  <!-- White-box Knowledge Write-Back Review Dialog -->
  <WritebackDialog
    v-model="writebackVisible"
    :question="result?.question || question"
    :answer-md="result?.answer || ''"
    :cited-paths="writebackCitedPaths"
    @committed="onWritebackCommitted"
  />
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api, type WritebackCommitResult } from '../api'
import WritebackDialog from '../components/WritebackDialog.vue'
import RawTableEvidenceViewer from '../components/RawTableEvidenceViewer.vue'
import { renderWikiMarkdown } from '../utils/markdown'
import { formatCategory, formatConfidence, formatStatus } from '../utils/labels'

const props = defineProps<{ initialQuestion?: string }>()
const emit = defineEmits<{
  (e: 'open-wiki', path: string): void
  (e: 'refresh-status'): void
  (e: 'consumed-initial'): void
}>()

const question = ref('')
const includeRepealed = ref(false)
const loading = ref(false)
const result = ref<any>(null)
const inspectedPage = ref<any>(null)
const inspectedBody = ref('')
const writebackVisible = ref(false)

const writebackCitedPaths = computed<string[]>(() => {
  if (!result.value) return []
  const pages = (result.value.cited_pages?.length ? result.value.cited_pages : result.value.retrieved_pages) || []
  return pages.map((p: any) => String(p.path || '')).filter(Boolean)
})

const canWriteback = computed(() => Boolean(result.value?.answer && writebackCitedPaths.value.length > 0))

function onWritebackCommitted(res: WritebackCommitResult) {
  emit('refresh-status')
  if (res.path) {
    emit('open-wiki', res.path)
  }
}

function applyInitialQuestion(q?: string) {
  const clean = (q || '').trim()
  if (!clean) return
  question.value = clean
  emit('consumed-initial')
  handleQuery()
}

watch(
  () => props.initialQuestion,
  (val) => {
    if (val) applyInitialQuestion(val)
  }
)

onMounted(() => {
  if (props.initialQuestion) applyInitialQuestion(props.initialQuestion)
})

async function handleQuery() {
  if (!question.value.trim()) {
    ElMessage.warning('请输入要查询的合规问题')
    return
  }
  loading.value = true
  try {
    const res = await api.queryWiki(question.value.trim(), includeRepealed.value)
    result.value = res
    const first = res.cited_pages?.[0] || res.retrieved_pages?.[0] || null
    if (first) {
      await inspectPage(first)
    } else {
      inspectedPage.value = null
      inspectedBody.value = ''
    }
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || err.message || '查询失败，请检查模型 API 配置')
  } finally {
    loading.value = false
  }
}

async function inspectPage(page: any) {
  inspectedPage.value = page
  try {
    const data = await api.readFile(page.path)
    inspectedBody.value = data.body || data.content
  } catch {
    inspectedBody.value = page.summary || ''
  }
}

function handleAnswerClick(e: MouseEvent) {
  const target = e.target as HTMLElement | null
  const linkEl = target?.closest('[data-wikilink]') as HTMLElement | null
  if (!linkEl || !result.value) return
  const title = linkEl.getAttribute('data-wikilink')
  const match =
    result.value.cited_pages?.find((p: any) => p.title === title) ||
    result.value.retrieved_pages?.find((p: any) => p.title === title)
  if (match) {
    inspectPage(match)
  } else {
    ElMessage.info(`页面 [[${title}]] 不在当前召回列表中`)
  }
}
</script>

<style scoped>
.mb-16 { margin-bottom: 16px; }
.flex-between { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
.card-title { font-size: 14px; font-weight: 600; }
.rewrite-box {
  padding: 10px 12px;
  border-radius: 8px;
  background: #f5f7fa;
  border: 1px solid #ebeef5;
  font-size: 12px;
  margin-bottom: 14px;
}
.source-box {
  padding: 10px 12px;
  border-radius: 8px;
  background: #ecf5ff;
  border: 1px solid #b3d8ff;
}
.source-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  padding: 3px 0;
}
</style>
