import { useEffect, useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from 'recharts'
import {
  AlertTriangle,
  ChevronDown,
  Fingerprint,
  Lock,
  Radar,
  RotateCcw,
  SlidersHorizontal,
  Sparkles,
  Tag,
} from 'lucide-react'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { PageSkeleton, Skeleton } from '../components/ui/Skeleton'
import { useAuthStore } from '../store/auth'
import { api, apiErrorMessage } from '../lib/api'
import { cn } from '../lib/cn'
import { CATEGORIES, categoryTone, titleCase } from '../lib/domain'
import { formatDateTime } from '../lib/format'
import type { ClusterInfo, ClustersResponse, ScatterPoint, ScatterResponse } from '../types/api'

const PALETTE = ['#22d3ee', '#6366f1', '#a78bfa', '#34d399', '#fbbf24', '#fb7185', '#38bdf8', '#f472b6']

function colorForCluster(clusterId: number, clusters: ClusterInfo[]): string {
  const ordered = [...clusters].filter((cluster) => !cluster.is_noise).sort((a, b) => a.id - b.id)
  const index = ordered.findIndex((cluster) => cluster.id === clusterId)
  if (index < 0) return '#64748b'
  return PALETTE[index % PALETTE.length]
}

function ScatterTooltip({
  active,
  payload,
}: {
  active?: boolean
  payload?: { payload: ScatterPoint }[]
}) {
  if (!active || !payload?.length) return null
  const point = payload[0].payload
  return (
    <div className="max-w-xs rounded-xl border border-line bg-panel px-3 py-2 text-[11px] shadow-xl">
      <p className="font-semibold text-fg">
        {point.cluster_name ?? (point.is_noise ? 'Noise' : `Cluster ${point.cluster_label}`)}
      </p>
      <p className="mt-0.5 font-mono text-[10px] text-muted">
        log #{point.log_id} · {point.category} · {point.confidence.toFixed(1)}%
      </p>
      <p className="mt-1 line-clamp-3 text-[10px] text-muted">{point.text}</p>
    </div>
  )
}

export default function Anomalies() {
  const queryClient = useQueryClient()
  const role = useAuthStore((s) => s.user?.role)
  const canWrite = role === 'admin' || role === 'analyst'

  const clustersQuery = useQuery({
    queryKey: ['anomaly-clusters'],
    queryFn: async () => {
      const response = await api.get<ClustersResponse>('/anomalies/clusters')
      return response.data
    },
  })

  const run = clustersQuery.data?.run ?? null
  const clusters = clustersQuery.data?.clusters ?? []

  const scatterQuery = useQuery({
    queryKey: ['anomaly-scatter', run?.id],
    queryFn: async () => {
      const response = await api.get<ScatterResponse>('/anomalies/scatter')
      return response.data
    },
    enabled: run !== null,
    staleTime: 60_000,
  })

  const [selectedCluster, setSelectedCluster] = useState<number | null>(null)
  const [eps, setEps] = useState('')
  const [minSamples, setMinSamples] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [labelCategory, setLabelCategory] = useState<string>(CATEGORIES[0])
  const [labelName, setLabelName] = useState('')
  const [labelBusy, setLabelBusy] = useState(false)
  const [labelNotice, setLabelNotice] = useState<string | null>(null)

  useEffect(() => {
    if (run) {
      setEps(String(run.eps))
      setMinSamples(String(run.min_samples))
    }
  }, [run])

  useEffect(() => {
    setSelectedCluster(null)
  }, [run?.id])

  const points = scatterQuery.data?.points ?? []

  const selected = clusters.find((cluster) => cluster.id === selectedCluster) ?? null
  const selectedPoints = useMemo(
    () => (selected ? points.filter((point) => point.cluster_id === selected.id) : []),
    [points, selected],
  )

  const recluster = async () => {
    setBusy(true)
    setError(null)
    try {
      const body: { eps?: number; min_samples?: number } = {}
      const parsedEps = Number.parseFloat(eps)
      const parsedMin = Number.parseInt(minSamples, 10)
      if (Number.isFinite(parsedEps) && parsedEps > 0) body.eps = parsedEps
      if (Number.isFinite(parsedMin) && parsedMin >= 2) body.min_samples = parsedMin
      await api.post('/anomalies/recluster', body)
      await queryClient.invalidateQueries({ queryKey: ['anomaly-clusters'] })
      await queryClient.invalidateQueries({ queryKey: ['anomaly-scatter'] })
    } catch (reclusterError) {
      setError(apiErrorMessage(reclusterError, 'Could not re-cluster the candidate logs.'))
    } finally {
      setBusy(false)
    }
  }

  const labelCluster = async () => {
    if (!selected) return
    setLabelBusy(true)
    setError(null)
    setLabelNotice(null)
    try {
      const response = await api.post<{ feedback_rows: number; name: string; mapped_category: string }>(
        `/anomalies/clusters/${selected.id}/label`,
        { category: labelCategory, name: labelName.trim() || undefined },
      )
      setLabelNotice(
        `Cluster ${selected.label} labelled ${response.data.mapped_category} · ${response.data.feedback_rows} feedback rows written.`,
      )
      setLabelName('')
      await queryClient.invalidateQueries({ queryKey: ['anomaly-clusters'] })
      await queryClient.invalidateQueries({ queryKey: ['feedback-summary'] })
    } catch (labelError) {
      setError(apiErrorMessage(labelError, 'Could not label this cluster.'))
    } finally {
      setLabelBusy(false)
    }
  }

  if (clustersQuery.isLoading) return <PageSkeleton />

  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Discovery</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Anomaly explorer</h1>
          <p className="mt-2 max-w-3xl text-sm text-muted">
            DBSCAN runs only on abstained and low-confidence logs. The scatter, clusters and labels below come from{' '}
            <code className="rounded bg-panel px-1 py-0.5 font-mono text-[11px] text-brand">GET /api/v1/anomalies/*</code>{' '}
            — nothing is projected or clustered in the browser.
          </p>
        </div>
        {!canWrite && (
          <Badge tone="neutral">
            <Lock className="size-3" /> Read-only account
          </Badge>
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

      {clustersQuery.isError && (
        <Card className="border-rose-500/30">
          <CardBody className="flex flex-wrap items-center gap-3 text-xs text-muted">
            <AlertTriangle className="size-4 text-rose-400" />
            <span className="flex-1">{apiErrorMessage(clustersQuery.error)}</span>
            <Button variant="secondary" size="sm" onClick={() => void clustersQuery.refetch()}>
              Retry
            </Button>
          </CardBody>
        </Card>
      )}

      <Card>
        <CardHeader
          title={
            <span className="inline-flex items-center gap-2">
              <SlidersHorizontal className="size-4 text-brand" /> Re-cluster controls
            </span>
          }
          subtitle="POST /anomalies/recluster · omit a value to use the eps from artifacts/calibration.json"
          action={
            canWrite ? (
              <Button
                size="sm"
                loading={busy}
                leftIcon={<RotateCcw className="size-3.5" />}
                onClick={() => void recluster()}
              >
                Re-cluster
              </Button>
            ) : undefined
          }
        />
        <CardBody className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="block">
            <span className="mb-1.5 block text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">eps</span>
            <input
              value={eps}
              onChange={(event) => setEps(event.target.value)}
              inputMode="decimal"
              placeholder="auto from calibration.json"
              disabled={!canWrite}
              className="focus-ring h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 font-mono text-xs text-fg disabled:opacity-60"
            />
          </label>
          <label className="block">
            <span className="mb-1.5 block text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">
              min_samples
            </span>
            <input
              value={minSamples}
              onChange={(event) => setMinSamples(event.target.value)}
              inputMode="numeric"
              placeholder="5"
              disabled={!canWrite}
              className="focus-ring h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 font-mono text-xs text-fg disabled:opacity-60"
            />
          </label>
          <div className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
            <p className="text-[10px] tracking-wide text-muted uppercase">Points in run</p>
            <p className="mt-0.5 text-lg font-bold text-fg">
              {scatterQuery.isLoading ? (
                <Skeleton className="h-6 w-16" />
              ) : run ? (
                points.length.toLocaleString()
              ) : (
                '—'
              )}
            </p>
          </div>
          <div className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
            <p className="text-[10px] tracking-wide text-muted uppercase">Current run</p>
            <p className="mt-0.5 text-sm font-semibold text-fg">
              {run ? `#${run.id} · ${run.n_clusters} clusters` : 'None'}
            </p>
          </div>
          {!canWrite && (
            <p className="text-[10px] leading-relaxed text-muted lg:col-span-4">
              Read-only account: re-clustering and cluster labelling need an analyst or admin.
            </p>
          )}
        </CardBody>
      </Card>

      {run === null ? (
        <Card>
          <CardBody>
            <EmptyState
              icon={<Radar className="size-5" />}
              title="No clustering run yet"
              description="Re-clustering builds the first run from the abstained and low-confidence logs currently stored. It needs at least max(10, min_samples × 2) such logs."
              action={
                canWrite ? (
                  <Button size="sm" loading={busy} onClick={() => void recluster()}>
                    Run DBSCAN now
                  </Button>
                ) : undefined
              }
            />
          </CardBody>
        </Card>
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
            {[
              { label: 'Clusters', value: run.n_clusters },
              { label: 'eps', value: run.eps.toFixed(4) },
              { label: 'min_samples', value: run.min_samples },
              { label: 'Noise ratio', value: `${(run.noise_ratio * 100).toFixed(1)}%` },
              { label: 'Silhouette', value: run.silhouette === null ? '—' : run.silhouette.toFixed(3) },
            ].map((stat) => (
              <Card key={stat.label} className="p-4">
                <p className="text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">{stat.label}</p>
                <p className="mt-2 text-xl font-extrabold text-fg">{stat.value}</p>
              </Card>
            ))}
          </div>

          <div className="grid gap-4 xl:grid-cols-[1.5fr_1fr]">
            <Card>
              <CardHeader
                title={
                  <span className="inline-flex items-center gap-2">
                    <Radar className="size-4 text-brand" /> Embedding scatter (PCA)
                  </span>
                }
                subtitle={
                  scatterQuery.isLoading
                    ? `Run #${run.id} · loading scatter…`
                    : `Run #${run.id} · ${points.length} points · ${formatDateTime(run.created_at)}`
                }
              />
              <CardBody>
                {scatterQuery.isError ? (
                  <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
                    <AlertTriangle className="size-4 text-rose-400" />
                    <span className="flex-1">{apiErrorMessage(scatterQuery.error)}</span>
                    <Button variant="secondary" size="sm" onClick={() => void scatterQuery.refetch()}>
                      Retry
                    </Button>
                  </div>
                ) : scatterQuery.isLoading ? (
                  <Skeleton className="h-[420px]" />
                ) : points.length === 0 ? (
                  <EmptyState
                    icon={<Radar className="size-5" />}
                    title="No scatter points"
                    description="This run has no member rows to project."
                  />
                ) : (
                  <>
                    <ResponsiveContainer width="100%" height={420}>
                      <ScatterChart margin={{ top: 10, right: 16, bottom: 10, left: 0 }}>
                        <CartesianGrid stroke="var(--sl-line)" strokeDasharray="3 3" />
                        <XAxis
                          type="number"
                          dataKey="x"
                          name="PC1"
                          tick={{ fontSize: 10, fill: 'var(--sl-muted)' }}
                          stroke="var(--sl-line)"
                          tickFormatter={(value: number) => value.toFixed(1)}
                        />
                        <YAxis
                          type="number"
                          dataKey="y"
                          name="PC2"
                          tick={{ fontSize: 10, fill: 'var(--sl-muted)' }}
                          stroke="var(--sl-line)"
                          tickFormatter={(value: number) => value.toFixed(1)}
                        />
                        <ZAxis range={[36, 36]} />
                        <Tooltip content={<ScatterTooltip />} />
                        <Scatter data={points} isAnimationActive={false} onClick={(entry: unknown) => {
                          const payload = (entry as { payload?: ScatterPoint }).payload
                          if (payload) setSelectedCluster(payload.cluster_id)
                        }}>
                          {points.map((point) => (
                            <Cell
                              key={`${point.log_id}`}
                              fill={point.is_noise ? '#64748b' : colorForCluster(point.cluster_id, clusters)}
                              fillOpacity={
                                selectedCluster === null
                                  ? point.is_noise
                                    ? 0.35
                                    : 0.78
                                  : point.cluster_id === selectedCluster
                                    ? 0.95
                                    : 0.12
                              }
                            />
                          ))}
                        </Scatter>
                      </ScatterChart>
                    </ResponsiveContainer>
                    <p className="mt-2 text-[10px] leading-relaxed text-muted">
                      The API projects with PCA only — <code className="font-mono">reduce_2d</code> supports UMAP
                      server-side, but no endpoint parameter exposes it, so there is no reducer toggle here. Grey points
                      are DBSCAN noise. Click a point or a cluster card to isolate it.
                    </p>
                  </>
                )}
              </CardBody>
            </Card>

            <Card>
              <CardHeader
                title={
                  <span className="inline-flex items-center gap-2">
                    <Fingerprint className="size-4 text-brand" /> Clusters
                  </span>
                }
                subtitle="Click a cluster to inspect its members"
              />
              <CardBody className="max-h-[520px] space-y-2 overflow-y-auto p-3">
                {clusters.map((cluster) => {
                  const active = cluster.id === selectedCluster
                  return (
                    <button
                      key={cluster.id}
                      type="button"
                      onClick={() => setSelectedCluster(active ? null : cluster.id)}
                      className={cn(
                        'focus-ring w-full rounded-xl border px-3 py-2.5 text-left transition-colors',
                        active ? 'border-brand/50 bg-brand/10' : 'border-line bg-panel-2/30 hover:border-brand/30',
                      )}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="flex items-center gap-2 text-xs font-semibold text-fg">
                          <span
                            className="size-2.5 rounded-full"
                            style={{
                              backgroundColor: cluster.is_noise ? '#64748b' : colorForCluster(cluster.id, clusters),
                            }}
                          />
                          {cluster.is_noise ? 'Noise' : cluster.name ?? `Cluster ${cluster.label}`}
                        </span>
                        <span className="font-mono text-[10px] text-muted">{cluster.size} logs</span>
                      </div>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                        {cluster.user_labeled && <Badge tone="success">Labelled</Badge>}
                        {cluster.mapped_category && (
                          <Badge tone={categoryTone(cluster.mapped_category)} className="normal-case">
                            {cluster.mapped_category}
                          </Badge>
                        )}
                        {cluster.top_terms.slice(0, 4).map((term) => (
                          <span key={term} className="rounded bg-panel px-1.5 py-0.5 font-mono text-[9px] text-muted">
                            {term}
                          </span>
                        ))}
                      </div>
                    </button>
                  )
                })}
              </CardBody>
            </Card>
          </div>

          {selected && (
            <div className="grid gap-4 xl:grid-cols-[1.4fr_1fr]">
              <Card>
                <CardHeader
                  title={`Members of ${selected.is_noise ? 'noise' : selected.name ?? `cluster ${selected.label}`}`}
                  subtitle={`${selectedPoints.length} points in this scatter${
                    selectedPoints.length > 25 ? ' · showing the first 25' : ''
                  }`}
                  action={
                    <Button variant="ghost" size="sm" onClick={() => setSelectedCluster(null)}>
                      Clear
                    </Button>
                  }
                />
                <CardBody className="p-0">
                  {selectedPoints.length === 0 ? (
                    <p className="p-5 text-xs text-muted">No member rows were returned for this cluster.</p>
                  ) : (
                    <ul className="max-h-80 divide-y divide-line/60 overflow-y-auto">
                      {selectedPoints.slice(0, 25).map((point) => (
                        <li key={point.log_id} className="px-5 py-2.5">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-mono text-[10px] text-brand">log #{point.log_id}</span>
                            <Badge tone={categoryTone(point.category)} className="normal-case">
                              {point.category}
                            </Badge>
                            <span className="font-mono text-[10px] text-muted">{point.confidence.toFixed(1)}%</span>
                          </div>
                          <p className="mt-1 line-clamp-2 font-mono text-[11px] break-words text-muted">{point.text}</p>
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
                      <Tag className="size-4 text-brand" /> Label this cluster
                    </span>
                  }
                  subtitle="POST /anomalies/clusters/{id}/label writes feedback rows"
                />
                <CardBody className="space-y-3">
                  <div className="flex flex-wrap gap-1.5">
                    {selected.top_terms.map((term) => (
                      <span key={term} className="rounded bg-panel-2 px-2 py-0.5 font-mono text-[10px] text-muted">
                        {term}
                      </span>
                    ))}
                  </div>
                  <label className="block">
                    <span className="mb-1.5 block text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">
                      Category
                    </span>
                    <div className="relative">
                      <select
                        value={labelCategory}
                        onChange={(event) => setLabelCategory(event.target.value)}
                        disabled={!canWrite}
                        className="focus-ring h-10 w-full appearance-none rounded-xl border border-line bg-panel-2/70 px-3 pr-9 text-xs font-medium text-fg disabled:opacity-60"
                      >
                        {CATEGORIES.map((category) => (
                          <option key={category} value={category}>
                            {titleCase(category)}
                          </option>
                        ))}
                      </select>
                      <ChevronDown className="pointer-events-none absolute top-1/2 right-3 size-3.5 -translate-y-1/2 text-muted" />
                    </div>
                  </label>
                  <label className="block">
                    <span className="mb-1.5 block text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">
                      Name (optional)
                    </span>
                    <input
                      value={labelName}
                      onChange={(event) => setLabelName(event.target.value)}
                      maxLength={120}
                      disabled={!canWrite}
                      placeholder={selected.name ?? 'Human-readable cluster name'}
                      className="focus-ring h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 text-xs text-fg disabled:opacity-60"
                    />
                  </label>
                  {canWrite ? (
                    <Button
                      size="sm"
                      loading={labelBusy}
                      disabled={labelBusy || selected.is_noise}
                      onClick={() => void labelCluster()}
                    >
                      Save label
                    </Button>
                  ) : (
                    <p className="text-[10px] text-muted">Read-only account: labelling needs an analyst or admin.</p>
                  )}
                  {selected.is_noise && canWrite && (
                    <p className="text-[10px] text-muted">The noise group is not a cluster, so it cannot be labelled.</p>
                  )}
                  {labelNotice && (
                    <p className="flex items-center gap-2 rounded-xl border border-emerald-500/25 bg-emerald-500/8 px-3 py-2 text-[11px] text-emerald-300">
                      <Sparkles className="size-3.5" /> {labelNotice}
                    </p>
                  )}
                  <p className="border-t border-line pt-2 text-[10px] leading-relaxed text-muted">
                    Cluster naming is manual: the API exposes no LLM naming route, so this page does not invent one.
                  </p>
                </CardBody>
              </Card>
            </div>
          )}
        </>
      )}
    </div>
  )
}
