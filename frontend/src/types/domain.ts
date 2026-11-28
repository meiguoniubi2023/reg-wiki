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
