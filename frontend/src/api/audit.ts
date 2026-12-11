import { http } from './http'
import type { AuditEventsResponse, AuditSummaryResponse } from '../types/domain'
import { getBrowserTzOffsetMinutes } from '../utils/time'

export interface AuditQueryParams {
  days?: number
  start_date?: string
  end_date?: string
  event_type?: string
  status?: string
  source?: string
  client_ip?: string
  keyword?: string
  page?: number
  page_size?: number
  tz_offset?: number
}

function withBrowserTz<T extends { tz_offset?: number }>(params: T): T & { tz_offset: number } {
  return {
    ...params,
    tz_offset: params.tz_offset ?? getBrowserTzOffsetMinutes(),
  }
}

export const auditApi = {
  getAuditSummary: (params: Pick<AuditQueryParams, 'days' | 'start_date' | 'end_date' | 'tz_offset'> = {}) =>
    http.get<AuditSummaryResponse>('/audit/summary', { params: withBrowserTz(params) }).then((r) => r.data),

  getAuditEvents: (params: AuditQueryParams = {}) =>
    http.get<AuditEventsResponse>('/audit/events', { params: withBrowserTz(params) }).then((r) => r.data),

  exportAuditCsv: async (params: AuditQueryParams = {}): Promise<void> => {
    const resp = await http.get('/audit/export', {
      params: withBrowserTz(params),
      responseType: 'blob',
    })
    const disp = String(resp.headers?.['content-disposition'] || '')
    const match = disp.match(/filename="?([^"]+)"?/i)
    const filename = match ? match[1] : `regwiki-audit-${new Date().toISOString().slice(0, 10)}.csv`
    const blob = new Blob([resp.data], { type: 'text/csv;charset=utf-8;' })
    const url = window.URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    window.URL.revokeObjectURL(url)
  },
}
