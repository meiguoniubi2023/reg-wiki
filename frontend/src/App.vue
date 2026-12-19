<template>
  <!-- =================================================================== -->
  <!-- MODE 1 (DEFAULT): 极简用户端门户 (单页 AI 法规智搜，前后台职责隔离) -->
  <!-- =================================================================== -->
  <div v-if="appMode === 'portal'" class="portal-shell" :class="{ 'is-embed-shell': isEmbedMode }">
    <main class="portal-main">
      <SearchPortalView
        ref="portalSearchRef"
        :embed-mode="isEmbedMode"
        :user-label="embedUserLabel"
        :suppress-auto-welcome="suppressAutoWelcome"
        :raw-count="status?.raw_count ?? 0"
        :changelog-refresh-key="changelogRefreshKey"
        :recommended-queries="status?.recommended_queries"
        :citation-display="status?.query_citation_display"
        :welcome-notice="status?.welcome_notice"
        :portal-texts="status?.portal_texts"
        @open-admin="enterAdmin('pipeline')"
      />
    </main>
  </div>

  <!-- =================================================================== -->
  <!-- MODE 2: 后台治理工作台 (流水线 / Raw / Wiki / 检索调试台 / 模型配置) -->
  <!-- =================================================================== -->
  <el-container v-else class="admin-shell">
    <el-aside width="236px" class="app-aside">
      <div class="brand-box">
        <div class="brand-logo">法</div>
        <div class="brand-text">
          <div class="brand-name">法规库管理后台</div>
          <div class="brand-sub">知识加工与质量维护</div>
        </div>
      </div>

      <div class="aside-menu-scroll">
        <el-menu
          :default-active="adminTab"
          :collapse-transition="false"
          class="admin-menu"
          @select="onSelectAdminTab"
        >
          <el-menu-item index="pipeline">
            <el-icon><Operation /></el-icon>
            <span>资料导入与生成</span>
          </el-menu-item>
          <el-menu-item index="raw">
            <el-icon><FolderOpened /></el-icon>
            <span>原始文件库</span>
          </el-menu-item>
          <el-menu-item index="wiki">
            <el-icon><Reading /></el-icon>
            <span>法规百科与质检</span>
          </el-menu-item>
          <el-menu-item index="query">
            <el-icon><ChatDotRound /></el-icon>
            <span>问答效果测试</span>
          </el-menu-item>
          <el-menu-item index="audit">
            <el-icon><DataAnalysis /></el-icon>
            <span>使用监控与审计</span>
          </el-menu-item>
          <el-menu-item index="settings">
            <el-icon class="settings-gear-icon">
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <circle cx="12" cy="12" r="3" />
                <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.08a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h.08a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.08a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
              </svg>
            </el-icon>
            <span>系统与模型配置</span>
          </el-menu-item>
        </el-menu>
      </div>

      <div class="aside-stats" v-if="status">
        <div class="stat-row"><span>原始文件</span><strong>{{ status.raw_count }} 份</strong></div>
        <div class="stat-row"><span>法规百科</span><strong>{{ status.wiki_count }} 篇</strong></div>
        <div class="stat-row"><span>知识关联</span><strong>{{ status.graph_edges }} 条</strong></div>
        <div class="stat-row">
          <span>AI 服务</span>
          <el-tag size="small" :type="status.llm_configured ? 'success' : 'danger'">
            {{ status.llm_configured ? '运行正常' : '未配置密钥' }}
          </el-tag>
        </div>
      </div>
    </el-aside>

    <el-container class="admin-right-container">
      <el-header class="app-header">
        <div class="header-title" :title="adminHeaderTitle">{{ adminHeaderTitle }}</div>
        <div class="header-actions">
          <el-tag
            size="small"
            :type="status?.llm_configured ? 'success' : 'danger'"
            effect="plain"
            style="cursor: pointer;"
            @click="onSelectAdminTab('settings')"
          >
            {{ status?.llm_configured ? '● 智能引擎就绪' : '● 智能引擎待配置' }}
          </el-tag>
          <el-button v-if="adminAuthEnabled" size="small" type="warning" plain @click="handleAdminLogout">
            退出管理
          </el-button>
          <el-button size="small" plain @click="backToPortal">← 返回法规智搜首页</el-button>
        </div>
      </el-header>

      <el-main style="padding: 18px; overflow-y: auto;">
        <PipelineView
          v-if="adminTab === 'pipeline'"
          :status="status"
          @refresh-status="loadStatus"
          @open-wiki="jumpToWikiInAdmin"
        />
        <RawLibraryView
          v-else-if="adminTab === 'raw'"
          :initial-raw-path="rawJumpPath"
          @refresh-status="loadStatus"
          @open-wiki="jumpToWikiInAdmin"
        />
        <WikiBrowserView
          v-else-if="adminTab === 'wiki'"
          :initial-path="wikiJumpPath"
          @refresh-status="loadStatus"
          @open-raw="jumpToRawInAdmin"
        />
        <QueryView
          v-else-if="adminTab === 'query'"
          :initial-question="queryJumpQuestion"
          @open-wiki="jumpToWikiInAdmin"
          @refresh-status="loadStatus"
          @consumed-initial="queryJumpQuestion = ''"
        />
        <AuditView
          v-else-if="adminTab === 'audit'"
          @jump-query="jumpToQueryInAdmin"
          @jump-pipeline="onSelectAdminTab('pipeline')"
          @refresh-status="loadStatus"
        />
        <SettingsView
          v-else
          :status="status"
          @refresh-status="loadStatus"
        />
      </el-main>
    </el-container>
  </el-container>

  <!-- 管理员口令验证弹窗（仅服务端配置 ADMIN_PASSWORD 时启用；普通员工首页智搜免登录） -->
  <el-dialog
    v-model="authDialogVisible"
    :title="handoffReadyUrl ? '验证通过 · 打开独立管理后台' : '管理员口令验证'"
    width="390px"
    append-to-body
    :lock-scroll="!isEmbedMode"
    :close-on-click-modal="false"
    @opened="focusPasswordInput"
    @closed="resetAuthDialogState"
  >
    <template v-if="handoffReadyUrl">
      <p style="margin: 0 0 12px; font-size: 13px; color: #303133; line-height: 1.65;">
        {{ handoffReadyNotice }}
      </p>
      <p style="margin: 0; font-size: 12px; color: #909399; line-height: 1.55;">
        提示：新标签页将全屏展示管理后台，当前业务系统搜索页保持不变。
      </p>
    </template>
    <template v-else>
      <p style="margin: 0 0 12px; font-size: 13px; color: #606266; line-height: 1.6;">
        {{
          isEmbedMode
            ? '当前知识库已启用管理后台保护。普通检索与溯源免登录，验证管理员口令后将在新标签页独立全屏打开管理后台。'
            : '当前知识库已启用管理后台保护。普通检索与溯源免登录，进入后台维护需验证管理员口令。'
        }}
      </p>
      <el-input
        ref="passwordInputRef"
        v-model="adminPasswordInput"
        type="password"
        show-password
        placeholder="请输入管理员口令"
        @keyup.enter="submitAdminLogin"
      />
      <p v-if="authError" style="margin: 8px 0 0; font-size: 12px; color: #f56c6c;">
        {{ authError }}
      </p>
    </template>
    <template #footer>
      <template v-if="handoffReadyUrl">
        <el-button @click="authDialogVisible = false">关闭</el-button>
        <a
          class="handoff-open-link"
          :href="handoffReadyUrl"
          target="_blank"
          rel="noopener noreferrer"
          @click="onManualHandoffClick"
        >
          打开全屏管理后台 ↗
        </a>
      </template>
      <template v-else>
        <el-button @click="authDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="authSubmitting" @click="submitAdminLogin">
          {{ isEmbedMode ? '验证并新窗口打开' : '验证并进入' }}
        </el-button>
      </template>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  ChatDotRound,
  DataAnalysis,
  FolderOpened,
  Operation,
  Reading,
} from '@element-plus/icons-vue'
import { api } from './api'
import {
  clearAdminToken,
  onAdminUnauthorized,
  setAdminToken,
  setCurrentSource,
  setCurrentUserLabel,
} from './api/http'
import { useVaultStatus } from './composables/useVaultStatus'
import { handleSmartTableClick } from './utils/markdown'
import SearchPortalView from './views/SearchPortalView.vue'
import PipelineView from './views/PipelineView.vue'
import RawLibraryView from './views/RawLibraryView.vue'
import WikiBrowserView from './views/WikiBrowserView.vue'
import QueryView from './views/QueryView.vue'
import AuditView from './views/AuditView.vue'
import SettingsView from './views/SettingsView.vue'

