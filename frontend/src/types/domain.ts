export interface RecommendedQueryItem {
  tone: 'blue' | 'emerald' | 'violet' | 'amber' | string
  icon: string
  tag: string
  query: string
}

export type WelcomeNoticeFrequency = 'daily' | 'always' | 'once'

export interface WelcomeNoticeConfig {
  enabled: boolean
  frequency: WelcomeNoticeFrequency
  badge: string
  title: string
  content: string
  confirm_text: string
  updated_at?: string
}

export interface PortalTextsConfig {
  hero_eyebrow: string
  hero_title: string
  hero_title_accent: string
  hero_subtitle: string
  corpus_badge_template: string
  search_placeholder: string
  search_btn: string
  bilingual_btn: string
  stop_btn: string
  scenarios_label: string
  trust_item_1: string
  trust_item_2: string
  trust_item_3: string
  back_home_short: string
  back_home_float: string
  welcome_btn: string
  admin_btn: string
  loading_status: string
  feedback_prompt: string
  feedback_up: string
  feedback_down: string
  disclaimer: string
  copy_btn: string
  copy_bilingual_btn: string
  clear_btn: string
  side_sources_title: string
  side_toc_title: string
  side_followups_title: string
  source_kind_raw: string
  source_kind_wiki: string
  feedback_panel_title: string
  feedback_comment_placeholder: string
  feedback_submit_btn: string
}

export interface PortalTextPresetOption {
  id: string
  name: string
  texts: PortalTextsConfig
}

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
  query_citation_display?: CitationDisplayMode
  recommended_queries?: RecommendedQueryItem[]
  welcome_notice?: WelcomeNoticeConfig
  portal_texts?: PortalTextsConfig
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

export type BilingualMode = 'parallel' | 'mirror_translate'

export interface BilingualModeOption {
  id: BilingualMode
  name: string
  tag: string
  short_label: string
  description: string
}

export type CitationDisplayMode = 'full' | 'compact'

export interface CitationDisplayOption {
  id: CitationDisplayMode
  name: string
  tag: string
  short_label: string
  description: string
}

export interface QueryStylePresetInfo {
  id: string
  name: string
  tag: string
  description: string
  recommended_temperature: number
  recommended_max_tokens: number
  sample_preview: string
}

export interface OutputConfigHistoryItem {
  snapshot_id: string
  saved_at: string
  note: string
  summary: string
  config: Record<string, any>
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
  audit_log_enabled?: boolean
  audit_retention_days?: number
  query_style_preset?: string
  query_bilingual_mode?: BilingualMode
  query_citation_display?: CitationDisplayMode
  query_temperature?: number
  query_max_output_tokens?: number
  query_nonsense_guard_enabled?: boolean
  query_min_vector_sim?: number
  query_refusal_message?: string
  query_custom_rules?: string
  query_style_presets?: QueryStylePresetInfo[]
  bilingual_mode_options?: BilingualModeOption[]
  citation_display_options?: CitationDisplayOption[]
  default_output_config?: Record<string, any>
  output_config_history?: OutputConfigHistoryItem[]
  daily_usage?: DailyUsageInfo
  recommended_queries?: RecommendedQueryItem[]
  default_recommended_queries?: RecommendedQueryItem[]
  welcome_notice?: WelcomeNoticeConfig
  default_welcome_notice?: WelcomeNoticeConfig
  portal_texts?: PortalTextsConfig
  portal_text_presets?: PortalTextPresetOption[]
}

export interface AuditSummaryKpis {
  total_events: number
  total_queries: number
  ok_queries: number
  empty_hit_queries: number
  rate_limited_queries: number
  rejected_queries: number
  error_queries: number
  aborted_queries: number
  cached_queries: number
  cache_hit_rate: number
  bilingual_queries: number
  bilingual_rate: number
  unique_ips: number
  avg_total_ms: number
  total_est_tokens: number
  total_downloads: number
  admin_actions: number
  admin_login_fails: number
  feedback_up?: number
  feedback_down?: number
  feedback_satisfaction_rate?: number | null
}

export interface AuditFeedbackIssueItem {
  id: string
  ts: string
  question: string
  reason_tag: string
  reason_label: string
  comment: string
  cited_titles: string[]
  answer_preview: string
  bilingual: boolean
  client_ip: string
  user_label?: string
  source: string
}

export interface QueryFeedbackPayload {
  rating: 'up' | 'down'
  question: string
  answer_preview?: string
  cited_titles?: string[]
  bilingual?: boolean
  reason_tag?: string
  comment?: string
}

