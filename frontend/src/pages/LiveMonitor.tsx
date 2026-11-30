import { useCallback, useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import toast from 'react-hot-toast'
import { Activity, Pause, Play, Radio, RefreshCw, Square, Zap } from 'lucide-react'
import { api } from '../lib/api'
import { formatDateTime, parseApiDate } from '../lib/format'
import { useSocketEvent, useSocketStatus } from '../hooks/useSocket'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { Skeleton } from '../components/ui/Skeleton'

interface IncidentEvent {
  incident_id: number
  code: string
  title: string
  severity: string
  category: string
  log_count: number
  services: string[]
  receivedAt: number
  isNew?: boolean
}

interface SimulatorStatus {
  running: boolean
  emitted: number
  interval_seconds: number
  scenario: string
  started_at: string | null
  last_error: string | null
  ticks: number
}

interface IncidentListItem {
  id: number
  code: string
  title: string
  severity: string
  category: string
  log_count: number
  services: string | string[]
  window_start: string
}

interface IncidentListResponse {
  items: IncidentListItem[]
  total: number
}

const SEVERITY_TONE: Record<string, 'danger' | 'warning' | 'brand' | 'neutral'> = {
  Critical: 'danger',
  High: 'danger',
  Medium: 'warning',
  Low: 'neutral',
}

function toEvent(item: IncidentListItem): IncidentEvent {
  let services: string[] = []
  if (Array.isArray(item.services)) services = item.services
  else if (typeof item.services === 'string') {
    try {
      services = JSON.parse(item.services)
    } catch {
      services = []
    }
  }
  return {
    incident_id: item.id,
    code: item.code,
    title: item.title,
    severity: item.severity,
    category: item.category,
    log_count: item.log_count,
    services,
    receivedAt: parseApiDate(item.window_start).getTime() || Date.now(),
  }
}

export default function LiveMonitor() {
  const queryClient = useQueryClient()
  const status = useSocketStatus()
  const [paused, setPaused] = useState(false)
  const [buffered, setBuffered] = useState<IncidentEvent[]>([])
  const [feed, setFeed] = useState<IncidentEvent[]>([])
  const [pulseIds, setPulseIds] = useState<Set<number>>(new Set())
  const pausedRef = useRef(paused)
  pausedRef.current = paused

  const simulator = useQuery<SimulatorStatus>({
    queryKey: ['simulator', 'status'],
    queryFn: async () => {
      const { data } = await api.get('/simulator/status')
      return data as SimulatorStatus
    },
    refetchInterval: 3000,
    refetchIntervalInBackground: true,
    staleTime: 1000,
  })

  const startMutation = useMutation({
    mutationFn: async () => {
      const { data } = await api.post('/simulator/start', { interval: 1.0 })
      return data
    },
    onSuccess: () => {
      toast.success('Simulator started', { icon: '▶' })
      queryClient.invalidateQueries({ queryKey: ['simulator', 'status'] })
    },
    onError: (error) => toast.error((error as Error).message || 'Could not start simulator'),
  })

  const stopMutation = useMutation({
    mutationFn: async () => {
      const { data } = await api.post('/simulator/stop')
      return data
    },
    onSuccess: () => {
      toast.success('Simulator stopped', { icon: '■' })
      queryClient.invalidateQueries({ queryKey: ['simulator', 'status'] })
    },
    onError: (error) => toast.error((error as Error).message || 'Could not stop simulator'),
  })

  const burstMutation = useMutation({
    mutationFn: async () => {
      const { data } = await api.post('/simulator/burst', { scenario: 'db_outage', count: 12 })
      return data
    },
    onSuccess: () => {
      toast.success('Burst injected', { icon: '⚡' })
      queryClient.invalidateQueries({ queryKey: ['simulator', 'status'] })
    },
    onError: (error) => toast.error((error as Error).message || 'Burst failed'),
  })

  // Seed the feed with the most recent incidents once.
  const seededRef = useRef(false)
  useEffect(() => {
    if (seededRef.current) return
    seededRef.current = true
    api
      .get<IncidentListResponse>('/incidents', { params: { page: 1, size: 25 } })
      .then(({ data }) => {
        const items = (data.items ?? []).map(toEvent)
        setFeed(items.sort((a, b) => b.receivedAt - a.receivedAt))
      })
      .catch(() => {
        /* ignore seed errors */
      })
  }, [])

  const handleIncident = useCallback((payload: IncidentEvent) => {
    const event: IncidentEvent = { ...payload, receivedAt: Date.now(), isNew: true }
    if (pausedRef.current) {
      setBuffered((prev) => [event, ...prev])
      return
    }
    setFeed((prev) => [event, ...prev].slice(0, 200))
    if (event.severity === 'High' || event.severity === 'Critical') {
      setPulseIds((prev) => new Set(prev).add(event.incident_id))
      window.setTimeout(() => {
        setPulseIds((prev) => {
          const next = new Set(prev)
          next.delete(event.incident_id)
          return next
        })
      }, 2400)
    }
  }, [])

  useSocketEvent<IncidentEvent>('incident.created', handleIncident)

  const flushBuffer = () => {
    setFeed((prev) => [...buffered, ...prev].slice(0, 200))
    setBuffered([])
    setPaused(false)
  }

  const clearFeed = () => {
    setFeed([])
    setBuffered([])
  }

  const statusColor =
    status === 'connected'
      ? 'success'
      : status === 'connecting'
        ? 'warning'
        : status === 'error'
          ? 'danger'
          : 'neutral'

  const sim = simulator.data

  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Realtime</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Live Monitor</h1>
          <p className="mt-2 text-sm text-muted">
            Incidents stream in over Socket.IO as the simulator correlates bursts. Connection:{' '}
            <span className="font-semibold text-fg">{status}</span>.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={statusColor} dot>
            {status === 'connected' ? 'Live' : status}
          </Badge>
          <Button
            variant={paused ? 'primary' : 'secondary'}
            leftIcon={paused ? <Play className="size-4" /> : <Pause className="size-4" />}
            onClick={() => setPaused((p) => !p)}
          >
            {paused ? 'Resume' : 'Pause'}
          </Button>
          <Button variant="ghost" leftIcon={<RefreshCw className="size-4" />} onClick={clearFeed}>
            Clear
          </Button>
        </div>
      </div>

      {paused && buffered.length > 0 && (
        <button
          type="button"
          onClick={flushBuffer}
          className="focus-ring flex w-full items-center justify-center gap-2 rounded-2xl border border-brand/30 bg-brand/10 px-4 py-3 text-sm font-semibold text-brand transition-colors hover:bg-brand/20"
        >
          <Zap className="size-4" />
          {buffered.length} new incident{buffered.length === 1 ? '' : 's'} buffered — click to flush
        </button>
      )}

      <div className="grid gap-4 lg:grid-cols-[1.4fr_1fr]">
        {/* Feed */}
        <Card className="overflow-hidden">
          <CardHeader
            title="Incident feed"
            subtitle="incident.created events · newest first"
            action={
              <span className="text-[11px] text-muted">
                {feed.length} shown{buffered.length ? ` · ${buffered.length} buffered` : ''}
              </span>
            }
          />
          <CardBody className="max-h-[640px] overflow-y-auto p-3">
            {feed.length === 0 ? (
              <EmptyState
                icon={<Radio className="size-5" />}
                title="Waiting for incidents"
                description="Start the simulator or inject a burst. New incidents appear here in real time."
              />
            ) : (
              <ul className="space-y-2.5">
                {feed.map((incident) => {
                  const pulsing = pulseIds.has(incident.incident_id)
                  return (
                    <li
                      key={`${incident.incident_id}-${incident.receivedAt}`}
                      className={
                        'rounded-2xl border border-line bg-panel-2/40 p-4 transition-all ' +
                        (pulsing ? 'animate-pulse border-rose-400/60 bg-rose-500/10' : '')
                      }
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-xs font-bold text-brand">{incident.code}</span>
                            <Badge tone={SEVERITY_TONE[incident.severity] ?? 'neutral'} dot>
                              {incident.severity}
                            </Badge>
                            <Badge tone="violet">{incident.category.replace(/_/g, ' ')}</Badge>
                          </div>
                          <p className="mt-1.5 text-sm font-semibold text-fg">{incident.title}</p>
                          <p className="mt-0.5 text-[11px] text-muted">
                            {incident.log_count} logs · {incident.services.slice(0, 3).join(', ') || '—'}
                          </p>
                        </div>
                        <span className="text-[10px] text-muted">
                          {formatDateTime(new Date(incident.receivedAt).toISOString())}
                        </span>
                      </div>
                    </li>
                  )
                })}
              </ul>
            )}
          </CardBody>
        </Card>

        {/* Simulator control */}
        <div className="space-y-4">
          <Card>
            <CardHeader title="Simulator" subtitle="Drives log ingestion and incident correlation" />
            <CardBody className="space-y-4">
              {simulator.isLoading ? (
                <Skeleton className="h-24" />
              ) : simulator.isError ? (
                <EmptyState icon={<Activity className="size-5" />} title="Could not reach simulator" />
              ) : (
                <>
                  <div className="grid grid-cols-2 gap-3">
                    <div className="rounded-xl border border-line bg-panel-2/40 p-3">
                      <p className="text-[10px] tracking-wide text-muted uppercase">Status</p>
                      <p className="mt-0.5 text-sm font-bold text-fg">
                        {sim?.running ? 'Running' : 'Stopped'}
                      </p>
                    </div>
                    <div className="rounded-xl border border-line bg-panel-2/40 p-3">
                      <p className="text-[10px] tracking-wide text-muted uppercase">Emitted</p>
                      <p className="mt-0.5 text-sm font-bold text-fg">{sim?.emitted ?? 0}</p>
                    </div>
                    <div className="rounded-xl border border-line bg-panel-2/40 p-3">
                      <p className="text-[10px] tracking-wide text-muted uppercase">Ticks</p>
                      <p className="mt-0.5 text-sm font-bold text-fg">{sim?.ticks ?? 0}</p>
                    </div>
                    <div className="rounded-xl border border-line bg-panel-2/40 p-3">
                      <p className="text-[10px] tracking-wide text-muted uppercase">Scenario</p>
                      <p className="mt-0.5 truncate text-sm font-bold text-fg">{sim?.scenario ?? '—'}</p>
                    </div>
                  </div>

                  {sim?.last_error && (
                    <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
                      {sim.last_error}
                    </div>
                  )}

                  <div className="flex flex-wrap gap-2">
                    <Button
                      fullWidth
                      leftIcon={<Play className="size-4" />}
                      loading={startMutation.isPending}
                      disabled={!!sim?.running}
                      onClick={() => startMutation.mutate()}
                    >
                      Start
                    </Button>
                    <Button
                      variant="secondary"
                      fullWidth
                      leftIcon={<Square className="size-4" />}
                      loading={stopMutation.isPending}
                      disabled={!sim?.running}
                      onClick={() => stopMutation.mutate()}
                    >
                      Stop
                    </Button>
                  </div>
                  <Button
                    variant="ghost"
                    fullWidth
                    leftIcon={<Zap className="size-4" />}
                    loading={burstMutation.isPending}
                    onClick={() => burstMutation.mutate()}
                  >
                    Inject burst now
                  </Button>
                </>
              )}
            </CardBody>
          </Card>

          <Card>
            <CardHeader title="Connection" subtitle="Socket.IO handshake" />
            <CardBody className="space-y-3">
              <div className="flex items-center justify-between rounded-xl border border-line bg-panel-2/40 px-3.5 py-3">
                <div className="flex items-center gap-2.5">
                  <span
                    className={
                      'size-2.5 rounded-full ' +
                      (status === 'connected'
                        ? 'bg-emerald-400 shadow-[0_0_10px_rgba(52,211,153,0.7)]'
                        : status === 'connecting'
                          ? 'bg-amber-400'
                          : 'bg-rose-400')
                    }
                  />
                  <span className="text-sm font-semibold text-fg capitalize">{status}</span>
                </div>
                <Badge tone={status === 'connected' ? 'success' : status === 'connecting' ? 'warning' : 'danger'} dot>
                  {status === 'connected' ? 'live' : 'offline'}
                </Badge>
              </div>
              <p className="text-[11px] leading-relaxed text-muted">
                Auto-reconnect is enabled. The JWT is sent in the handshake{' '}
                <code className="rounded bg-panel px-1 py-0.5 font-mono text-[10px] text-brand">auth.token</code> field and
                refreshed on reconnect.
              </p>
            </CardBody>
          </Card>
        </div>
      </div>
    </div>
  )
}
