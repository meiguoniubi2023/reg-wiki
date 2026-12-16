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
 * Format answer Markdown for clipboard copy:
 * - compact=true: strip citation tags completely for clean prose
 * - compact=false: unwrap raw `[[Target|Label]]` / `[[Title]]` brackets into plain readable titles
 */
export function formatMarkdownForCopy(md: string, compact: boolean): string {
  if (!md) return ''
  if (compact) return stripWikilinksForCopy(md)
  return md
    .replace(/`?\[\[([^\[\]|\n]+?)(?:\|([^\[\]\n]+?))?\]\]`?/g, (_m, target: string, label?: string) =>
      (label || target || '').trim()
    )
    .replace(/[ \t]+([。，、；：！？.,;:!?])/g, '$1')
    .trim()
}

/**
 * Parse a single GFM Markdown table row into cell strings while respecting escaped pipes (`\|`).
 */
export function parseMarkdownTableRow(line: string): string[] {
  let raw = (line || '').trim()
  if (!raw) return []
  if (raw.startsWith('|')) raw = raw.slice(1)
  if (raw.endsWith('|') && !raw.endsWith('\\|')) raw = raw.slice(0, -1)

  const cells: string[] = []
  let cur = ''
  for (let i = 0; i < raw.length; i++) {
    const ch = raw[i]
    if (ch === '\\' && i + 1 < raw.length && raw[i + 1] === '|') {
      cur += '|'
      i++
    } else if (ch === '|') {
      cells.push(cur.trim())
      cur = ''
    } else {
      cur += ch
    }
  }
  cells.push(cur.trim())
  return cells
}

/**
 * Safely render inline Markdown inside a single Excel / table cell (supports `<br/>`, bold, links, wikilinks).
 */
export function renderCellInlineHtml(cellText: string): string {
  if (!cellText) return ''
  try {
    return wikiMarked.parseInline(cellText) as string
  } catch {
    return sanitizeInlineHtml(cellText)
  }
}

const LONG_CELL_CHAR_THRESHOLD = 140
const LONG_CELL_BR_THRESHOLD = 4

function enhanceMarkdownTables(html: string): string {
  if (!html || !html.includes('<table') || typeof document === 'undefined') {
    return html
  }
  const tpl = document.createElement('template')
  tpl.innerHTML = html

  const tables = Array.from(tpl.content.querySelectorAll('table'))
  if (!tables.length) return html

  for (const table of tables) {
    if (table.closest('.md-table-shell')) continue

    const headCells = Array.from(table.querySelectorAll('thead tr:first-child th'))
    const bodyRows = Array.from(table.querySelectorAll('tbody tr'))
    const colCount = Math.max(
      headCells.length,
      bodyRows.reduce((m, tr) => Math.max(m, tr.children.length), 0)
    )
    if (colCount === 0) continue

    const colStats = Array.from({ length: colCount }, (_, idx) => ({
      headerLen: (headCells[idx]?.textContent || '').trim().length,
      maxLen: 0,
      maxBr: 0,
    }))

    for (const tr of bodyRows) {
      const cells = Array.from(tr.children)
      for (let c = 0; c < cells.length && c < colCount; c++) {
        const td = cells[c] as HTMLElement
        const txtLen = (td.textContent || '').trim().length
        const brCnt = td.querySelectorAll('br').length
        if (txtLen > colStats[c].maxLen) colStats[c].maxLen = txtLen
        if (brCnt > colStats[c].maxBr) colStats[c].maxBr = brCnt
      }
    }

    const colClasses = colStats.map((st) => {
      if (st.maxLen <= 10 && st.headerLen <= 6 && st.maxBr === 0) return 'md-col-xs'
      if (st.maxLen <= 28 && st.maxBr <= 1) return 'md-col-sm'
      if (st.maxLen <= 90 && st.maxBr <= 2) return 'md-col-md'
      return 'md-col-lg'
    })
    const lgColCount = colClasses.filter((c) => c === 'md-col-lg').length
    const isWideTable = colCount >= 5 || (colCount === 4 && lgColCount >= 2)

    headCells.forEach((th, idx) => {
      if (colClasses[idx]) th.classList.add(colClasses[idx])
    })

    let clampedCount = 0
    for (const tr of bodyRows) {
      const cells = Array.from(tr.children)
      for (let c = 0; c < cells.length && c < colCount; c++) {
        const td = cells[c] as HTMLElement
        if (colClasses[c]) td.classList.add(colClasses[c])

        const txtLen = (td.textContent || '').trim().length
        const brCnt = td.querySelectorAll('br').length
        if (txtLen > LONG_CELL_CHAR_THRESHOLD || brCnt >= LONG_CELL_BR_THRESHOLD) {
          const clamp = document.createElement('div')
          clamp.className = 'md-cell-clamp is-clamped'

          const body = document.createElement('div')
          body.className = 'md-cell-body'
          while (td.firstChild) {
            body.appendChild(td.firstChild)
          }

          const btn = document.createElement('button')
          btn.type = 'button'
          btn.className = 'md-cell-toggle'
          btn.setAttribute('data-md-cell-toggle', '1')
          btn.textContent = '展开全文 ▾'

          clamp.appendChild(body)
          clamp.appendChild(btn)
          td.appendChild(clamp)
          clampedCount++
        }
      }
    }

    table.classList.add('md-smart-table')
    if (colCount >= 5 && colStats[0].maxLen <= 18 && colStats[0].headerLen <= 10) {
      table.classList.add('has-sticky-first-col')
    }

    const shell = document.createElement('div')
    shell.className = 'md-table-shell'
    shell.classList.add(isWideTable ? 'is-wide-table' : 'is-fluid-table')

    const showBar = clampedCount > 0 || isWideTable || bodyRows.length >= 8
    if (showBar) {
      const bar = document.createElement('div')
      bar.className = 'md-table-bar'

      const meta = document.createElement('span')
      meta.className = 'md-table-meta'
      const scrollHint = isWideTable ? ' · 支持横向滚动' : ''
      meta.textContent = `共 ${bodyRows.length} 行 · ${colCount} 列${scrollHint}`
      bar.appendChild(meta)

      if (clampedCount > 0) {
        const actions = document.createElement('div')
        actions.className = 'md-table-actions'
        const toggleAllBtn = document.createElement('button')
        toggleAllBtn.type = 'button'
        toggleAllBtn.className = 'md-table-btn'
        toggleAllBtn.setAttribute('data-md-table-toggle-all', '1')
        toggleAllBtn.setAttribute('data-expanded', '0')
        toggleAllBtn.setAttribute('data-count', String(clampedCount))
        toggleAllBtn.textContent = `全部展开长列 (${clampedCount})`
        actions.appendChild(toggleAllBtn)
        bar.appendChild(actions)
      }
      shell.appendChild(bar)
    }

    const scrollWrap = document.createElement('div')
    scrollWrap.className = 'md-table-scroll'

    const parent = table.parentNode
    if (parent) {
      parent.insertBefore(shell, table)
      scrollWrap.appendChild(table)
      shell.appendChild(scrollWrap)
    }
  }

  return tpl.innerHTML
}

