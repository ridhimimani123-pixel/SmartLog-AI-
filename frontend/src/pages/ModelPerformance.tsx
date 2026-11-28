import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import {
  AlertTriangle,
  BarChart3,
  Gauge,
  Grid3x3,
  Layers,
  RefreshCw,
  Scale,
  Sparkles,
  Timer,
} from 'lucide-react'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { PageSkeleton } from '../components/ui/Skeleton'
import { api, apiErrorMessage } from '../lib/api'
import { cn } from '../lib/cn'
import { categoryTone, formatMetric, formatMs, formatPct, titleCase } from '../lib/domain'
import { formatDateTime } from '../lib/format'
import type { ModelMetrics, ReliabilityBin } from '../types/api'

const TOOLTIP_STYLE = {
  background: 'var(--sl-panel)',
  border: '1px solid var(--sl-line)',
  borderRadius: 12,
  fontSize: 11,
  color: 'var(--sl-fg)',
}

const SHORT: Record<string, string> = {
  api_failure: 'api',
  database_error: 'db',
  login_failure: 'login',
  payment_issue: 'pay',
  resource_usage: 'res',
  security_alert: 'sec',
  user_action: 'user',
  workflow_error: 'workflow',
  unknown_anomaly: 'unknown',
}

function shortLabel(category: string): string {
  return SHORT[category] ?? category
}

function StatCard({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <Card className="p-4">
      <p className="text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">{label}</p>
      <p className="mt-2 text-2xl font-extrabold tracking-tight text-fg">{value}</p>
      {note && <p className="mt-1 text-[10px] leading-relaxed text-muted">{note}</p>}
    </Card>
  )
}

function reliabilityData(bins: ReliabilityBin[]): { x: number; observed: number; predicted: number; count: number }[] {
  return bins.map((bin) => ({
    x: Number((((bin.lower + bin.upper) / 2) * 100).toFixed(2)),
    observed: Number((bin.accuracy * 100).toFixed(2)),
    predicted: Number((bin.confidence * 100).toFixed(2)),
    count: bin.count,
  }))
}

