import { http } from './http'
import type { WikiPageMeta } from '../types/domain'

export const wikiApi = {
  compileSource: (raw_path: string) =>
    http.post('/compile', { raw_path }).then((r) => r.data),
  buildIndex: (include_vectors = true) =>
    http.post('/index', { include_vectors }).then((r) => r.data),
  runLint: (use_llm = false) =>
    http.post('/lint', { use_llm }).then((r) => r.data),
  listWikiPages: () =>
    http.get<{ pages: WikiPageMeta[] }>('/wiki/pages').then((r) => r.data.pages),
  deleteWikiPage: (path: string) =>
    http.delete('/wiki/page', { params: { path } }).then((r) => r.data),
  listLogs: () =>
    http.get<{ logs: Array<{ name: string; path: string; content: string }> }>('/wiki/logs').then((r) => r.data.logs),
  readFile: (path: string) =>
    http.get<{ path: string; content: string; meta: Record<string, any>; body: string }>('/file', {
      params: { path },
    }).then((r) => r.data),
  saveFile: (path: string, content: string) =>
    http.put('/file', { path, content }).then((r) => r.data),
}
