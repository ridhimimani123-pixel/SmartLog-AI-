import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { CornerDownLeft, Search } from 'lucide-react'
import { cn } from '../../lib/cn'
import { useAuthStore } from '../../store/auth'
import { navForRole } from './nav'

export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const navigate = useNavigate()
  const user = useAuthStore((s) => s.user)
  const inputRef = useRef<HTMLInputElement>(null)

  const items = useMemo(() => {
    const all = navForRole(user?.role)
    const q = query.trim().toLowerCase()
    return q ? all.filter((i) => i.label.toLowerCase().includes(q)) : all
  }, [query, user?.role])

  useEffect(() => {
    if (open) {
      setQuery('')
      setActive(0)
      const t = window.setTimeout(() => inputRef.current?.focus(), 30)
      return () => window.clearTimeout(t)
    }
    return undefined
  }, [open])

  useEffect(() => {
    if (!open) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
      if (event.key === 'ArrowDown') {
        event.preventDefault()
        setActive((i) => (items.length ? (i + 1) % items.length : 0))
      }
      if (event.key === 'ArrowUp') {
        event.preventDefault()
        setActive((i) => (items.length ? (i - 1 + items.length) % items.length : 0))
      }
      if (event.key === 'Enter' && items[active]) {
        event.preventDefault()
        navigate(items[active].to)
        onClose()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, items, active, navigate, onClose])

  if (!open) return null

  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center px-4 pt-[12vh]" role="dialog" aria-modal="true" aria-label="Command palette">
      <div className="animate-fade-in absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={onClose} />
      <div className="animate-fade-up relative w-full max-w-lg overflow-hidden rounded-2xl border border-line bg-panel shadow-2xl">
        <div className="flex items-center gap-3 border-b border-line px-4">
          <Search className="size-4 shrink-0 text-muted" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              setActive(0)
            }}
            placeholder="Jump to a page…"
            className="h-12 flex-1 bg-transparent text-sm text-fg outline-none placeholder:text-muted/70"
            aria-label="Search pages"
          />
          <kbd className="rounded-md border border-line bg-panel-2 px-1.5 py-0.5 font-mono text-[10px] text-muted">Esc</kbd>
        </div>
        <div className="max-h-80 overflow-y-auto p-2">
          {items.length === 0 && (
            <p className="px-3 py-6 text-center text-xs text-muted">No pages match “{query}”.</p>
          )}
          {items.map((item, index) => {
            const Icon = item.icon
            return (
              <button
                key={item.to}
                type="button"
                onMouseEnter={() => setActive(index)}
                onClick={() => {
                  navigate(item.to)
                  onClose()
                }}
                className={cn(
                  'focus-ring flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-sm transition-colors',
                  index === active ? 'bg-panel-2 text-fg' : 'text-muted hover:bg-panel-2/60',
                )}
              >
                <Icon className="size-4 text-brand" />
                <span className="flex-1">{item.label}</span>
                <span className="text-[10px] tracking-wide text-muted/70 uppercase">{item.phase}</span>
                {index === active && <CornerDownLeft className="size-3.5 text-muted" />}
              </button>
            )
          })}
        </div>
      </div>
    </div>
  )
}
