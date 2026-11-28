import { NavLink } from 'react-router-dom'
import { ChevronsLeft, ChevronsRight, X } from 'lucide-react'
import { cn } from '../../lib/cn'
import { useAuthStore } from '../../store/auth'
import { Badge } from '../ui/Badge'
import { Logo } from '../ui/Logo'
import { navForRole } from './nav'

interface SidebarProps {
  collapsed: boolean
  mobileOpen: boolean
  onToggleCollapse: () => void
  onCloseMobile: () => void
}

export function Sidebar({ collapsed, mobileOpen, onToggleCollapse, onCloseMobile }: SidebarProps) {
  const user = useAuthStore((s) => s.user)
  const items = navForRole(user?.role)

  const content = (
    <div className="flex h-full flex-col">
      <div className={cn('flex h-16 items-center border-b border-line px-4', collapsed && 'justify-center px-0')}>
        <NavLink to="/dashboard" className="focus-ring rounded-lg" aria-label="SmartLog AI dashboard">
          <Logo size={collapsed ? 'sm' : 'md'} withWordmark={!collapsed} />
        </NavLink>
        <button
          type="button"
          onClick={onCloseMobile}
          className="focus-ring ml-auto grid size-9 place-items-center rounded-lg text-muted hover:bg-panel-2 hover:text-fg lg:hidden"
          aria-label="Close navigation"
        >
          <X className="size-4" />
        </button>
      </div>

      <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4" aria-label="Main">
        {!collapsed && (
          <p className="px-2 pb-2 text-[10px] font-semibold tracking-[0.16em] text-muted/70 uppercase">
            Workspace
          </p>
        )}
        {items.map((item) => {
          const Icon = item.icon
          return (
            <NavLink
              key={item.to}
              to={item.to}
              onClick={onCloseMobile}
              title={collapsed ? item.label : undefined}
              className={({ isActive }) =>
                cn(
                  'focus-ring group relative flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-all duration-200',
                  collapsed && 'justify-center px-0',
                  isActive
                    ? 'bg-gradient-to-r from-brand/15 to-accent/10 text-fg shadow-[inset_0_0_0_1px_rgba(34,211,238,0.22)]'
                    : 'text-muted hover:bg-panel-2 hover:text-fg',
                )
              }
            >
              {({ isActive }) => (
                <>
                  <span
                    className={cn(
                      'absolute left-0 h-5 w-0.5 rounded-r-full bg-brand opacity-0 transition-opacity',
                      isActive && 'opacity-100',
                    )}
                    aria-hidden
                  />
                  <Icon className={cn('size-[18px] shrink-0', isActive ? 'text-brand' : 'text-muted group-hover:text-fg')} />
                  {!collapsed && <span className="truncate">{item.label}</span>}
                </>
              )}
            </NavLink>
          )
        })}
      </nav>

      <div className="border-t border-line p-3">
        {!collapsed && user && (
          <div className="mb-3 rounded-xl border border-line bg-panel-2/60 p-3">
            <p className="truncate text-xs font-semibold text-fg">{user.full_name}</p>
            <div className="mt-1.5 flex items-center justify-between gap-2">
              <span className="truncate text-[11px] text-muted">{user.email}</span>
              <Badge tone={user.role === 'admin' ? 'violet' : user.role === 'analyst' ? 'brand' : 'neutral'}>
                {user.role}
              </Badge>
            </div>
          </div>
        )}
        <button
          type="button"
          onClick={onToggleCollapse}
          className={cn(
            'focus-ring hidden w-full items-center gap-2 rounded-xl px-3 py-2 text-xs font-medium text-muted transition-colors hover:bg-panel-2 hover:text-fg lg:flex',
            collapsed && 'justify-center px-0',
          )}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        >
          {collapsed ? <ChevronsRight className="size-4" /> : <ChevronsLeft className="size-4" />}
          {!collapsed && 'Collapse'}
        </button>
      </div>
    </div>
  )

  return (
    <>
      <aside
        className={cn(
          'fixed inset-y-0 left-0 z-40 hidden border-r border-line bg-panel/95 backdrop-blur-xl transition-[width] duration-300 lg:block',
          collapsed ? 'w-20' : 'w-64',
        )}
      >
        {content}
      </aside>

      {/* mobile drawer */}
      <div
        className={cn(
          'fixed inset-0 z-50 lg:hidden',
          mobileOpen ? 'pointer-events-auto' : 'pointer-events-none',
        )}
        aria-hidden={!mobileOpen}
      >
        <div
          className={cn(
            'absolute inset-0 bg-black/60 backdrop-blur-sm transition-opacity duration-300',
            mobileOpen ? 'opacity-100' : 'opacity-0',
          )}
          onClick={onCloseMobile}
        />
        <aside
          className={cn(
            'absolute inset-y-0 left-0 w-72 border-r border-line bg-panel shadow-2xl transition-transform duration-300',
            mobileOpen ? 'translate-x-0' : '-translate-x-full',
          )}
        >
          {content}
        </aside>
      </div>
    </>
  )
}
