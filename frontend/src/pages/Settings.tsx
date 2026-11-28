import { useCallback, useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardList,
  Database,
  History,
  Info,
  Lock,
  Moon,
  RefreshCw,
  Save,
  ShieldCheck,
  SlidersHorizontal,
  Sun,
  UserCog,
  Users,
} from 'lucide-react'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { Skeleton } from '../components/ui/Skeleton'
import { api, apiErrorMessage } from '../lib/api'
import { cn } from '../lib/cn'
import { formatDateTime } from '../lib/format'
import { useAuthStore } from '../store/auth'
import { useThemeStore } from '../store/theme'
import type {
  AdminSetting,
  AuditEntry,
  JobRecord,
  ModelRunRecord,
  Role,
  User,
} from '../types/api'

const RETRAIN_CONFIRMATION = 'RETRAIN'

function toneForRole(role: string) {
  return role === 'admin' ? ('violet' as const) : role === 'analyst' ? ('brand' as const) : ('neutral' as const)
}

function MetricRow({ label, before, after }: { label: string; before: string; after: string }) {
  return (
    <div className="grid grid-cols-3 gap-2 border-b border-line/60 py-2 text-[11px] last:border-0">
      <span className="text-muted">{label}</span>
      <span className="font-mono text-fg">{before}</span>
      <span className="font-mono text-fg">{after}</span>
    </div>
  )
}

