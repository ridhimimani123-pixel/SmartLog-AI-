import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { ChevronDown, LogOut, UserRound } from 'lucide-react'
import { cn } from '../../lib/cn'
import { formatDate, initials } from '../../lib/format'
import { useAuthStore } from '../../store/auth'
import { Badge } from '../ui/Badge'

export function UserMenu() {
  const user = useAuthStore((s) => s.user)
  const logout = useAuthStore((s) => s.logout)
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onPointerDown = (event: MouseEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) setOpen(false)
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  if (!user) return null

  const handleLogout = () => {
    setOpen(false)
    logout()
    toast.success('Signed out')
    navigate('/login', { replace: true })
  }

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        className="focus-ring flex items-center gap-2 rounded-full border border-line bg-panel-2/60 py-1 pr-2.5 pl-1 transition-colors hover:border-brand/40"
      >
        <span
          className="grid size-8 place-items-center rounded-full text-xs font-bold text-[#04121a]"
          style={{ backgroundColor: user.avatar_color ?? '#22d3ee' }}
        >
          {initials(user.full_name)}
        </span>
        <span className="hidden max-w-[9rem] truncate text-xs font-semibold text-fg sm:block">
          {user.full_name.split(' ')[0]}
        </span>
        <ChevronDown className={cn('size-3.5 text-muted transition-transform', open && 'rotate-180')} />
      </button>

      {open && (
        <div
          role="menu"
          className="animate-fade-up absolute right-0 z-50 mt-2 w-64 overflow-hidden rounded-2xl border border-line bg-panel shadow-2xl"
        >
          <div className="border-b border-line px-4 py-3">
            <p className="truncate text-sm font-semibold text-fg">{user.full_name}</p>
            <p className="truncate text-xs text-muted">{user.email}</p>
            <div className="mt-2 flex items-center justify-between">
              <Badge tone={user.role === 'admin' ? 'violet' : user.role === 'analyst' ? 'brand' : 'neutral'}>
                {user.role}
              </Badge>
              <span className="text-[11px] text-muted">Since {formatDate(user.created_at)}</span>
            </div>
          </div>
          <div className="p-1.5">
            <Link
              to="/profile"
              role="menuitem"
              onClick={() => setOpen(false)}
              className="focus-ring flex items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-muted transition-colors hover:bg-panel-2 hover:text-fg"
            >
              <UserRound className="size-4" /> Profile
            </Link>
            <button
              type="button"
              role="menuitem"
              onClick={handleLogout}
              className="focus-ring flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-rose-400 transition-colors hover:bg-rose-500/10"
            >
              <LogOut className="size-4" /> Sign out
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
