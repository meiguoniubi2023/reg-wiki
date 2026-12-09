<template>
  <el-dialog
    v-model="dialogVisible"
    title="问答知识回补 · 白盒审阅沉淀"
    width="min(1060px, 94vw)"
    top="5vh"
    :close-on-click-modal="false"
    @open="handleOpen"
  >
    <div
      v-loading="draftLoading"
      element-loading-text="正在继承原件溯源、检索相似专题并生成规范百科草稿..."
      class="wb-body"
    >
      <el-alert
        v-if="draftError"
        type="error"
        :closable="false"
        :title="draftError"
        style="margin-bottom: 12px;"
      />

      <template v-if="draft">
        <!-- Mode & Category Bar -->
        <div class="wb-top-bar">
          <div class="wb-top-left">
            <el-tag :type="draft.mode === 'merge' ? 'warning' : 'success'" effect="light">
              {{ draft.mode === 'merge' ? '增量合并既有专题' : '新建专题沉淀' }}
            </el-tag>
            <el-radio-group
              v-if="draft.mode === 'create'"
              v-model="form.category"
              size="small"
              @change="onCategoryChange"
            >
              <el-radio-button label="syntheses">专题综合 (syntheses)</el-radio-button>
              <el-radio-button label="comparisons">对比分析 (comparisons)</el-radio-button>
            </el-radio-group>
            <span v-else class="wb-merge-path">
              合并目标：<code>{{ draft.merge_target_path }}</code>
              <el-button link type="primary" size="small" @click="switchToCreate">改为新建专题</el-button>
            </span>
          </div>
          <div class="wb-top-right">
            <el-checkbox v-model="syncVectors" size="small">同步更新单页语义向量</el-checkbox>
          </div>
        </div>

        <!-- Similar Existing Pages Dedup Banner -->
        <div v-if="draft.similar_pages.length && draft.mode === 'create'" class="wb-similar-box">
          <span class="wb-sim-title">发现相似既有专题（防建重，点击可改为增量合并）：</span>
          <div class="wb-sim-list">
            <el-button
              v-for="sp in draft.similar_pages"
              :key="sp.path"
              size="small"
              plain
              type="warning"
              @click="switchToMerge(sp.path)"
            >
              合并至「{{ sp.title }}」
            </el-button>
          </div>
        </div>

        <el-row :gutter="16">
          <!-- Left: Editable Form & Markdown Body -->
          <el-col :xs="24" :lg="16">
            <el-form label-position="top" size="small">
              <el-form-item label="专题页面标题">
                <el-input
                  v-model="form.title"
                  :disabled="draft.mode === 'merge'"
                  placeholder="请输入规范简洁的专题名称"
                />
              </el-form-item>

              <el-form-item label="口语检索别名（逗号或顿号分隔，享受 BM25 3× 加权）">
                <el-input
                  v-model="aliasesInput"
                  placeholder="例如：欧包法, 包装回收标, PPWR 第12条"
                />
              </el-form-item>

              <el-form-item>
                <template #label>
                  <div class="wb-editor-head">
                    <span>Markdown 正文（可直接人工修订后再入库）</span>
                    <el-radio-group v-model="viewTab" size="small">
                      <el-radio-button label="edit">编辑</el-radio-button>
                      <el-radio-button label="preview">预览</el-radio-button>
                      <el-radio-button v-if="draft.diff" label="diff">
                        合并 Diff (+{{ draft.diff.added }}/-{{ draft.diff.removed }})
                      </el-radio-button>
                    </el-radio-group>
                  </div>
                </template>

                <el-input
                  v-if="viewTab === 'edit'"
                  v-model="form.body_md"
                  type="textarea"
                  :rows="15"
                  class="wb-code-area"
                />

                <div
                  v-else-if="viewTab === 'preview'"
                  class="wb-preview markdown-body"
                  v-html="renderWikiMarkdown(form.body_md)"
                />

                <div v-else-if="viewTab === 'diff' && draft.diff" class="wb-diff-box">
                  <div
                    v-for="(ln, i) in draft.diff.lines"
                    :key="i"
                    class="wb-diff-line"
                    :class="`diff-${ln.kind}`"
                  >{{ ln.text }}</div>
                </div>
              </el-form-item>
            </el-form>
          </el-col>

          <!-- Right: Safety Guardrails & Provenance -->
          <el-col :xs="24" :lg="8">
            <div class="wb-side-card">
              <div class="wb-side-title">🛡️ 确定性事实锚点核验（0 Token）</div>
              <div class="wb-grounding-stat">
                <span>文号 / 条款 / 年份 / 比例匹配：</span>
                <el-tag
                  size="small"
                  :type="draft.grounding.unverified_count === 0 ? 'success' : 'warning'"
                >
                  {{ draft.grounding.verified_count }} / {{ draft.grounding.total_anchors }}
                </el-tag>
              </div>
              <div v-if="draft.grounding.unverified_items.length" class="wb-warn-list">
                <div class="wb-warn-hint">以下事实项未在所绑原件文本中直接匹配，请人工复核：</div>
                <div class="wb-tag-wrap">
                  <el-tag
                    v-for="(item, idx) in draft.grounding.unverified_items"
                    :key="`${item.kind}-${idx}`"
                    size="small"
                    type="warning"
                    effect="plain"
                    :title="item.value"
                  >
                    {{ item.value }}
                  </el-tag>
                </div>
              </div>
              <div v-else class="wb-ok-hint">
                全部法规文号、条款号、年份与百分比均在原始依据中校验通过。
              </div>
            </div>

            <div class="wb-side-card">
              <div class="wb-side-title">📄 强制继承原件依据（{{ draft.sources.length }} 份）</div>
              <div class="wb-source-note">
                严格遵守 LLMWiki 三层隔离铁律：专题页强绑定底层 <code>raw/</code> 事实原件，后续原件修订替代时自动触发过期提醒。
              </div>
              <ul class="wb-list">
                <li v-for="s in draft.sources" :key="s"><code>{{ s }}</code></li>
              </ul>
            </div>

            <div v-if="draft.derived_from_pages.length" class="wb-side-card">
              <div class="wb-side-title">🔗 关联既有百科（{{ draft.derived_from_pages.length }} 篇）</div>
              <div class="wb-tag-wrap">
                <el-tag
                  v-for="t in draft.derived_from_pages"
                  :key="t"
                  size="small"
                  effect="plain"
                  :title="t"
                >{{ t }}</el-tag>
              </div>
            </div>
          </el-col>
        </el-row>
      </template>
    </div>

    <template #footer>
      <div class="wb-footer">
        <span class="wb-footer-tip">入库前将自动写入 <code>.snapshots/</code> 快照，支持随时一键回滚</span>
        <div>
          <el-button @click="dialogVisible = false">取消</el-button>
          <el-button
            type="primary"
            :disabled="!draft || draftLoading"
            :loading="committing"
            @click="handleCommit"
          >
            确认沉淀入库
          </el-button>
        </div>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, type WritebackCommitResult, type WritebackDraftResult } from '../api'
