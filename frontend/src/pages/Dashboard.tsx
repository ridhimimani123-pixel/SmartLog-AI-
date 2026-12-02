import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Activity, BarChart3, Cpu, Download, Flame, Gauge, Layers, ShieldAlert } from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { api, apiErrorMessage } from '../lib/api'
import { downloadBlob } from '../lib/domain'
import { localHour, parseApiDate } from '../lib/format'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { KpiCard } from '../components/ui/KpiCard'
import { Skeleton, SkeletonText } from '../components/ui/Skeleton'

const TIME_RANGES = [
  { label: '1h', hours: 1 },
  { label: '6h', hours: 6 },
  { label: '24h', hours: 24 },
  { label: '7d', hours: 168 },
  { label: '30d', hours: 720 },
]

const SEVERITY_COLORS: Record<string, string> = {
  Low: '#94a3b8',
  Medium: '#fbbf24',
  High: '#fb7185',
  Critical: '#f43f5e',
}

const PIPELINE_STAGES = ['rule', 'model', 'llm', 'abstain', 'dbscan'] as const

const STAGE_COLORS: Record<string, string> = {
  rule: '#22d3ee',
  model: '#6366f1',
  llm: '#a78bfa',
  abstain: '#fbbf24',
  dbscan: '#34d399',
}

const PIE_COLORS = ['#22d3ee', '#6366f1', '#a78bfa', '#34d399', '#fbbf24', '#fb7185', '#94a3b8', '#f472b6']

type BucketSize = '15m' | '1h' | '1d'

const BUCKET_LABELS: Record<BucketSize, string> = {
  '15m': '15-minute buckets',
  '1h': 'Hourly buckets',
  '1d': 'Daily buckets',
}

/**
 * Bucket width for the selected range, mirrored by the `bucket` query parameter
 * that /analytics/timeseries groups by: 15 minutes up to a day, an hour for a
 * week, a day beyond that. The API returns only buckets that contain logs.
 */
function bucketForRange(hours: number): BucketSize {
  if (hours <= 24) return '15m'
  if (hours <= 168) return '1h'
  return '1d'
}

function useAnalytics<T>(path: string, params: Record<string, unknown>, enabled = true) {
  return useQuery<T>({
    queryKey: [path, params],
    queryFn: async () => {
      const { data } = await api.get(path, { params })
      return data as T
    },
    enabled,
    staleTime: 15_000,
  })
}

interface Overview {
  window_hours: number
  total_logs: number
  logs_in_window: number
  avg_confidence: number
  abstain_rate: number
  bands: { high: number; medium: number; low: number }
  incidents_total: number
  incidents_open: number
  alerts_open: number
  total_predictions: number
  categories: Record<string, number>
}

interface TimeseriesPoint {
  bucket: string
  count: number
  avg_confidence: number
  critical: number
}

interface TimeseriesResponse {
  bucket: string
  hours: number
  points: TimeseriesPoint[]
}

interface HeatmapCell {
  system: string
  hour: number
  count: number
}

interface HeatmapResponse {
  days: number
  cells: HeatmapCell[]
  max_count: number
}

interface CategoryItem {
  category: string
  count: number
  avg_confidence: number
  abstained: number
}

interface CategoriesResponse {
  hours: number
  items: CategoryItem[]
}

interface SeverityItem {
  severity: string
  count: number
}

interface SeverityResponse {
  hours: number
  items: SeverityItem[]
}

interface PipelineItem {
  stage: string
  count: number
}

interface PipelineResponse {
  hours: number
  llm_configured?: boolean
  items: PipelineItem[]
}

interface LatencyResponse {
  samples: number
  p50: number
  p90: number
  p95: number
  p99: number
  mean: number
  max: number
}

interface IncidentListItem {
  id: number
  code: string
  title: string
  severity: string
  category: string
  status: string
  log_count: number
  window_start: string
  created_at: string
}

interface IncidentListResponse {
  items: IncidentListItem[]
  total: number
  page: number
  size: number
}

/**
 * Colour a heatmap cell from the counts that are actually plotted. Filled cells
 * always keep at least a 20% brand mix so they read as "has logs" even at the
 * minimum, and empty cells stay transparent with a hatched fill.
 */
const EMPTY_CELL_HATCH =
  'repeating-linear-gradient(45deg, var(--sl-line) 0, var(--sl-line) 1px, transparent 1px, transparent 4px)'

