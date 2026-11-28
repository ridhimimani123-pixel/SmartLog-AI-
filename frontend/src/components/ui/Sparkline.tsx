import { cn } from '../../lib/cn'

export type Trend = 'up' | 'down' | 'flat'

export function trendFromSeries(series: number[]): Trend {
  if (series.length < 2) return 'flat'
  const first = series[0]
  const last = series[series.length - 1]
  const delta = last - first
  const scale = Math.max(Math.abs(first), 1)
  if (delta / scale > 0.04) return 'up'
  if (delta / scale < -0.04) return 'down'
  return 'flat'
}

export function Sparkline({
  data,
  trend = 'flat',
  className,
}: {
  data: number[]
  trend?: Trend
  className?: string
}) {
  const width = 96
  const height = 28
  const pad = 2

  if (!data || data.length === 0) {
    return <svg viewBox={`0 0 ${width} ${height}`} className={cn('h-7 w-24', className)} aria-hidden />
  }

  const min = Math.min(...data)
  const max = Math.max(...data)
  const range = max - min || 1
  const step = data.length > 1 ? width / (data.length - 1) : width

  const points = data
    .map((value, index) => {
      const x = index * step
      const y = height - pad - ((value - min) / range) * (height - pad * 2)
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')

  const stroke =
    trend === 'up' ? '#34d399' : trend === 'down' ? '#fb7185' : '#22d3ee'

  return (
    <svg viewBox={`0 0 ${width} ${height}`} className={cn('h-7 w-24', className)} aria-hidden>
      <defs>
        <linearGradient id={`g-${trend}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={stroke} stopOpacity="0.28" />
          <stop offset="100%" stopColor={stroke} stopOpacity="0" />
        </linearGradient>
      </defs>
      <polygon
        points={`0,${height} ${points} ${width},${height}`}
        fill={`url(#g-${trend})`}
      />
      <polyline
        points={points}
        fill="none"
        stroke={stroke}
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle
        cx={width}
        cy={height - pad - ((data[data.length - 1] - min) / range) * (height - pad * 2)}
        r="2.2"
        fill={stroke}
      />
    </svg>
  )
}
