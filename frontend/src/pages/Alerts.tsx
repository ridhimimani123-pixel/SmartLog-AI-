import { useCallback, useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  BellRing,
  CheckCircle2,
  Lock,
  Mail,
  MessageSquare,
  Pencil,
  Plus,
  Send,
  Siren,
  Trash2,
  X,
} from 'lucide-react'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { Skeleton } from '../components/ui/Skeleton'
import { useSocketEvent } from '../hooks/useSocket'
import { api, apiErrorMessage } from '../lib/api'
import { cn } from '../lib/cn'
import { CATEGORIES, SEVERITIES, titleCase } from '../lib/domain'
import { formatDateTime } from '../lib/format'
import { useAuthStore } from '../store/auth'
import type {
  AlertChannel,
  AlertCondition,
  AlertRule,
  FiredAlert,
  NotificationRecord,
  Severity,
} from '../types/api'

const CHANNEL_LABEL: Record<AlertChannel, string> = {
  email: 'Email',
  slack: 'Slack',
  pagerduty: 'PagerDuty',
};

const CHANNELS: { id: AlertChannel; label: string; icon: typeof Mail }[] = [
  { id: 'email', label: 'Email', icon: Mail },
  { id: 'slack', label: 'Slack', icon: MessageSquare },
  { id: 'pagerduty', label: 'PagerDuty', icon: Siren },
]

/** The API records the delivery outcome on every fired alert. */
function deliveryStatus(alert: FiredAlert): string {
  const delivery = alert.meta.delivery
  return typeof delivery === 'string' ? delivery : 'not delivered (no channel configured)'
}

interface RuleForm {
  name: string
  description: string
  category: string
  system: string
  severityMin: '' | Severity
  count: string
  windowSeconds: string
  channels: AlertChannel[]
  enabled: boolean
}

const EMPTY_FORM: RuleForm = {
  name: '',
  description: '',
  category: 'payment_issue',
  system: '',
  severityMin: '',
  count: '5',
  windowSeconds: '120',
  channels: ['email'],
  enabled: true,
}

function formFromRule(rule: AlertRule): RuleForm {
  return {
    name: rule.name,
    description: rule.description ?? '',
    category: rule.condition.category ?? '',
    system: rule.condition.system ?? '',
    severityMin: rule.condition.severity_min ?? '',
    count: String(rule.condition.count ?? 5),
    windowSeconds: String(rule.condition.window_seconds ?? 120),
    channels: rule.channels.length ? rule.channels : ['email'],
    enabled: rule.enabled,
  }
}

function conditionSummary(rule: AlertRule): string {
  const { condition } = rule
  if (condition.spike) {
    // The volume-spike rule is a rolling z-score, not a plain count threshold.
    return `Ingest volume spike · rolling z-score over ${condition.window_seconds ?? 300}s buckets`
  }
  const parts = [
    `More than ${condition.count ?? '—'} ${condition.category ? titleCase(condition.category) : 'matching'} logs`,
    condition.severity_min ? `at ${condition.severity_min}+ severity` : null,
    condition.system ? `on ${condition.system.toUpperCase()}` : null,
    `within ${condition.window_seconds ?? '—'}s`,
  ]
  return parts.filter(Boolean).join(' ')
}

function severityTone(value: string) {
  if (value === 'Critical') return 'danger' as const
  if (value === 'High') return 'warning' as const
  if (value === 'Medium') return 'brand' as const
  return 'neutral' as const
}

function statusTone(value: string) {
  return value === 'acked' ? ('success' as const) : ('warning' as const)
}

