import { create } from 'zustand'
import { AUTH_EVENTS, clearSession, readSession, writeSession } from '../lib/authStorage'
import { apiErrorMessage, authApi } from '../lib/api'
import type { User } from '../types/api'

type AuthStatus = 'idle' | 'loading' | 'ready'

interface AuthState {
  user: User | null
  status: AuthStatus
  remember: boolean
  bootstrap: () => Promise<void>
  login: (email: string, password: string, remember: boolean) => Promise<User>
  register: (fullName: string, email: string, password: string, remember: boolean) => Promise<User>
  logout: () => void
  setUser: (user: User) => void
}

export const useAuthStore = create<AuthState>((set, get) => ({
  user: null,
  status: 'idle',
  remember: false,

  async bootstrap() {
    if (get().status !== 'idle') return
    const stored = readSession()
    if (!stored) {
      set({ status: 'ready' })
      return
    }
    // Trust the cached session immediately so a network hiccup never logs the user out,
    // then confirm it (and silently refresh an expired access token) against /auth/me.
    set({ user: stored.session.user, remember: stored.remember, status: 'loading' })
    try {
      const user = await authApi.me()
      writeSession({ ...stored.session, user }, stored.remember)
      set({ user, status: 'ready' })
    } catch {
      if (get().user) {
        set({ status: 'ready' })
      } else {
        clearSession()
        set({ status: 'ready' })
      }
    }
  },

  async login(email, password, remember) {
    try {
      const tokens = await authApi.login({ email: email.trim().toLowerCase(), password })
      writeSession(
        {
          access_token: tokens.access_token,
          refresh_token: tokens.refresh_token,
          user: tokens.user,
        },
        remember,
      )
      set({ user: tokens.user, remember, status: 'ready' })
      return tokens.user
    } catch (error) {
      throw new Error(apiErrorMessage(error, 'Unable to sign in right now.'))
    }
  },

  async register(fullName, email, password, remember) {
    try {
      const tokens = await authApi.register({
        full_name: fullName.trim(),
        email: email.trim().toLowerCase(),
        password,
      })
      writeSession(
        {
          access_token: tokens.access_token,
          refresh_token: tokens.refresh_token,
          user: tokens.user,
        },
        remember,
      )
      set({ user: tokens.user, remember, status: 'ready' })
      return tokens.user
    } catch (error) {
      throw new Error(apiErrorMessage(error, 'Unable to create your account right now.'))
    }
  },

  logout() {
    clearSession()
    set({ user: null, status: 'ready', remember: false })
  },

  setUser(user) {
    const stored = readSession()
    set({ user })
    if (stored) writeSession({ ...stored.session, user }, stored.remember)
  },
}))

if (typeof window !== 'undefined') {
  window.addEventListener(AUTH_EVENTS.logout, () => {
    useAuthStore.getState().logout()
  })
  window.addEventListener(AUTH_EVENTS.refreshed, (event) => {
    const detail = (event as CustomEvent<{ user: User }>).detail
    if (detail?.user) useAuthStore.getState().setUser(detail.user)
  })
}
