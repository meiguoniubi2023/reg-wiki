export interface StatusInfo {
  raw_count: number
  superseded_raw_count?: number
  uncompiled_count: number
  wiki_count: number
  wiki_by_category: Record<string, number>
  contested_count: number
  graph_edges: number
  bm25_indexed_count?: number
  vector_indexed_count?: number
  vector_pending_count?: number
  vector_built_at?: string
  llm_configured: boolean
  embedding_configured: boolean
  token_budget: number
  max_raw_docs?: number
  max_upload_batch?: number
  max_upload_file_mb?: number
  max_question_chars?: number
}

export interface DailyUsageInfo {
  date: string
  calls: number
  call_limit: number
  estimated_tokens: number
  token_limit: number
  by_category: Record<string, number>
  active_concurrency: number
  concurrency_limit: number
  circuit_open: boolean
}

export interface AdminConfigInfo {
  llm_configured: boolean
  llm_key_source: string
  llm_model: string
  llm_base_url: string
  embedding_configured: boolean
  embedding_key_source: string
  embedding_model: string
  embedding_base_url: string
  token_budget: number
  max_raw_docs: number
  max_upload_batch: number
  max_upload_file_mb: number
  max_question_chars: number
  rate_limit_query_per_min: number
  rate_limit_query_per_hour: number
  max_concurrent_llm_queries: number
  daily_llm_call_limit: number
  daily_token_budget: number
  daily_usage?: DailyUsageInfo
}

export interface RawItem {
  raw_path: string
  slug: string
  title: string
  file_type: string
  original_filename: string
  external_path: string
  ingested_at: string
  compiled: boolean
  version_status?: 'active' | 'superseded'
  version_no?: number
  supersedes?: string
  superseded_by?: string
  superseded_at?: string
  char_count: number
  derived_wiki_count?: number
}

export interface VersionDetectionCandidate {
  raw_path: string
  original_filename: string
  title: string
  file_type: string
  ingested_at: string
  version_no: number
  score: number
  reason: string
}

export interface VersionDetectionItem {
  filename: string
  file_type: string
  duplicate_of: { raw_path: string; original_filename: string; ingested_at: string } | null
  recommended_replace: VersionDetectionCandidate | null
  candidates: VersionDetectionCandidate[]
  match_reason: string
}

export interface RawDetail {
  raw_path: string
  meta: Record<string, any>
  body: string
  sections: string[]
  derived_wiki_pages: Array<{
    path: string
    title: string
    category: string
    status: string
    confidence: string
    contested: boolean
    summary: string
    source_count: number
    exclusive: boolean
  }>
}

export interface RawSearchMatch {
  raw_path: string
  title: string
  original_filename: string
  file_type: string
  external_path: string
  match_count: number
  snippets: Array<{ line_no: number; section: string; text: string }>
}

export interface WikiPageMeta {
  path: string
  category: string
  filename: string
  title: string
  type: string
  subtype?: string | null
  aliases: string[]
  status: string
  confidence: string
  contested: boolean
  sources: string[]
  updated: string
  summary: string
  links: string[]
}

export interface PlannedPageItem {
  category: string
  filename: string
  title: string
  subtype?: string | null
  aliases: string[]
  status: string
  contested: boolean
  focus: string
  merge_target_path: string
  planned_action: 'create' | 'update'
  match_mode?: string
  existing_chars?: number
  existing_source_count?: number
}

export interface CompileOutlineInfo {
  total_chars: number
  excerpt_limit: number
  truncated: boolean
  total_sections: number
  sections: Array<{ title: string; char_count: number; columns: string[] }>
  raw_heading_count: number
}

export interface CompilePlanResult {
  raw_path: string
  original_filename: string
  compile_summary: string
  planned_pages: PlannedPageItem[]
  outline_info: CompileOutlineInfo
  existing_wiki_options: Array<{
    path: string
    title: string
    category: string
    status: string
    char_count: number
  }>
  supersedes?: string
  superseded_filename?: string
  version_no?: number
  custom_instruction?: string
}

export interface CompilePageDiff {
  added_lines: number
  removed_lines: number
  truncated: boolean
  lines: Array<{ kind: 'add' | 'del' | 'ctx' | 'hunk'; text: string }>
}

export interface CompilePageAudit {
  title: string
  path: string
  category: string
  action: 'created' | 'updated'
  old_chars: number
  new_chars: number
  shrink_warning: boolean
  unverified_count: number
  diff: CompilePageDiff | null
}

export interface CompileAuditReport {
  total_raw_chars: number
  truncated: boolean
  total_sections: number
  covered_sections: string[]
  uncovered_sections: string[]
  coverage_ratio: number
  unverified_anchors: Array<{
    title: string
    path: string
    items: Array<{ kind: string; value: string }>
  }>
  unverified_anchor_total: number
  shrink_warnings: Array<{
    title: string
    path: string
    old_chars: number
    new_chars: number
    ratio: number
    message: string
  }>
  failed_pages: Array<{ title: string; category: string; error: string }>
  page_audits: CompilePageAudit[]
}

export interface CompileResult {
  compile_id: string
  raw_path: string
  compile_summary: string
  written_pages: Array<{
    path: string
    category: string
    title: string
    action: string
    confidence: string
    contested: boolean
  }>
  failed_pages?: Array<{ title: string; category: string; error: string }>
  lint_issue_count: number
  log_file: string
  supersedes?: string
  superseded_filename?: string
  version_no?: number
  audit_report?: CompileAuditReport
}

export interface CompileSnapshotItem {
  compile_id: string
  created_at: string
  raw_path: string
  original_filename: string
  compile_summary: string
  created_count: number
  updated_count: number
  rolled_back: boolean
  rolled_back_at: string
}
