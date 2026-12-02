<template>
  <div class="settings-wrap" v-loading="loading">
    <!-- Live Quota & Daily Usage Monitor Card -->
    <el-card shadow="never" class="mb-16">
      <template #header>
        <div class="flex-between">
          <span class="card-title">今日容量与模型用量监控 ({{ usage?.date || '今日' }})</span>
          <div style="display: flex; gap: 8px; align-items: center;">
            <el-tag v-if="usage?.circuit_open" type="danger" size="small" effect="dark">
              ⚠ 今日额度已触发熔断
            </el-tag>
            <el-tag v-else type="success" size="small" effect="plain">
              运行正常
            </el-tag>
            <el-button size="small" @click="loadConfig">刷新用量</el-button>
          </div>
        </div>
      </template>

      <div class="usage-grid">
        <div class="usage-box">
          <div class="usage-label">原始文档容量</div>
          <div class="usage-val">
            <strong>{{ status?.raw_count ?? 0 }}</strong>
            <span>/ {{ form.max_raw_docs > 0 ? `${form.max_raw_docs} 份` : '不限' }}</span>
          </div>
          <el-progress
            v-if="form.max_raw_docs > 0"
            :percentage="calcPct(status?.raw_count ?? 0, form.max_raw_docs)"
            :status="calcProgressStatus(status?.raw_count ?? 0, form.max_raw_docs)"
            :stroke-width="6"
            :show-text="false"
          />
        </div>

        <div class="usage-box">
          <div class="usage-label">今日模型调用次数</div>
          <div class="usage-val">
            <strong>{{ usage?.calls ?? 0 }}</strong>
            <span>/ {{ form.daily_llm_call_limit > 0 ? `${form.daily_llm_call_limit} 次` : '不限' }}</span>
          </div>
          <el-progress
            v-if="form.daily_llm_call_limit > 0"
            :percentage="calcPct(usage?.calls ?? 0, form.daily_llm_call_limit)"
            :status="calcProgressStatus(usage?.calls ?? 0, form.daily_llm_call_limit)"
            :stroke-width="6"
            :show-text="false"
          />
        </div>

        <div class="usage-box">
          <div class="usage-label">今日估算 Token 消耗</div>
          <div class="usage-val">
            <strong>{{ formatNum(usage?.estimated_tokens ?? 0) }}</strong>
            <span>/ {{ form.daily_token_budget > 0 ? formatNum(form.daily_token_budget) : '不限' }}</span>
          </div>
          <el-progress
            v-if="form.daily_token_budget > 0"
            :percentage="calcPct(usage?.estimated_tokens ?? 0, form.daily_token_budget)"
            :status="calcProgressStatus(usage?.estimated_tokens ?? 0, form.daily_token_budget)"
            :stroke-width="6"
            :show-text="false"
          />
        </div>

        <div class="usage-box">
          <div class="usage-label">当前问答并发</div>
          <div class="usage-val">
            <strong>{{ usage?.active_concurrency ?? 0 }}</strong>
            <span>/ {{ form.max_concurrent_llm_queries > 0 ? `${form.max_concurrent_llm_queries} 并发` : '不限' }}</span>
          </div>
          <div class="usage-sub">
            问答 {{ usage?.by_category?.query ?? 0 }} 次 · 编译 {{ usage?.by_category?.compile ?? 0 }} 次
          </div>
        </div>
      </div>
    </el-card>

    <!-- Main Configuration Form (Hot-Reloaded & Persisted to backend/.env) -->
    <el-card shadow="never">
      <template #header>
        <div class="flex-between">
          <span class="card-title">系统与 AI 模型配置（仅运维可见 · 保存后免重启实时生效）</span>
          <el-button type="success" size="small" :loading="testing" @click="handleTest">
            测试模型连通性
          </el-button>
        </div>
      </template>

      <!-- Security Notice: strictly OS environment variable, zero plaintext key storage -->
      <el-alert
        :type="configInfo?.llm_configured ? 'success' : 'warning'"
        :closable="false"
        show-icon
        style="margin-bottom: 18px;"
      >
        <template #title>
          密钥安全托管：自动从系统环境变量读取（不存入代码、配置文件或前端接口）
        </template>
        <div style="font-size: 12px; margin-top: 4px;">
          当前状态：
          问答引擎（<strong>{{ configInfo?.llm_key_source || '检测中...' }}</strong>） /
          语义向量（<strong>{{ configInfo?.embedding_key_source || '检测中...' }}</strong>）
        </div>
      </el-alert>

      <el-form :model="form" label-width="180px" size="default">
        <el-divider content-position="left">问答与百科生成引擎</el-divider>
        <el-form-item label="接口地址">
          <el-input v-model="form.llm_base_url" placeholder="请输入对话模型接口地址 (URL)" />
        </el-form-item>
        <el-form-item label="模型标识">
          <el-input v-model="form.llm_model" placeholder="请输入问答模型标识 (Model ID)" />
        </el-form-item>

        <el-divider content-position="left">语义检索向量引擎（可选）</el-divider>
        <el-form-item label="接口地址">
          <el-input v-model="form.embedding_base_url" placeholder="请输入向量模型接口地址 (URL)" />
        </el-form-item>
        <el-form-item label="模型标识">
          <el-input v-model="form.embedding_model" placeholder="请输入语义向量模型标识 (Model ID)" />
        </el-form-item>

        <el-divider content-position="left">回答参考容量</el-divider>
        <el-form-item label="单次参考字数上限">
          <el-input-number v-model="form.token_budget" :min="2000" :max="64000" :step="1000" />
          <span class="field-hint">每次问答送给模型的内部法规参考上下文预算（Tokens）</span>
        </el-form-item>

        <el-divider content-position="left">文档容量与上传限额（填 0 表示不限制）</el-divider>
        <el-form-item label="原始文档总上限 (份)">
          <el-input-number v-model="form.max_raw_docs" :min="0" :max="100000" :step="10" />
          <span class="field-hint">同 SHA256 重复上传自动去重，不占用新配额</span>
        </el-form-item>
        <el-form-item label="单次批量上传上限 (份)">
          <el-input-number v-model="form.max_upload_batch" :min="0" :max="500" :step="5" />
        </el-form-item>
        <el-form-item label="单文件体积上限 (MB)">
          <el-input-number v-model="form.max_upload_file_mb" :min="0" :max="500" :step="10" />
        </el-form-item>

        <el-divider content-position="left">防刷限流与每日 Token 熔断保护（填 0 表示不限制）</el-divider>
        <el-form-item label="单次提问最大字数">
          <el-input-number v-model="form.max_question_chars" :min="0" :max="10000" :step="100" />
          <span class="field-hint">防止粘贴超长文本灌入消耗大量 Token</span>
        </el-form-item>
        <el-form-item label="单 IP 每分钟问答上限">
          <el-input-number v-model="form.rate_limit_query_per_min" :min="0" :max="1000" :step="2" />
          <span class="field-hint">命中 10 分钟热点缓存的问答 0 消耗，不计入限流</span>
        </el-form-item>
        <el-form-item label="单 IP 每小时问答上限">
          <el-input-number v-model="form.rate_limit_query_per_hour" :min="0" :max="50000" :step="10" />
        </el-form-item>
        <el-form-item label="全站问答最大并发数">
          <el-input-number v-model="form.max_concurrent_llm_queries" :min="0" :max="200" :step="1" />
          <span class="field-hint">保护上游模型网关免受瞬时并发洪峰冲击</span>
        </el-form-item>
        <el-form-item label="全站每日调用次数熔断">
          <el-input-number v-model="form.daily_llm_call_limit" :min="0" :max="1000000" :step="100" />
          <span class="field-hint">含问答与编译，达到上限自动熔断停止外调</span>
        </el-form-item>
        <el-form-item label="全站每日 Token 预算熔断">
          <el-input-number v-model="form.daily_token_budget" :min="0" :max="1000000000" :step="100000" />
          <span class="field-hint">估算值，按日持久化存盘，重启不丢失当日累计</span>
        </el-form-item>

        <el-divider content-position="left">使用监控与搜索审计日志（存 vault/.audit/）</el-divider>
        <el-form-item label="开启使用审计记录">
          <el-switch v-model="form.audit_log_enabled" />
          <span class="field-hint">记录用户搜索提问、IP、命中情况、原件下载与后台操作</span>
        </el-form-item>
        <el-form-item label="日志保留天数">
          <el-input-number v-model="form.audit_retention_days" :min="0" :max="3650" :step="30" />
          <span class="field-hint">超过天数自动滚动清理旧日志；填 0 表示永久保留</span>
        </el-form-item>

        <el-form-item>
          <el-button type="primary" :loading="saving" @click="handleSave">保存配置并立即生效</el-button>
        </el-form-item>
      </el-form>

      <div v-if="testRes" style="margin-top: 16px; display: flex; flex-direction: column; gap: 10px;">
        <el-alert
          :type="testRes.llm.ok ? 'success' : 'error'"
          :closable="false"
          :title="`问答/编译引擎：${testRes.llm.message}`"
        />
        <el-alert
          :type="testRes.embedding.ok ? 'success' : 'warning'"
          :closable="false"
          :title="`语义向量引擎：${testRes.embedding.message}`"
        />
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, type AdminConfigInfo, type StatusInfo } from '../api'

