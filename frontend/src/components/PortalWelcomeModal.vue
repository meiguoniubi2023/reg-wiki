<template>
  <el-dialog
    :model-value="modelValue"
    width="min(520px, 92vw)"
    align-center
    append-to-body
    :show-close="true"
    :close-on-click-modal="true"
    class="portal-welcome-dialog"
    @update:model-value="onUpdateVisible"
    @close="onDismiss"
  >
    <template #header>
      <div class="wm-header">
        <div class="wm-badge-row">
          <span v-if="notice?.badge" class="wm-badge">{{ notice.badge }}</span>
          <span v-if="previewMode" class="wm-preview-tag">后台效果预览</span>
        </div>
        <h3 class="wm-title">{{ notice?.title || '使用说明' }}</h3>
      </div>
    </template>

    <div class="wm-body markdown-body" v-html="renderedContent" />

    <template #footer>
      <div class="wm-footer">
        <span class="wm-freq-hint">{{ frequencyHint }}</span>
        <el-button type="primary" round class="wm-confirm-btn" @click="handleConfirm">
          {{ notice?.confirm_text || '我知道了' }}
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { WelcomeNoticeConfig } from '../types/domain'
import { renderWikiMarkdown } from '../utils/markdown'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    notice: WelcomeNoticeConfig | null | undefined
    previewMode?: boolean
  }>(),
  {
    previewMode: false,
  }
)

const emit = defineEmits<{
  (e: 'update:modelValue', val: boolean): void
  (e: 'dismiss'): void
}>()

const renderedContent = computed(() => {
  const md = String(props.notice?.content || '').trim()
  return md ? renderWikiMarkdown(md) : ''
})

const frequencyHint = computed(() => {
  const f = props.notice?.frequency || 'daily'
  if (f === 'always') return '每次进入提示 · 可随时点击右下角「试用说明」重看'
  if (f === 'once') return '确认后不再重复弹出 · 右下角「试用说明」可随时重看'
  return '今日内不再重复弹出 · 右下角「试用说明」可随时重看'
})

function onUpdateVisible(val: boolean) {
  emit('update:modelValue', val)
}

function onDismiss() {
  emit('dismiss')
}

function handleConfirm() {
  emit('update:modelValue', false)
  emit('dismiss')
}
</script>

<style scoped>
.wm-header {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-right: 18px;
}

.wm-badge-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.wm-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 10px;
  border-radius: 999px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #1d4ed8;
  font-size: 11.5px;
  font-weight: 600;
}

.wm-preview-tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  background: #fffbeb;
  border: 1px solid #fde68a;
  color: #b45309;
  font-size: 11px;
  font-weight: 600;
}

.wm-title {
  margin: 0;
  font-size: 17.5px;
  font-weight: 700;
  color: #0f172a;
  line-height: 1.38;
}

.wm-body {
  padding: 12px 14px;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  font-size: 13.5px;
  line-height: 1.72;
  color: #334155;
  max-height: 52vh;
  overflow-y: auto;
}

.wm-body :deep(p) {
  margin: 0 0 8px;
}

.wm-body :deep(p:last-child) {
  margin-bottom: 0;
}

.wm-body :deep(ul),
.wm-body :deep(ol) {
  margin: 6px 0 0;
  padding-left: 20px;
}

.wm-body :deep(li) {
  margin-bottom: 5px;
}

.wm-body :deep(li:last-child) {
  margin-bottom: 0;
}

.wm-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.wm-freq-hint {
  font-size: 11.5px;
  color: #94a3b8;
}

.wm-confirm-btn {
  padding: 8px 22px;
  font-weight: 600;
}
</style>
