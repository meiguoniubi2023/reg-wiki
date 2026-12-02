import { http } from './http'
import type {
  CompilePlanResult,
  CompileResult,
  CompileSnapshotItem,
  PlannedPageItem,
  WikiPageMeta,
  WritebackAliasResult,
  WritebackCommitResult,
  WritebackDraftResult,
} from '../types/domain'

export const wikiApi = {
  planCompile: (raw_path: string, custom_instruction?: string) =>
    http
      .post<CompilePlanResult>('/compile/plan', { raw_path, custom_instruction: custom_instruction || undefined })
      .then((r) => r.data),
  compileSource: (
    raw_path: string,
    options?: {
      planned_pages?: PlannedPageItem[]
      custom_instruction?: string
      compile_summary?: string
    },
  ) =>
    http
      .post<CompileResult>('/compile', {
        raw_path,
        planned_pages: options?.planned_pages,
        custom_instruction: options?.custom_instruction || undefined,
        compile_summary: options?.compile_summary || undefined,
      })
      .then((r) => r.data),
  listCompileSnapshots: () =>
    http.get<{ snapshots: CompileSnapshotItem[] }>('/compile/snapshots').then((r) => r.data.snapshots),
  rollbackCompile: (compile_id: string) =>
    http.post('/compile/rollback', { compile_id }).then((r) => r.data),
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
  draftWriteback: (payload: {
    question: string
    answer_md: string
    cited_paths: string[]
    target_category?: 'syntheses' | 'comparisons'
    merge_target_path?: string | null
  }) => http.post<WritebackDraftResult>('/wiki/writeback/draft', payload).then((r) => r.data),
  commitWriteback: (payload: {
    title: string
    category: 'syntheses' | 'comparisons'
    body_md: string
    sources: string[]
    aliases: string[]
    subtype?: string
    merge_target_path?: string | null
    derived_from_pages?: string[]
    question?: string
    sync_vectors?: boolean
  }) => http.post<WritebackCommitResult>('/wiki/writeback/commit', payload).then((r) => r.data),
  appendPageAliases: (page_path: string, aliases: string[]) =>
    http.post<WritebackAliasResult>('/wiki/writeback/alias', { page_path, aliases }).then((r) => r.data),
}
