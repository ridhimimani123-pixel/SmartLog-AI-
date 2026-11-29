import axios, {
  AxiosError,
  type AxiosInstance,
  type InternalAxiosRequestConfig,
} from 'axios'
import type {
  LoginInput,
  RegisterInput,
  TokenResponse,
  User,
} from '../types/api'
import {
  AUTH_EVENTS,
  clearSession,
  getAccessToken,
  getRefreshToken,
  updateSession,
} from './authStorage'

const BASE_URL = import.meta.env.VITE_API_URL ?? '/api/v1'

export const api: AxiosInstance = axios.create({
  baseURL: BASE_URL,
  timeout: 20000,
})

api.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const token = getAccessToken()
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

let refreshPromise: Promise<string | null> | null = null

async function refreshAccessToken(): Promise<string | null> {
  const refreshToken = getRefreshToken()
  if (!refreshToken) return null
  try {
    const { data } = await axios.post<TokenResponse>(
      `${BASE_URL}/auth/refresh`,
      { refresh_token: refreshToken },
      { headers: { 'Content-Type': 'application/json' }, timeout: 20000 },
    )
    updateSession({
      access_token: data.access_token,
      refresh_token: data.refresh_token,
      user: data.user,
    })
    window.dispatchEvent(new CustomEvent<TokenResponse>(AUTH_EVENTS.refreshed, { detail: data }))
    return data.access_token
  } catch {
    return null
  }
}

function isAuthCall(url?: string): boolean {
  if (!url) return false
  return url.includes('/auth/login') || url.includes('/auth/register') || url.includes('/auth/refresh')
}

api.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const original = error.config as (InternalAxiosRequestConfig & { _retry?: boolean }) | undefined
    const status = error.response?.status

    if (status === 401 && original && !original._retry && !isAuthCall(original.url)) {
      original._retry = true
      refreshPromise ??= refreshAccessToken().finally(() => {
        refreshPromise = null
      })
      const token = await refreshPromise
      if (token) {
        original.headers.Authorization = `Bearer ${token}`
        return api(original)
      }
      clearSession()
      window.dispatchEvent(new Event(AUTH_EVENTS.logout))
      if (!window.location.pathname.startsWith('/login')) {
        const next = encodeURIComponent(window.location.pathname + window.location.search)
        window.location.assign(`/login?expired=1&next=${next}`)
      }
    }
    return Promise.reject(error)
  },
)

/** Pull a human-readable message out of FastAPI / network errors. */
export function apiErrorMessage(error: unknown, fallback = 'Something went wrong. Please try again.'): string {
  if (axios.isAxiosError(error)) {
    const detail = (error.response?.data as { detail?: unknown } | undefined)?.detail
    if (Array.isArray(detail)) {
      // FastAPI returns validation errors as an array of objects with loc, msg, type
      const first = detail[0] as { msg?: string; loc?: (string | number)[] }
      if (first?.msg) {
        // Extract field name from loc, e.g. ['body', 'file'] or ['file']
        const loc = first.loc
        const fieldName = Array.isArray(loc) ? loc.pop() : String(loc)
        return `${fieldName}: ${first.msg}`
      }
      return detail.toString()
    }
    if (typeof detail === 'string') {
      // Try to extract field name from detail like "Field required: file"
      const fieldMatch = detail.match(/^(.+?): .+$/)
      if (fieldMatch) return `${fieldMatch[1]}: ${detail}`
      return detail
    }
    if (!error.response) return 'Cannot reach the SmartLog AI API. Is the backend running on port 8000?'
  }
  if (error instanceof Error && error.message) return error.message
  return fallback
}

export function isUnauthorized(error: unknown): boolean {
  return axios.isAxiosError(error) && error.response?.status === 401
}

export const authApi = {
  async login(input: LoginInput): Promise<TokenResponse> {
    const { data } = await api.post<TokenResponse>('/auth/login', input)
    return data
  },
  async register(input: RegisterInput): Promise<TokenResponse> {
    const { data } = await api.post<TokenResponse>('/auth/register', input)
    return data
  },
  async me(): Promise<User> {
    const { data } = await api.get<User>('/auth/me')
    return data
  },
  async refresh(refresh_token: string): Promise<TokenResponse> {
    const { data } = await api.post<TokenResponse>('/auth/refresh', { refresh_token })
    return data
  },
}

export { BASE_URL as API_BASE_URL }
