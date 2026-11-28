import { BadgeCheck, CalendarDays, Clock3, Mail, ShieldCheck } from 'lucide-react'
import { Badge } from '../components/ui/Badge'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { formatDate, formatDateTime, initials } from '../lib/format'
import { useAuthStore } from '../store/auth'
import { useThemeStore } from '../store/theme'

export default function Profile() {
  const user = useAuthStore((s) => s.user)
  const theme = useThemeStore((s) => s.theme)
  const toggleTheme = useThemeStore((s) => s.toggle)

  if (!user) return null

  const rows = [
    { icon: Mail, label: 'Email', value: user.email },
    { icon: ShieldCheck, label: 'Role', value: user.role },
    { icon: CalendarDays, label: 'Member since', value: formatDate(user.created_at) },
    { icon: Clock3, label: 'Last sign-in', value: formatDateTime(user.last_login_at) },
  ]

  return (
    <div className="animate-fade-up space-y-6">
      <div>
        <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Account</p>
        <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Your profile</h1>
        <p className="mt-2 text-sm text-muted">Session details for this browser.</p>
      </div>

      <div className="grid gap-6 lg:grid-cols-[1fr_1.2fr]">
        <Card className="overflow-hidden">
          <div className="h-24 bg-gradient-to-r from-brand/25 via-accent/20 to-violet/20" />
          <CardBody className="-mt-12">
            <span
              className="grid size-20 place-items-center rounded-2xl border-4 border-panel text-xl font-extrabold text-[#04121a] shadow-xl"
              style={{ backgroundColor: user.avatar_color ?? '#22d3ee' }}
            >
              {initials(user.full_name)}
            </span>
            <h2 className="mt-4 text-lg font-bold text-fg">{user.full_name}</h2>
            <p className="text-sm text-muted">{user.email}</p>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Badge tone={user.role === 'admin' ? 'violet' : user.role === 'analyst' ? 'brand' : 'neutral'}>
                {user.role}
              </Badge>
              <Badge tone={user.is_active ? 'success' : 'danger'} dot>
                {user.is_active ? 'Active' : 'Inactive'}
              </Badge>
            </div>
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Session" subtitle="Editable profile fields arrive in Phase 7." />
          <CardBody className="space-y-4">
            {rows.map(({ icon: Icon, label, value }) => (
              <div key={label} className="flex items-center gap-3 rounded-xl border border-line bg-panel-2/40 px-3.5 py-3">
                <span className="grid size-8 place-items-center rounded-lg bg-panel text-brand">
                  <Icon className="size-4" />
                </span>
                <div className="min-w-0">
                  <p className="text-[11px] tracking-wide text-muted uppercase">{label}</p>
                  <p className="truncate text-sm font-medium text-fg capitalize">{value}</p>
                </div>
              </div>
            ))}

            <div className="flex items-center justify-between rounded-xl border border-line bg-panel-2/40 px-3.5 py-3">
              <div className="flex items-center gap-3">
                <span className="grid size-8 place-items-center rounded-lg bg-panel text-brand">
                  <BadgeCheck className="size-4" />
                </span>
                <div>
                  <p className="text-[11px] tracking-wide text-muted uppercase">Appearance</p>
                  <p className="text-sm font-medium text-fg capitalize">{theme} theme</p>
                </div>
              </div>
              <button
                type="button"
                onClick={toggleTheme}
                className="focus-ring rounded-lg border border-line px-3 py-1.5 text-xs font-semibold text-muted transition-colors hover:border-brand/40 hover:text-fg"
              >
                Switch to {theme === 'dark' ? 'light' : 'dark'}
              </button>
            </div>
          </CardBody>
        </Card>
      </div>
    </div>
  )
}