import { renderWikiMarkdown } from '../utils/markdown'

const props = defineProps<{
  modelValue: boolean
  question: string
  answerMd: string
  citedPaths: string[]
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'committed', res: WritebackCommitResult): void
}>()

const dialogVisible = computed({
  get: () => props.modelValue,
  set: (v: boolean) => emit('update:modelValue', v),
})

const draftLoading = ref(false)
const committing = ref(false)
const draftError = ref('')
const draft = ref<WritebackDraftResult | null>(null)
const viewTab = ref<'edit' | 'preview' | 'diff'>('edit')
const syncVectors = ref(true)
const aliasesInput = ref('')

const form = reactive({
  title: '',
  category: 'syntheses' as 'syntheses' | 'comparisons',
  subtype: 'guide',
  body_md: '',
})

async function requestDraft(
  category: 'syntheses' | 'comparisons' = 'syntheses',
  mergePath: string | null = null
) {
  draftLoading.value = true
  draftError.value = ''
  viewTab.value = 'edit'
  try {
    const res = await api.draftWriteback({
      question: props.question,
      answer_md: props.answerMd,
      cited_paths: props.citedPaths,
      target_category: category,
      merge_target_path: mergePath,
    })
    draft.value = res
    form.title = res.title
    form.category = res.target_category
    form.subtype = res.subtype || 'guide'
    form.body_md = res.body_md
    aliasesInput.value = (res.aliases || []).join(', ')
  } catch (err: any) {
    draft.value = null
    draftError.value = err?.message || '生成知识回补草稿失败'
  } finally {
    draftLoading.value = false
  }
}

function handleOpen() {
  draft.value = null
  requestDraft('syntheses', null)
}

