/**
 * Unified browser-local timezone formatting & conversion utilities.
 *
 * Backend stores canonical UTC ISO-8601 timestamps (e.g. "2026-12-11T16:30:00Z")
 * or offset-aware ISO-8601 strings (e.g. "2026-12-11T17:30:12.123+01:00").
 * All UI views render timestamps in each visitor's local browser timezone automatically.
 */

const PURE_DATE_RE = /^\d{4}-\d{2}-\d{2}$/
const LOCAL_INPUT_RE = /^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[ T](\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?$/

function pad2(n: number): string {
  return String(n).padStart(2, '0')
}

/** Minutes east of UTC for the visitor's browser (e.g. +480 for UTC+8, +60 for CET). */
export function getBrowserTzOffsetMinutes(): number {
  return -new Date().getTimezoneOffset()
}

/** Human-friendly short timezone label for the visitor's browser (e.g. "UTC+8", "UTC+1", "UTC+5:30"). */
export function getBrowserTzLabel(): string {
  const offset = getBrowserTzOffsetMinutes()
  const sign = offset >= 0 ? '+' : '-'
  const absMin = Math.abs(offset)
  const hh = Math.floor(absMin / 60)
  const mm = absMin % 60
  return mm === 0 ? `UTC${sign}${hh}` : `UTC${sign}${hh}:${pad2(mm)}`
}

/**
 * Parse an ISO-8601 timestamp string (with Z or ±HH:MM) into a Date object.
 * Also handles legacy space-separated strings safely.
 */
export function parseTimestamp(ts?: string | null): Date | null {
  const raw = String(ts || '').trim()
  if (!raw || PURE_DATE_RE.test(raw)) return null
  const normalized = raw.includes('T') ? raw : raw.replace(' ', 'T')
  const dt = new Date(normalized)
  if (Number.isNaN(dt.getTime())) return null
  return dt
}

/** Format as visitor-local "YYYY-MM-DD HH:mm:ss". */
export function formatLocalDateTime(ts?: string | null, fallback = '-'): string {
  const raw = String(ts || '').trim()
  if (!raw) return fallback
  if (PURE_DATE_RE.test(raw)) return raw
  const dt = parseTimestamp(raw)
  if (!dt) return raw.replace('T', ' ').slice(0, 19)
  return (
    `${dt.getFullYear()}-${pad2(dt.getMonth() + 1)}-${pad2(dt.getDate())} ` +
    `${pad2(dt.getHours())}:${pad2(dt.getMinutes())}:${pad2(dt.getSeconds())}`
  )
}

/** Format as visitor-local "YYYY-MM-DD HH:mm". */
export function formatLocalMinute(ts?: string | null, fallback = '-'): string {
  const raw = String(ts || '').trim()
  if (!raw) return fallback
  if (PURE_DATE_RE.test(raw)) return raw
  const dt = parseTimestamp(raw)
  if (!dt) return raw.replace('T', ' ').slice(0, 16)
  return (
    `${dt.getFullYear()}-${pad2(dt.getMonth() + 1)}-${pad2(dt.getDate())} ` +
    `${pad2(dt.getHours())}:${pad2(dt.getMinutes())}`
  )
}

/** Format as visitor-local "MM-DD HH:mm" (compact pill display). */
export function formatLocalMonthMinute(ts?: string | null, fallback = ''): string {
  const raw = String(ts || '').trim()
  if (!raw) return fallback
  if (PURE_DATE_RE.test(raw)) return raw.slice(5)
  const dt = parseTimestamp(raw)
  if (!dt) return raw.replace('T', ' ').slice(5, 16)
  return `${pad2(dt.getMonth() + 1)}-${pad2(dt.getDate())} ${pad2(dt.getHours())}:${pad2(dt.getMinutes())}`
}

/** Format as visitor-local "YYYY-MM-DD". */
export function formatLocalDate(ts?: string | null, fallback = '-'): string {
  const raw = String(ts || '').trim()
  if (!raw) return fallback
  if (PURE_DATE_RE.test(raw)) return raw
  const dt = parseTimestamp(raw)
  if (!dt) return raw.slice(0, 10)
  return `${dt.getFullYear()}-${pad2(dt.getMonth() + 1)}-${pad2(dt.getDate())}`
}

/**
 * Convert an admin-entered local datetime string (e.g. "2026-12-12 16:40") into
 * canonical UTC ISO-8601 ("2026-12-12T08:40:00Z") before sending to backend.
 * Pure dates ("2026-12-12") and already-timezone-aware ISO strings are preserved cleanly.
 */
export function localInputToUtcIso(input?: string | null): string {
  const raw = String(input || '').trim()
  if (!raw || PURE_DATE_RE.test(raw)) return raw
  if (/[zZ]$|[+-]\d{2}:?\d{2}$/.test(raw)) {
    const parsed = new Date(raw)
    if (!Number.isNaN(parsed.getTime())) {
      return parsed.toISOString().replace(/\.\d{3}Z$/, 'Z')
    }
    return raw
  }
  const m = raw.match(LOCAL_INPUT_RE)
  if (!m) return raw
  const year = Number(m[1])
  const month = Number(m[2])
  const day = Number(m[3])
  const hour = m[4] !== undefined ? Number(m[4]) : 0
  const minute = m[5] !== undefined ? Number(m[5]) : 0
  const second = m[6] !== undefined ? Number(m[6]) : 0
  const dt = new Date(year, month - 1, day, hour, minute, second)
  if (Number.isNaN(dt.getTime())) return raw
  return dt.toISOString().replace(/\.\d{3}Z$/, 'Z')
}
