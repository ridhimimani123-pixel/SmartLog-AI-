import type { User } from '../types/api'

export const AUTH_KEY = 'smartlog.auth'

export interface StoredSession {
  access_token: string
  refresh_token: string
  user: User
}

let cached: { session: StoredSession; remember: boolean } | null | undefined

function parse(raw: string | null): StoredSession | null {
  if (!raw) return null
  try {
    const value = JSON.parse(raw) as Partial<StoredSession>
    if (!value.access_token || !value.refresh_token || !value.user) return null
    return value as StoredSession
  } catch {
    return null
  }
}

export function readSession(): { session: StoredSession; remember: boolean } | null {
  if (cached !== undefined) return cached
  if (typeof window === 'undefined') {
    cached = null
    return null
  }
  const remember = parse(window.localStorage.getItem(AUTH_KEY))
  if (remember) {
    cached = { session: remember, remember: true }
    return cached
  }
  const session = parse(window.sessionStorage.getItem(AUTH_KEY))
  cached = session ? { session, remember: false } : null
  return cached
}

export function writeSession(session: StoredSession, remember: boolean): void {
  if (typeof window === 'undefined') return
  clearSession()
  const target = remember ? window.localStorage : window.sessionStorage
  target.setItem(AUTH_KEY, JSON.stringify(session))
  cached = { session, remember }
}

/** Keep the same storage slot (remember-me decision) but swap tokens/user. */
export function updateSession(session: StoredSession): void {
  const current = readSession()
  writeSession(session, current?.remember ?? true)
}

export function clearSession(): void {
  if (typeof window === 'undefined') return
  window.localStorage.removeItem(AUTH_KEY)
  window.sessionStorage.removeItem(AUTH_KEY)
  cached = null
}

export function getAccessToken(): string | null {
  return readSession()?.session.access_token ?? null
}

export function getRefreshToken(): string | null {
  return readSession()?.session.refresh_token ?? null
}

export function isRemembered(): boolean {
  return readSession()?.remember ?? false
}

export const AUTH_EVENTS = {
  logout: 'smartlog:logout',
  refreshed: 'smartlog:refreshed',
} as const