export default function ModelPerformance() {
  const [curveClass, setCurveClass] = useState<string>('')
  const [curveKind, setCurveKind] = useState<'roc' | 'pr'>('roc')

  const metricsQuery = useQuery({
    queryKey: ['model-metrics'],
    queryFn: async () => {
      const response = await api.get<ModelMetrics>('/models/metrics')
      return response.data
    },
    staleTime: 60_000,
  })

  const metrics = metricsQuery.data
  const test = metrics?.test

  const selectedClass = curveClass || test?.labels[0] || ''
  const rocPr = selectedClass && test ? test.roc_pr[selectedClass] : undefined

  const curveData = useMemo(() => {
    if (!rocPr) return []
    const points = curveKind === 'roc' ? rocPr.roc : rocPr.pr
    return points.map(([x, y]) => ({ x: Number((x * 100).toFixed(2)), y: Number((y * 100).toFixed(2)) }))
  }, [rocPr, curveKind])

  const histogramData = useMemo(() => {
    if (!test) return []
    const { edges, correct, incorrect } = test.confidence_histogram
    return correct.map((count, index) => ({
      bin: `${(edges[index] * 100).toFixed(0)}–${(edges[index + 1] * 100).toFixed(0)}`,
      correct: count,
      incorrect: incorrect[index] ?? 0,
    }))
  }, [test])

  const calibratedBins = metrics ? reliabilityData(metrics.test.reliability.calibrated) : []
  const confidenceBins = metrics ? reliabilityData(metrics.test.reliability.confidence) : []

  if (metricsQuery.isLoading) return <PageSkeleton />

  if (metricsQuery.isError || !metrics || !test) {
    return (
      <div className="animate-fade-up space-y-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Trust</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Model performance</h1>
        </div>
        <Card className="border-rose-500/30">
          <CardBody className="flex flex-wrap items-center gap-3 text-xs text-muted">
            <AlertTriangle className="size-4 shrink-0 text-rose-400" />
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-fg">Could not load metrics.json</p>
              <p className="mt-1 leading-relaxed">{apiErrorMessage(metricsQuery.error)}</p>
            </div>
            <Button variant="secondary" size="sm" onClick={() => void metricsQuery.refetch()}>
              Retry
            </Button>
          </CardBody>
        </Card>
      </div>
    )
  }

  const matrixMax = Math.max(...test.confusion_matrix.flat())
  const gates = Object.entries(metrics.gates)
  const stageEntries = Object.entries(test.stage_usage)
  const stageTotal = stageEntries.reduce((sum, [, count]) => sum + count, 0)

  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Trust</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Model performance</h1>
          <p className="mt-2 max-w-3xl text-sm text-muted">
            Every figure on this page is rendered verbatim from{' '}
            <code className="rounded bg-panel px-1 py-0.5 font-mono text-[11px] text-brand">artifacts/metrics.json</code>{' '}
            via <code className="rounded bg-panel px-1 py-0.5 font-mono text-[11px] text-brand">GET /api/v1/models/metrics</code>
            . Nothing is recomputed in the browser.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone="brand" dot>
            {metrics.model.classifier} · {metrics.model.calibration_method}
          </Badge>
          <Badge tone="neutral">{metrics.model.embedding_model}</Badge>
          <Button
            variant="secondary"
            size="sm"
            loading={metricsQuery.isFetching}
            leftIcon={<RefreshCw className="size-3.5" />}
            onClick={() => void metricsQuery.refetch()}
          >
            Reload
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[10px] text-muted">
        <span>generated {formatDateTime(metrics.generated_at)}</span>
        <span>test n = {test.n.toLocaleString()}</span>
        <span>train pool {metrics.model.n_pool.toLocaleString()}</span>
        <span>unseen {metrics.unseen.n.toLocaleString()}</span>
        <span>runtime {metrics.runtime_seconds}s</span>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="Accuracy" value={formatPct(test.accuracy, 2)} note="all test rows" />
        <StatCard label="Macro F1" value={formatMetric(test.macro_f1, 4)} note="8 trainable classes" />
        <StatCard label="Top-3 accuracy" value={formatPct(test.top3_accuracy, 2)} note={`hybrid ${formatPct(test.top3_hybrid_accuracy, 2)}`} />
        <StatCard label="Coverage" value={formatPct(test.coverage, 2)} note={`abstain ${formatPct(test.abstain_rate, 2)}`} />
        <StatCard label="ECE · calibrated" value={formatMetric(test.ece.calibrated, 4)} note={test.ece.calibrated_scope} />
        <StatCard
          label="ECE · blended confidence"
          value={formatMetric(test.ece.confidence, 4)}
          note={`${test.ece.confidence_scope ?? 'answered rows'} · n=${test.ece.confidence_rows ?? '—'}`}
        />
        <StatCard label="Brier · confidence" value={formatMetric(test.brier.confidence, 4)} note={`calibrated ${formatMetric(test.brier.calibrated, 4)}`} />
        <StatCard label="p95 latency" value={formatMs(test.latency_ms.p95)} note={`p50 ${formatMs(test.latency_ms.p50)} · mean ${formatMs(test.latency_ms.mean)}`} />
      </div>

      <div className="grid gap-4 xl:grid-cols-[1.2fr_1fr]">
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Grid3x3 className="size-4 text-brand" /> Confusion matrix
              </span>
            }
            subtitle="Rows = ground truth, columns = predicted · test split"
          />
          <CardBody className="overflow-x-auto p-4">
            <table className="w-full min-w-[640px] border-separate border-spacing-0.5 text-[10px]">
              <thead>
                <tr>
                  <th className="px-1 py-1 text-left text-muted">actual ↓ / predicted →</th>
                  {test.labels.map((label) => (
                    <th key={label} className="px-1 py-1 font-mono text-muted" title={titleCase(label)}>
                      {shortLabel(label)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {test.confusion_matrix.map((row, rowIndex) => (
                  <tr key={test.labels[rowIndex]}>
                    <th
                      className="max-w-[110px] truncate pr-2 text-right font-mono text-muted"
                      title={titleCase(test.labels[rowIndex])}
                    >
                      {shortLabel(test.labels[rowIndex])}
                    </th>
                    {row.map((count, columnIndex) => {
                      const ratio = matrixMax ? count / matrixMax : 0
                      const diagonal = rowIndex === columnIndex
                      return (
                        <td
                          key={`${rowIndex}-${columnIndex}`}
                          className={cn(
                            'rounded px-1 py-2 text-center font-mono',
                            diagonal ? 'text-emerald-100' : 'text-fg',
                          )}
                          style={{
                            backgroundColor: diagonal
                              ? `rgba(52, 211, 153, ${0.1 + ratio * 0.65})`
                              : `rgba(34, 211, 238, ${0.04 + ratio * 0.55})`,
                          }}
                          title={`${titleCase(test.labels[rowIndex])} → ${titleCase(test.labels[columnIndex])}: ${count}`}
                        >
                          {count === 0 ? '·' : count}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-3 text-[10px] leading-relaxed text-muted">
              Labels are two-character abbreviations; hover a cell for the full category pair. Intensity is relative to{' '}
              {matrixMax.toLocaleString()}, the largest cell.
            </p>
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Scale className="size-4 text-brand" /> Evaluation gates
              </span>
            }
            subtitle="Recorded pass/fail from the training run"
          />
          <CardBody className="space-y-2">
            {gates.map(([name, gate]) => (
              <div
                key={name}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-panel-2/40 px-3 py-2"
              >
                <div className="min-w-0">
                  <p className="text-[11px] font-semibold text-fg">{titleCase(name)}</p>
                  <p className="font-mono text-[10px] text-muted">
                    target {typeof gate.target === 'string' ? gate.target : JSON.stringify(gate.target)}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-[10px] text-muted">
                    {typeof gate.value === 'object' ? JSON.stringify(gate.value) : gate.value}
                  </span>
                  <Badge tone={gate.passed ? 'success' : 'danger'}>{gate.passed ? 'pass' : 'fail'}</Badge>
                </div>
              </div>
            ))}
            {metrics.gates.unseen_abstain?.note && (
              <p className="rounded-xl border border-amber-500/20 bg-amber-500/8 px-3 py-2 text-[10px] leading-relaxed text-amber-300">
                {metrics.gates.unseen_abstain.note}
              </p>
            )}
          </CardBody>
        </Card>
      </div>

      <Card>
        <CardHeader
          title={
            <span className="inline-flex items-center gap-2">
              <Layers className="size-4 text-brand" /> Per-class metrics
            </span>
          }
          subtitle="Precision, recall, F1, support and calibration error per category"
        />
        <CardBody className="overflow-x-auto p-0">
          <table className="w-full min-w-[720px] text-left text-xs">
            <thead>
              <tr className="border-b border-line text-[10px] tracking-wide text-muted uppercase">
                <th className="px-4 py-3 font-semibold">Category</th>
                <th className="px-4 py-3 font-semibold">Precision</th>
                <th className="px-4 py-3 font-semibold">Recall</th>
                <th className="px-4 py-3 font-semibold">F1</th>
                <th className="px-4 py-3 font-semibold">Support</th>
                <th className="px-4 py-3 font-semibold">ECE</th>
              </tr>
            </thead>
            <tbody>
              {test.per_class.map((row) => (
                <tr key={row.category} className="border-b border-line/60 last:border-0">
                  <td className="px-4 py-2.5">
                    <Badge tone={categoryTone(row.category)} className="normal-case">
                      {row.category}
                    </Badge>
                  </td>
                  <td className="px-4 py-2.5 font-mono text-[11px] text-fg">{formatMetric(row.precision, 4)}</td>
                  <td className="px-4 py-2.5 font-mono text-[11px] text-fg">{formatMetric(row.recall, 4)}</td>
                  <td className="px-4 py-2.5 font-mono text-[11px] text-fg">{formatMetric(row.f1, 4)}</td>
                  <td className="px-4 py-2.5 font-mono text-[11px] text-muted">{row.support}</td>
                  <td className="px-4 py-2.5 font-mono text-[11px] text-muted">
                    {test.ece_per_class[row.category] === undefined ? '—' : formatMetric(test.ece_per_class[row.category], 4)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardBody>
      </Card>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Gauge className="size-4 text-brand" /> Reliability diagram
              </span>
            }
            subtitle="Both curves from metrics.json · diagonal is perfect calibration"
          />
          <CardBody>
            <ResponsiveContainer width="100%" height={320}>
              <LineChart data={calibratedBins} margin={{ top: 8, right: 16, bottom: 4, left: 0 }}>
                <CartesianGrid stroke="var(--sl-line)" strokeDasharray="3 3" />
                <XAxis
                  dataKey="x"
                  type="number"
                  domain={[0, 100]}
                  tick={{ fontSize: 10, fill: 'var(--sl-muted)' }}
                  stroke="var(--sl-line)"
                  label={{ value: 'predicted %', position: 'insideBottom', offset: -2, fontSize: 10, fill: 'var(--sl-muted)' }}
                />
                <YAxis
                  domain={[0, 100]}
                  tick={{ fontSize: 10, fill: 'var(--sl-muted)' }}
                  stroke="var(--sl-line)"
                  label={{ value: 'observed %', angle: -90, position: 'insideLeft', fontSize: 10, fill: 'var(--sl-muted)' }}
                />
                <Tooltip contentStyle={TOOLTIP_STYLE} />
                <Legend wrapperStyle={{ fontSize: 10 }} />
                <Line type="linear" dataKey="x" name="perfect" stroke="#64748b" strokeDasharray="4 4" dot={false} isAnimationActive={false} />
                <Line
                  type="monotone"
                  data={calibratedBins}
                  dataKey="observed"
                  name="calibrated accuracy"
                  stroke="#22d3ee"
                  dot={{ r: 2 }}
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  data={confidenceBins}
                  dataKey="observed"
                  name="blended confidence accuracy"
                  stroke="#a78bfa"
                  dot={{ r: 2 }}
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  data={calibratedBins}
                  dataKey="predicted"
                  name="mean predicted (calibrated)"
                  stroke="#6366f1"
                  strokeDasharray="2 2"
                  dot={false}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
            <p className="mt-2 text-[10px] text-muted">
              Reliability sums: calibrated {(metrics.reliability_sums.calibrated * 100).toFixed(0)}% · confidence{' '}
              {(metrics.reliability_sums.confidence * 100).toFixed(0)}%.
            </p>
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Sparkles className="size-4 text-brand" /> ROC / PR
              </span>
            }
            subtitle={`${titleCase(selectedClass)} · AUC ${formatMetric(rocPr?.auc ?? 0, 4)} · AP ${formatMetric(rocPr?.average_precision ?? 0, 4)}`}
            action={
              <div className="flex items-center gap-2">
                <select
                  value={selectedClass}
                  onChange={(event) => setCurveClass(event.target.value)}
                  className="focus-ring h-8 rounded-lg border border-line bg-panel-2/70 px-2 text-[11px] text-fg"
                >
                  {test.labels.map((label) => (
                    <option key={label} value={label}>
                      {label}
                    </option>
                  ))}
                </select>
                <div className="flex overflow-hidden rounded-lg border border-line">
                  {(['roc', 'pr'] as const).map((kind) => (
                    <button
                      key={kind}
                      type="button"
                      onClick={() => setCurveKind(kind)}
                      className={cn(
                        'focus-ring px-2 py-1 text-[10px] font-semibold uppercase',
                        curveKind === kind ? 'bg-brand/15 text-brand' : 'text-muted hover:text-fg',
                      )}
                    >
                      {kind}
                    </button>
                  ))}
                </div>
              </div>
            }
          />
          <CardBody>
            <ResponsiveContainer width="100%" height={300}>
              <LineChart data={curveData} margin={{ top: 8, right: 16, bottom: 4, left: 0 }}>
                <CartesianGrid stroke="var(--sl-line)" strokeDasharray="3 3" />
                <XAxis
                  dataKey="x"
                  type="number"
                  domain={[0, 100]}
                  tick={{ fontSize: 10, fill: 'var(--sl-muted)' }}
                  stroke="var(--sl-line)"
                  label={{
                    value: curveKind === 'roc' ? 'false positive %' : 'recall %',
                    position: 'insideBottom',
                    offset: -2,
                    fontSize: 10,
                    fill: 'var(--sl-muted)',
                  }}
                />
                <YAxis
                  domain={[0, 100]}
                  tick={{ fontSize: 10, fill: 'var(--sl-muted)' }}
                  stroke="var(--sl-line)"
                  label={{
                    value: curveKind === 'roc' ? 'true positive %' : 'precision %',
                    angle: -90,
                    position: 'insideLeft',
                    fontSize: 10,
                    fill: 'var(--sl-muted)',
                  }}
                />
                <Tooltip contentStyle={TOOLTIP_STYLE} />
                <Line
                  type="monotone"
                  dataKey="y"
                  name={curveKind === 'roc' ? 'TPR' : 'precision'}
                  stroke="#22d3ee"
                  dot={false}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
            <p className="mt-2 text-[10px] text-muted">
              One-vs-rest curves are stored per class; the dropdown switches class, the toggle switches ROC/PR.
            </p>
          </CardBody>
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-[1.4fr_1fr]">
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <BarChart3 className="size-4 text-brand" /> Confidence histogram
              </span>
            }
            subtitle="Correct vs incorrect test predictions per confidence bin"
          />
          <CardBody>
            <ResponsiveContainer width="100%" height={300}>
              <BarChart data={histogramData} margin={{ top: 8, right: 16, bottom: 4, left: 0 }}>
                <CartesianGrid stroke="var(--sl-line)" strokeDasharray="3 3" />
                <XAxis dataKey="bin" tick={{ fontSize: 9, fill: 'var(--sl-muted)' }} stroke="var(--sl-line)" interval={1} />
                <YAxis tick={{ fontSize: 10, fill: 'var(--sl-muted)' }} stroke="var(--sl-line)" />
                <Tooltip contentStyle={TOOLTIP_STYLE} />
                <Legend wrapperStyle={{ fontSize: 10 }} />
                <Bar dataKey="correct" name="correct" fill="#34d399" isAnimationActive={false} />
                <Bar dataKey="incorrect" name="incorrect" fill="#fb7185" isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Timer className="size-4 text-brand" /> Latency
              </span>
            }
            subtitle="Milliseconds, pipeline-level"
          />
          <CardBody className="space-y-3">
            <div className="grid grid-cols-3 gap-2">
              {(['mean', 'p50', 'p95'] as const).map((key) => (
                <div key={key} className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
                  <p className="text-[10px] tracking-wide text-muted uppercase">test {key}</p>
                  <p className="mt-0.5 text-sm font-bold text-fg">{formatMs(test.latency_ms[key])}</p>
                </div>
              ))}
            </div>
            <div className="grid grid-cols-3 gap-2">
              {(['mean', 'p50', 'p95'] as const).map((key) => (
                <div key={key} className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
                  <p className="text-[10px] tracking-wide text-muted uppercase">unseen {key}</p>
                  <p className="mt-0.5 text-sm font-bold text-fg">{formatMs(metrics.unseen.latency_ms[key])}</p>
                </div>
              ))}
            </div>
            <p className="border-t border-line pt-2 text-[10px] leading-relaxed text-muted">
              metrics.json stores pipeline-level latency only; there is no per-stage latency block, so none is shown.
            </p>
          </CardBody>
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Scale className="size-4 text-brand" /> Baselines
              </span>
            }
            subtitle={`${metrics.baselines.length} rows recorded in metrics.json · same test split`}
          />
          <CardBody className="overflow-x-auto p-0">
            <table className="w-full min-w-[520px] text-left text-xs">
              <thead>
                <tr className="border-b border-line text-[10px] tracking-wide text-muted uppercase">
                  <th className="px-4 py-3 font-semibold">System</th>
                  <th className="px-4 py-3 font-semibold">Accuracy</th>
                  <th className="px-4 py-3 font-semibold">Macro F1</th>
                  <th className="px-4 py-3 font-semibold">Coverage</th>
                  <th className="px-4 py-3 font-semibold">n</th>
                </tr>
              </thead>
              <tbody>
                {metrics.baselines.map((baseline) => (
                  <tr key={baseline.name} className="border-b border-line/60 last:border-0">
                    <td className="px-4 py-2.5 text-[11px] font-medium text-fg">{baseline.name}</td>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-fg">{formatPct(baseline.accuracy, 2)}</td>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-fg">{formatMetric(baseline.macro_f1, 4)}</td>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-muted">{formatPct(baseline.coverage, 1)}</td>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-muted">{baseline.n}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="px-4 py-3 text-[10px] leading-relaxed text-muted">
              The recorded hybrid row already includes the rules, ML, OOD gate and LLM stage; metrics.json has no separate
              fourth row, so this table shows the three rows it actually contains.
            </p>
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Layers className="size-4 text-brand" /> Stage usage &amp; unseen families
              </span>
            }
            subtitle="test.stage_usage and unseen.per_family"
          />
          <CardBody className="space-y-4">
            <div>
              <p className="mb-2 text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">Stage usage</p>
              <div className="space-y-1.5">
                {stageEntries.map(([stage, count]) => (
                  <div key={stage} className="flex items-center gap-2">
                    <span className="w-20 text-[11px] text-muted">{titleCase(stage)}</span>
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-panel-2">
                      <div
                        className="h-full rounded-full bg-brand/70"
                        style={{ width: `${Math.max(2, (count / Math.max(1, stageTotal)) * 100)}%` }}
                      />
                    </div>
                    <span className="w-10 text-right font-mono text-[10px] text-fg">{count}</span>
                  </div>
                ))}
              </div>
            </div>
            <div>
              <p className="mb-2 text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">
                Unseen abstain rate · {formatPct(metrics.unseen.abstain_rate, 2)} overall
              </p>
              <div className="space-y-1.5">
                {Object.entries(metrics.unseen.per_family).map(([family, stat]) => (
                  <div key={family} className="flex items-center justify-between gap-2 rounded-lg border border-line px-2.5 py-1.5">
                    <span className="text-[11px] text-muted">{titleCase(family)}</span>
                    <span className="font-mono text-[10px] text-fg">
                      {stat.abstained}/{stat.n} · {(stat.abstain_rate * 100).toFixed(1)}%
                    </span>
                  </div>
                ))}
              </div>
            </div>
            <p className="border-t border-line pt-2 text-[10px] leading-relaxed text-muted">
              LLM stage: {metrics.llm_stage.provider} · {metrics.llm_stage.labels_produced} labels produced. {metrics.llm_stage.note}
            </p>
          </CardBody>
        </Card>
      </div>

      <Card>
        <CardBody className="grid gap-3 text-[10px] leading-relaxed text-muted sm:grid-cols-2">
          <p>
            <span className="font-semibold text-fg">Abstain rule</span> · {metrics.revision.abstain_rule} · confidence
            metrics scope: {metrics.revision.confidence_metrics_scope}
          </p>
          <p>
            <span className="font-semibold text-fg">DBSCAN eps</span> · {formatMetric(Number(metrics.revision.dbscan_eps), 6)} ·{' '}
            {metrics.revision.dbscan_eps_method}
          </p>
          <p>
            <span className="font-semibold text-fg">OOD calibration</span> · {metrics.revision.ood_calibration}
          </p>
          <p>
            <span className="font-semibold text-fg">Novelty sensitivity</span> · evaluation-only levels are stored under
            novelty_sensitivity; the serving pipeline keeps {metrics.novelty_sensitivity.default_id} (p threshold{' '}
            {metrics.novelty_sensitivity.p_threshold}).
          </p>
        </CardBody>
      </Card>
    </div>
  )
}
