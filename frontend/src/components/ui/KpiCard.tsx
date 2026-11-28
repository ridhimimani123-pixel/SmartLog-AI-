import { ArrowDownRight, ArrowRight, ArrowUpRight } from 'lucide-react'
import { Card } from './Card'
import { Skeleton } from './Skeleton'
import { Sparkline, trendFromSeries, type Trend } from './Sparkline'
import { cn } from '../../lib/cn'

interface KpiCardProps {
  label: string
  value: string | number
  hint?: string
  series?: number[]
  trend?: Trend
  icon: React.ReactNode
  tone?: 'brand' | 'violet' | 'emerald' | 'amber' | 'rose'
  loading?: boolean
}

const tones: Record<NonNullable<KpiCardProps['tone']>, string> = {
  brand: 'from-brand/15 to-brand/0 text-brand',
  violet: 'from-violet/15 to-violet/0 text-violet',
  emerald: 'from-emerald-400/15 to-emerald-400/0 text-emerald-400',
  amber: 'from-amber-400/15 to-amber-400/0 text-amber-400',
  rose: 'from-rose-400/15 to-rose-400/0 text-rose-400',
}

export function KpiCard({
  label,
  value,
  hint,
  series = [],
  trend,
  icon,
  tone = 'brand',
  loading = false,
}: KpiCardProps) {
  const resolvedTrend = trend ?? trendFromSeries(series)

  if (loading) {
    return (
      <Card className="p-5">
        <div className="flex items-start justify-between">
          <Skeleton className="h-3 w-24" />
          <Skeleton className="size-8 rounded-xl" />
        </div>
        <Skeleton className="mt-4 h-7 w-20" />
        <Skeleton className="mt-2 h-3 w-32" />
        <Skeleton className="mt-4 h-7 w-full" />
      </Card>
    )
  }

  return (
    <Card className="group relative overflow-hidden p-5 transition-all duration-300 hover:border-brand/30 hover:shadow-[0_22px_60px_-36px_rgba(34,211,238,0.35)]">
      <div
        className={cn(
          'pointer-events-none absolute inset-x-0 top-0 h-24 bg-gradient-to-b opacity-70',
          tones[tone],
        )}
      />
      <div className="relative flex items-start justify-between gap-3">
        <p className="text-[11px] font-semibold tracking-[0.14em] text-muted uppercase">{label}</p>
        <span
          className={cn(
            'grid size-9 place-items-center rounded-xl border border-line bg-panel-2/70 backdrop-blur',
            tones[tone].split(' ').pop(),
          )}
        >
          {icon}
        </span>
      </div>
      <div className="relative mt-3 flex items-end justify-between gap-3">
        <div>
          <p className="text-2xl font-extrabold tracking-tight text-fg">{value}</p>
          {hint && <p className="mt-0.5 text-[11px] text-muted">{hint}</p>}
        </div>
        <TrendChip trend={resolvedTrend} />
      </div>
      <div className="relative mt-3">
        <Sparkline data={series} trend={resolvedTrend} />
      </div>
    </Card>
  )
}

function TrendChip({ trend }: { trend: Trend }) {
  const Icon = trend === 'up' ? ArrowUpRight : trend === 'down' ? ArrowDownRight : ArrowRight
  const color =
    trend === 'up' ? 'text-emerald-400' : trend === 'down' ? 'text-rose-400' : 'text-muted'
  const label = trend === 'up' ? 'Up' : trend === 'down' ? 'Down' : 'Flat'
  return (
    <span className={cn('inline-flex items-center gap-0.5 text-[11px] font-semibold', color)}>
      <Icon className="size-3.5" />
      {label}
    </span>
  )
}
