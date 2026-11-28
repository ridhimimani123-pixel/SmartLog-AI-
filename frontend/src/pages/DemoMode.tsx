import { useCallback, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  CheckCircle2,
  Circle,
  Loader2,
  Lock,
  Play,
  Radio,
  RotateCcw,
  Square,
  Trash2,
} from 'lucide-react'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { Skeleton } from '../components/ui/Skeleton'
import { useSocketEvent } from '../hooks/useSocket'
import { api, apiErrorMessage } from '../lib/api'
import { cn } from '../lib/cn'
import { formatDateTime } from '../lib/format'
import { useAuthStore } from '../store/auth'
import type { DemoStatus, DemoStepState } from '../types/api'

const RESET_CONFIRMATION = 'RESET DEMO DATA'

const RESET_SCOPE = [
  "logs ingested by Demo Mode (source='demo')",
  'their predictions and incident links',
  'correlated incidents left with no logs',
  "alerts and notifications from the 'Demo · attack burst' rule",
  'the demo alert rule itself',
]

const RESET_UNTOUCHED = [
  'logs from the simulator, uploads, web import or manual classify',
  'user accounts, chat sessions, model artifacts and settings',
]

function stepIcon(status: DemoStepState['status']) {
  if (status === 'done') return <CheckCircle2 className="size-4 text-emerald-400" />
  if (status === 'running') return <Loader2 className="size-4 animate-spin-slow text-brand" />
  if (status === 'failed') return <AlertTriangle className="size-4 text-rose-400" />
  if (status === 'stopped') return <Square className="size-3.5 text-amber-400" />
  return <Circle className="size-4 text-muted/50" />
}

function stepTone(status: DemoStepState['status']) {
  if (status === 'done') return 'success' as const
  if (status === 'running') return 'brand' as const
  if (status === 'failed') return 'danger' as const
  if (status === 'stopped') return 'warning' as const
  return 'neutral' as const
}

