import { useCallback, useEffect, useRef, useState } from 'react'
import { Pause, Play, Radio, RefreshCw, ScrollText, Zap } from 'lucide-react'
import { api } from '../lib/api'
import { formatDateTime, parseApiDate } from '../lib/format'
import { useSocketEvent, useSocketStatus } from '../hooks/useSocket'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'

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

interface LogItem {
  id: number
  ts: string
  system: string | null
  service: string | null
  host: string | null
  level: string | null
  raw_text: string
  source: string | null
  category: string
  severity: string
  confidence: number
}

interface LogListResponse {
  items: LogItem[]
  total: number
}

const SEVERITY_TONE: Record<string, 'danger' | 'warning' | 'brand' | 'neutral'> = {
  Critical: 'danger',
  High: 'danger',
  Medium: 'warning',
  Low: 'neutral',
}

const LEVEL_TONE: Record<string, 'danger' | 'warning' | 'brand' | 'neutral'> = {
  ERROR: 'danger',
  WARN: 'warning',
  WARNING: 'warning',
  INFO: 'brand',
  DEBUG: 'neutral',
}

const POLL_INTERVAL_MS = 3_000
const MAX_ROWS = 200

const EMPTY_LOGS_HINT =
  'Send logs via Batch Upload, Web Import, POST /api/v1/ingest or tools/tail_logs.py.'

const EMPTY_INCIDENTS_HINT =
  'Incidents appear when correlated failure logs are ingested. Send logs via Batch Upload, Web Import, POST /api/v1/ingest or tools/tail_logs.py.'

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

function mergeById<T>(previous: T[], fresh: T[], getId: (item: T) => number): T[] {
  const seen = new Set(previous.map(getId))
  return [...fresh.filter((item) => !seen.has(getId(item))), ...previous]
}