defineProps<{ status: StatusInfo | null }>()
const emit = defineEmits<{ (e: 'refresh-status'): void }>()

const loading = ref(false)
const configInfo = ref<AdminConfigInfo | null>(null)
const usage = computed(() => configInfo.value?.daily_usage)

const form = reactive({
  llm_base_url: '',
  llm_model: '',
  embedding_base_url: '',
  embedding_model: '',
  token_budget: 12000,
  max_raw_docs: 200,
  max_upload_batch: 20,
  max_upload_file_mb: 50,
  max_question_chars: 500,
  rate_limit_query_per_min: 12,
  rate_limit_query_per_hour: 100,
  max_concurrent_llm_queries: 6,
  daily_llm_call_limit: 800,
  daily_token_budget: 2000000,
  audit_log_enabled: true,
  audit_retention_days: 90,
})

function calcPct(used: number, limit: number): number {
  if (!limit || limit <= 0) return 0
  return Math.min(100, Math.round((used / limit) * 100))
}

function calcProgressStatus(used: number, limit: number): '' | 'success' | 'warning' | 'exception' {
  if (!limit || limit <= 0) return ''
  const ratio = used / limit
  if (ratio >= 1) return 'exception'
  if (ratio >= 0.8) return 'warning'
  return 'success'
}