const VALID_ADMIN_TABS = new Set(['pipeline', 'raw', 'wiki', 'query', 'audit', 'settings'])
const ADMIN_SESSION_ACTIVE_KEY = 'regwiki_admin_active'
const ADMIN_SESSION_TAB_KEY = 'regwiki_admin_tab'
const ADMIN_SESSION_USER_KEY = 'regwiki_session_user'

function readSessionStorage(key: string): string {
  try {
    return typeof window !== 'undefined' && window.sessionStorage ? window.sessionStorage.getItem(key) || '' : ''
  } catch {
    return ''
  }
}

function writeSessionStorage(key: string, value: string) {
  try {
    if (typeof window === 'undefined' || !window.sessionStorage) return
    if (value) {
      window.sessionStorage.setItem(key, value)
    } else {
      window.sessionStorage.removeItem(key)
    }
  } catch {
    // ignore storage errors in restricted contexts
  }
}

function saveStandaloneAdminSession(tab: string) {
  if (isEmbedMode.value) return
  writeSessionStorage(ADMIN_SESSION_ACTIVE_KEY, '1')
  writeSessionStorage(ADMIN_SESSION_TAB_KEY, VALID_ADMIN_TABS.has(tab) ? tab : 'pipeline')
}

function clearStandaloneAdminSession() {
  writeSessionStorage(ADMIN_SESSION_ACTIVE_KEY, '')
  writeSessionStorage(ADMIN_SESSION_TAB_KEY, '')
}

