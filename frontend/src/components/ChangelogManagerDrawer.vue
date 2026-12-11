<template>
  <el-drawer
    :model-value="modelValue"
    title="📢 前台知识库范围与更新日志管理"
    size="min(680px, 94vw)"
    @update:model-value="emit('update:modelValue', $event)"
    @open="loadAdminData"
  >
    <div class="chg-drawer-body" v-loading="loading">
      <div class="chg-intro-tip">
        配置前台右上角「已收录 N 份资料」悬停卡片展示的收录范围与更新动态。后台每次上传、版本替代或删除资料均会<strong>自动追加记录</strong>（同一批次多文件自动合并为 1 条）；也可在此手动发布公告、润色说明或隐藏测试记录。
      </div>

      <!-- Section 1: Knowledge Base Scope Notice -->
      <div class="chg-section">
        <div class="chg-sec-head">
          <span class="chg-sec-title">1. 知识库收录范围说明（展示在浮层最顶部）</span>
          <el-button type="primary" size="small" :loading="savingScope" @click="handleSaveScope">
            保存范围说明
          </el-button>
        </div>
        <el-input
          v-model="scopeNotice"
          type="textarea"
          :rows="2"
          maxlength="300"
          show-word-limit
          placeholder="例如：当前已收录欧盟包装法 (PPWR)、食品接触材料 PFAS 限值及出口合规台账，暂不含北美州级法规。"
        />
      </div>

      <!-- Section 2: Add Manual Announcement / Changelog -->
      <div class="chg-section chg-add-box">
        <div class="chg-sec-head">
          <span class="chg-sec-title">2. 手动新增一条更新日志 / 重点公告</span>
        </div>
        <div class="chg-form-grid">
          <el-input
            v-model="newForm.title"
            maxlength="180"
            placeholder="标题（必填），例如：2026年12月法规库集中更新说明"
            class="span-2"
          />
          <el-input
            v-model="newForm.operator"
            maxlength="64"
            placeholder="发布人 / 责任人（留空自动取当前登录人）"
          />
          <el-input
            v-model="newForm.timestamp"
            maxlength="32"
            :placeholder="`发布时间（留空取当前，本地 ${browserTzLabel}，如 2026-12-08 16:40）`"
          />
          <el-input
            v-model="newForm.summary"
            type="textarea"
            :rows="2"
            maxlength="600"
            show-word-limit
            placeholder="业务说明（选填，如覆盖哪些新条款、适用范围或注意事项）"
            class="span-2"
          />
        </div>
        <div class="chg-form-foot">
          <el-checkbox v-model="newForm.pinned">置顶展示在时间线最上方</el-checkbox>
          <el-button type="primary" size="small" :loading="creating" @click="handleCreate">
            + 发布至前台更新日志
          </el-button>
        </div>
      </div>

      <!-- Section 3: Manage All Entries (Auto + Manual) -->
      <div class="chg-section">
        <div class="chg-sec-head">
          <span class="chg-sec-title">3. 全部更新日志管理（共 {{ entries.length }} 条）</span>
          <el-button size="small" link type="primary" @click="loadAdminData">刷新列表</el-button>
        </div>

        <div v-if="entries.length" class="chg-list">
          <div
            v-for="item in entries"
            :key="item.id"
            class="chg-item-card"
            :class="{ 'is-hidden': !item.visible }"
          >
            <template v-if="editingId === item.id">
              <div class="chg-edit-grid">
                <el-input v-model="editForm.title" size="small" maxlength="180" placeholder="标题" />
                <div class="chg-edit-row2">
                  <el-input v-model="editForm.operator" size="small" maxlength="64" placeholder="操作人" />
                  <el-input
                    v-model="editForm.timestamp"
                    size="small"
                    maxlength="32"
                    :placeholder="`本地时间 (${browserTzLabel})`"
                  />
                </div>
                <el-input
                  v-model="editForm.summary"
                  type="textarea"
                  :rows="2"
                  size="small"
                  maxlength="600"
                  placeholder="业务说明（可为空）"
                />
                <div class="chg-edit-ops">
                  <el-button size="small" @click="editingId = ''">取消</el-button>
                  <el-button size="small" type="primary" :loading="updatingId === item.id" @click="handleSaveEdit(item.id)">
                    保存修改
                  </el-button>
                </div>
              </div>
            </template>

            <template v-else>
              <div class="chg-item-top">
                <div class="chg-item-tags">
                  <el-tag v-if="item.pinned" size="small" type="warning" effect="dark">置顶</el-tag>
                  <el-tag size="small" :type="kindTagType(item.kind)" effect="light">
                    {{ kindLabel(item.kind) }}
                  </el-tag>
                  <el-tag size="small" type="info" effect="plain">
                    {{ item.kind === 'manual' ? '人工公告' : '自动记录' }}
                  </el-tag>
                  <el-tag v-if="!item.visible" size="small" type="danger" effect="plain">已隐藏</el-tag>
                  <span class="chg-item-meta">{{ formatLocalMinute(item.timestamp) }} · {{ item.operator }}</span>
                </div>

                <div class="chg-item-actions">
                  <el-button link size="small" type="primary" @click="startEdit(item)">编辑</el-button>
                  <el-button link size="small" type="warning" :disabled="updatingId === item.id" @click="handleQuickToggle(item, 'pinned')">
                    {{ item.pinned ? '取消置顶' : '置顶' }}
                  </el-button>
                  <el-button link size="small" :disabled="updatingId === item.id" @click="handleQuickToggle(item, 'visible')">
                    {{ item.visible ? '隐藏' : '显示' }}
                  </el-button>
                  <el-button link size="small" type="danger" :disabled="updatingId === item.id" @click="handleDelete(item)">
                    删除
                  </el-button>
                </div>
              </div>

              <div class="chg-item-title">{{ item.title }}</div>
              <div v-if="item.summary" class="chg-item-summary">{{ item.summary }}</div>
              <div v-if="item.files && item.files.length > 1" class="chg-item-files">
                包含 {{ item.files.length }} 份文件：{{ item.files.map((f) => f.name).join('、') }}
              </div>
            </template>
          </div>
        </div>
        <el-empty v-else description="暂无更新日志记录" :image-size="56" />
      </div>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, type KbChangelogEntry } from '../api'