export interface AuditDailyTrendItem {
  date: string
  queries: number
  empty_hits: number
  downloads: number
  est_tokens: number
  unique_ips: number
}

export interface AuditTopQuestionItem {
  question: string
  count: number
  empty_hits: number
  bilingual_count: number
  last_ts: string
}

export interface AuditEmptyQuestionItem {
  question: string
  count: number
  unique_ips: number
  last_ts: string
}

export interface AuditTopIpItem {
  client_ip: string
  user_labels: string[]
  queries: number
  bilingual_queries: number
  empty_hits: number
  rate_limited: number
  downloads: number
  est_tokens: number
  last_ts: string
}

export interface AuditSummaryResponse {
  date_range: { start_date: string; end_date: string }
  audit_enabled: boolean
  retention_days: number
  kpis: AuditSummaryKpis
  by_source: Record<string, number>
  daily_trend: AuditDailyTrendItem[]
  top_questions: AuditTopQuestionItem[]
  empty_hit_questions: AuditEmptyQuestionItem[]
  top_ips: AuditTopIpItem[]
  feedback_reason_counts?: Record<string, number>
  feedback_issues?: AuditFeedbackIssueItem[]
}

export interface AuditEventItem {
  ts: string
  date: string
  req_id: string
  event_type: 'query' | 'raw_download' | 'admin_action' | 'feedback' | string
  client_ip: string
  remote_ip: string
  source: string
  user_label: string
  client_agent: string
  status: string
  question?: string
  bilingual?: boolean
  include_repealed?: boolean
  mode?: string
  cached?: boolean
  cited_count?: number
  cited_titles?: string[]
  raw_hit_count?: number
  total_ms?: number
  est_tokens?: number
  answer_preview?: string
  error_msg?: string
  raw_path?: string
  filename?: string
  action?: string
  target?: string
  detail?: string
  rating?: 'up' | 'down'
  reason_tag?: string
  comment?: string
}

export interface AuditEventsResponse {
  date_range: { start_date: string; end_date: string }
  total: number
  page: number
  page_size: number
  items: AuditEventItem[]
}

export interface WritebackGroundingReport {
  total_anchors: number
  verified_count: number
  unverified_count: number
  unverified_items: Array<{ kind: string; value: string }>
}

export interface WritebackSimilarPage {
  path: string
  title: string
  category: string
  aliases: string[]
  summary: string
  score: number
}

export interface WritebackDraftResult {
  mode: 'create' | 'merge'
  target_category: 'syntheses' | 'comparisons'
  target_path: string
  merge_target_path: string | null
  title: string
  subtype: string
  aliases: string[]
  sources: string[]
  derived_from_pages: string[]
  summary_note: string
  body_md: string
  grounding: WritebackGroundingReport
  diff: { added: number; removed: number; lines: Array<{ kind: string; text: string }> } | null
  similar_pages: WritebackSimilarPage[]
}

export interface WritebackCommitResult {
  saved: boolean
  action: 'created' | 'updated'
  path: string
  title: string
  category: string
  sources: string[]
  aliases: string[]
  snapshot_id: string
  grounding: WritebackGroundingReport
  vector_synced: boolean
  lint_issue_count: number
}

export interface WritebackAliasResult {
  saved: boolean
  path: string
  title: string
  added_aliases: string[]
  aliases: string[]
  snapshot_id: string
  message?: string
}

export interface RawItem {
  raw_path: string
  slug: string
  title: string
  file_type: string
  original_filename: string
  external_path: string
  ingested_at: string
  uploaded_by?: string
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
  stale_source_updated?: boolean
  stale_replaced_by?: string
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

export interface KbChangelogFileTag {
  name: string
  tag: string
}

export interface KbChangelogEntry {
  id: string
  kind: 'manual' | 'ingest' | 'supersede' | 'delete'
  pinned: boolean
  visible: boolean
  timestamp: string
  operator: string
  title: string
  summary: string
  files: KbChangelogFileTag[]
  raw_path: string
}

export interface KbCatalogItem {
  raw_path: string
  title: string
  original_filename: string
  file_type: string
  version_no: number
  ingested_at: string
  uploaded_by: string
  compiled: boolean
  external_path: string
}

export interface KbChangelogPublicData {
  raw_count: number
  wiki_count: number
  last_updated_at: string
  scope_notice: string
  changelog: KbChangelogEntry[]
  catalog: KbCatalogItem[]
}

export interface KbChangelogAdminData {
  raw_count: number
  scope_notice: string
  entries: KbChangelogEntry[]
  catalog: KbCatalogItem[]
}