function applyUserLabel(raw: string, persistToSession = false) {
  const clean = String(raw || '').trim().slice(0, 64)
  embedUserLabel.value = clean
  setCurrentUserLabel(clean)
  if (persistToSession && !isEmbedMode.value) {
    writeSessionStorage(ADMIN_SESSION_USER_KEY, clean)
  }
}

const urlParams = typeof window !== 'undefined' ? new URLSearchParams(window.location.search) : new URLSearchParams()
const isEmbedMode = ref(urlParams.get('embed') === '1' || urlParams.get('embed') === 'true')
const urlUserLabel = (urlParams.get('user') || urlParams.get('userLabel') || '').trim().slice(0, 64)
const restoredSessionUser = !isEmbedMode.value ? readSessionStorage(ADMIN_SESSION_USER_KEY).trim().slice(0, 64) : ''
const embedUserLabel = ref(urlUserLabel || restoredSessionUser)
const requestedMode = (urlParams.get('mode') || '').trim().toLowerCase()
const requestedAdminFlag = (urlParams.get('admin') || '').trim().toLowerCase()
const initialHandoffCode = !isEmbedMode.value ? (urlParams.get('handoff') || '').trim() : ''
const restoredAdminActive = !isEmbedMode.value && readSessionStorage(ADMIN_SESSION_ACTIVE_KEY) === '1'
const shouldAutoEnterAdmin =
  !isEmbedMode.value &&
  (Boolean(initialHandoffCode) ||
    requestedMode === 'admin' ||
    requestedAdminFlag === '1' ||
    requestedAdminFlag === 'true' ||
    restoredAdminActive)
const requestedTabRaw = (urlParams.get('tab') || '').trim().toLowerCase()
const restoredTabRaw = !isEmbedMode.value ? readSessionStorage(ADMIN_SESSION_TAB_KEY).trim().toLowerCase() : ''
const initialAdminTab = VALID_ADMIN_TABS.has(requestedTabRaw)
  ? requestedTabRaw
  : VALID_ADMIN_TABS.has(restoredTabRaw)
    ? restoredTabRaw
    : 'pipeline'
const suppressAutoWelcome = ref(shouldAutoEnterAdmin)
setCurrentUserLabel(embedUserLabel.value)
if (urlUserLabel && !isEmbedMode.value) {
  writeSessionStorage(ADMIN_SESSION_USER_KEY, urlUserLabel)
}
if (isEmbedMode.value) {
  setCurrentSource('vue2_embed')
}