import { getCurrentUserLabel } from '../api/http'
import { formatLocalMinute, getBrowserTzLabel, localInputToUtcIso } from '../utils/time'

const browserTzLabel = getBrowserTzLabel()

defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{ (e: 'update:modelValue', val: boolean): void }>()

const loading = ref(false)
const savingScope = ref(false)
const creating = ref(false)
const updatingId = ref('')
const editingId = ref('')

const scopeNotice = ref('')
const entries = ref<KbChangelogEntry[]>([])

const newForm = reactive({
  title: '',
  operator: '',
  timestamp: '',
  summary: '',
  pinned: false,
})

const editForm = reactive({
  title: '',
  operator: '',
  timestamp: '',
  summary: '',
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

function kindTagType(kind: string): '' | 'success' | 'warning' | 'info' | 'danger' {
  if (kind === 'manual') return ''
  if (kind === 'supersede') return 'warning'
  if (kind === 'ingest') return 'success'
  return 'info'
}

async function loadAdminData() {
  loading.value = true
  try {
    const res = await api.getAdminChangelog()
    scopeNotice.value = res.scope_notice || ''
    entries.value = res.entries || []
    if (!newForm.operator) {
      newForm.operator = getCurrentUserLabel() || ''
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '读取更新日志失败')
  } finally {
    loading.value = false
  }
}

async function handleSaveScope() {
  savingScope.value = true
  try {
    const res = await api.updateChangelogScope(scopeNotice.value)
    scopeNotice.value = res.scope_notice || ''
    ElMessage.success('收录范围说明已保存，前台悬停卡片即时生效')
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally {
    savingScope.value = false
  }
}

async function handleCreate() {
  if (!newForm.title.trim()) {
    ElMessage.warning('请填写公告标题')
    return
  }
  creating.value = true
  try {
    const res = await api.createChangelogEntry({
      title: newForm.title.trim(),
      summary: newForm.summary.trim(),
      operator: newForm.operator.trim(),
      timestamp: localInputToUtcIso(newForm.timestamp.trim()),
      pinned: newForm.pinned,
      visible: true,
    })
    entries.value = res.entries || []
    newForm.title = ''
    newForm.summary = ''
    newForm.timestamp = ''
    newForm.pinned = false
    ElMessage.success('已发布至前台更新日志')
  } catch (e: any) {
    ElMessage.error(e?.message || '发布失败')
  } finally {
    creating.value = false
  }
}

function startEdit(item: KbChangelogEntry) {
  editingId.value = item.id
  editForm.title = item.title
  editForm.operator = item.operator
  editForm.timestamp = formatLocalMinute(item.timestamp, '')
  editForm.summary = item.summary
}

async function handleSaveEdit(entryId: string) {
  if (!editForm.title.trim()) {
    ElMessage.warning('标题不能为空')
    return
  }
  updatingId.value = entryId
  try {
    const res = await api.updateChangelogEntry(entryId, {
      title: editForm.title.trim(),
      operator: editForm.operator.trim(),
      timestamp: localInputToUtcIso(editForm.timestamp.trim()),
      summary: editForm.summary.trim(),
    })
    entries.value = res.entries || []
    editingId.value = ''
    ElMessage.success('已更新日志条目')
  } catch (e: any) {
    ElMessage.error(e?.message || '更新失败')
  } finally {
    updatingId.value = ''
  }
}

async function handleQuickToggle(item: KbChangelogEntry, field: 'pinned' | 'visible') {
  updatingId.value = item.id
  try {
    const res = await api.updateChangelogEntry(item.id, {
      [field]: !item[field],
    })
    entries.value = res.entries || []
    ElMessage.success(
      field === 'pinned'
        ? (!item.pinned ? '已置顶' : '已取消置顶')
        : (!item.visible ? '已恢复前台展示' : '已隐藏（前台普通用户不可见）')
    )
  } catch (e: any) {
    ElMessage.error(e?.message || '操作失败')
  } finally {
    updatingId.value = ''
  }
}

async function handleDelete(item: KbChangelogEntry) {
  try {
    await ElMessageBox.confirm(
      `确认删除更新日志「${item.title}」？（仅删除此条动态展示记录，不会删除知识库原始文件）`,
      '确认删除日志',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  updatingId.value = item.id
  try {
    const res = await api.deleteChangelogEntry(item.id)
    entries.value = res.entries || []
    ElMessage.success('已删除该条日志')
  } catch (e: any) {
    ElMessage.error(e?.message || '删除失败')
  } finally {
    updatingId.value = ''
  }
}
</script>

<style scoped>
.chg-drawer-body {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.chg-intro-tip {
  padding: 10px 12px;
  border-radius: 8px;
  background: #eff6ff;
  border: 1px solid #dbeafe;
  font-size: 12.5px;
  line-height: 1.6;
  color: #1e40af;
}
.chg-section {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.chg-add-box {
  padding: 14px;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}
.chg-sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.chg-sec-title {
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
}
.chg-form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.chg-form-grid .span-2 {
  grid-column: span 2;
}
.chg-form-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.chg-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.chg-item-card {
  padding: 12px 14px;
  border-radius: 10px;
  border: 1px solid #e2e8f0;
  background: #ffffff;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.chg-item-card.is-hidden {
  border-style: dashed;
  background: #f8fafc;
  opacity: 0.78;
}
.chg-item-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.chg-item-tags {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.chg-item-meta {
  font-size: 12px;
  color: #64748b;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.chg-item-actions {
  display: flex;
  align-items: center;
  gap: 2px;
}
.chg-item-title {
  font-size: 13px;
  font-weight: 600;
  color: #1e293b;
  word-break: break-all;
}
.chg-item-summary {
  font-size: 12.5px;
  color: #475569;
  line-height: 1.55;
  word-break: break-word;
}
.chg-item-files {
  font-size: 12px;
  color: #64748b;
  background: #f8fafc;
  padding: 5px 8px;
  border-radius: 6px;
  word-break: break-all;
}
.chg-edit-grid {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.chg-edit-row2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.chg-edit-ops {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
}
</style>
