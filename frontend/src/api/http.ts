import axios from 'axios'

const ADMIN_TOKEN_KEY = 'regwiki_admin_token'

type UnauthorizedHandler = () => void
let unauthorizedHandler: UnauthorizedHandler | null = null
let currentUserLabel = ''
let currentSource = ''

export function setCurrentUserLabel(label: string): void {
  currentUserLabel = String(label || '').trim().slice(0, 64)
}

export function getCurrentUserLabel(): string {
  return currentUserLabel
}

export function setCurrentSource(source: string): void {
  currentSource = String(source || '').trim().slice(0, 24)
}

function getAdminToken(): string {
  try {
    return window.sessionStorage.getItem(ADMIN_TOKEN_KEY) || ''
  } catch {
    return ''
  }
}

export function setAdminToken(token: string): void {
  try {
    if (token) {
      window.sessionStorage.setItem(ADMIN_TOKEN_KEY, token)
    } else {
      window.sessionStorage.removeItem(ADMIN_TOKEN_KEY)
    }
  } catch {
    // ignore storage errors in private browsing
  }
}

export function clearAdminToken(): void {
  setAdminToken('')
}

export function onAdminUnauthorized(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler
}

/**
 * Build a sub-path-safe API URL relative to the current page base (`./api/...`).
 * Works transparently for both root hosting (`http(s)://ip:18801/`) and reverse-proxy sub-paths (`https://host/regwiki/`).
 */
export function resolveApiUrl(path: string): string {
  const suffix = String(path || '').replace(/^\/+/, '')
  return suffix ? `./api/${suffix}` : './api'
}

export const http = axios.create({
  baseURL: './api',
  timeout: 180000,
})

http.interceptors.request.use((config) => {
  config.headers = config.headers || {}
  const token = getAdminToken()
  if (token) {
    config.headers['X-Admin-Token'] = token
  }
  if (currentUserLabel && !config.headers['X-RegWiki-User']) {
    config.headers['X-RegWiki-User'] = encodeURIComponent(currentUserLabel)
  }
  if (currentSource && !config.headers['X-RegWiki-Source']) {
    config.headers['X-RegWiki-Source'] = currentSource
  }
  return config
})

http.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status
    const url = String(error?.config?.url || '')
    const detail = error?.response?.data?.detail
    if (detail && typeof detail === 'string') {
      error.message = detail
    }
    if (status === 401 && !url.includes('/auth/login') && !url.includes('/auth/handoff/exchange')) {
      clearAdminToken()
      if (unauthorizedHandler) {
        unauthorizedHandler()
      }
    }
    return Promise.reject(error)
  }
)
