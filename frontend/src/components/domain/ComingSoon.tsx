import type { ReactNode } from 'react'
import { ArrowRight, Sparkles } from 'lucide-react'
import { Badge } from '../ui/Badge'
import { Card } from '../ui/Card'

export function ComingSoon({
  eyebrow,
  title,
  description,
  phase,
  bullets,
  icon,
  footnote,
}: {
  eyebrow: string
  title: string
  description: string
  phase: string
  bullets: string[]
  icon: ReactNode
  footnote?: string
}) {
  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">{eyebrow}</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">{title}</h1>
          <p className="mt-2 max-w-2xl text-sm leading-relaxed text-muted">{description}</p>
        </div>
        <Badge tone="brand" dot>
          {phase}
        </Badge>
      </div>

      <Card className="overflow-hidden">
        <div className="grid gap-6 p-6 sm:p-8 lg:grid-cols-[1.1fr_1fr] lg:items-center">
          <div>
            <div className="mb-4 grid size-12 place-items-center rounded-2xl border border-line bg-gradient-to-br from-brand/15 to-accent/10 text-brand">
              {icon}
            </div>
            <h2 className="text-base font-semibold text-fg">Planned for {phase}</h2>
            <ul className="mt-4 space-y-3">
              {bullets.map((bullet) => (
                <li key={bullet} className="flex gap-2.5 text-sm text-muted">
                  <Sparkles className="mt-0.5 size-4 shrink-0 text-brand/80" />
                  <span className="leading-relaxed">{bullet}</span>
                </li>
              ))}
            </ul>
            {footnote && <p className="mt-5 text-xs text-muted/80">{footnote}</p>}
          </div>

          <div className="rounded-2xl border border-dashed border-line bg-panel-2/40 p-5">
            <div className="flex items-center justify-between text-[11px] font-medium tracking-wide text-muted uppercase">
              <span>Module status</span>
              <span className="text-brand">Not wired yet</span>
            </div>
            <div className="mt-4 space-y-2.5">
              {[72, 54, 86, 40].map((width, index) => (
                <div key={index} className="h-3 rounded-full bg-panel-2" style={{ width: `${width}%` }} />
              ))}
            </div>
            <p className="mt-5 text-xs leading-relaxed text-muted">
              This route exists so navigation, auth and layout can be reviewed now. Real data from
              <code className="mx-1 rounded bg-panel px-1 py-0.5 font-mono text-[11px] text-brand">/api/v1</code>
              lands here in {phase}.
            </p>
            <div className="mt-4 flex items-center gap-1.5 text-xs font-semibold text-brand">
              Backend endpoints already live <ArrowRight className="size-3.5" />
            </div>
          </div>
        </div>
      </Card>
    </div>
  )
}
