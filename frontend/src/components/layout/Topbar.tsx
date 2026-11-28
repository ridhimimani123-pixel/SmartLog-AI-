import { Bell, Menu, Moon, PanelLeft, Search, Sun } from 'lucide-react'
import toast from 'react-hot-toast'
import { useThemeStore } from '../../store/theme'
import { useAuthStore } from '../../store/auth'
import { Badge } from '../ui/Badge'
import { UserMenu } from './UserMenu'

interface TopbarProps {
  onOpenMobile: () => void
  onToggleCollapse: () => void
  onOpenPalette: () => void
}

export function Topbar({ onOpenMobile, onToggleCollapse, onOpenPalette }: TopbarProps) {
  const theme = useThemeStore((s) => s.theme)
  const toggleTheme = useThemeStore((s) => s.toggle)
  const user = useAuthStore((s) => s.user)

  return (
    <header className="glass sticky top-0 z-30 flex h-16 items-center gap-2 border-b border-line px-3 sm:px-5">
      <button
        type="button"
        onClick={onOpenMobile}
        className="focus-ring grid size-9 place-items-center rounded-xl text-muted hover:bg-panel-2 hover:text-fg lg:hidden"
        aria-label="Open navigation"
      >
        <Menu className="size-5" />
      </button>
      <button
        type="button"
        onClick={onToggleCollapse}
        className="focus-ring hidden size-9 place-items-center rounded-xl text-muted hover:bg-panel-2 hover:text-fg lg:grid"
        aria-label="Toggle sidebar"
      >
        <PanelLeft className="size-4" />
      </button>

      <button
        type="button"
        onClick={onOpenPalette}
        className="focus-ring ml-1 flex h-9 items-center gap-2 rounded-xl border border-line bg-panel-2/60 px-3 text-xs text-muted transition-colors hover:border-brand/40 hover:text-fg sm:min-w-56"
      >
        <Search className="size-3.5" />
        <span className="hidden sm:inline">Search or jump to…</span>
        <kbd className="ml-auto hidden rounded-md border border-line bg-panel px-1.5 py-0.5 font-mono text-[10px] sm:inline">
          Ctrl K
        </kbd>
      </button>

      <div className="ml-auto flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => {
            toggleTheme()
            toast.success(theme === 'dark' ? 'Light theme on' : 'Dark theme on', { id: 'theme' })
          }}
          className="focus-ring grid size-9 place-items-center rounded-xl text-muted hover:bg-panel-2 hover:text-fg"
          aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
        >
          {theme === 'dark' ? <Sun className="size-[18px]" /> : <Moon className="size-[18px]" />}
        </button>

        <button
          type="button"
          onClick={() => window.location.href = '/alerts'}
          className="focus-ring relative grid size-9 place-items-center rounded-xl text-muted hover:bg-panel-2 hover:text-fg"
          aria-label="Notifications"
        >
          <Bell className="size-[18px]" />
        </button>

        <div className="mx-1 hidden h-6 w-px bg-line sm:block" />
        <UserMenu />
        {user && (
          <Badge
            className="ml-1 hidden md:inline-flex"
            tone={user.role === 'admin' ? 'violet' : user.role === 'analyst' ? 'brand' : 'neutral'}
          >
            {user.role}
          </Badge>
        )}
      </div>
    </header>
  )
}
