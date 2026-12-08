import { Marked, type TokenizerAndRendererExtension } from 'marked'

function escapeHtml(str: string): string {
  return str
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
}

function isSafeUrl(href: string | null | undefined): boolean {
  if (!href) return false
  const cleaned = href.replace(/[\u0000-\u0020\u007f-\u009f]/g, '').trim().toLowerCase()
  if (!cleaned) return false
  if (cleaned.startsWith('#') || cleaned.startsWith('/') || cleaned.startsWith('./') || cleaned.startsWith('../')) {
    return true
  }
  return cleaned.startsWith('http://') || cleaned.startsWith('https://') || cleaned.startsWith('mailto:')
}

function sanitizeInlineHtml(raw: string): string {
  // 仅放行系统 Excel 多行单元格生成的安全换行标签 <br> / <br/>，其余任意原始 HTML 全部转义防 XSS
  if (/^<br\s*\/?>$/i.test(raw.trim())) {
    return '<br/>'
  }
  // 若混合文本中仅含 <br/>，先占位再转义其余 HTML
  const placeholder = '___REGWIKI_SAFE_BR___'
  const protectedText = raw.replace(/<br\s*\/?>/gi, placeholder)
  return escapeHtml(protectedText).replace(new RegExp(placeholder, 'g'), '<br/>')
}

let activeCitationIndexMap: Record<string, number> | null = null
let activeCiteDisplayMode: 'full' | 'ref' | 'compact' = 'full'

export function normalizeWikiTitleKey(text: string): string {
  return (text || '')
    .trim()
    .toLowerCase()
    .replace(/（/g, '(')
    .replace(/）/g, ')')
    .replace(/【/g, '[')
    .replace(/】/g, ']')
    .replace(/\s+/g, '')
}

function lookupCitationIndex(target: string, label?: string): number | null {
  if (!activeCitationIndexMap) return null
  const keys = [normalizeWikiTitleKey(target)]
  const stem = keys[0].replace(/\([^)]*\)/g, '')
  if (stem.length >= 4) keys.push(stem)
  if (label && label !== target) {
    const lKey = normalizeWikiTitleKey(label)
    if (lKey) keys.push(lKey)
  }
  for (const k of keys) {
    const num = activeCitationIndexMap[k]
    if (typeof num === 'number' && num > 0) return num
  }
  return null
}

function renderChip(target: string, label?: string): string {
  const cleanTarget = target.trim()
  const display = (label || target).trim()
  const citeIdx = lookupCitationIndex(cleanTarget, display)
  if (activeCiteDisplayMode === 'compact') {
    const safeTarget = escapeHtml(cleanTarget)
    if (citeIdx !== null) {
      return `<span role="button" tabindex="0" class="wikilink-chip has-cite-idx is-compact-cite" data-wikilink="${safeTarget}" data-cite-idx="${citeIdx}" title="参考依据 [${citeIdx}]：${safeTarget}">${citeIdx}</span>`
    }
    return `<span role="button" tabindex="0" class="wikilink-chip is-compact-cite" data-wikilink="${safeTarget}" title="参考依据：${safeTarget}">↗</span>`
  }
  if (activeCiteDisplayMode === 'ref') {
    const safeTarget = escapeHtml(cleanTarget)
    if (citeIdx !== null) {
      return `<span role="button" tabindex="0" class="wikilink-chip has-cite-idx is-ref-chip" data-wikilink="${safeTarget}" data-cite-idx="${citeIdx}" title="${safeTarget}"><span class="wikilink-idx">${citeIdx}</span>Ref.${citeIdx}</span>`
    }
    return `<span role="button" tabindex="0" class="wikilink-chip is-ref-chip" data-wikilink="${safeTarget}" title="${safeTarget}">Ref</span>`
  }
  if (citeIdx !== null) {
    return `<span role="button" tabindex="0" class="wikilink-chip has-cite-idx" data-wikilink="${escapeHtml(cleanTarget)}" data-cite-idx="${citeIdx}"><span class="wikilink-idx">${citeIdx}</span>${escapeHtml(display)}</span>`
  }
  return `<span role="button" tabindex="0" class="wikilink-chip" data-wikilink="${escapeHtml(cleanTarget)}">${escapeHtml(display)}</span>`
}

/**
 * Native marked inline extension for [[Page Title]] and [[Page Title|Display]].
 * Also gracefully handles accidental backtick-wrapped `[[Page Title]]` emitted by LLMs,
 * while leaving fenced code blocks (```...```) and normal inline code (`PKG-012`) untouched.
 */
