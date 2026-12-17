import { http } from './http'
import type {
  AdminConfigInfo,
  KbChangelogAdminData,
  KbChangelogEntry,
  KbChangelogPublicData,
  PortalTextsConfig,
  RecommendedQueryItem,
  StatusInfo,
  WelcomeNoticeConfig,
} from '../types/domain'

export interface AdminAuthStatus {
  auth_enabled: boolean
  authenticated: boolean
}

export interface AdminLoginResult {
  ok: boolean
  auth_enabled: boolean
  token: string
  expires_in: number
  handoff_code?: string
  handoff_expires_in?: number
  user_label?: string
}

export const systemApi = {
  getStatus: () => http.get<StatusInfo>('/status').then((r) => r.data),
  getAuthStatus: (recordEnter = false) =>
    http
      .get<AdminAuthStatus>('/auth/status', {
        params: recordEnter ? { record_enter: true } : undefined,
      })
      .then((r) => r.data),
  adminLogin: (password: string, issueHandoff = false) =>
    http
      .post<AdminLoginResult>('/auth/login', { password, issue_handoff: issueHandoff })
      .then((r) => r.data),
  exchangeAdminHandoff: (code: string) =>
    http.post<AdminLoginResult>('/auth/handoff/exchange', { code }).then((r) => r.data),
  getAdminHandoffStatus: (code: string) =>
    http.post<{ consumed: boolean }>('/auth/handoff/status', { code }).then((r) => r.data),
  adminLogout: () => http.post('/auth/logout').then((r) => r.data),
  getConfig: () => http.get<AdminConfigInfo>('/config').then((r) => r.data),
  initVault: (forceSchema = false) =>
    http.post('/init', null, { params: { force_schema: forceSchema } }).then((r) => r.data),
  updateConfig: (payload: Record<string, unknown>) =>
    http.post('/config', payload).then((r) => r.data),
  testModels: () => http.post('/test-models').then((r) => r.data),
  previewQueryOutput: (payload: Record<string, unknown>) =>
    http.post('/config/preview-query', payload).then((r) => r.data),
  rollbackQueryOutput: (snapshot_id?: string) =>
    http.post('/config/rollback-query-output', { snapshot_id: snapshot_id || null }).then((r) => r.data),
  resetQueryOutput: () =>
    http.post('/config/reset-query-output').then((r) => r.data),
  getPublicChangelog: (limit = 60) =>
    http.get<KbChangelogPublicData>('/changelog', { params: { limit } }).then((r) => r.data),
  getAdminChangelog: () => http.get<KbChangelogAdminData>('/changelog/admin').then((r) => r.data),
  updateChangelogScope: (scope_notice: string) =>
    http.put<KbChangelogAdminData>('/changelog/scope', { scope_notice }).then((r) => r.data),
  createChangelogEntry: (payload: {
    title: string
    summary?: string
    operator?: string
    timestamp?: string
    pinned?: boolean
    visible?: boolean
    files?: Array<{ name: string; tag: string }>
  }) =>
    http
      .post<KbChangelogAdminData & { entry: KbChangelogEntry }>('/changelog/entries', payload)
      .then((r) => r.data),
  updateChangelogEntry: (
    entryId: string,
    payload: {
      title?: string
      summary?: string
      operator?: string
      timestamp?: string
      pinned?: boolean
      visible?: boolean
    }
  ) =>
    http
      .put<KbChangelogAdminData & { entry: KbChangelogEntry }>(
        `/changelog/entries/${encodeURIComponent(entryId)}`,
        payload
      )
      .then((r) => r.data),
  deleteChangelogEntry: (entryId: string) =>
    http
      .delete<KbChangelogAdminData & { deleted: boolean }>(
        `/changelog/entries/${encodeURIComponent(entryId)}`
      )
      .then((r) => r.data),
  updateRecommendedQueries: (items: RecommendedQueryItem[]) =>
    http
      .put<{ saved: boolean; recommended_queries: RecommendedQueryItem[] }>(
        '/config/recommended-queries',
        { items }
      )
      .then((r) => r.data),
  updateWelcomeNotice: (payload: Omit<WelcomeNoticeConfig, 'updated_at'>) =>
    http
      .put<{ saved: boolean; welcome_notice: WelcomeNoticeConfig }>(
        '/config/welcome-notice',
        payload
      )
      .then((r) => r.data),
  updatePortalTexts: (texts: PortalTextsConfig) =>
    http
      .put<{ saved: boolean; portal_texts: PortalTextsConfig }>(
        '/config/portal-texts',
        { texts }
      )
      .then((r) => r.data),
}
