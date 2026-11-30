import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock3,
  Download,
  GitBranch,
  Lock,
  MessageSquarePlus,
  ShieldAlert,
  Sparkles,
  Workflow,
} from 'lucide-react'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { PageSkeleton, Skeleton } from '../components/ui/Skeleton'
import { useAuthStore } from '../store/auth'
import { api, apiErrorMessage } from '../lib/api'
import { cn } from '../lib/cn'
import {
  bandTone,
  categoryTone,
  confidenceBand,
  downloadBlob,
  formatDuration,
  severityTone,
  statusTone,
  titleCase,
} from '../lib/domain'
import { formatDateTime, initials, parseApiDate } from '../lib/format'
import type { IncidentDetail, IncidentStatus } from '../types/api'

const STATUS_ACTIONS: { value: IncidentStatus; label: string }[] = [
  { value: 'open', label: 'Open' },
  { value: 'investigating', label: 'Investigating' },
  { value: 'resolved', label: 'Resolved' },
]

const CORRELATION_RULE =
  'Bursts are grouped by service + category inside a 5-minute bucket and kept only when the sampled logs\u2019 mean cosine similarity is at least 0.55. Those are backend constants in app/services/incidents.py; this page does not recompute them.'

export default function IncidentDetailPage() {
  const { id } = useParams<{ id: string }>()
  const incidentId = Number(id)
  const queryClient = useQueryClient()
  const role = useAuthStore((s) => s.user?.role)
  const canWrite = role === 'admin' || role === 'analyst'
  const [comment, setComment] = useState('')
  const [actionError, setActionError] = useState<string | null>(null)
  const [downloading, setDownloading] = useState(false)

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['incident', incidentId],
    queryFn: async () => {
      const response = await api.get<IncidentDetail>(`/incidents/${incidentId}`)
      return response.data
    },
    enabled: Number.isFinite(incidentId),
  })

  const statusMutation = useMutation({
    mutationFn: async (status: IncidentStatus) => {
      const response = await api.patch<IncidentDetail>(`/incidents/${incidentId}`, { status })
      return response.data
    },
    onSuccess: () => {
      setActionError(null)
      void queryClient.invalidateQueries({ queryKey: ['incident', incidentId] })
      void queryClient.invalidateQueries({ queryKey: ['incidents'] })
    },
    onError: (mutationError) => setActionError(apiErrorMessage(mutationError, 'Could not update the incident status.')),
  })

  const downloadReport = async () => {
    setDownloading(true)
    setActionError(null)
    try {
      const response = await api.get(`/incidents/${incidentId}/report.pdf`, { responseType: 'blob' })
      downloadBlob(response.data as Blob, `${data?.code ?? 'incident'}-report.pdf`)
    } catch (downloadError) {
      setActionError(apiErrorMessage(downloadError, 'Could not download the PDF report.'))
    } finally {
      setDownloading(false)
    }
  }

  const commentMutation = useMutation({
    mutationFn: async (body: string) => {
      const response = await api.post(`/incidents/${incidentId}/comments`, { body })
      return response.data
    },
    onSuccess: () => {
      setComment('')
      setActionError(null)
      void queryClient.invalidateQueries({ queryKey: ['incident', incidentId] })
    },
    onError: (mutationError) => setActionError(apiErrorMessage(mutationError, 'Could not add the comment.')),
  })

  if (isLoading) return <PageSkeleton />

  if (isError || !data) {
    return (
      <div className="animate-fade-up space-y-4">
        <Link to="/incidents" className="focus-ring inline-flex items-center gap-1.5 text-xs font-semibold text-brand">
          <ArrowLeft className="size-3.5" /> Back to incidents
        </Link>
        <Card className="border-rose-500/30">
          <CardBody className="flex flex-wrap items-start gap-3">
            <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-rose-500/12 text-rose-400">
              <AlertTriangle className="size-4" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-fg">Could not load this incident</p>
              <p className="mt-1 text-xs leading-relaxed text-muted">{apiErrorMessage(error)}</p>
            </div>
            <Button variant="secondary" size="sm" onClick={() => void refetch()}>
              Retry
            </Button>
          </CardBody>
        </Card>
      </div>
    )
  }

  const band = confidenceBand(data.avg_confidence)
  const isOfflineSummary =
    !!data.summary_provider &&
    (data.summary_provider === 'mock' || data.summary_provider.endsWith('->mock'))
  const windowMinutes = Math.max(
    1,
    Math.round((parseApiDate(data.window_end).getTime() - parseApiDate(data.window_start).getTime()) / 60000),
  )

  return (
    <div className="animate-fade-up space-y-6">
      <Link to="/incidents" className="focus-ring inline-flex items-center gap-1.5 text-xs font-semibold text-brand">
        <ArrowLeft className="size-3.5" /> Back to incidents
      </Link>

      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="font-mono text-[11px] font-semibold tracking-[0.16em] text-brand uppercase">{data.code}</p>
          <h1 className="mt-1 max-w-3xl text-2xl font-bold tracking-tight text-fg sm:text-3xl">{data.title}</h1>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Badge tone={severityTone(data.severity)}>Severity: {data.severity}</Badge>
            <Badge tone={statusTone(data.status)}>Status: {titleCase(data.status)}</Badge>
            <Badge tone={categoryTone(data.category)} className="normal-case">
              {data.category}
            </Badge>
            <Badge tone={bandTone(band)}>
              Avg confidence: {data.avg_confidence.toFixed(1)}% · {band} band
            </Badge>
            <Badge tone="neutral">{data.log_count} correlated logs</Badge>
            {!canWrite && (
              <Badge tone="neutral">
                <Lock className="size-3" /> Read-only
              </Badge>
            )}
          </div>
        </div>

        <div className="rounded-2xl border border-line bg-panel/80 p-3">
          <p className="mb-2 text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">Status workflow</p>
          <div className="flex flex-wrap gap-2">
            {STATUS_ACTIONS.map((action) => (
              <Button
                key={action.value}
                size="sm"
                variant={data.status === action.value ? 'primary' : 'secondary'}
                disabled={!canWrite || statusMutation.isPending || data.status === action.value}
                loading={statusMutation.isPending && statusMutation.variables === action.value}
                onClick={() => statusMutation.mutate(action.value)}
              >
                {action.label}
              </Button>
            ))}
          </div>
          <p className="mt-2 max-w-[240px] text-[10px] leading-relaxed text-muted">
            {canWrite
              ? 'PATCH /incidents/{id} accepts open, investigating and resolved. The API\u2019s acknowledged state is named investigating.'
              : 'Read-only account: status changes need an analyst or admin.'}
          </p>
          <Button
            className="mt-2 w-full"
            variant="secondary"
            size="sm"
            loading={downloading}
            leftIcon={<Download className="size-3.5" />}
            onClick={() => void downloadReport()}
          >
            Download PDF report
          </Button>
        </div>
      </div>

      {actionError && (
        <Card className="border-rose-500/30">
          <CardBody className="flex items-center gap-3 text-xs text-rose-300">
            <AlertTriangle className="size-4 shrink-0" /> {actionError}
          </CardBody>
        </Card>
      )}

      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Clock3 className="size-4 text-brand" /> Affected logs &amp; timeline
              </span>
            }
            subtitle={`${data.logs.length} log rows returned by GET /incidents/${data.id} (the endpoint caps the list at 200)`}
          />
          <CardBody className="p-0">
            {data.logs.length === 0 ? (
              <div className="p-5">
                <EmptyState
                  icon={<GitBranch className="size-5" />}
                  title="No log rows linked"
                  description="This incident has no incident_logs rows, so there is nothing to plot on the timeline."
                />
              </div>
            ) : (
              <ol className="max-h-[560px] divide-y divide-line/60 overflow-y-auto">
                {data.logs.map((log) => (
                  <li key={log.log_id} className="flex gap-3 px-5 py-3">
                    <div className="relative mt-1 flex flex-col items-center">
                      <span className="size-2 rounded-full bg-brand" />
                      <span className="mt-1 w-px flex-1 bg-line" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[10px] text-muted">{formatDateTime(log.ts)}</span>
                        <span className="font-mono text-[10px] text-brand">{log.service}</span>
                        <Badge tone="neutral">{log.level}</Badge>
                        {log.category && (
                          <Badge tone={categoryTone(log.category)} className="normal-case">
                            {log.category}
                          </Badge>
                        )}
                        {log.severity && <Badge tone={severityTone(log.severity)}>{log.severity}</Badge>}
                        {log.confidence !== null && (
                          <span className="font-mono text-[10px] text-muted">{log.confidence.toFixed(1)}%</span>
                        )}
                      </div>
                      <p className="mt-1.5 font-mono text-[11px] leading-relaxed break-words text-fg">{log.raw_text}</p>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </CardBody>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader
              title={
                <span className="inline-flex items-center gap-2">
                  <Workflow className="size-4 text-brand" /> Why these logs
                </span>
              }
              subtitle="Correlation basis from the incident payload"
            />
            <CardBody className="space-y-3">
              <div className="grid grid-cols-2 gap-2 text-[11px]">
                <div className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
                  <p className="text-[10px] tracking-wide text-muted uppercase">Origin</p>
                  <p className="mt-0.5 font-semibold text-fg">{titleCase(data.origin)}</p>
                </div>
                <div className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
                  <p className="text-[10px] tracking-wide text-muted uppercase">Window</p>
                  <p className="mt-0.5 font-semibold text-fg">{windowMinutes} min</p>
                </div>
                <div className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
                  <p className="text-[10px] tracking-wide text-muted uppercase">Duration</p>
                  <p className="mt-0.5 font-semibold text-fg">{formatDuration(data.window_start, data.window_end)}</p>
                </div>
                <div className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
                  <p className="text-[10px] tracking-wide text-muted uppercase">Services</p>
                  <p className="mt-0.5 truncate font-semibold text-fg">{data.services.join(', ') || '—'}</p>
                </div>
              </div>
              <p className="text-[11px] leading-relaxed text-muted">{CORRELATION_RULE}</p>
                              <div className="rounded-xl border border-dashed border-line px-3 py-2">
                <p className="text-[10px] leading-relaxed text-muted">
                  The confidence band is derived from the incident&apos;s average confidence with the documented thresholds
                  (high ≥ 85, medium 60–85, low &lt; 60). Per-incident similarity scores and per-log stage usage are not
                  part of the incident detail response, so they are shown as unavailable rather than estimated.
                </p>
              </div>
              <div className="border-t border-line pt-3 text-[11px] text-muted">
                <p>Window start · {formatDateTime(data.window_start)}</p>
                <p>Window end · {formatDateTime(data.window_end)}</p>
                <p>Created · {formatDateTime(data.created_at)}</p>
                {data.resolved_at && <p>Resolved · {formatDateTime(data.resolved_at)}</p>}
                <p>Assignee · {data.assignee_id ? `user #${data.assignee_id}` : 'Unassigned'}</p>
              </div>
            </CardBody>
          </Card>

          <Card>
            <CardHeader
              title={
                <span className="inline-flex items-center gap-2">
                  <Sparkles className="size-4 text-violet" /> AI root cause &amp; fix
                </span>
              }
              subtitle="Stored on the incident by the summarisation stage"
            />
            <CardBody className="space-y-3">
              {data.root_cause ? (
                <>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone="violet">LLM narrative</Badge>
                    {isOfflineSummary && (
                      <Badge tone="neutral">Generated offline (mock provider)</Badge>
                    )}
                    <span className="text-[10px] text-muted">read-only checklist</span>
                    {data.summary_provider && (
                      <span className="text-[10px] text-muted">provider: {data.summary_provider}</span>
                    )}
                  </div>
                  <p className="text-xs leading-relaxed text-fg">{data.root_cause}</p>
                  {data.remediation.length > 0 ? (
                    <ul className="space-y-2">
                      {data.remediation.map((item) => (
                        <li key={item.text} className="flex items-start gap-2 text-[11px] text-muted">
                          <CheckCircle2
                            className={cn('mt-0.5 size-3.5 shrink-0', item.done ? 'text-emerald-400' : 'text-muted/60')}
                          />
                          <span className={item.done ? 'line-through' : undefined}>{item.text}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-[11px] text-muted">No remediation items were stored for this incident.</p>
                  )}
                  <p className="border-t border-line pt-2 text-[10px] leading-relaxed text-muted">
                    Provider: {data.summary_provider ?? 'not recorded'}. Remediation items are read-only:
                    PATCH /incidents/{'{id}'} updates status, assignee and root cause only.
                  </p>
                </>
              ) : (
                <>
                  <Badge tone="neutral">
                    <ShieldAlert className="size-3" /> No root cause stored
                  </Badge>
                  <p className="text-[11px] leading-relaxed text-muted">
                    This incident has no root-cause narrative. The page does not generate one client-side.
                  </p>
                </>
              )}
            </CardBody>
          </Card>
        </div>
      </div>

      <Card>
        <CardHeader
          title={
            <span className="inline-flex items-center gap-2">
              <MessageSquarePlus className="size-4 text-brand" /> Comments
            </span>
          }
          subtitle={`${data.comments.length} comment${data.comments.length === 1 ? '' : 's'}`}
        />
        <CardBody className="space-y-4">
          {data.comments.length === 0 ? (
            <p className="text-xs text-muted">No comments yet.</p>
          ) : (
            <ul className="space-y-3">
              {data.comments.map((entry) => (
                <li key={entry.id} className="flex gap-3 rounded-xl border border-line bg-panel-2/40 p-3">
                  <span className="grid size-8 shrink-0 place-items-center rounded-full bg-brand/15 text-[10px] font-bold text-brand">
                    {initials(entry.author)}
                  </span>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-semibold text-fg">{entry.author}</span>
                      <span className="text-[10px] text-muted">{formatDateTime(entry.created_at)}</span>
                    </div>
                    <p className="mt-1 text-[11px] leading-relaxed break-words text-muted">{entry.body}</p>
                  </div>
                </li>
              ))}
            </ul>
          )}

          {canWrite ? (
            <div className="space-y-2">
              <textarea
                value={comment}
                onChange={(event) => setComment(event.target.value)}
                rows={3}
                maxLength={4000}
                placeholder="Add an investigation note for the team…"
                className="focus-ring w-full resize-y rounded-xl border border-line bg-panel-2/60 p-3 text-xs leading-relaxed text-fg placeholder:text-muted/60"
              />
              <div className="flex items-center justify-between gap-3">
                <span className="font-mono text-[10px] text-muted">{comment.length}/4000</span>
                <Button
                  size="sm"
                  loading={commentMutation.isPending}
                  disabled={comment.trim().length === 0 || commentMutation.isPending}
                  onClick={() => commentMutation.mutate(comment.trim())}
                >
                  Add comment
                </Button>
              </div>
            </div>
          ) : (
            <p className="flex items-center gap-2 rounded-xl border border-line bg-panel-2/40 px-3 py-2 text-[11px] text-muted">
              <Lock className="size-3.5" /> Read-only account: commenting needs an analyst or admin.
            </p>
          )}

          {commentMutation.isPending && <Skeleton className="h-10" />}
        </CardBody>
      </Card>
    </div>
  )
}