const wikilinkExtension: TokenizerAndRendererExtension = {
  name: 'wikilink',
  level: 'inline',
  start(src: string) {
    const idxBracket = src.indexOf('[[')
    const idxBacktick = src.indexOf('`[[')
    if (idxBracket === -1) return idxBacktick
    if (idxBacktick === -1) return idxBracket
    return Math.min(idxBracket, idxBacktick)
  },
  tokenizer(src: string) {
    // 1) Accidental single-backtick wrapped `[[Page Title]]`
    const backtickRule = /^`\[\[([^\[\]|`\n]+?)(?:\|([^\[\]`\n]+?))?\]\]`/
    const mBacktick = backtickRule.exec(src)
    if (mBacktick) {
      return {
        type: 'wikilink',
        raw: mBacktick[0],
        target: mBacktick[1].trim(),
        label: (mBacktick[2] || mBacktick[1]).trim(),
      }
    }

    // 2) Standard [[Page Title]] or [[Page Title|Label]]
    const rule = /^\[\[([^\[\]|\n]+?)(?:\|([^\[\]\n]+?))?\]\]/
    const m = rule.exec(src)
    if (m) {
      return {
        type: 'wikilink',
        raw: m[0],
        target: m[1].trim(),
        label: (m[2] || m[1]).trim(),
      }
    }
    return undefined
  },
  renderer(token: any) {
    return renderChip(token.target, token.label)
  },
}

/**
 * CJK-safe bare URL inline extension:
 * Standard GFM autolink greedily swallows immediately-following Chinese punctuation/text
 * (e.g. "http://data.europa.eu/eli/reg/2025/40/oj）编制。" -> broken %EF%BC%89 URL).
 * This tokenizer matches strictly RFC-3986 ASCII URL chars and trims unbalanced trailing
 * punctuation so Chinese text/brackets stay outside the <a> tag.
 */
const safeBareUrlExtension: TokenizerAndRendererExtension = {
  name: 'safeBareUrl',
  level: 'inline',
  start(src: string) {
    const m = /https?:\/\//i.exec(src)
    return m ? m.index : undefined
  },
  tokenizer(src: string) {
    const m = /^(https?:\/\/[A-Za-z0-9\-._~:/?#[\]@!$&'()*+,;=%]+)/i.exec(src)
    if (!m) return undefined
    let url = m[1]

    // Trim trailing sentence punctuation & unbalanced closing brackets
    while (url.length > 0) {
      const last = url[url.length - 1]
      if ('.!?,;:\'"'.includes(last)) {
        url = url.slice(0, -1)
        continue
      }
      if (last === ')') {
        const opens = (url.match(/\(/g) || []).length
        const closes = (url.match(/\)/g) || []).length
        if (closes > opens) {
          url = url.slice(0, -1)
          continue
        }
      }
      if (last === ']') {
        const opens = (url.match(/\[/g) || []).length
        const closes = (url.match(/\]/g) || []).length
        if (closes > opens) {
          url = url.slice(0, -1)
          continue
        }
      }
      break
    }

    if (!/^https?:\/\/[^\s]+$/i.test(url)) return undefined
    return {
      type: 'safeBareUrl',
      raw: url,
      href: url,
    }
  },
  renderer(token: any) {
    const href = String(token.href || '')
    if (!isSafeUrl(href)) {
      return escapeHtml(href)
    }
    const safeHref = escapeHtml(href)
    return `<a href="${safeHref}" target="_blank" rel="noopener noreferrer">${safeHref}</a>`
  },
}

const wikiMarked = new Marked({
  gfm: true,
  breaks: true,
})

wikiMarked.use({
  extensions: [wikilinkExtension, safeBareUrlExtension],
  renderer: {
    html(raw: any) {
      const text = typeof raw === 'string' ? raw : String(raw?.text ?? raw?.raw ?? '')
      return sanitizeInlineHtml(text)
    },
    link(href: any, title: any, text: any) {
      // 兼容 marked v12 传参 (href, title, text) 与对象传参
      const isObj = href && typeof href === 'object'
      const rawHref = isObj ? href.href : href
      const rawTitle = isObj ? href.title : title
      const rawText = isObj ? (href.text ?? '') : (text ?? '')
      if (!isSafeUrl(rawHref)) {
        return `<span class="blocked-link" title="已拦截不安全链接">${rawText}</span>`
      }
      const titleAttr = rawTitle ? ` title="${escapeHtml(String(rawTitle))}"` : ''
      return `<a href="${escapeHtml(String(rawHref))}" target="_blank" rel="noopener noreferrer"${titleAttr}>${rawText}</a>`
    },
  },
})

/**
 * Clean raw [[Document Title]] markup for clipboard copy in compact citation mode.
 */
export function stripWikilinksForCopy(md: string): string {
  if (!md) return ''
  return md
    .replace(/\s*`?\[\[[^\[\]\n]+?\]\]`?/g, '')
    .replace(/[ \t]+([。，、；：！？.,;:!?])/g, '$1')
    .replace(/[ \t]{2,}/g, ' ')
    .trim()
}

/**
 * Render Markdown to sanitized HTML with safe native [[Page Title]] clickable chips.
 * Optionally pass `citationIndexMap` (normalized title -> 1-based right-rail index) and
 * `citeDisplayMode` ('full' shows badge + title; 'ref' renders compact English Ref.N; 'compact' renders Google-style superscript [N]).
 */
export function renderWikiMarkdown(
  md: string,
  citationIndexMap?: Record<string, number> | null,
  citeDisplayMode: 'full' | 'ref' | 'compact' = 'full'
): string {
  if (!md) return ''
  activeCitationIndexMap = citationIndexMap || null
  activeCiteDisplayMode = citeDisplayMode
  try {
    return wikiMarked.parse(md) as string
  } finally {
    activeCitationIndexMap = null
    activeCiteDisplayMode = 'full'
  }
}