function onCategoryChange() {
  requestDraft(form.category, null)
}

function switchToMerge(path: string) {
  requestDraft(form.category, path)
}

function switchToCreate() {
  requestDraft(form.category, null)
}

async function handleCommit() {
  if (!draft.value) return
  if (!form.title.trim() || !form.body_md.trim()) {
    ElMessage.warning('标题和正文不能为空')
    return
  }
  committing.value = true
  try {
    const aliases = aliasesInput.value
      .split(/[,，、;\n]+/)
      .map((s) => s.trim())
      .filter(Boolean)
    const res = await api.commitWriteback({
      title: form.title.trim(),
      category: form.category,
      body_md: form.body_md,
      sources: draft.value.sources,
      aliases,
      subtype: form.subtype,
      merge_target_path: draft.value.merge_target_path,
      derived_from_pages: draft.value.derived_from_pages,
      question: props.question,
      sync_vectors: syncVectors.value,
    })
    ElMessage.success(
      `已沉淀入库：${res.title}（快照 ${res.snapshot_id}，检索索引已刷新）`
    )
    dialogVisible.value = false
    emit('committed', res)
  } catch (err: any) {
    ElMessage.error(err?.message || '知识回补入库失败')
  } finally {
    committing.value = false
  }
}
</script>

<style scoped>
.wb-body {
  position: relative;
  min-height: 280px;
}
.wb-top-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
  padding: 10px 12px;
  background: #f8fafc;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
}
.wb-top-left,
.wb-top-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.wb-merge-path {
  font-size: 12.5px;
  color: #374151;
  word-break: break-all;
}
.wb-similar-box {
  margin-bottom: 12px;
  padding: 9px 12px;
  background: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 8px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.wb-sim-title {
  font-size: 12.5px;
  font-weight: 600;
  color: #92400e;
}
.wb-sim-list {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  max-width: 100%;
  min-width: 0;
}
.wb-sim-list :deep(.el-button) {
  max-width: 100%;
  height: auto;
  min-height: 24px;
  padding: 4px 10px;
  margin-left: 0;
  white-space: normal;
  text-align: left;
  line-height: 1.4;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.wb-editor-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  width: 100%;
  gap: 8px;
}
.wb-code-area :deep(textarea) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.6;
}
.wb-preview {
  min-height: 320px;
  max-height: 400px;
  overflow-y: auto;
  padding: 12px 14px;
  border: 1px solid #dcdfe6;
  border-radius: 6px;
  background: #ffffff;
}
.wb-diff-box {
  max-height: 400px;
  overflow-y: auto;
  border: 1px solid #dcdfe6;
  border-radius: 6px;
  background: #fafafa;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12px;
  padding: 8px;
}
.wb-diff-line {
  white-space: pre-wrap;
  line-height: 1.5;
  padding: 1px 4px;
}
.wb-diff-line.diff-add {
  background: #dcfce7;
  color: #166534;
}
.wb-diff-line.diff-del {
  background: #fee2e2;
  color: #991b1b;
}
.wb-side-card {
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 12px;
  background: #fafcff;
  min-width: 0;
  overflow: hidden;
}
.wb-side-title {
  font-size: 13px;
  font-weight: 600;
  color: #1f2937;
  margin-bottom: 8px;
}
.wb-grounding-stat {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12.5px;
  margin-bottom: 8px;
}
.wb-warn-hint {
  font-size: 12px;
  color: #b45309;
  margin-bottom: 4px;
}
.wb-ok-hint {
  font-size: 12px;
  color: #15803d;
  line-height: 1.5;
}
.wb-source-note {
  font-size: 11.5px;
  color: #6b7280;
  line-height: 1.5;
  margin-bottom: 8px;
}
.wb-list {
  margin: 0;
  padding-left: 16px;
  font-size: 12px;
  color: #374151;
  line-height: 1.65;
  word-break: break-all;
}
.wb-tag-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
  max-width: 100%;
}
.wb-tag-wrap :deep(.el-tag) {
  max-width: 100%;
  height: auto;
  min-height: 24px;
  padding: 3px 8px;
  white-space: normal;
  line-height: 1.45;
  word-break: break-word;
  overflow-wrap: anywhere;
  align-items: flex-start;
}
.wb-tag-wrap :deep(.el-tag__content) {
  white-space: normal;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.wb-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.wb-footer-tip {
  font-size: 12px;
  color: #6b7280;
}
</style>
