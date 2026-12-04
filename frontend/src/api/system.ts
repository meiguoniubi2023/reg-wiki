import { http } from './http'
import type { AdminConfigInfo, StatusInfo } from '../types/domain'

export interface AdminAuthStatus {
  auth_enabled: boolean
  authenticated: boolean
}

export interface AdminLoginResult {
  ok: boolean
  auth_enabled: boolean
  token: string
  expires_in: number
}

export const systemApi = {
  getStatus: () => http.get<StatusInfo>('/status').then((r) => r.data),
  getAuthStatus: () => http.get<AdminAuthStatus>('/auth/status').then((r) => r.data),
  adminLogin: (password: string) =>
    http.post<AdminLoginResult>('/auth/login', { password }).then((r) => r.data),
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
}