function heatColor(count: number, min: number, max: number): string {
  if (count <= 0) return 'transparent'
  const t = max <= min ? 1 : Math.min(1, Math.max(0, (count - min) / (max - min)))
  const mix = Math.round(20 + t * 70)
  return `color-mix(in srgb, var(--sl-brand) ${mix}%, var(--sl-panel-2))`
}

function formatBucketLabel(bucket: string, size: BucketSize): string {
  const d = parseApiDate(bucket)
  if (Number.isNaN(d.getTime())) return bucket
  // Daily buckets read better as a date; finer buckets keep the original HH:MM.
  if (size === '1d') return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
  return d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}

function bucketStart(date: Date, size: BucketSize): Date {
  if (size === '1d') return new Date(date.getFullYear(), date.getMonth(), date.getDate())
  const width = size === '15m' ? 15 * 60_000 : 3_600_000
  // Epoch flooring keeps 15-minute and hourly slots on local clock boundaries.
  return new Date(Math.floor(date.getTime() / width) * width)
}

function bucketIncidents(
  items: IncidentListItem[],
  size: BucketSize,
): { bucket: string; count: number }[] {
  const map = new Map<string, number>()
  for (const item of items) {
    const d = parseApiDate(item.created_at)
    if (Number.isNaN(d.getTime())) continue
    // Slot start in the viewer's local zone, matching the axis labels.
    const key = bucketStart(d, size).toISOString()
    map.set(key, (map.get(key) ?? 0) + 1)
  }
  return [...map.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([bucket, count]) => ({
      bucket,
      count,
    }))
}