/**
 * Global delegated click handler for smart table cell/table expand-collapse controls.
 * Registered once on document in App.vue so every `.markdown-body` view works automatically.
 */
export function handleSmartTableClick(e: MouseEvent): void {
  const target = e.target as HTMLElement | null
  if (!target) return

  const cellBtn = target.closest('[data-md-cell-toggle]') as HTMLButtonElement | null
  if (cellBtn) {
    e.stopPropagation()
    const clamp = cellBtn.closest('.md-cell-clamp')
    if (!clamp) return
    const nowClamped = clamp.classList.toggle('is-clamped')
    cellBtn.textContent = nowClamped ? '展开全文 ▾' : '收起 ▴'

    const shell = clamp.closest('.md-table-shell')
    const allBtn = shell?.querySelector('[data-md-table-toggle-all]') as HTMLButtonElement | null
    if (shell && allBtn) {
      const remainingClamped = shell.querySelectorAll('.md-cell-clamp.is-clamped').length
      const total = allBtn.getAttribute('data-count') || String(shell.querySelectorAll('.md-cell-clamp').length)
      if (remainingClamped === 0) {
        allBtn.setAttribute('data-expanded', '1')
        allBtn.textContent = '紧凑折叠长列'
      } else {
        allBtn.setAttribute('data-expanded', '0')
        allBtn.textContent = `全部展开长列 (${total})`
      }
    }
    return
  }

  const allBtn = target.closest('[data-md-table-toggle-all]') as HTMLButtonElement | null
  if (allBtn) {
    e.stopPropagation()
    const shell = allBtn.closest('.md-table-shell')
    if (!shell) return
    const isExpanded = allBtn.getAttribute('data-expanded') === '1'
    const nextExpand = !isExpanded
    const clamps = Array.from(shell.querySelectorAll('.md-cell-clamp'))
    for (const clamp of clamps) {
      clamp.classList.toggle('is-clamped', !nextExpand)
      const btn = clamp.querySelector('[data-md-cell-toggle]')
      if (btn) btn.textContent = nextExpand ? '收起 ▴' : '展开全文 ▾'
    }
    const total = allBtn.getAttribute('data-count') || String(clamps.length)
    allBtn.setAttribute('data-expanded', nextExpand ? '1' : '0')
    allBtn.textContent = nextExpand ? '紧凑折叠长列' : `全部展开长列 (${total})`
  }
}

/**
 * Render Markdown to sanitized HTML with safe native [[Page Title]] clickable chips
 * and smart responsive table enhancement (column sizing, sticky headers, long-cell clamping).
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
    const rawHtml = wikiMarked.parse(md) as string
    return enhanceMarkdownTables(rawHtml)
  } finally {
    activeCitationIndexMap = null
    activeCiteDisplayMode = 'full'
  }
}