export default function Settings() {
  const user = useAuthStore((s) => s.user)
  const isAdmin = user?.role === 'admin'
  const theme = useThemeStore((s) => s.theme)
  const setTheme = useThemeStore((s) => s.setTheme)
  const queryClient = useQueryClient()

  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [editingKey, setEditingKey] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [pendingSave, setPendingSave] = useState<{ key: string; value: unknown } | null>(null)
  const [retrainConfirm, setRetrainConfirm] = useState('')

  const users = useQuery({
    queryKey: ['admin-users'],
    queryFn: async () => {
      const { data } = await api.get<User[]>('/users')
      return data
    },
    enabled: isAdmin,
  })

  const settingsQuery = useQuery({
    queryKey: ['admin-settings'],
    queryFn: async () => {
      const { data } = await api.get<{ items: AdminSetting[] }>('/admin/settings')
      return data
    },
    enabled: isAdmin,
  })

  const audit = useQuery({
    queryKey: ['admin-audit'],
    queryFn: async () => {
      const { data } = await api.get<{ items: AuditEntry[]; total: number }>('/admin/audit', {
        params: { size: 30 },
      })
      return data
    },
    enabled: isAdmin,
  })

  const runs = useQuery({
    queryKey: ['model-runs'],
    queryFn: async () => {
      const { data } = await api.get<{ items: ModelRunRecord[]; total: number }>('/models/runs')
      return data
    },
    enabled: isAdmin,
    refetchInterval: 6000,
  })

  const jobs = useQuery({
    queryKey: ['admin-jobs'],
    queryFn: async () => {
      const { data } = await api.get<{ items: JobRecord[]; total: number }>('/admin/jobs', {
        params: { size: 10 },
      })
      return data
    },
    enabled: isAdmin,
    refetchInterval: (query) => (query.state.data?.items.some((job) => job.status === 'running') ? 4000 : false),
  })

  const roleMutation = useMutation({
    mutationFn: async ({ id, role }: { id: number; role: Role }) => {
      const { data } = await api.patch<User>(`/users/${id}`, { role })
      return data
    },
    onSuccess: (updated) => {
      setNotice(`${updated.full_name} is now ${updated.role}.`)
      setError(null)
      void queryClient.invalidateQueries({ queryKey: ['admin-users'] })
      void queryClient.invalidateQueries({ queryKey: ['admin-audit'] })
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not change the role.')),
  })

  const activeMutation = useMutation({
    mutationFn: async ({ id, is_active }: { id: number; is_active: boolean }) => {
      const { data } = await api.patch<User>(`/users/${id}`, { is_active })
      return data
    },
    onSuccess: (updated) => {
      setNotice(`${updated.full_name} is now ${updated.is_active ? 'active' : 'inactive'}.`)
      setError(null)
      void queryClient.invalidateQueries({ queryKey: ['admin-users'] })
      void queryClient.invalidateQueries({ queryKey: ['admin-audit'] })
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not update the account.')),
  })

  const saveSettingMutation = useMutation({
    mutationFn: async ({ key, value }: { key: string; value: unknown }) => {
      const { data } = await api.put<{ updated: string[] }>('/admin/settings', { values: { [key]: value } })
      return data
    },
    onSuccess: (data) => {
      setNotice(`Saved ${data.updated.join(', ')}.`)
      setError(null)
      setEditingKey(null)
      setDraft('')
      setPendingSave(null)
      void queryClient.invalidateQueries({ queryKey: ['admin-settings'] })
      void queryClient.invalidateQueries({ queryKey: ['admin-audit'] })
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not save the setting.')),
  })

  const retrainMutation = useMutation({
    mutationFn: async () => {
      const { data } = await api.post<{ status: string; version: string; job_id: number; feedback_rows: number }>(
        '/models/retrain',
      )
      return data
    },
    onSuccess: (data) => {
      setNotice(
        `Retrain ${data.version} started with ${data.feedback_rows} corrections (job #${data.job_id}). The live pipeline keeps the active artifacts until you promote a run.`,
      )
      setError(null)
      setRetrainConfirm('')
      void queryClient.invalidateQueries({ queryKey: ['admin-jobs'] })
      void queryClient.invalidateQueries({ queryKey: ['model-runs'] })
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not start the retrain.')),
  })

  const latestRunning = jobs.data?.items.find((job) => job.status === 'running') ?? null

  const runItems = runs.data?.items ?? []
  const activeRun = useMemo(() => runItems.find((run) => run.is_active) ?? null, [runItems])
  const newestRun = runItems[0] ?? null
  const beforeRun = activeRun && activeRun.id !== newestRun?.id ? activeRun : runItems[1] ?? null

  const startEdit = (setting: AdminSetting) => {
    setEditingKey(setting.key)
    setDraft(JSON.stringify(setting.value, null, 2))
    setPendingSave(null)
    setError(null)
  }

  const saveSetting = () => {
    if (!editingKey) return
    try {
      const parsed = JSON.parse(draft)
      // Never write a live platform setting on a single click: confirm first.
      setError(null)
      setPendingSave({ key: editingKey, value: parsed })
    } catch {
      setError('The value must be valid JSON.')
    }
  }

  useEffect(() => {
    if (settingsQuery.isError) setError(apiErrorMessage(settingsQuery.error))
  }, [settingsQuery.isError, settingsQuery.error])

  const refreshAll = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ['admin-users'] })
    void queryClient.invalidateQueries({ queryKey: ['admin-settings'] })
    void queryClient.invalidateQueries({ queryKey: ['admin-audit'] })
    void queryClient.invalidateQueries({ queryKey: ['admin-jobs'] })
    void queryClient.invalidateQueries({ queryKey: ['model-runs'] })
  }, [queryClient])

  if (!user) return null

  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Administration</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Settings</h1>
          <p className="mt-2 max-w-3xl text-sm text-muted">
            {isAdmin
              ? 'Users, platform settings, the audit trail and feedback retraining. Every value here comes from the admin API.'
              : 'Your profile and display theme. Workspace administration is available to admins only.'}
          </p>
        </div>
        {isAdmin && (
          <Button variant="secondary" size="sm" leftIcon={<RefreshCw className="size-3.5" />} onClick={refreshAll}>
            Refresh
          </Button>
        )}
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

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <ShieldCheck className="size-4 text-brand" /> Your profile
              </span>
            }
            subtitle="GET /auth/me"
          />
          <CardBody className="space-y-3">
            <div className="flex items-center gap-3">
              <span className="grid size-11 place-items-center rounded-xl border border-line bg-panel-2 text-sm font-bold text-brand">
                {user.full_name.slice(0, 1).toUpperCase()}
              </span>
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-fg">{user.full_name}</p>
                <p className="truncate text-[11px] text-muted">{user.email}</p>
              </div>
              <Badge tone={toneForRole(user.role)} className="ml-auto">
                {user.role}
              </Badge>
            </div>
            <div className="grid grid-cols-2 gap-2 text-[11px] text-muted">
              <p>Member since · {formatDateTime(user.created_at)}</p>
              <p>Last sign-in · {formatDateTime(user.last_login_at)}</p>
            </div>
            <p className="text-[10px] leading-relaxed text-muted">
              Profile editing is not exposed by the API; use Settings → Users (admin) to change a role or account state.
            </p>
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                {theme === 'dark' ? <Moon className="size-4 text-brand" /> : <Sun className="size-4 text-amber-400" />}
                Appearance
              </span>
            }
            subtitle="Stored in this browser; the API is not involved."
          />
          <CardBody className="flex flex-wrap items-center gap-3">
            {(['dark', 'light'] as const).map((option) => (
              <button
                key={option}
                type="button"
                onClick={() => setTheme(option)}
                className={cn(
                  'focus-ring inline-flex items-center gap-2 rounded-xl border px-4 py-2.5 text-xs font-semibold capitalize transition-colors',
                  theme === option
                    ? 'border-brand/40 bg-brand/12 text-brand'
                    : 'border-line bg-panel-2/40 text-muted hover:text-fg',
                )}
              >
                {option === 'dark' ? <Moon className="size-4" /> : <Sun className="size-4" />}
                {option} theme
              </button>
            ))}
          </CardBody>
        </Card>
      </div>

      {!isAdmin && (
        <Card>
          <CardBody className="flex flex-wrap items-center gap-3 text-xs text-muted">
            <Lock className="size-4 text-muted" />
            Users, platform settings, the audit log and model retraining require the admin role. The API rejects them
            with 403 for analyst and viewer accounts.
          </CardBody>
        </Card>
      )}

      {isAdmin && (
        <>
          <Card>
            <CardHeader
              title={
                <span className="inline-flex items-center gap-2">
                  <Users className="size-4 text-brand" /> Users
                </span>
              }
              subtitle="GET /users · PATCH /users/{id} (admin only)"
              action={<span className="font-mono text-[10px] text-muted">{users.data?.length ?? 0} accounts</span>}
            />
            <CardBody className="p-0">
              {users.isError ? (
                <div className="flex flex-wrap items-center gap-3 p-5 text-xs text-muted">
                  <AlertTriangle className="size-4 text-rose-400" />
                  <span className="flex-1">{apiErrorMessage(users.error)}</span>
                  <Button variant="secondary" size="sm" onClick={() => void users.refetch()}>
                    Retry
                  </Button>
                </div>
              ) : users.isLoading ? (
                <div className="space-y-2 p-5">
                  {Array.from({ length: 3 }).map((_, index) => (
                    <Skeleton key={index} className="h-12" />
                  ))}
                </div>
              ) : (users.data?.length ?? 0) === 0 ? (
                <div className="p-5">
                  <EmptyState icon={<Users className="size-5" />} title="No users" description="Seeded accounts appear here." />
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[680px] text-left text-xs">
                    <thead>
                      <tr className="border-b border-line text-[10px] tracking-wide text-muted uppercase">
                        <th className="px-4 py-3 font-semibold">User</th>
                        <th className="px-4 py-3 font-semibold">Role</th>
                        <th className="px-4 py-3 font-semibold">State</th>
                        <th className="px-4 py-3 font-semibold">Last sign-in</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(users.data ?? []).map((row) => (
                        <tr key={row.id} className="border-b border-line/60 last:border-0 hover:bg-panel-2/40">
                          <td className="px-4 py-3">
                            <p className="font-semibold text-fg">
                              {row.full_name}
                              {row.id === user.id && <span className="ml-1.5 text-[10px] text-muted">(you)</span>}
                            </p>
                            <p className="text-[10px] text-muted">{row.email}</p>
                          </td>
                          <td className="px-4 py-3">
                            <select
                              value={row.role}
                              disabled={row.id === user.id || roleMutation.isPending}
                              onChange={(event) =>
                                roleMutation.mutate({ id: row.id, role: event.target.value as Role })
                              }
                              className="focus-ring h-8 rounded-lg border border-line bg-panel-2/70 px-2 text-[11px] text-fg disabled:opacity-60"
                              aria-label={`Role for ${row.full_name}`}
                            >
                              <option value="admin">admin</option>
                              <option value="analyst">analyst</option>
                              <option value="viewer">viewer</option>
                            </select>
                          </td>
                          <td className="px-4 py-3">
                            <button
                              type="button"
                              disabled={row.id === user.id || activeMutation.isPending}
                              onClick={() => activeMutation.mutate({ id: row.id, is_active: !row.is_active })}
                              className="focus-ring"
                            >
                              <Badge tone={row.is_active ? 'success' : 'danger'} dot>
                                {row.is_active ? 'Active' : 'Inactive'}
                              </Badge>
                            </button>
                          </td>
                          <td className="px-4 py-3 text-[11px] text-muted">{formatDateTime(row.last_login_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardBody>
          </Card>

          <Card>
            <CardHeader
              title={
                <span className="inline-flex items-center gap-2">
                  <SlidersHorizontal className="size-4 text-brand" /> Platform settings
                </span>
              }
              subtitle="GET /admin/settings · PUT /admin/settings writes JSON values and an audit entry"
              action={<span className="font-mono text-[10px] text-muted">{settingsQuery.data?.items.length ?? 0} keys</span>}
            />
            <CardBody className="space-y-2">
              {settingsQuery.isLoading ? (
                <div className="space-y-2">
                  {Array.from({ length: 3 }).map((_, index) => (
                    <Skeleton key={index} className="h-14" />
                  ))}
                </div>
              ) : settingsQuery.isError ? (
                <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
                  <AlertTriangle className="size-4 text-rose-400" />
                  <span className="flex-1">{apiErrorMessage(settingsQuery.error)}</span>
                  <Button variant="secondary" size="sm" onClick={() => void settingsQuery.refetch()}>
                    Retry
                  </Button>
                </div>
              ) : (settingsQuery.data?.items.length ?? 0) === 0 ? (
                <EmptyState
                  icon={<Database className="size-5" />}
                  title="No settings rows"
                  description="The settings table is empty; seeded defaults appear after startup."
                />
              ) : (
                (settingsQuery.data?.items ?? []).map((setting) => (
                  <div key={setting.key} className="rounded-xl border border-line bg-panel-2/30 px-3 py-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <code className="font-mono text-[11px] text-brand">{setting.key}</code>
                      <span className="text-[10px] text-muted">updated {formatDateTime(setting.updated_at)}</span>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="ml-auto"
                        onClick={() => (editingKey === setting.key ? setEditingKey(null) : startEdit(setting))}
                      >
                        {editingKey === setting.key ? 'Cancel' : 'Edit'}
                      </Button>
                    </div>
                    {editingKey === setting.key ? (
                      <div className="mt-2 space-y-2">
                        <textarea
                          value={draft}
                          onChange={(event) => {
                            setDraft(event.target.value)
                            // Any edit invalidates an unconfirmed save so Save anyway never writes a stale value.
                            setPendingSave(null)
                          }}
                          rows={5}
                          className="focus-ring w-full rounded-lg border border-line bg-panel px-2 py-1.5 font-mono text-[11px] text-fg"
                          aria-label={`JSON value for ${setting.key}`}
                        />
                        <Button
                          size="sm"
                          loading={saveSettingMutation.isPending}
                          leftIcon={<Save className="size-3.5" />}
                          onClick={saveSetting}
                        >
                          Save JSON
                        </Button>
                        {pendingSave?.key === setting.key && (
                          <div className="rounded-lg border border-amber-500/30 bg-amber-500/8 px-2.5 py-2 text-[10px] leading-relaxed text-amber-300">
                            <AlertTriangle className="mr-1 inline size-3.5" />
                            These values are read by the live pipeline. Invalid values can break classification until a
                            valid value is saved back.
                            <div className="mt-2 flex flex-wrap gap-2">
                              <Button
                                size="sm"
                                variant="danger"
                                loading={saveSettingMutation.isPending}
                                onClick={() => saveSettingMutation.mutate(pendingSave)}
                              >
                                Save anyway
                              </Button>
                              <Button variant="ghost" size="sm" onClick={() => setPendingSave(null)}>
                                Cancel
                              </Button>
                            </div>
                          </div>
                        )}
                      </div>
                    ) : (
                      <pre className="mt-1 max-h-24 overflow-auto font-mono text-[10px] whitespace-pre-wrap text-muted">
                        {JSON.stringify(setting.value, null, 2)}
                      </pre>
                    )}
                  </div>
                ))
              )}
            </CardBody>
          </Card>

          <Card>
            <CardHeader
              title={
                <span className="inline-flex items-center gap-2">
                  <UserCog className="size-4 text-violet" /> Retrain with feedback
                </span>
              }
              subtitle="POST /models/retrain · needs at least 10 corrected logs · the active pipeline is not replaced"
            />
            <CardBody className="space-y-4">
              <div className="rounded-xl border border-line bg-panel-2/30 px-3 py-2 text-[11px] leading-relaxed text-muted">
                <Info className="mr-1 inline size-3.5 text-brand" />
                A retrain fits a new model on the training pool plus stored corrections, scores it on the held-out test
                split, and records an <strong className="text-fg">inactive</strong> model run. Comparison below uses the
                newest recorded run and the active run from the database.
              </div>

              {beforeRun && newestRun ? (
                <div className="rounded-xl border border-line bg-panel-2/20 px-3 py-2">
                  <div className="grid grid-cols-3 gap-2 border-b border-line pb-2 text-[10px] font-semibold tracking-wide text-muted uppercase">
                    <span>Metric</span>
                    <span>
                      Before · {beforeRun.version}
                      {beforeRun.is_active ? ' (active)' : ''}
                    </span>
                    <span>After · {newestRun.version}</span>
                  </div>
                  <MetricRow
                    label="Accuracy"
                    before={beforeRun.accuracy.toFixed(4)}
                    after={newestRun.accuracy.toFixed(4)}
                  />
                  <MetricRow
                    label="Macro F1"
                    before={beforeRun.macro_f1.toFixed(4)}
                    after={newestRun.macro_f1.toFixed(4)}
                  />
                  <MetricRow label="ECE" before={beforeRun.ece.toFixed(4)} after={newestRun.ece.toFixed(4)} />
                  <MetricRow
                    label="Top-3 accuracy"
                    before={beforeRun.top3_accuracy.toFixed(4)}
                    after={newestRun.top3_accuracy.toFixed(4)}
                  />
                  <MetricRow
                    label="Feedback rows"
                    before={String(beforeRun.n_feedback_rows)}
                    after={String(newestRun.n_feedback_rows)}
                  />
                </div>
              ) : (
                <p className="text-[11px] text-muted">
                  Only {runItems.length} model run{runItems.length === 1 ? '' : 's'} recorded, so there is nothing to
                  compare yet. Start a retrain to create a second run.
                </p>
              )}

              {latestRunning && (
                <div className="rounded-xl border border-brand/25 bg-brand/8 px-3 py-2 text-[11px] text-brand">
                  Job #{latestRunning.id} ({latestRunning.kind}) is running · {Math.round(latestRunning.progress * 100)}%
                </div>
              )}

              <div className="flex flex-wrap items-end gap-3 border-t border-line pt-3">
                <label className="min-w-0 flex-1">
                  <span className="mb-1.5 block text-[11px] text-muted">
                    Type <code className="rounded bg-panel-2 px-1 font-mono text-amber-300">{RETRAIN_CONFIRMATION}</code>{' '}
                    to enable retraining
                  </span>
                  <input
                    value={retrainConfirm}
                    onChange={(event) => setRetrainConfirm(event.target.value)}
                    className="focus-ring h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 font-mono text-xs text-fg"
                    placeholder={RETRAIN_CONFIRMATION}
                    aria-label="Retrain confirmation"
                  />
                </label>
                <Button
                  loading={retrainMutation.isPending}
                  disabled={retrainConfirm !== RETRAIN_CONFIRMATION || retrainMutation.isPending}
                  onClick={() => retrainMutation.mutate()}
                >
                  Start retrain
                </Button>
              </div>

              <div className="space-y-1">
                <p className="text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">Recent jobs</p>
                {(jobs.data?.items.length ?? 0) === 0 ? (
                  <p className="text-[11px] text-muted">No background jobs recorded.</p>
                ) : (
                  (jobs.data?.items ?? []).map((job) => (
                    <div key={job.id} className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
                      <Badge tone={job.status === 'done' ? 'success' : job.status === 'failed' ? 'danger' : 'brand'}>
                        {job.status}
                      </Badge>
                      <span className="font-mono text-[10px]">#{job.id}</span>
                      <span>{job.kind}</span>
                      <span className="ml-auto text-[10px]">{formatDateTime(job.finished_at ?? job.started_at)}</span>
                      {job.error && <span className="w-full text-[10px] text-rose-300">{job.error}</span>}
                    </div>
                  ))
                )}
              </div>
            </CardBody>
          </Card>

          <Card>
            <CardHeader
              title={
                <span className="inline-flex items-center gap-2">
                  <History className="size-4 text-brand" /> Audit log
                </span>
              }
              subtitle="GET /admin/audit · newest first"
              action={<span className="font-mono text-[10px] text-muted">{audit.data?.total ?? 0} entries</span>}
            />
            <CardBody className="p-0">
              {audit.isError ? (
                <div className="flex flex-wrap items-center gap-3 p-5 text-xs text-muted">
                  <AlertTriangle className="size-4 text-rose-400" />
                  <span className="flex-1">{apiErrorMessage(audit.error)}</span>
                  <Button variant="secondary" size="sm" onClick={() => void audit.refetch()}>
                    Retry
                  </Button>
                </div>
              ) : audit.isLoading ? (
                <div className="space-y-2 p-5">
                  {Array.from({ length: 4 }).map((_, index) => (
                    <Skeleton key={index} className="h-8" />
                  ))}
                </div>
              ) : (audit.data?.items.length ?? 0) === 0 ? (
                <div className="p-5">
                  <EmptyState
                    icon={<ClipboardList className="size-5" />}
                    title="No audit entries"
                    description="Role changes, rule edits, uploads and retrains write an entry here."
                  />
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[720px] text-left text-xs">
                    <thead>
                      <tr className="border-b border-line text-[10px] tracking-wide text-muted uppercase">
                        <th className="px-4 py-3 font-semibold">When</th>
                        <th className="px-4 py-3 font-semibold">Actor</th>
                        <th className="px-4 py-3 font-semibold">Action</th>
                        <th className="px-4 py-3 font-semibold">Entity</th>
                        <th className="px-4 py-3 font-semibold">IP</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(audit.data?.items ?? []).map((entry) => (
                        <tr key={entry.id} className="border-b border-line/60 last:border-0 hover:bg-panel-2/40">
                          <td className="px-4 py-2.5 text-[11px] text-muted">{formatDateTime(entry.created_at)}</td>
                          <td className="px-4 py-2.5 text-[11px] text-fg">{entry.email ?? `user #${entry.user_id}`}</td>
                          <td className="px-4 py-2.5">
                            <code className="font-mono text-[10px] text-brand">{entry.action}</code>
                          </td>
                          <td className="px-4 py-2.5 text-[11px] text-muted">
                            {entry.entity_type ?? '—'}
                            {entry.entity_id !== null ? ` #${entry.entity_id}` : ''}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[10px] text-muted">{entry.ip ?? '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardBody>
          </Card>
        </>
      )}
    </div>
  )
}