export default function Dashboard() {
  const [hours, setHours] = useState(24)
  // null means "every system reported by the API"; the list is not fixed.
  const [selectedSystems, setSelectedSystems] = useState<string[] | null>(null)
  const [downloadingDaily, setDownloadingDaily] = useState(false)
  const [pdfError, setPdfError] = useState<string | null>(null)

  const bucketSize = bucketForRange(hours)

  const overview = useAnalytics<Overview>('/analytics/overview', { hours })
  const timeseries = useAnalytics<TimeseriesResponse>('/analytics/timeseries', {
    hours,
    bucket: bucketSize,
  })
  const heatmap = useAnalytics<HeatmapResponse>('/analytics/heatmap', {
    days: hours <= 24 ? 1 : hours <= 168 ? 7 : 30,
  })
  const categories = useAnalytics<CategoriesResponse>('/analytics/categories', { hours })
  const severity = useAnalytics<SeverityResponse>('/analytics/severity', { hours })
  const pipeline = useAnalytics<PipelineResponse>('/analytics/pipeline-stages', { hours })
  const latency = useAnalytics<LatencyResponse>('/analytics/latency', { limit: 5000 })
  const incidents = useAnalytics<IncidentListResponse>('/incidents', { page: 1, size: 200 })
  // Ask for a single row and read `total`, so the card is not limited by the
  // page size used for the incident chart below.
  const criticalIncidentCount = useAnalytics<IncidentListResponse>('/incidents', {
    severity: 'Critical',
    page: 1,
    size: 1,
  })

  const unknownAnomalies = useMemo(() => {
    const item = categories.data?.items.find((i) => i.category === 'unknown_anomaly')
    return item?.count ?? 0
  }, [categories.data])

  const criticalIncidents = criticalIncidentCount.data?.total ?? 0

  const mediumLowShare = useMemo(() => {
    const o = overview.data
    if (!o || !o.total_predictions) return 0
    return Math.round(((o.bands.medium + o.bands.low) / o.total_predictions) * 100)
  }, [overview.data])

  const incidentSeries = useMemo(() => {
    const since = Date.now() - hours * 3_600_000
    const inRange = (incidents.data?.items ?? []).filter(
      (incident) => parseApiDate(incident.created_at).getTime() >= since,
    )
    return bucketIncidents(inRange, bucketSize)
  }, [incidents.data, hours, bucketSize])

  const heatmapCells = useMemo(() => {
    const cells = heatmap.data?.cells ?? []
    const byLocalHour = new Map<string, HeatmapCell>()
    for (const cell of cells) {
      if (cell.count <= 0) continue
      if (selectedSystems !== null && !selectedSystems.includes(cell.system)) continue
      // The API buckets by UTC hour; shift each cell to the viewer's local column.
      const hour = localHour(cell.hour)
      const key = `${cell.system}:${hour}`
      const existing = byLocalHour.get(key)
      if (existing) existing.count += cell.count
      else byLocalHour.set(key, { ...cell, hour })
    }
    return [...byLocalHour.values()]
  }, [heatmap.data, selectedSystems])

  // Scale against the counts that are actually plotted, not the API-wide max_count,
  // so a filtered selection still uses the full colour range.
  const heatmapMax = useMemo(
    () => Math.max(1, ...heatmapCells.map((c) => c.count)),
    [heatmapCells],
  )
  const heatmapMin = useMemo(
    () => (heatmapCells.length ? Math.min(...heatmapCells.map((c) => c.count)) : 0),
    [heatmapCells],
  )

  const heatmapSystems = useMemo(() => {
    const present = new Set((heatmap.data?.cells ?? []).map((c) => c.system))
    return [...present]
      .sort()
      .map((key) => ({ key, label: key.replace(/_/g, ' ') }))
  }, [heatmap.data])

  const isSystemSelected = (key: string) =>
    selectedSystems === null || selectedSystems.includes(key)

  const toggleSystem = (key: string) => {
    const all = heatmapSystems.map((system) => system.key)
    setSelectedSystems((prev) => {
      const current = prev ?? all
      return current.includes(key) ? current.filter((s) => s !== key) : [...current, key]
    })
  }

  const downloadDailyPdf = async () => {
    setDownloadingDaily(true)
    setPdfError(null)
    try {
      const response = await api.get('/analytics/daily.pdf', {
        params: { hours },
        responseType: 'blob',
      })
      downloadBlob(response.data as Blob, `smartlog-daily-${hours}h.pdf`)
    } catch (downloadError) {
      setPdfError(apiErrorMessage(downloadError, 'Could not download the daily PDF.'))
    } finally {
      setDownloadingDaily(false)
    }
  }

  const rangeLabel = TIME_RANGES.find((range) => range.hours === hours)?.label ?? `${hours}h`

  const timeseriesPoints = timeseries.data?.points ?? []
  // A line with fewer than three points has nothing to connect, so the same
  // buckets are drawn as bars. Points are never added to reach that threshold.
  const timeseriesIsBars = timeseriesPoints.length < 3
  const timeseriesHasCritical = timeseriesPoints.some((point) => point.critical > 0)

  // Every stage is plotted, even at zero, so the chart never hides a stage.
  const pipelineItems = useMemo(
    () =>
      PIPELINE_STAGES.map((stage) => ({
        stage,
        count: pipeline.data?.items.find((item) => item.stage === stage)?.count ?? 0,
      })),
    [pipeline.data],
  )
  const llmStageDisabled =
    !pipeline.data?.llm_configured &&
    (pipelineItems.find((item) => item.stage === 'llm')?.count ?? 0) === 0

  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Operations</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Dashboard</h1>
          <p className="mt-2 max-w-3xl text-sm text-muted">
            Live classification volume, incident pressure and pipeline health — all from{' '}
            <code className="rounded bg-panel px-1 py-0.5 font-mono text-[11px] text-brand">/api/v1/analytics</code>.
            Range filters count when logs were classified; incidents keep the timestamps parsed from
            their log lines.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            loading={downloadingDaily}
            leftIcon={<Download className="size-3.5" />}
            onClick={() => void downloadDailyPdf()}
          >
            Daily PDF
          </Button>
          <div className="flex items-center gap-1 rounded-xl border border-line bg-panel-2/60 p-1">
            {TIME_RANGES.map((range) => (
              <button
                key={range.label}
                type="button"
                onClick={() => setHours(range.hours)}
                className={
                  'focus-ring rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ' +
                  (hours === range.hours
                    ? 'bg-gradient-to-r from-brand to-accent text-[#04121a]'
                    : 'text-muted hover:text-fg')
                }
              >
                {range.label}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {heatmapSystems.map(({ key, label }) => {
              const active = isSystemSelected(key)
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => toggleSystem(key)}
                  className={
                    'focus-ring rounded-lg border px-2.5 py-1.5 text-[11px] font-semibold transition-colors ' +
                    (active
                      ? 'border-brand/40 bg-brand/12 text-brand'
                      : 'border-line bg-panel-2/40 text-muted hover:text-fg')
                  }
                >
                  {label}
                </button>
              )
            })}
          </div>
        </div>
      </div>

      {pdfError && (
        <Card className="border-rose-500/30">
          <CardBody className="flex flex-wrap items-center gap-3 text-xs text-rose-300">
            <ShieldAlert className="size-4 shrink-0" />
            <span className="min-w-0 flex-1">{pdfError}</span>
            <Button variant="ghost" size="sm" onClick={() => setPdfError(null)}>
              Dismiss
            </Button>
          </CardBody>
        </Card>
      )}

      {/* KPIs */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-6">
        <KpiCard
          label="Logs classified"
          value={overview.data?.logs_in_window ?? '—'}
          hint={`(last ${rangeLabel}, by ingest time) · ${overview.data?.total_logs ?? 0} all time`}
          series={timeseries.data?.points.map((p) => p.count) ?? []}
          icon={<Activity className="size-4" />}
          tone="brand"
          loading={overview.isLoading}
        />
        <KpiCard
          label="Incidents open"
          value={overview.data?.incidents_open ?? '—'}
          hint="(all time)"
          icon={<ShieldAlert className="size-4" />}
          tone="rose"
          loading={overview.isLoading}
        />
        <KpiCard
          label="Critical incidents"
          value={criticalIncidents}
          hint="(all time) · from incident list"
          icon={<Flame className="size-4" />}
          tone="rose"
          loading={incidents.isLoading}
        />
        <KpiCard
          label="Unknown anomalies"
          value={unknownAnomalies}
          hint={`(last ${rangeLabel}) · abstained / novel`}
          icon={<Cpu className="size-4" />}
          tone="violet"
          loading={categories.isLoading}
        />
        <KpiCard
          label="Medium + Low share"
          value={`${mediumLowShare}%`}
          hint={`(last ${rangeLabel}) · needs review or escalated`}
          icon={<Layers className="size-4" />}
          tone="amber"
          loading={overview.isLoading}
        />
        <KpiCard
          label="p95 latency"
          value={latency.data ? `${Math.round(latency.data.p95)} ms` : '—'}
          hint={latency.data ? `(all time) · ${latency.data.samples} samples` : '(all time)'}
          icon={<Gauge className="size-4" />}
          tone="brand"
          loading={latency.isLoading}
        />
      </div>

      {/* Charts row 1 */}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="Classification volume over time" subtitle={`${BUCKET_LABELS[bucketSize]} by ingest time from /analytics/timeseries`} />
          <CardBody>
            {timeseries.isLoading ? (
              <Skeleton className="h-64" />
            ) : timeseries.isError ? (
              <EmptyState icon={<BarChart3 className="size-5" />} title="Could not load timeseries" description="Check that the backend is running on port 8000." />
            ) : timeseriesPoints.length === 0 ? (
              <EmptyState icon={<BarChart3 className="size-5" />} title="No data in this window" description="Send logs via Batch Upload, Web Import, POST /api/v1/ingest or tools/tail_logs.py." />
            ) : (
              <>
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    {timeseriesIsBars ? (
                      <BarChart data={timeseriesPoints} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                        <CartesianGrid stroke="var(--sl-line)" strokeDasharray="3 3" vertical={false} />
                        <XAxis dataKey="bucket" tickFormatter={(v) => formatBucketLabel(String(v), bucketSize)} tick={{ fill: 'var(--sl-muted)', fontSize: 11 }} axisLine={false} tickLine={false} />
                        <YAxis tick={{ fill: 'var(--sl-muted)', fontSize: 11 }} axisLine={false} tickLine={false} allowDecimals={false} />
                        <Tooltip
                          contentStyle={{ background: 'var(--sl-panel)', border: '1px solid var(--sl-line)', borderRadius: 12, fontSize: 12 }}
                          labelFormatter={(v) => formatBucketLabel(String(v), bucketSize)}
                        />
                        <Bar dataKey="count" name="Logs" fill="#22d3ee" radius={[6, 6, 0, 0]} maxBarSize={48} />
                        {timeseriesHasCritical && (
                          <Bar dataKey="critical" name="Critical" fill="#fb7185" radius={[6, 6, 0, 0]} maxBarSize={48} />
                        )}
                      </BarChart>
                    ) : (
                      <LineChart data={timeseriesPoints} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                        <CartesianGrid stroke="var(--sl-line)" strokeDasharray="3 3" vertical={false} />
                        <XAxis dataKey="bucket" tickFormatter={(v) => formatBucketLabel(String(v), bucketSize)} tick={{ fill: 'var(--sl-muted)', fontSize: 11 }} axisLine={false} tickLine={false} />
                        <YAxis tick={{ fill: 'var(--sl-muted)', fontSize: 11 }} axisLine={false} tickLine={false} allowDecimals={false} />
                        <Tooltip
                          contentStyle={{ background: 'var(--sl-panel)', border: '1px solid var(--sl-line)', borderRadius: 12, fontSize: 12 }}
                          labelFormatter={(v) => formatBucketLabel(String(v), bucketSize)}
                        />
                        <Line type="monotone" dataKey="count" name="Logs" stroke="#22d3ee" strokeWidth={2.2} dot={false} activeDot={{ r: 4 }} />
                        {/* An all-zero series is hidden entirely rather than drawn flat on the axis. */}
                        {timeseriesHasCritical && (
                          <Line type="monotone" dataKey="critical" name="Critical" stroke="#fb7185" strokeWidth={1.6} dot={false} />
                        )}
                      </LineChart>
                    )}
                  </ResponsiveContainer>
                </div>
                {timeseriesPoints.length === 1 && (
                  <p className="mt-2 text-[11px] text-muted">Only 1 time bucket in this range — bars show its total.</p>
                )}
              </>
            )}
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Incidents over time" subtitle="New incidents by creation time" />
          <CardBody>
            {incidents.isLoading ? (
              <Skeleton className="h-64" />
            ) : incidentSeries.length === 0 ? (
              <EmptyState icon={<ShieldAlert className="size-5" />} title="No incidents yet" description="Incidents appear when ingested logs are correlated into a burst." />
            ) : (
              <>
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    {incidentSeries.length < 3 ? (
                      <BarChart data={incidentSeries} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                        <CartesianGrid stroke="var(--sl-line)" strokeDasharray="3 3" vertical={false} />
                        <XAxis dataKey="bucket" tickFormatter={(v) => formatBucketLabel(String(v), bucketSize)} tick={{ fill: 'var(--sl-muted)', fontSize: 11 }} axisLine={false} tickLine={false} />
                        <YAxis tick={{ fill: 'var(--sl-muted)', fontSize: 11 }} axisLine={false} tickLine={false} allowDecimals={false} />
                        <Tooltip contentStyle={{ background: 'var(--sl-panel)', border: '1px solid var(--sl-line)', borderRadius: 12, fontSize: 12 }} labelFormatter={(v) => formatBucketLabel(String(v), bucketSize)} />
                        <Bar dataKey="count" name="Incidents" fill="#fb7185" radius={[6, 6, 0, 0]} maxBarSize={48} />
                      </BarChart>
                    ) : (
                      <LineChart data={incidentSeries} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
                        <CartesianGrid stroke="var(--sl-line)" strokeDasharray="3 3" vertical={false} />
                        <XAxis dataKey="bucket" tickFormatter={(v) => formatBucketLabel(String(v), bucketSize)} tick={{ fill: 'var(--sl-muted)', fontSize: 11 }} axisLine={false} tickLine={false} />
                        <YAxis tick={{ fill: 'var(--sl-muted)', fontSize: 11 }} axisLine={false} tickLine={false} allowDecimals={false} />
                        <Tooltip contentStyle={{ background: 'var(--sl-panel)', border: '1px solid var(--sl-line)', borderRadius: 12, fontSize: 12 }} labelFormatter={(v) => formatBucketLabel(String(v), bucketSize)} />
                        <Line type="monotone" dataKey="count" name="Incidents" stroke="#fb7185" strokeWidth={2.2} dot={{ r: 3 }} />
                      </LineChart>
                    )}
                  </ResponsiveContainer>
                </div>
                {incidentSeries.length === 1 && (
                  <p className="mt-2 text-[11px] text-muted">Only 1 time bucket in this range — bars show its total.</p>
                )}
              </>
            )}
          </CardBody>
        </Card>
      </div>

      {/* Charts row 2 */}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader title="Category distribution" subtitle={`Last ${rangeLabel}`} />
          <CardBody>
            {categories.isLoading ? (
              <Skeleton className="h-64" />
            ) : (categories.data?.items.length ?? 0) === 0 ? (
              <EmptyState icon={<BarChart3 className="size-5" />} title="No categories yet" />
            ) : (
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={categories.data!.items}
                      dataKey="count"
                      nameKey="category"
                      innerRadius={52}
                      outerRadius={84}
                      paddingAngle={2}
                      stroke="var(--sl-panel)"
                    >
                      {categories.data!.items.map((_, index) => (
                        <Cell key={index} fill={PIE_COLORS[index % PIE_COLORS.length]} />
                      ))}
                    </Pie>
                    <Tooltip contentStyle={{ background: 'var(--sl-panel)', border: '1px solid var(--sl-line)', borderRadius: 12, fontSize: 12 }} />
                    <Legend
                      verticalAlign="bottom"
                      height={36}
                      iconType="circle"
                      wrapperStyle={{ fontSize: 11, color: 'var(--sl-muted)' }}
                    />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            )}
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Severity breakdown" subtitle={`Last ${rangeLabel}`} />
          <CardBody>
            {severity.isLoading ? (
              <Skeleton className="h-64" />
            ) : (severity.data?.items.every((i) => i.count === 0) ?? true) ? (
              <EmptyState icon={<BarChart3 className="size-5" />} title="No severity data yet" />
            ) : (
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={severity.data!.items} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
                    <CartesianGrid stroke="var(--sl-line)" strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="severity" tick={{ fill: 'var(--sl-muted)', fontSize: 11 }} axisLine={false} tickLine={false} />
                    <YAxis tick={{ fill: 'var(--sl-muted)', fontSize: 11 }} axisLine={false} tickLine={false} allowDecimals={false} />
                    <Tooltip contentStyle={{ background: 'var(--sl-panel)', border: '1px solid var(--sl-line)', borderRadius: 12, fontSize: 12 }} />
                    <Bar dataKey="count" radius={[8, 8, 0, 0]}>
                      {severity.data!.items.map((item) => (
                        <Cell key={item.severity} fill={SEVERITY_COLORS[item.severity] ?? '#94a3b8'} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title="Pipeline stage usage"
            subtitle={`Which stage produced the final label · last ${rangeLabel}`}
          />
          <CardBody>
            {pipeline.isLoading ? (
              <Skeleton className="h-64" />
            ) : pipeline.isError ? (
              <EmptyState icon={<Cpu className="size-5" />} title="Could not load pipeline stages" />
            ) : !pipeline.data ? (
              <EmptyState icon={<Cpu className="size-5" />} title="No pipeline data yet" />
            ) : (
              <>
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={pipelineItems} layout="vertical" margin={{ top: 8, right: 34, left: 8, bottom: 0 }}>
                      <CartesianGrid stroke="var(--sl-line)" strokeDasharray="3 3" horizontal={false} />
                      <XAxis type="number" domain={[0, (max: number) => Math.max(1, max)]} tick={{ fill: 'var(--sl-muted)', fontSize: 11 }} axisLine={false} tickLine={false} allowDecimals={false} />
                      <YAxis type="category" dataKey="stage" tick={{ fill: 'var(--sl-muted)', fontSize: 11 }} axisLine={false} tickLine={false} width={62} />
                      <Tooltip contentStyle={{ background: 'var(--sl-panel)', border: '1px solid var(--sl-line)', borderRadius: 12, fontSize: 12 }} />
                      <Bar dataKey="count" radius={[0, 8, 8, 0]} minPointSize={0}>
                        {pipelineItems.map((item) => (
                          <Cell key={item.stage} fill={STAGE_COLORS[item.stage] ?? '#94a3b8'} />
                        ))}
                        {/* A zero count keeps its label and draws no bar at all. */}
                        <LabelList dataKey="count" position="right" fill="var(--sl-muted)" fontSize={11} />
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                {llmStageDisabled && (
                  <p className="mt-2 text-[11px] text-muted">llm: disabled (no LLM provider configured)</p>
                )}
              </>
            )}
          </CardBody>
        </Card>
      </div>

      {/* Heatmap */}
      <Card>
        <CardHeader
          title="Source × hour heatmap"
          subtitle={`Logs by system and ingestion hour (last ${rangeLabel}, local time)`}
          action={
            <span className="text-[11px] text-muted">
              {heatmap.data ? `${heatmap.data.cells.length} cells` : ''}
            </span>
          }
        />
        <CardBody>
          {heatmap.isLoading ? (
            <Skeleton className="h-48" />
          ) : heatmap.isError ? (
            <EmptyState icon={<Activity className="size-5" />} title="Could not load heatmap" />
          ) : (heatmap.data?.cells.length ?? 0) === 0 ? (
            <EmptyState icon={<Activity className="size-5" />} title="No heatmap data yet" description="Ingest logs to see system × hour patterns." />
          ) : (
            <div className="overflow-x-auto">
              <div className="min-w-[640px]">
                <div className="mb-2 grid grid-cols-[72px_repeat(24,1fr)] gap-1 text-[9px] text-muted">
                  <span />
                  {Array.from({ length: 24 }).map((_, hour) => (
                    <span key={hour} className="text-center">
                      {hour % 3 === 0 ? hour : ''}
                    </span>
                  ))}
                </div>
                {heatmapSystems.map(({ key, label }) => (
                  <div key={key} className="mb-1 grid grid-cols-[72px_repeat(24,1fr)] gap-1">
                    <span
                      className={`flex items-center truncate pr-2 text-[11px] font-medium ${
                        isSystemSelected(key) ? 'text-muted' : 'text-muted/40'
                      }`}
                    >
                      {label}
                    </span>
                    {Array.from({ length: 24 }).map((_, hour) => {
                      const count =
                        heatmapCells.find((c) => c.system === key && c.hour === hour)?.count ?? 0
                      const visible = isSystemSelected(key)
                      const tooltip = `${label} · ${String(hour).padStart(2, '0')}:00 — ${
                        count > 0 ? `${count.toLocaleString()} logs` : 'no logs'
                      }`
                      return (
                        <div
                          key={hour}
                          title={visible ? tooltip : `${tooltip} (filtered out)`}
                          aria-label={tooltip}
                          className={`aspect-square rounded-md border transition-colors ${
                            count > 0 ? 'border-brand/30' : 'border-line/30'
                          }`}
                          style={{
                            backgroundColor: visible ? heatColor(count, heatmapMin, heatmapMax) : 'transparent',
                            opacity: visible ? 1 : 0.3,
                            backgroundImage:
                              visible && count === 0 ? EMPTY_CELL_HATCH : undefined,
                          }}
                        />
                      )
                    })}
                  </div>
                ))}
                <div className="mt-3 flex flex-wrap items-center gap-3 text-[10px] text-muted">
                  <span className="inline-flex items-center gap-1.5">
                    <span
                      className="size-3 rounded-sm border border-line/40"
                      style={{ backgroundImage: EMPTY_CELL_HATCH }}
                    />
                    empty
                  </span>
                  {heatmapCells.length > 0 && (
                    <span className="inline-flex items-center gap-1.5">
                      <span>Less</span>
                      <span className="inline-flex gap-1">
                        {[heatmapMin, heatmapMin + (heatmapMax - heatmapMin) * 0.5, heatmapMax].map(
                          (value, index) => (
                            <span
                              key={index}
                              className="size-3 rounded-sm"
                              style={{ backgroundColor: heatColor(value, heatmapMin, heatmapMax) }}
                            />
                          ),
                        )}
                      </span>
                      <span>More</span>
                      <span className="font-mono text-muted/80">
                        {heatmapMin.toLocaleString()}–{heatmapMax.toLocaleString()} logs/cell
                      </span>
                    </span>
                  )}
                  <span className="ml-auto">max {heatmap.data?.max_count ?? 0}</span>
                </div>
              </div>
            </div>
          )}
        </CardBody>
      </Card>

      {/* latency summary */}
      <Card>
        <CardHeader title="Latency profile" subtitle="Recent classification samples" />
        <CardBody>
          {latency.isLoading ? (
            <SkeletonText lines={2} />
          ) : latency.isError ? (
            <EmptyState icon={<Gauge className="size-5" />} title="Could not load latency" />
          ) : (latency.data?.samples ?? 0) === 0 ? (
            <EmptyState icon={<Gauge className="size-5" />} title="No latency samples yet" />
          ) : (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
              {[
                { label: 'p50', value: latency.data!.p50 },
                { label: 'p90', value: latency.data!.p90 },
                { label: 'p95', value: latency.data!.p95 },
                { label: 'p99', value: latency.data!.p99 },
                { label: 'mean', value: latency.data!.mean },
                { label: 'max', value: latency.data!.max },
              ].map((item) => (
                <div key={item.label} className="rounded-xl border border-line bg-panel-2/40 px-3 py-2.5">
                  <p className="text-[10px] tracking-wide text-muted uppercase">{item.label}</p>
                  <p className="mt-0.5 text-sm font-bold text-fg">{Math.round(item.value)} ms</p>
                </div>
              ))}
            </div>
          )}
        </CardBody>
      </Card>
    </div>
  )
}