export default function DemoMode() {
  const role = useAuthStore((s) => s.user?.role)
  const canRun = role === 'admin' || role === 'analyst'
  const isAdmin = role === 'admin'
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [confirmation, setConfirmation] = useState('')
  const [resetResult, setResetResult] = useState<Record<string, number> | null>(null)

  const statusQuery = useQuery({
    queryKey: ['demo-status'],
    queryFn: async () => {
      const { data } = await api.get<DemoStatus>('/demo/status')
      return data
    },
    refetchInterval: (query) => (query.state.data?.running ? 1200 : false),
  })

  const onStep = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ['demo-status'] })
    void queryClient.invalidateQueries({ queryKey: ['alerts'] })
    void queryClient.invalidateQueries({ queryKey: ['notifications'] })
    void queryClient.invalidateQueries({ queryKey: ['incidents'] })
    void queryClient.invalidateQueries({ queryKey: ['overview'] })
  }, [queryClient])
  useSocketEvent('demo.step', onStep)

  const startMutation = useMutation({
    mutationFn: async () => {
      const { data } = await api.post<DemoStatus>('/demo/start')
      return data
    },
    onSuccess: () => {
      setError(null)
      setResetResult(null)
      void queryClient.invalidateQueries({ queryKey: ['demo-status'] })
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not start Demo Mode.')),
  })

  const stopMutation = useMutation({
    mutationFn: async () => {
      const { data } = await api.post<DemoStatus>('/demo/stop')
      return data
    },
    onSuccess: () => {
      setError(null)
      void queryClient.invalidateQueries({ queryKey: ['demo-status'] })
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not stop Demo Mode.')),
  })

  const resetMutation = useMutation({
    mutationFn: async () => {
      const { data } = await api.delete('/demo/data', { data: { confirm: confirmation } })
      return data as { deleted: Record<string, number> }
    },
    onSuccess: (data) => {
      setError(null)
      setConfirmation('')
      setResetResult(data.deleted)
      void queryClient.invalidateQueries()
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not reset demo data.')),
  })

  if (statusQuery.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-72" />
        <Skeleton className="h-48" />
      </div>
    )
  }

  if (statusQuery.isError || !statusQuery.data) {
    return (
      <Card className="border-rose-500/30">
        <CardBody className="flex flex-wrap items-center gap-3 text-xs text-muted">
          <AlertTriangle className="size-4 text-rose-400" />
          <span className="flex-1">{apiErrorMessage(statusQuery.error)}</span>
          <Button variant="secondary" size="sm" onClick={() => void statusQuery.refetch()}>
            Retry
          </Button>
        </CardBody>
      </Card>
    )
  }

  const status = statusQuery.data
  const current = status.steps[Math.min(status.current, status.steps.length - 1)]
  const done = status.steps.filter((step) => step.status === 'done').length
  const percent = Math.round((done / Math.max(1, status.steps.length)) * 100)

  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Demo</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Demo Mode</h1>
          <p className="mt-2 max-w-3xl text-sm text-muted">
            A scripted scenario that runs through the real pipeline: routine traffic, an attack burst, an unseen
            anomaly, a fired alert and an analyst resolution. Every label, alert and incident is produced by the
            same services as normal ingestion — nothing here is mocked up in the browser.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={status.running ? 'brand' : 'neutral'} dot>
            {status.running ? 'Running' : status.finished_at ? 'Finished' : 'Idle'}
          </Badge>
          {!canRun && (
            <Badge tone="neutral">
              <Lock className="size-3" /> Read-only account
            </Badge>
          )}
        </div>
      </div>

      {error && (
        <Card className="border-rose-500/30">
          <CardBody className="flex flex-wrap items-center gap-3 text-xs text-rose-300">
            <AlertTriangle className="size-4 shrink-0" />
            <span className="min-w-0 flex-1">{error}</span>
            <Button variant="ghost" size="sm" onClick={() => setError(null)}>
              Dismiss
            </Button>
          </CardBody>
        </Card>
      )}

      <Card>
        <CardHeader
          title={
            <span className="inline-flex items-center gap-2">
              <Radio className="size-4 text-brand" /> Scenario progress
            </span>
          }
          subtitle={
            status.started_at
              ? `Started ${formatDateTime(status.started_at)}${status.finished_at ? ` · finished ${formatDateTime(status.finished_at)}` : ''}`
              : 'POST /demo/start runs the scenario; POST /demo/stop halts it between steps.'
          }
          action={
            <div className="flex items-center gap-2">
              {status.running ? (
                <Button
                  variant="secondary"
                  size="sm"
                  loading={stopMutation.isPending}
                  leftIcon={<Square className="size-3.5" />}
                  onClick={() => stopMutation.mutate()}
                  disabled={!canRun}
                >
                  Stop
                </Button>
              ) : (
                <Button
                  size="sm"
                  loading={startMutation.isPending}
                  leftIcon={<Play className="size-3.5" />}
                  onClick={() => startMutation.mutate()}
                  disabled={!canRun}
                >
                  Start demo
                </Button>
              )}
            </div>
          }
        />
        <CardBody className="space-y-5">
          <div className="rounded-2xl border border-line bg-panel-2/40 px-4 py-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                {stepIcon(current.status)}
                <p className="text-sm font-semibold text-fg">
                  Step {Math.min(status.current + 1, status.steps.length)} of {status.steps.length} · {current.label}
                </p>
              </div>
              <span className="font-mono text-[11px] text-muted">{percent}%</span>
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-muted">{current.detail || current.description}</p>
            <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-panel-2">
              <div
                className="h-full rounded-full bg-gradient-to-r from-brand to-accent transition-[width] duration-500"
                style={{ width: `${Math.max(2, percent)}%` }}
              />
            </div>
          </div>

          <ol className="space-y-2">
            {status.steps.map((step, index) => (
              <li
                key={step.key}
                className={cn(
                  'flex items-start gap-3 rounded-xl border px-3 py-2.5',
                  step.status === 'running' ? 'border-brand/40 bg-brand/8' : 'border-line bg-panel-2/25',
                )}
              >
                <span className="mt-0.5 shrink-0">{stepIcon(step.status)}</span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold text-fg">
                      {index + 1}. {step.label}
                    </span>
                    <Badge tone={stepTone(step.status)}>{step.status}</Badge>
                  </div>
                  <p className="mt-0.5 text-[11px] leading-relaxed text-muted">{step.detail || step.description}</p>
                </div>
              </li>
            ))}
          </ol>

          <div className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
              <p className="text-[10px] tracking-wide text-muted uppercase">Logs written</p>
              <p className="mt-0.5 text-lg font-bold text-fg">{status.logs_written}</p>
            </div>
            <div className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
              <p className="text-[10px] tracking-wide text-muted uppercase">Alert</p>
              <p className="mt-0.5 text-lg font-bold text-fg">
                {status.alert_id ? `#${status.alert_id}` : '—'}
              </p>
            </div>
            <div className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
              <p className="text-[10px] tracking-wide text-muted uppercase">Incident</p>
              <p className="mt-0.5 text-lg font-bold text-fg">
                {status.incident_id ? `#${status.incident_id}` : '—'}
              </p>
            </div>
          </div>

          <p className="text-[10px] leading-relaxed text-muted">
            Demo Mode refuses to start while the live simulator is running; stop it on the Live Monitor first. Each
            step is spaced {status.delay_seconds}s apart so the panel can follow along; stopping cancels between steps.
          </p>
        </CardBody>
      </Card>

      {isAdmin && (
        <Card className="border-rose-500/25">
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Trash2 className="size-4 text-rose-400" /> Reset demo data
              </span>
            }
            subtitle="Admin only. Destructive, and not reversible — type the confirmation phrase to enable it."
          />
          <CardBody className="space-y-4">
            <div className="grid gap-4 lg:grid-cols-2">
              <div>
                <p className="text-[10px] font-semibold tracking-[0.12em] text-rose-300 uppercase">Deletes</p>
                <ul className="mt-2 space-y-1 text-[11px] text-muted">
                  {RESET_SCOPE.map((item) => (
                    <li key={item} className="flex gap-2">
                      <span className="text-rose-400">×</span> {item}
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <p className="text-[10px] font-semibold tracking-[0.12em] text-emerald-300 uppercase">Untouched</p>
                <ul className="mt-2 space-y-1 text-[11px] text-muted">
                  {RESET_UNTOUCHED.map((item) => (
                    <li key={item} className="flex gap-2">
                      <CheckCircle2 className="mt-0.5 size-3 shrink-0 text-emerald-400" /> {item}
                    </li>
                  ))}
                </ul>
              </div>
            </div>

            <div className="flex flex-wrap items-end gap-3">
              <label className="min-w-0 flex-1">
                <span className="mb-1.5 block text-[11px] text-muted">
                  Type <code className="rounded bg-panel-2 px-1 font-mono text-rose-300">{RESET_CONFIRMATION}</code> to
                  confirm
                </span>
                <input
                  value={confirmation}
                  onChange={(event) => setConfirmation(event.target.value)}
                  className="focus-ring h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 font-mono text-xs text-fg placeholder:text-muted/60"
                  placeholder={RESET_CONFIRMATION}
                  aria-label="Reset confirmation phrase"
                  disabled={status.running}
                />
              </label>
              <Button
                variant="danger"
                loading={resetMutation.isPending}
                leftIcon={<RotateCcw className="size-4" />}
                disabled={confirmation !== RESET_CONFIRMATION || status.running}
                onClick={() => resetMutation.mutate()}
              >
                Reset demo data
              </Button>
            </div>

            {status.running && (
              <p className="text-[11px] text-amber-300">Stop Demo Mode before resetting its data.</p>
            )}

            {resetResult && (
              <div className="rounded-xl border border-emerald-500/25 bg-emerald-500/8 px-3 py-2 text-[11px] text-emerald-300">
                Deleted {resetResult.logs} logs, {resetResult.predictions} predictions, {resetResult.incidents}{' '}
                incidents, {resetResult.alerts} alerts, {resetResult.notifications} notifications and{' '}
                {resetResult.rules} rule.
              </div>
            )}
          </CardBody>
        </Card>
      )}
    </div>
  )
}