export default function LiveMonitor() {
  const status = useSocketStatus()
  const [paused, setPaused] = useState(false)
  const [buffered, setBuffered] = useState<IncidentEvent[]>([])
  const [feed, setFeed] = useState<IncidentEvent[]>([])
  const [logs, setLogs] = useState<LogItem[]>([])
  const [pulseIds, setPulseIds] = useState<Set<number>>(new Set())
  const pausedRef = useRef(paused)
  pausedRef.current = paused

  const loadLogs = useCallback(async () => {
    if (pausedRef.current) return
    try {
      const { data } = await api.get<LogListResponse>('/logs', {
        params: { page: 1, size: 50 },
      })
      const items = data.items ?? []
      setLogs((previous) => {
        const merged = mergeById(previous, items, (item) => item.id)
        return merged
          .sort((a, b) => parseApiDate(b.ts).getTime() - parseApiDate(a.ts).getTime())
          .slice(0, MAX_ROWS)
      })
    } catch {
      /* a failed poll keeps the last known log stream */
    }
  }, [])

  const loadIncidents = useCallback(async () => {
    if (pausedRef.current) return
    try {
      const { data } = await api.get<IncidentListResponse>('/incidents', {
        params: { page: 1, size: 25 },
      })
      const items = (data.items ?? []).map(toEvent)
      setFeed((previous) => {
        const merged = mergeById(previous, items, (item) => item.incident_id)
        return merged.sort((a, b) => b.receivedAt - a.receivedAt).slice(0, MAX_ROWS)
      })
    } catch {
      /* a failed poll keeps the last known feed */
    }
  }, [])

  // Poll the database every 3 s so the page reflects real logs and incidents,
  // including rows written by Batch Upload, Web Import, POST /api/v1/ingest and
  // tools/tail_logs.py (which may never emit a socket event to this client).
  useEffect(() => {
    if (paused) return
    void loadLogs()
    void loadIncidents()
    const timer = window.setInterval(() => {
      void loadLogs()
      void loadIncidents()
    }, POLL_INTERVAL_MS)
    return () => window.clearInterval(timer)
  }, [paused, loadLogs, loadIncidents])

  // A newly classified log arrives without system/source in the socket payload,
  // so refresh the DB-backed stream instead of appending the partial event.
  const handleLogClassified = useCallback(() => {
    void loadLogs()
  }, [loadLogs])
  useSocketEvent('log.classified', handleLogClassified)

  const handleIncident = useCallback((payload: IncidentEvent) => {
    const event: IncidentEvent = { ...payload, receivedAt: Date.now(), isNew: true }
    if (pausedRef.current) {
      setBuffered((prev) => [event, ...prev])
      return
    }
    setFeed((prev) => [event, ...prev].slice(0, MAX_ROWS))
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
    setFeed((prev) => [...buffered, ...prev].slice(0, MAX_ROWS))
    setBuffered([])
    setPaused(false)
  }

  const clearFeed = () => {
    setFeed([])
    setLogs([])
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

  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Realtime</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Live Monitor</h1>
          <p className="mt-2 text-sm text-muted">
            Logs and incidents stream in from the database, refreshed every 3 seconds and on Socket.IO
            events. Connection: <span className="font-semibold text-fg">{status}</span>.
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

      {/* Logs – read straight from the database, newest first */}
      <Card className="overflow-hidden">
        <CardHeader
          title="Log stream"
          subtitle="GET /logs · newest first · polling every 3 s"
          action={
            <span className="text-[11px] text-muted">
              {logs.length} shown{paused ? ' · paused' : ''}
            </span>
          }
        />
        <CardBody className="max-h-[560px] overflow-y-auto p-3">
          {logs.length === 0 ? (
            <EmptyState
              icon={<ScrollText className="size-5" />}
              title="No logs yet"
              description={EMPTY_LOGS_HINT}
            />
          ) : (
            <ul className="space-y-2">
              {logs.map((log) => (
                <li
                  key={log.id}
                  className="rounded-2xl border border-line bg-panel-2/40 px-3.5 py-2.5"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge tone={LEVEL_TONE[(log.level ?? '').toUpperCase()] ?? 'neutral'}>
                          {log.level ?? '—'}
                        </Badge>
                        <Badge tone={SEVERITY_TONE[log.severity] ?? 'neutral'}>{log.severity}</Badge>
                        <Badge tone="violet">{log.category.replace(/_/g, ' ')}</Badge>
                        <span className="text-[11px] text-muted">{log.service ?? '—'}</span>
                      </div>
                      <p
                        className="mt-1 truncate font-mono text-xs text-fg"
                        title={log.raw_text}
                      >
                        {log.raw_text}
                      </p>
                    </div>
                    <div className="flex flex-col items-end gap-1.5">
                      <span className="text-[10px] whitespace-nowrap text-muted">
                        {formatDateTime(log.ts)}
                      </span>
                      <div className="flex flex-wrap items-center justify-end gap-1.5">
                        <Badge tone="brand">source: {log.source ?? '—'}</Badge>
                        <Badge tone="neutral">system: {log.system ?? '—'}</Badge>
                      </div>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </CardBody>
      </Card>

      <div className="grid gap-4 lg:grid-cols-[1.4fr_1fr]">
        {/* Incidents */}
        <Card className="overflow-hidden">
          <CardHeader
            title="Incident feed"
            subtitle="GET /incidents + incident.created events · newest first"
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
                title="No incidents yet"
                description={EMPTY_INCIDENTS_HINT}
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

        <div className="space-y-4">
          <Card>
            <CardHeader title="Connection" subtitle="Socket.IO handshake · polling fallback" />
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
                refreshed on reconnect. Logs and incidents are polled from the database every 3 seconds, so rows
                from Batch Upload, Web Import, POST /api/v1/ingest and tools/tail_logs.py appear even when the
                socket is offline.
              </p>
            </CardBody>
          </Card>
        </div>
      </div>
    </div>
  )
}
