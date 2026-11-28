import { create } from 'zustand'

export type Theme = 'dark' | 'light'

const THEME_KEY = 'smartlog.theme'

function readTheme(): Theme {
  if (typeof window === 'undefined') return 'dark'
  const stored = window.localStorage.getItem(THEME_KEY)
  return stored === 'light' ? 'light' : 'dark'
}

function applyTheme(theme: Theme) {
  if (typeof document === 'undefined') return
  document.documentElement.dataset.theme = theme
  document.documentElement.style.colorScheme = theme
}

interface ThemeState {
  theme: Theme
  setTheme: (theme: Theme) => void
  toggle: () => void
}

export const useThemeStore = create<ThemeState>((set, get) => ({
  theme: readTheme(),
  setTheme(theme) {
    applyTheme(theme)
    if (typeof window !== 'undefined') window.localStorage.setItem(THEME_KEY, theme)
    set({ theme })
  },
  toggle() {
    get().setTheme(get().theme === 'dark' ? 'light' : 'dark')
  },
}))

// Apply before React paints so there is no flash of the wrong theme.
applyTheme(useThemeStore.getState().theme)