export default function Alerts() {
  const role = useAuthStore((s) => s.user?.role)
  const canWrite = role === 'admin' || role === 'analyst'
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [form, setForm] = useState<RuleForm | null>(null)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [confirmDelete, setConfirmDelete] = useState<number | null>(null)
  const [alertFilter, setAlertFilter] = useState<'all' | 'open' | 'acked'>('all')

  const rules = useQuery({
    queryKey: ['alert-rules'],
    queryFn: async () => {
      const { data } = await api.get<{ items: AlertRule[]; total: number }>('/rules')
      return data
    },
  })

  const alerts = useQuery({
    queryKey: ['alerts', alertFilter],
    queryFn: async () => {
      const { data } = await api.get<{ items: FiredAlert[]; total: number }>('/alerts', {
        params: alertFilter === 'all' ? { size: 50 } : { size: 50, status: alertFilter },
      })
      return data
    },
  })

  const notifications = useQuery({
    queryKey: ['notifications'],
    queryFn: async () => {
      const { data } = await api.get<{ items: NotificationRecord[]; total: number }>('/notifications', {
        params: { size: 50 },
      })
      return data
    },
  })

  const refresh = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ['alerts'] })
    void queryClient.invalidateQueries({ queryKey: ['notifications'] })
    void queryClient.invalidateQueries({ queryKey: ['alert-rules'] })
  }, [queryClient])
  useSocketEvent('alert.fired', refresh)
  useSocketEvent('alert.updated', refresh)

  useEffect(() => {
    if (notifications.isError) setError(apiErrorMessage(notifications.error))
  }, [notifications.isError, notifications.error])

  const saveMutation = useMutation({
    mutationFn: async (payload: { id: number | null; body: Record<string, unknown> }) => {
      if (payload.id === null) {
        const { data } = await api.post<AlertRule>('/rules', payload.body)
        return data
      }
      const { data } = await api.patch<AlertRule>(`/rules/${payload.id}`, payload.body)
      return data
    },
    onSuccess: (rule) => {
      setError(null)
      setNotice(`Rule “${rule.name}” saved. It is evaluated on every new log.`)
      setForm(null)
      setEditingId(null)
      void queryClient.invalidateQueries({ queryKey: ['alert-rules'] })
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not save the rule.')),
  })

  const deleteMutation = useMutation({
    mutationFn: async (id: number) => {
      await api.delete(`/rules/${id}`)
      return id
    },
    onSuccess: (id) => {
      setConfirmDelete(null)
      setNotice(`Rule #${id} deleted. Alerts it already fired are kept.`)
      void queryClient.invalidateQueries({ queryKey: ['alert-rules'] })
      refresh()
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not delete the rule.')),
  })

  const toggleMutation = useMutation({
    mutationFn: async (rule: AlertRule) => {
      const { data } = await api.patch<AlertRule>(`/rules/${rule.id}`, { enabled: !rule.enabled })
      return data
    },
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['alert-rules'] }),
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not update the rule.')),
  })

  const ackMutation = useMutation({
    mutationFn: async (id: number) => {
      const { data } = await api.post<{ id: number; status: string }>(`/alerts/${id}/ack`)
      return data
    },
    onSuccess: (data) => {
      setNotice(`Alert #${data.id} acknowledged.`)
      refresh()
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not acknowledge the alert.')),
  })

  const isAdmin = role === 'admin'
  const testEmailMutation = useMutation({
    mutationFn: async () => {
      const { data } = await api.post<{ status: string; delivered: boolean }>('/alerts/test-email')
      return data
    },
    onSuccess: (data) => {
      setNotice(`Test email: ${data.status}`)
      void queryClient.invalidateQueries({ queryKey: ['notifications'] })
      void queryClient.invalidateQueries({ queryKey: ['alerts'] })
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not send test email.')),
  })

  const sendEmailMutation = useMutation({
    mutationFn: async (id: number) => {
      const { data } = await api.post<{ status: string; delivered: boolean }>(`/alerts/${id}/send-email`)
      return data
    },
    onSuccess: (data) => {
      setNotice(`Email: ${data.status}`)
      void queryClient.invalidateQueries({ queryKey: ['notifications'] })
      void queryClient.invalidateQueries({ queryKey: ['alerts'] })
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not send email.')),
  })

  const submitForm = () => {
    if (!form) return
    const count = Number(form.count)
    const windowSeconds = Number(form.windowSeconds)
    if (!form.name.trim()) {
      setError('Give the rule a name.')
      return
    }
    if (!Number.isFinite(count) || count < 1 || !Number.isFinite(windowSeconds) || windowSeconds < 1) {
      setError('Count and window must be positive whole numbers.')
      return
    }
    if (form.channels.length === 0) {
      setError('Pick at least one notification channel.')
      return
    }
    const condition: AlertCondition = { count, window_seconds: windowSeconds }
    if (form.category) condition.category = form.category
    if (form.system) condition.system = form.system
    if (form.severityMin) condition.severity_min = form.severityMin
    saveMutation.mutate({
      id: editingId,
      body: {
        name: form.name.trim(),
        description: form.description.trim() || null,
        enabled: form.enabled,
        condition,
        channels: form.channels,
      },
    })
  }

  const openCreate = () => {
    setEditingId(null)
    setForm({ ...EMPTY_FORM })
    setError(null)
  }

  const openEdit = (rule: AlertRule) => {
    setEditingId(rule.id)
    setForm(formFromRule(rule))
    setError(null)
  }

  const ruleItems = rules.data?.items ?? []
  const alertItems = alerts.data?.items ?? []
  const emailConfig = useQuery({
    queryKey: ['alerts-email-config'],
    queryFn: async () => {
      const { data } = await api.get<{ configured: boolean }>('/alerts/email-config')
      return data
    },
  })
  const smtpConfigured = emailConfig.data?.configured ?? false

  const notificationItems = notifications.data?.items ?? []

  const channelCounts = useMemo(() => {
    const counts: Record<string, number> = {}
    for (const item of notificationItems) {
      if (item.channel === 'email' && item.status !== 'delivered') continue
      counts[item.channel] = (counts[item.channel] ?? 0) + 1
    }
    return counts
  }, [notificationItems])

  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Response</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Alerts</h1>
          <p className="mt-2 max-w-3xl text-sm text-muted">
            Rules are evaluated server-side on every ingested log. Fired alerts arrive live over the{' '}
            <code className="rounded bg-panel px-1 py-0.5 font-mono text-[11px] text-brand">alert.fired</code>{' '}
            socket event.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {!canWrite && (
            <Badge tone="neutral">
              <Lock className="size-3" /> Read-only account
            </Badge>
          )}
          {canWrite && (
            <Button size="sm" leftIcon={<Plus className="size-3.5" />} onClick={openCreate}>
              New rule
            </Button>
          )}
          {isAdmin && (
            <Button
              variant="secondary"
              size="sm"
              leftIcon={<Mail className="size-3.5" />}
              loading={testEmailMutation.isPending}
              onClick={() => testEmailMutation.mutate()}
            >
              Send test email
            </Button>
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
      {notice && (
        <Card className="border-emerald-500/25">
          <CardBody className="flex flex-wrap items-center gap-3 text-xs text-emerald-300">
            <CheckCircle2 className="size-4 shrink-0" />
            <span className="min-w-0 flex-1">{notice}</span>
            <Button variant="ghost" size="sm" onClick={() => setNotice(null)}>
              Dismiss
            </Button>
          </CardBody>
        </Card>
      )}

      {form && (
        <Card>
          <CardHeader
            title={editingId === null ? 'New alert rule' : `Edit rule #${editingId}`}
            subtitle="Example: more than 5 Critical payment_issue logs in 2 minutes."
            action={
              <Button variant="ghost" size="sm" leftIcon={<X className="size-3.5" />} onClick={() => setForm(null)}>
                Close
              </Button>
            }
          />
          <CardBody className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="text-[11px] text-muted">
                Name
                <input
                  value={form.name}
                  onChange={(event) => setForm({ ...form, name: event.target.value })}
                  className="focus-ring mt-1 h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 text-sm text-fg"
                  placeholder="Critical payment failures"
                />
              </label>
              <label className="text-[11px] text-muted">
                Description
                <input
                  value={form.description}
                  onChange={(event) => setForm({ ...form, description: event.target.value })}
                  className="focus-ring mt-1 h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 text-sm text-fg"
                  placeholder="Optional"
                />
              </label>
              <label className="text-[11px] text-muted">
                Category
                <select
                  value={form.category}
                  onChange={(event) => setForm({ ...form, category: event.target.value })}
                  className="focus-ring mt-1 h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 text-sm text-fg"
                >
                  <option value="">Any category</option>
                  {CATEGORIES.filter((category) => category !== 'unknown_anomaly').map((category) => (
                    <option key={category} value={category}>
                      {titleCase(category)}
                    </option>
                  ))}
                  <option value="unknown_anomaly">{titleCase('unknown_anomaly')}</option>
                </select>
              </label>
              <label className="text-[11px] text-muted">
                System key (optional)
                <input
                  value={form.system}
                  onChange={(event) => setForm({ ...form, system: event.target.value })}
                  placeholder="Any system"
                  className="focus-ring mt-1 h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 text-sm text-fg"
                />
              </label>
              <label className="text-[11px] text-muted">
                Minimum severity
                <select
                  value={form.severityMin}
                  onChange={(event) => setForm({ ...form, severityMin: event.target.value as '' | Severity })}
                  className="focus-ring mt-1 h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 text-sm text-fg"
                >
                  <option value="">Any severity</option>
                  {SEVERITIES.map((severity) => (
                    <option key={severity} value={severity}>
                      {severity} and above
                    </option>
                  ))}
                </select>
              </label>
              <div className="grid grid-cols-2 gap-3">
                <label className="text-[11px] text-muted">
                  Notify when count exceeds
                  <input
                    type="number"
                    min={1}
                    value={form.count}
                    onChange={(event) => setForm({ ...form, count: event.target.value })}
                    className="focus-ring mt-1 h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 text-sm text-fg"
                  />
                </label>
                <label className="text-[11px] text-muted">
                  Window (s)
                  <input
                    type="number"
                    min={1}
                    value={form.windowSeconds}
                    onChange={(event) => setForm({ ...form, windowSeconds: event.target.value })}
                    className="focus-ring mt-1 h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 text-sm text-fg"
                  />
                </label>
              </div>
            </div>

            <div>
              <p className="mb-2 text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">
                Notification channels
              </p>
              <div className="flex flex-wrap gap-2">
                {CHANNELS.map((channel) => {
                  const active = form.channels.includes(channel.id)
                  const Icon = channel.icon
                  return (
                    <button
                      key={channel.id}
                      type="button"
                      onClick={() =>
                        setForm({
                          ...form,
                          channels: active
                            ? form.channels.filter((item) => item !== channel.id)
                            : [...form.channels, channel.id],
                        })
                      }
                      className={cn(
                        'focus-ring inline-flex items-center gap-2 rounded-xl border px-3 py-2 text-[11px] font-semibold transition-colors',
                        active
                          ? 'border-brand/40 bg-brand/12 text-brand'
                          : 'border-line bg-panel-2/40 text-muted hover:text-fg',
                      )}
                    >
                      <Icon className="size-3.5" /> {channel.label}
                    </button>
                  )
                })}
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3">
              <label className="inline-flex items-center gap-2 text-[11px] text-muted">
                <input
                  type="checkbox"
                  checked={form.enabled}
                  onChange={(event) => setForm({ ...form, enabled: event.target.checked })}
                />
                Rule enabled
              </label>
              <Button size="sm" loading={saveMutation.isPending} onClick={submitForm}>
                {editingId === null ? 'Create rule' : 'Save changes'}
              </Button>
            </div>
          </CardBody>
        </Card>
      )}

      <Card>
        <CardHeader
          title={
            <span className="inline-flex items-center gap-2">
              <BellRing className="size-4 text-brand" /> Rules
            </span>
          }
          subtitle="GET /rules · POST /rules · PATCH and DELETE /rules/{id}"
          action={<span className="font-mono text-[10px] text-muted">{ruleItems.length} total</span>}
        />
        <CardBody className="p-0">
          {rules.isError ? (
            <div className="flex flex-wrap items-center gap-3 p-5 text-xs text-muted">
              <AlertTriangle className="size-4 text-rose-400" />
              <span className="flex-1">{apiErrorMessage(rules.error)}</span>
              <Button variant="secondary" size="sm" onClick={() => void rules.refetch()}>
                Retry
              </Button>
            </div>
          ) : rules.isLoading ? (
            <div className="space-y-2 p-5">
              {Array.from({ length: 3 }).map((_, index) => (
                <Skeleton key={index} className="h-12" />
              ))}
            </div>
          ) : ruleItems.length === 0 ? (
            <div className="p-5">
              <EmptyState
                icon={<BellRing className="size-5" />}
                title="No alert rules yet"
                description="Create a rule such as “more than 5 Critical payment_issue logs in 2 minutes” and it will be evaluated on every new log."
                action={canWrite ? <Button size="sm" onClick={openCreate}>New rule</Button> : undefined}
              />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[860px] text-left text-xs">
                <thead>
                  <tr className="border-b border-line text-[10px] tracking-wide text-muted uppercase">
                    <th className="px-4 py-3 font-semibold">Rule</th>
                    <th className="px-4 py-3 font-semibold">Condition</th>
                    <th className="px-4 py-3 font-semibold">Channels</th>
                    <th className="px-4 py-3 font-semibold">Last fired</th>
                    <th className="px-4 py-3 font-semibold">State</th>
                    {canWrite && <th className="px-4 py-3" />}
                  </tr>
                </thead>
                <tbody>
                  {ruleItems.map((rule) => (
                    <tr key={rule.id} className="border-b border-line/60 last:border-0 hover:bg-panel-2/40">
                      <td className="max-w-[260px] px-4 py-3">
                        <p className="font-semibold text-fg">{rule.name}</p>
                        <p className="mt-0.5 line-clamp-1 text-[10px] text-muted">{rule.description ?? 'No description'}</p>
                      </td>
                      <td className="px-4 py-3 text-[11px] text-muted">{conditionSummary(rule)}</td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-1">
                          {rule.channels.map((channel) => (
                            <Badge key={channel} tone="neutral" className="normal-case">
                              {CHANNEL_LABEL[channel as AlertChannel]}
                            </Badge>
                          ))}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-[11px] text-muted">
                        {rule.last_fired_at ? formatDateTime(rule.last_fired_at) : 'Never'}
                      </td>
                      <td className="px-4 py-3">
                        <Badge tone={rule.enabled ? 'success' : 'neutral'}>{rule.enabled ? 'Enabled' : 'Disabled'}</Badge>
                      </td>
                      {canWrite && (
                        <td className="px-4 py-3">
                          <div className="flex items-center justify-end gap-1">
                            <Button variant="ghost" size="sm" onClick={() => openEdit(rule)} aria-label="Edit rule">
                              <Pencil className="size-3.5" />
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => toggleMutation.mutate(rule)}
                              aria-label="Toggle rule"
                            >
                              {rule.enabled ? 'Disable' : 'Enable'}
                            </Button>
                            {confirmDelete === rule.id ? (
                              <span className="flex items-center gap-1">
                                <Button
                                  variant="danger"
                                  size="sm"
                                  loading={deleteMutation.isPending}
                                  onClick={() => deleteMutation.mutate(rule.id)}
                                >
                                  Confirm
                                </Button>
                                <Button variant="ghost" size="sm" onClick={() => setConfirmDelete(null)}>
                                  Cancel
                                </Button>
                              </span>
                            ) : (
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => setConfirmDelete(rule.id)}
                                aria-label="Delete rule"
                              >
                                <Trash2 className="size-3.5 text-rose-400" />
                              </Button>
                            )}
                          </div>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardBody>
      </Card>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Siren className="size-4 text-rose-400" /> Fired alerts
              </span>
            }
            subtitle="Server-side evaluation only; acknowledgement is audited."
            action={
              <div className="flex items-center gap-1 rounded-lg border border-line bg-panel-2/60 p-1">
                {(['all', 'open', 'acked'] as const).map((filter) => (
                  <button
                    key={filter}
                    type="button"
                    onClick={() => setAlertFilter(filter)}
                    className={cn(
                      'focus-ring rounded-md px-2 py-1 text-[10px] font-semibold capitalize transition-colors',
                      alertFilter === filter ? 'bg-brand/15 text-brand' : 'text-muted hover:text-fg',
                    )}
                  >
                    {filter}
                  </button>
                ))}
              </div>
            }
          />
          <CardBody className="p-0">
            {alerts.isError ? (
              <div className="flex flex-wrap items-center gap-3 p-5 text-xs text-muted">
                <AlertTriangle className="size-4 text-rose-400" />
                <span className="flex-1">{apiErrorMessage(alerts.error)}</span>
                <Button variant="secondary" size="sm" onClick={() => void alerts.refetch()}>
                  Retry
                </Button>
              </div>
            ) : alerts.isLoading ? (
              <div className="space-y-2 p-5">
                {Array.from({ length: 3 }).map((_, index) => (
                  <Skeleton key={index} className="h-16" />
                ))}
              </div>
            ) : alertItems.length === 0 ? (
              <div className="p-5">
                <EmptyState
                  icon={<Siren className="size-5" />}
                  title={alertFilter === 'all' ? 'No alerts have fired' : `No ${alertFilter} alerts`}
                  description="Rules are checked after each stored log. Upload a file or import a URL to see one fire."
                />
              </div>
            ) : (
              <ul className="divide-y divide-line/60">
                {alertItems.map((alert) => (
                  <li key={alert.id} className="space-y-2 px-5 py-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={severityTone(alert.severity)}>{alert.severity}</Badge>
                      <Badge tone={statusTone(alert.status)}>{alert.status}</Badge>
                      <span className="text-[10px] text-muted">#{alert.id} · {alert.rule}</span>
                      <span className="ml-auto text-[10px] text-muted">{formatDateTime(alert.fired_at)}</span>
                    </div>
                    <p className="text-[11px] leading-relaxed text-fg">{alert.message}</p>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[10px] text-muted">matched {alert.matched_count} logs</span>
                      <Badge tone="neutral" className="normal-case">
                        {deliveryStatus(alert)}
                      </Badge>
                      {alert.incident_id && (
                        <a
                          href={`/incidents/${alert.incident_id}`}
                          className="focus-ring text-[10px] font-semibold text-brand hover:underline"
                        >
                          Incident #{alert.incident_id}
                        </a>
                      )}
                      {isAdmin && (
                        <Button
                          variant="secondary"
                          size="sm"
                          loading={sendEmailMutation.isPending && sendEmailMutation.variables === alert.id}
                          onClick={() => sendEmailMutation.mutate(alert.id)}
                        >
                          Send email
                        </Button>
                      )}
                      {canWrite && alert.status !== 'acked' && (
                        <Button
                          variant="secondary"
                          size="sm"
                          className="ml-auto"
                          loading={ackMutation.isPending && ackMutation.variables === alert.id}
                          onClick={() => ackMutation.mutate(alert.id)}
                        >
                          Acknowledge
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Send className="size-4 text-violet" /> Notifications
              </span>
            }
            subtitle={
              smtpConfigured
                ? 'Email delivery is configured (SMTP). Slack and PagerDuty are not connected.'
                : 'No delivery channel is configured, so fired alerts record that status instead of sending.'
            }
            action={
              <span className="font-mono text-[10px] text-muted">
                {notifications.data?.total ?? 0} notification{(notifications.data?.total ?? 0) === 1 ? '' : 's'}
              </span>
            }
          />
          <CardBody className="space-y-3">
            <div className="flex flex-wrap gap-2">
              {CHANNELS.map((channel) => {
                const Icon = channel.icon
                return (
                  <div
                    key={channel.id}
                    className="inline-flex items-center gap-2 rounded-xl border border-line bg-panel-2/40 px-3 py-1.5 text-[11px] text-muted"
                  >
                    <Icon className="size-3.5 text-brand" />
                    {channel.label}
                    <span className="font-mono text-fg">{channelCounts[channel.id] ?? 0}</span>
                  </div>
                )
                            })
            }</div>
            <div className="text-[10px] text-muted/60">
              latest 50
            </div>
            {notifications.isLoading ? (
              <div className="space-y-2">
                {Array.from({ length: 3 }).map((_, index) => (
                  <Skeleton key={index} className="h-14" />
                ))}
              </div>
            ) : notificationItems.length === 0 ? (
              <EmptyState
                icon={<Send className="size-5" />}
                title="No notifications recorded"
                description={
                  smtpConfigured
                    ? 'No notifications have been recorded yet.'
                    : 'No delivery channel is configured. Fired alerts store the rule and the “not delivered (no channel configured)” status.'
                }
              />
            ) : (
              <ul className="max-h-[420px] space-y-2 overflow-y-auto">
                {notificationItems.map((item) => (
                  <li key={item.id} className="rounded-xl border border-line bg-panel-2/30 px-3 py-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone="violet" className="normal-case">{CHANNEL_LABEL[item.channel as keyof typeof CHANNEL_LABEL]}</Badge>
                      <span className="text-[11px] font-semibold text-fg">{item.recipient}</span>
                      <Badge tone={item.status === 'delivered' ? 'success' : 'danger'} className="normal-case">
                        {item.status}
                      </Badge>
                      <span className="ml-auto text-[10px] text-muted">{formatDateTime(item.sent_at)}</span>
                    </div>
                    <p className="mt-1 text-[10px] text-muted">
                      {item.subject ? `${item.subject} · ` : ''}alert #{item.alert_id ?? '—'}
                      {typeof item.payload.message === 'string' ? ` · ${item.payload.message}` : ''}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </CardBody>
        </Card>
      </div>
    </div>
  )
}
