export const CATEGORY_CN: Record<string, string> = {
  summaries: '来源摘要',
  entities: '法规与主体',
  concepts: '合规概念',
  comparisons: '条款对比',
  syntheses: '实操指南',
}

export const TYPE_CN: Record<string, string> = {
  summary: '来源摘要',
  entity: '法规与主体',
  concept: '合规概念',
  comparison: '条款对比',
  synthesis: '实操指南',
}

export const STATUS_CN: Record<string, string> = {
  active: '现行有效',
  upcoming: '即将生效',
  revised: '部分修订',
  repealed: '已废止',
}

export const CONFIDENCE_CN: Record<string, string> = {
  high: '高（多源印证）',
  medium: '中（单一来源）',
  low: '待复核',
}

export function formatCategory(cat?: string): string {
  if (!cat) return ''
  return CATEGORY_CN[cat] || cat
}

export function formatType(t?: string): string {
  if (!t) return ''
  return TYPE_CN[t] || t
}

export function formatStatus(s?: string): string {
  if (!s) return '现行有效'
  return STATUS_CN[s] || s
}

export function formatConfidence(c?: string): string {
  if (!c) return '中'
  return CONFIDENCE_CN[c] || c
}