function buildStandaloneAdminUrl(tab = 'pipeline', handoffCode = ''): string {
  const cleanHandoff = String(handoffCode || '').trim()
  if (typeof window === 'undefined') {
    const params = new URLSearchParams({ mode: 'admin' })
    if (tab && tab !== 'pipeline' && VALID_ADMIN_TABS.has(tab)) {
      params.set('tab', tab)
    }
    if (cleanHandoff) {
      params.set('handoff', cleanHandoff)
    }
    return `?${params.toString()}`
  }
  const url = new URL(window.location.href)
  url.searchParams.delete('embed')
  url.searchParams.delete('admin')
  url.searchParams.delete('user')
  url.searchParams.delete('userLabel')
  url.searchParams.set('mode', 'admin')
  if (tab && tab !== 'pipeline' && VALID_ADMIN_TABS.has(tab)) {
    url.searchParams.set('tab', tab)
  } else {
    url.searchParams.delete('tab')
  }
  if (cleanHandoff) {
    url.searchParams.set('handoff', cleanHandoff)
  } else {
    url.searchParams.delete('handoff')
  }
  url.hash = ''
  return url.toString()
}

function clearSensitiveUrlParams(keepEmbed = false) {
  if (typeof window === 'undefined' || !window.history || typeof window.history.replaceState !== 'function') return
  try {
    const url = new URL(window.location.href)
    const keysToDelete = keepEmbed
      ? ['user', 'userLabel']
      : ['mode', 'admin', 'tab', 'handoff', 'user', 'userLabel']
    let changed = false
    for (const k of keysToDelete) {
      if (url.searchParams.has(k)) {
        url.searchParams.delete(k)
        changed = true
      }
    }
    if (!changed) return
    window.history.replaceState(null, '', url.toString())
  } catch {
    // ignore history API errors in restricted contexts
  }
}

async function waitForHandoffConsumed(code: string): Promise<boolean> {
  const cleanCode = String(code || '').trim()
  if (!cleanCode) return false
  const delays = [250, 450, 750]
  for (const ms of delays) {
    await new Promise((resolve) => setTimeout(resolve, ms))
    try {
      const st = await api.getAdminHandoffStatus(cleanCode)
      if (st?.consumed) {
        return true
      }
    } catch {
      // ignore transient network check errors
    }
  }
  return false
}

async function openStandaloneWindow(url: string, handoffCode = ''): Promise<boolean> {
  if (typeof window === 'undefined') return false
  try {
    const win = window.open(url, '_blank')
    if (win) {
      try {
        win.opener = null
      } catch {
        // ignore cross-origin restrictions
      }
      return true
    }
    // In cross-origin iframes Chromium enforces implicit noopener and returns null
    // even when the new tab opened successfully. Verify via backend single-use handoff consumption.
    if (handoffCode && (await waitForHandoffConsumed(handoffCode))) {
      return true
    }
  } catch {
    // fall through to manual link fallback
  }
  return false
}

const appMode = ref<'portal' | 'admin'>('portal')
watch(
  appMode,
  (mode) => {
    if (typeof document === 'undefined') return
    document.title = mode === 'admin' ? '法规库管理后台 — RegWiki' : '企业法规智能搜索 — RegWiki'
  },
  { immediate: true }
)
const adminTab = ref('pipeline')
const adminAuthEnabled = ref(false)
const authDialogVisible = ref(false)
const adminPasswordInput = ref('')
const authError = ref('')
const authSubmitting = ref(false)
const pendingAdminTab = ref('pipeline')
const handoffReadyUrl = ref('')
const handoffReadyNotice = ref('')
const passwordInputRef = ref<{ focus?: () => void } | null>(null)

const { status, refreshStatus: loadStatus } = useVaultStatus()
const changelogRefreshKey = ref(0)
const wikiJumpPath = ref('')
const rawJumpPath = ref('')
const queryJumpQuestion = ref('')
const portalSearchRef = ref<InstanceType<typeof SearchPortalView> | null>(null)

