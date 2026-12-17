import { http, resolveApiUrl } from './http'
import type { QueryFeedbackPayload } from '../types/domain'

export interface StreamQueryCallbacks {
  onStatus?: (data: { stage: string; message: string }) => void
  onMeta?: (data: any) => void
  onDelta?: (text: string, lang: 'zh' | 'en') => void
  onDone?: (data: any) => void
  onError?: (message: string) => void
}

export const queryApi = {
  queryWiki: (
    question: string,
    include_repealed = false,
    bilingual = false,
    source = 'admin_debug'
  ) =>
    http
      .post(
        '/query',
        { question, include_repealed, bilingual },
        { headers: { 'X-RegWiki-Source': source } }
      )
      .then((r) => r.data),

  submitQueryFeedback: (payload: QueryFeedbackPayload, source = 'portal', userLabel = '') => {
    const headers: Record<string, string> = { 'X-RegWiki-Source': source }
    const u = (userLabel || '').trim()
    if (u) headers['X-RegWiki-User'] = encodeURIComponent(u.slice(0, 64))
    return http
      .post('/query/feedback', payload, { headers })
      .then((r) => r.data as { ok: boolean; feedback_id: string; rating: 'up' | 'down' })
  },

  /**
   * Native SSE streaming query (POST /api/query/stream) with AbortController & optional bilingual parallel streaming.
   */
  queryWikiStream: async (
    question: string,
    include_repealed = false,
    callbacks: StreamQueryCallbacks = {},
    signal?: AbortSignal,
    bilingual = false,
    source = 'portal',
    userLabel = ''
  ): Promise<void> => {
    const reqHeaders: Record<string, string> = {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      'X-RegWiki-Source': source,
    }
    const u = (userLabel || '').trim()
    if (u) {
      reqHeaders['X-RegWiki-User'] = encodeURIComponent(u.slice(0, 64))
    }
    const resp = await fetch(resolveApiUrl('/query/stream'), {
      method: 'POST',
      headers: reqHeaders,
      body: JSON.stringify({ question, include_repealed, bilingual }),
      signal,
    })

    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`
      try {
        const errJson = await resp.json()
        detail = errJson?.detail || detail
      } catch {
        // ignore parse error
      }
      throw new Error(detail)
    }

    const reader = resp.body?.getReader()
    if (!reader) {
      throw new Error('浏览器不支持流式读取响应')
    }

    const decoder = new TextDecoder('utf-8')
    let buffer = ''

    const dispatchBlock = (block: string) => {
      if (signal?.aborted) return
      const lines = block.split(/\r?\n/)
      let eventName = 'message'
      const dataLines: string[] = []
      for (const line of lines) {
        if (line.startsWith('event:')) {
          eventName = line.slice(6).trim()
        } else if (line.startsWith('data:')) {
          dataLines.push(line.slice(5).trim())
        }
      }
      if (!dataLines.length) return
      let payload: any
      try {
        payload = JSON.parse(dataLines.join('\n'))
      } catch {
        return
      }
      if (signal?.aborted) return
      if (eventName === 'status') {
        callbacks.onStatus?.(payload)
      } else if (eventName === 'meta') {
        callbacks.onMeta?.(payload)
      } else if (eventName === 'delta') {
        const lang = payload?.lang === 'en' ? 'en' : 'zh'
        callbacks.onDelta?.(String(payload?.text || ''), lang)
      } else if (eventName === 'done') {
        callbacks.onDone?.(payload)
      } else if (eventName === 'error') {
        callbacks.onError?.(String(payload?.detail || '检索服务异常'))
      }
    }

    try {
      while (true) {
        if (signal?.aborted) break
        const { value, done } = await reader.read()
        if (done || signal?.aborted) break
        buffer += decoder.decode(value, { stream: true })
        const blocks = buffer.split(/\r?\n\r?\n/)
        buffer = blocks.pop() || ''
        for (const block of blocks) {
          if (signal?.aborted) break
          if (block.trim()) dispatchBlock(block)
        }
      }
      if (!signal?.aborted && buffer.trim()) {
        dispatchBlock(buffer)
      }
    } finally {
      if (signal?.aborted) {
        reader.cancel().catch(() => {})
      }
    }
  },
}
