import { http, resolveApiUrl } from './http'
import type { RawDetail, RawItem, RawSearchMatch, VersionDetectionItem } from '../types/domain'

export const rawApi = {
  listRaw: (includeSuperseded = false) =>
    http
      .get<{ items: RawItem[] }>('/raw', { params: { include_superseded: includeSuperseded } })
      .then((r) => r.data.items),
  getRawDetail: (path: string) =>
    http.get<RawDetail>('/raw/detail', { params: { path } }).then((r) => r.data),
  searchRaw: (q: string, limit = 50, includeSuperseded = false) =>
    http
      .get<{ query: string; matches: RawSearchMatch[]; total_matched_files?: number; truncated?: boolean }>(
        '/raw/search',
        { params: { q, limit, include_superseded: includeSuperseded } }
      )
      .then((r) => r.data),
  detectRawVersion: (files: File[]) => {
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    return http
      .post<{ detections: VersionDetectionItem[] }>('/raw/detect-version', fd)
      .then((r) => r.data.detections)
  },
  deleteRaw: (path: string, cleanup_exclusive_wiki = false) =>
    http.delete('/raw', { params: { path, cleanup_exclusive_wiki } }).then((r) => r.data),
  ingestFiles: (files: File[], replaceMap?: Record<string, string>) => {
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    if (replaceMap && Object.keys(replaceMap).length > 0) {
      fd.append('replace_map', JSON.stringify(replaceMap))
    }
    return http.post('/ingest', fd).then((r) => r.data)
  },
  createRawDownloadTicket: (path: string) =>
    http.post<{ ticket: string; expires_in: number }>('/raw-download/ticket', { path }).then((r) => r.data),
  rawDownloadTicketUrl: (ticket: string) =>
    resolveApiUrl(`/raw-download?ticket=${encodeURIComponent(ticket)}`),
  rawDownloadUrl: (externalPath: string) =>
    resolveApiUrl(`/raw-download?path=${encodeURIComponent(externalPath)}`),
}