const adminHeaderTitle = computed(() => {
  const map: Record<string, string> = {
    pipeline: '资料导入与生成（上传文件 → AI 生成百科 → 刷新搜索）',
    raw: '原始文件库（查看原件 / 全文精确检索 / 查看关联百科）',
    wiki: '法规百科与质检（分类浏览、在线修改与质量巡检）',
    query: '问答效果测试（管理员召回明细诊断视图）',
    audit: '使用监控与审计（搜索记录 / 活跃 IP / 知识库盲区 / CSV 导出）',
    settings: '系统与模型配置',
  }
  return map[adminTab.value] || ''
})

function focusPasswordInput() {
  if (handoffReadyUrl.value) return
  nextTick(() => {
    passwordInputRef.value?.focus?.()
  })
}

function resetAuthDialogState() {
  handoffReadyUrl.value = ''
  handoffReadyNotice.value = ''
  adminPasswordInput.value = ''
  authError.value = ''
}

function onManualHandoffClick() {
  authDialogVisible.value = false
}

async function enterAdmin(tab = 'pipeline') {
  try {
    const auth = await api.getAuthStatus(!isEmbedMode.value)
    adminAuthEnabled.value = auth.auth_enabled
    if (isEmbedMode.value) {
      pendingAdminTab.value = tab
      handoffReadyUrl.value = ''
      handoffReadyNotice.value = ''
      if (!auth.auth_enabled) {
        const targetUrl = buildStandaloneAdminUrl(tab)
        if (await openStandaloneWindow(targetUrl)) {
          ElMessage.success('已在新标签页打开管理后台')
        } else {
          handoffReadyUrl.value = targetUrl
          handoffReadyNotice.value = '如新标签页未自动弹出，请点击下方按钮在新标签页打开全屏管理后台。'
          authDialogVisible.value = true
        }
        return
      }
      adminPasswordInput.value = ''
      authError.value = ''
      authDialogVisible.value = true
      return
    }
    if (!auth.auth_enabled || auth.authenticated) {
      adminTab.value = tab
      appMode.value = 'admin'
      saveStandaloneAdminSession(tab)
      clearSensitiveUrlParams(false)
      return
    }
    pendingAdminTab.value = tab
    handoffReadyUrl.value = ''
    handoffReadyNotice.value = ''
    adminPasswordInput.value = ''
    authError.value = ''
    authDialogVisible.value = true
  } catch (e: any) {
    ElMessage.error(e?.message || '检查管理员状态失败')
  }
}

async function exchangeHandoffAndEnterAdmin(code: string, tab = 'pipeline') {
  clearSensitiveUrlParams(false)
  try {
    const res = await api.exchangeAdminHandoff(code)
    adminAuthEnabled.value = res.auth_enabled
    if (res.token) {
      setAdminToken(res.token)
    }
    if (res.user_label) {
      applyUserLabel(res.user_label, true)
    }
    adminTab.value = tab
    appMode.value = 'admin'
    saveStandaloneAdminSession(tab)
  } catch (e: any) {
    clearStandaloneAdminSession()
    pendingAdminTab.value = tab
    handoffReadyUrl.value = ''
    handoffReadyNotice.value = ''
    adminPasswordInput.value = ''
    authError.value = e?.message || '独立后台登录凭证已失效，请重新验证管理员口令'
    authDialogVisible.value = true
  }
}

async function submitAdminLogin() {
  if (!adminPasswordInput.value.trim()) {
    authError.value = '请输入管理员口令'
    return
  }
  authSubmitting.value = true
  authError.value = ''
  try {
    const res = await api.adminLogin(adminPasswordInput.value, isEmbedMode.value)
    adminAuthEnabled.value = res.auth_enabled
    adminPasswordInput.value = ''
    if (isEmbedMode.value) {
      const code = res.handoff_code || ''
      const targetUrl = buildStandaloneAdminUrl(pendingAdminTab.value, code)
      if (await openStandaloneWindow(targetUrl, code)) {
        authDialogVisible.value = false
        ElMessage.success('管理员验证通过，已在新标签页打开管理后台')
      } else {
        handoffReadyUrl.value = targetUrl
        handoffReadyNotice.value =
          '管理员口令验证通过！如新标签页未自动弹出，请点击下方按钮打开全屏管理后台（60 秒内单次有效）。'
      }
      return
    }
    if (res.token) {
      setAdminToken(res.token)
    }
    authDialogVisible.value = false
    adminTab.value = pendingAdminTab.value
    appMode.value = 'admin'
    saveStandaloneAdminSession(pendingAdminTab.value)
    clearSensitiveUrlParams(false)
    ElMessage.success('管理员验证通过')
  } catch (e: any) {
    authError.value = e?.message || '口令验证失败'
  } finally {
    authSubmitting.value = false
  }
}