function formatNum(n: number): string {
  return Number(n || 0).toLocaleString()
}

async function loadConfig() {
  loading.value = true
  try {
    const cfg = await api.getConfig()
    configInfo.value = cfg
    form.llm_base_url = cfg.llm_base_url
    form.llm_model = cfg.llm_model
    form.embedding_base_url = cfg.embedding_base_url
    form.embedding_model = cfg.embedding_model
    form.token_budget = cfg.token_budget
    form.max_raw_docs = cfg.max_raw_docs
    form.max_upload_batch = cfg.max_upload_batch
    form.max_upload_file_mb = cfg.max_upload_file_mb
    form.max_question_chars = cfg.max_question_chars
    form.rate_limit_query_per_min = cfg.rate_limit_query_per_min
    form.rate_limit_query_per_hour = cfg.rate_limit_query_per_hour
    form.max_concurrent_llm_queries = cfg.max_concurrent_llm_queries
    form.daily_llm_call_limit = cfg.daily_llm_call_limit
    form.daily_token_budget = cfg.daily_token_budget
    form.audit_log_enabled = cfg.audit_log_enabled ?? true
    form.audit_retention_days = cfg.audit_retention_days ?? 90
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || '读取模型配置失败')
  } finally {
    loading.value = false
  }
}

const saving = ref(false)
const testing = ref(false)
const testRes = ref<any>(null)

async function handleSave() {
  saving.value = true
  try {
    await api.updateConfig({ ...form })
    ElMessage.success('系统与限额配置已保存并立即生效')
    await loadConfig()
    emit('refresh-status')
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

async function handleTest() {
  testing.value = true
  try {
    testRes.value = await api.testModels()
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || '测试请求失败')
  } finally {
    testing.value = false
  }
}

onMounted(loadConfig)
</script>

<style scoped>
.settings-wrap { max-width: 860px; }
.mb-16 { margin-bottom: 16px; }
.flex-between { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
.card-title { font-size: 14px; font-weight: 600; }
.usage-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.usage-box {
  padding: 12px;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  background: #fafcff;
}
.usage-label { font-size: 12px; color: #909399; margin-bottom: 6px; }
.usage-val {
  display: flex;
  align-items: baseline;
  gap: 4px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}
.usage-val strong { font-size: 18px; color: #1f2937; }
.usage-val span { font-size: 12px; color: #909399; }
.usage-sub { font-size: 11.5px; color: #606266; }
.field-hint {
  margin-left: 10px;
  font-size: 12px;
  color: #909399;
}
@media (max-width: 900px) {
  .usage-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