async function handleAdminLogout() {
  try {
    await api.adminLogout()
  } catch {
    // ignore
  }
  clearAdminToken()
  clearStandaloneAdminSession()
  clearSensitiveUrlParams(false)
  appMode.value = 'portal'
  ElMessage.info('已退出管理后台')
  loadStatus()
}

function backToPortal() {
  clearStandaloneAdminSession()
  clearSensitiveUrlParams(false)
  appMode.value = 'portal'
  changelogRefreshKey.value += 1
  loadStatus()
}

function onSelectAdminTab(index: string) {
  queryJumpQuestion.value = ''
  adminTab.value = index
  saveStandaloneAdminSession(index)
}

function jumpToWikiInAdmin(path: string) {
  wikiJumpPath.value = path
  adminTab.value = 'wiki'
  saveStandaloneAdminSession('wiki')
}

function jumpToRawInAdmin(path: string) {
  rawJumpPath.value = path
  adminTab.value = 'raw'
  saveStandaloneAdminSession('raw')
}

function jumpToQueryInAdmin(q: string) {
  queryJumpQuestion.value = q
  adminTab.value = 'query'
  saveStandaloneAdminSession('query')
}

function notifyEmbedReady() {
  if (!isEmbedMode.value || typeof window === 'undefined') return
  ;(window as unknown as Record<string, unknown>).__regwikiAppMounted = true
  const msg = { type: 'regwiki:ready', embed: true, appMounted: true }
  if (window.parent && window.parent !== window) {
    try {
      window.parent.postMessage(msg, '*')
    } catch {
      // ignore cross-origin postMessage restrictions
    }
  }
  if (window.top && window.top !== window && window.top !== window.parent) {
    try {
      window.top.postMessage(msg, '*')
    } catch {
      // ignore cross-origin postMessage restrictions
    }
  }
}

function handleEmbedMessage(e: MessageEvent) {
  if (!isEmbedMode.value || !e || !e.data || typeof e.data !== 'object') return
  const data = e.data as Record<string, unknown>
  if (data.type === 'regwiki:set-user' && typeof data.userLabel === 'string') {
    embedUserLabel.value = data.userLabel.trim().slice(0, 64)
    setCurrentUserLabel(embedUserLabel.value)
  } else if (data.type === 'regwiki:ping') {
    notifyEmbedReady()
  }
}

onMounted(() => {
  loadStatus()
  if (typeof document !== 'undefined') {
    document.addEventListener('click', handleSmartTableClick)
  }
  if (isEmbedMode.value && typeof window !== 'undefined') {
    clearSensitiveUrlParams(true)
    window.addEventListener('message', handleEmbedMessage)
    if (typeof document !== 'undefined') {
      document.documentElement.classList.add('is-embed-doc')
    }
    notifyEmbedReady()
  } else {
    clearSensitiveUrlParams(false)
    if (shouldAutoEnterAdmin) {
      if (initialHandoffCode) {
        void exchangeHandoffAndEnterAdmin(initialHandoffCode, initialAdminTab)
      } else {
        void enterAdmin(initialAdminTab)
      }
    }
  }
  onAdminUnauthorized(() => {
    if (appMode.value === 'admin') {
      clearStandaloneAdminSession()
      pendingAdminTab.value = adminTab.value
      appMode.value = 'portal'
      adminPasswordInput.value = ''
      authError.value = '登录状态已失效，请重新验证管理员口令'
      authDialogVisible.value = true
    }
  })
})

onUnmounted(() => {
  if (typeof document !== 'undefined') {
    document.removeEventListener('click', handleSmartTableClick)
  }
  if (isEmbedMode.value && typeof window !== 'undefined') {
    window.removeEventListener('message', handleEmbedMessage)
    if (typeof document !== 'undefined') {
      document.documentElement.classList.remove('is-embed-doc')
    }
  }
  onAdminUnauthorized(null)
})
</script>

<style scoped>
/* Portal LegalTech Blue Shell */
.portal-shell {
  min-height: 100vh;
  background:
    radial-gradient(ellipse 75% 44% at 50% -8%, rgba(59, 130, 246, 0.14), rgba(99, 102, 241, 0.05) 54%, transparent 82%),
    linear-gradient(180deg, #f5f9ff 0%, #f8fafc 48%, #ffffff 100%);
  display: flex;
  flex-direction: column;
}
.portal-shell.is-embed-shell {
  height: 100%;
  min-height: 100%;
  overflow-y: auto;
  overflow-x: hidden;
  scrollbar-width: thin;
  scrollbar-color: rgba(148, 163, 184, 0.55) transparent;
  overscroll-behavior: contain;
}
.portal-main {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

/* Admin Workbench Shell */
.admin-shell {
  height: 100vh;
  min-height: 0;
  overflow: hidden;
}
.admin-right-container {
  min-width: 0;
  min-height: 0;
}
.app-aside {
  background: #ffffff;
  border-right: 1px solid #e4e7ed;
  display: flex;
  flex-direction: column;
  height: 100%;
  overflow: hidden;
  flex-shrink: 0;
}
.brand-box {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 14px 16px;
  border-bottom: 1px solid #ebeef5;
}
.brand-logo {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  background: #409eff;
  color: #fff;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.brand-text {
  min-width: 0;
}
.brand-name { font-size: 14px; font-weight: 700; white-space: nowrap; }
.brand-sub { font-size: 12px; color: #909399; white-space: nowrap; }
.aside-menu-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
}
.aside-menu-scroll :deep(.el-menu) {
  border-right: none;
}
.aside-menu-scroll :deep(.el-menu-item) {
  display: flex;
  align-items: center;
  gap: 9px;
  height: 48px;
  line-height: 48px;
  padding: 0 18px !important;
  box-sizing: border-box;
}
/* 锚定在真实容器 .aside-menu-scroll 上（避开 ElMenu Transition 吞透传属性），并锁定图标尺寸防缩放丢帧 */
.aside-menu-scroll :deep(.el-menu-item .el-icon) {
  width: 18px !important;
  height: 18px !important;
  min-width: 18px;
  min-height: 18px;
  margin-right: 0 !important;
  font-size: 18px;
  line-height: 1;
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  overflow: visible;
}
.aside-menu-scroll :deep(.el-menu-item .el-icon svg) {
  width: 18px;
  height: 18px;
  display: block;
  flex-shrink: 0;
  shape-rendering: geometricPrecision;
}
.aside-menu-scroll :deep(.el-menu-item span) {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.aside-stats {
  flex-shrink: 0;
  padding: 12px 16px;
  border-top: 1px solid #ebeef5;
  background: #fafcff;
  font-size: 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.stat-row { display: flex; justify-content: space-between; align-items: center; color: #606266; }
.app-header {
  background: #ffffff;
  border-bottom: 1px solid #e4e7ed;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 54px;
  height: auto !important;
  padding: 8px 20px;
  flex-shrink: 0;
}
.header-title {
  font-size: 15px;
  font-weight: 600;
  min-width: 0;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #606266;
  flex-shrink: 0;
  flex-wrap: wrap;
}
@media (max-width: 1180px) {
  .app-aside {
    width: 204px !important;
  }
}
@media (max-width: 860px) {
  .app-header {
    flex-wrap: wrap;
  }
  .header-title {
    flex-basis: 100%;
    white-space: normal;
  }
}
@media (max-width: 480px) {
  .portal-topbar {
    padding: 0 12px;
    gap: 8px;
  }
  .portal-brand {
    gap: 7px;
    font-size: 14px;
    min-width: 0;
  }
  .portal-nav {
    gap: 6px;
    flex-shrink: 0;
  }
  .portal-corpus-badge {
    padding: 3px 8px;
    font-size: 11px;
  }
  .portal-admin-btn {
    padding: 5px 9px;
    font-size: 12px;
  }
}
.handoff-open-link {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 32px;
  padding: 0 15px;
  margin-left: 12px;
  border-radius: 4px;
  background: #409eff;
  color: #ffffff;
  font-size: 14px;
  font-weight: 500;
  text-decoration: none;
  transition: background-color 0.16s ease;
}
.handoff-open-link:hover {
  background: #66b1ff;
}
</style>
