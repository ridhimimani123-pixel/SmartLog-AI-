import { useMemo, useState } from 'react'
import {
  AlertTriangle,
  ArrowUpDown,
  BrainCircuit,
  ChevronDown,
  Clock3,
  Cpu,
  Layers,
  Loader2,
  Play,
  RotateCcw,
  ScanText,
  ShieldAlert,
  Sparkles,
  Terminal,
} from 'lucide-react'
import { api, apiErrorMessage } from '../lib/api'
import { cn } from '../lib/cn'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { Skeleton } from '../components/ui/Skeleton'
import { useAuthStore } from '../store/auth'
import type { ClassifyResponse, ClassifyResult, LogLevel, StageTrace } from '../types/api'

type Tone = 'neutral' | 'brand' | 'success' | 'warning' | 'danger' | 'violet'

interface ClassifiedRow {
  line: string
  result: ClassifyResult
}

type SortKey = 'index' | 'category' | 'severity' | 'stage' | 'confidence' | 'band'

interface SampleLog {
  id: string
  label: string
  hint: string
  level: LogLevel
  system: string
  text: string
}

const LEVELS: LogLevel[] = ['INFO', 'WARN', 'ERROR', 'CRITICAL']

const SAMPLE_LOGS: SampleLog[] = [
  {
    id: 'deadlock',
    label: 'Database deadlock',
    hint: 'database_error · high confidence',
    level: 'ERROR',
    system: 'orders',
    text: '2026-11-26 10:02:11 ERROR [order-db] deadlock detected while waiting for lock on table orders; transaction 8842 rolled back after 40s',
  },
  {
    id: 'gateway',
    label: 'Payment gateway 502',
    hint: 'api_failure · regex rule',
    level: 'ERROR',
    system: 'payments',
    text: '2026-11-26 10:04:32 ERROR [payments-api] payment gateway returned 502 Bad Gateway for charge ch_9f2 after 3 retries; capture pending',
  },
  {
    id: 'bruteforce',
    label: 'Brute-force login',
    hint: 'login_failure · low band, needs review',
    level: 'WARN',
    system: 'identity',
    text: '2026-11-26 10:05:00 WARN [auth-proxy] 37 failed login attempts from 203.0.113.9 within 60 seconds for user admin',
  },
  {
    id: 'memory',
    label: 'Memory pressure / OOM',
    hint: 'resource_usage · high confidence',
    level: 'CRITICAL',
    system: 'platform',
    text: '2026-11-26 10:06:10 CRITICAL [k8s-node-7] OOMKilled container smartlog-worker after memory pressure exceeded cgroup limit on node',
  },
  {
    id: 'workflow',
    label: 'Workflow failure',
    hint: 'workflow_error · high confidence',
    level: 'ERROR',
    system: 'workflow',
    text: '2026-11-26 10:07:20 ERROR [leave-workflow] workflow transition rejected: prerequisite approval step is missing for request 5512',
  },
  {
    id: 'user',
    label: 'Routine user action',
    hint: 'user_action · no remediation',
    level: 'INFO',
    system: 'analytics',
    text: '2026-11-26 10:08:05 INFO [report-web] user ada exported the monthly pipeline report with 240 rows',
  },
  {
    id: 'ambiguous',
    label: 'Ambiguous payroll error',
    hint: 'workflow_error · low band, needs review',
    level: 'ERROR',
    system: 'workflow',
    text: '2026-11-26 10:09:00 ERROR [records-api] request to payroll service failed with unexpected response while processing employee record',
  },
  {
    id: 'unseen',
    label: 'Unseen pattern (abstains)',
    hint: 'unknown_anomaly · OOD abstain',
    level: 'ERROR',
    system: 'platform',
    text: '2026-11-26 10:10:00 ERROR [edge-node] chromium rendering pipeline stalled while compositing telemetry glyphs',
  },
  {
    id: 'security',
    label: 'Security alert',
    hint: 'security_alert · high confidence',
    level: 'CRITICAL',
    system: 'edge',
    text: '2026-11-26 10:11:00 CRITICAL [edge-gateway] blocked SQL injection attempt from 198.51.100.7 against /api/login',
  },
  {
    id: 'payment',
    label: 'Payment decline',
    hint: 'payment_issue · medium confidence',
    level: 'ERROR',
    system: 'payments',
    text: '2026-11-26 10:12:00 ERROR [payments-api] card declined by acquirer for subscription renewal; payment authorization failed',
  },
]

const STAGE_LABELS: Record<string, string> = {
  rule: 'Regex rule',
  model: 'SBERT + LR',
  llm: 'LLM fallback',
  dbscan: 'DBSCAN',
  abstain: 'Abstain gate',
}

const STATUS_TONE: Record<string, Tone> = {
  ok: 'brand',
  matched: 'success',
  used: 'success',
  miss: 'neutral',
  skipped: 'neutral',
  overruled: 'warning',
  abstained: 'warning',
  unavailable: 'neutral',
  rejected: 'warning',
  error: 'danger',
}

const TONE_DOT: Record<Tone, string> = {
  neutral: 'bg-muted',
  brand: 'bg-brand',
  success: 'bg-emerald-400',
  warning: 'bg-amber-400',
  danger: 'bg-rose-400',
  violet: 'bg-violet',
}

function parseLines(value: string): string[] {
  return value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
}

function labelStage(value: string): string {
  return STAGE_LABELS[value] ?? value
}

function bandTone(band: string): Tone {
  if (band === 'high') return 'success'
  if (band === 'medium') return 'warning'
  return 'danger'
}

function severityTone(severity: string): Tone {
  if (severity === 'Critical') return 'danger'
  if (severity === 'High') return 'warning'
  if (severity === 'Medium') return 'brand'
  return 'neutral'
}

function categoryTone(category: string): Tone {
  if (category === 'unknown_anomaly') return 'violet'
  if (category === 'security_alert' || category === 'api_failure') return 'danger'
  if (category === 'user_action') return 'success'
  if (category === 'workflow_error' || category === 'login_failure') return 'brand'
  if (category === 'database_error' || category === 'payment_issue' || category === 'resource_usage') {
    return 'warning'
  }
  return 'neutral'
}

function formatDelta(delta: number): string {
  return `${delta > 0 ? '+' : ''}${delta.toFixed(4)}`
}

/**
 * The margin between the model's top-1 and top-2 calibrated probabilities.
 * `result.margin` is scored for the class the decision table settled on, which is
 * 0.000 whenever a rule overrides the model; the SBERT margin always comes from
 * the model's own top-3 so it stays truthful in both cases.
 */
function sbertMargin(result: ClassifyResult): string {
  const [first, second] = result.top3
  if (!first || !second) return '—'
  return Math.max(0, first.probability - second.probability).toFixed(3)
}

function sortValue(row: ClassifiedRow, index: number, key: SortKey): string | number {
  if (key === 'index') return index
  if (key === 'confidence') return row.result.confidence
  if (key === 'stage') return labelStage(row.result.stage_used)
  if (key === 'severity') return row.result.severity
  if (key === 'band') return row.result.band
  return row.result.category
}

function SelectField({
  label,
  value,
  options,
  onChange,
  className,
}: {
  label: string
  value: string
  options: { value: string; label: string }[]
  onChange: (value: string) => void
  className?: string
}) {
  return (
    <label className={cn('block', className)}>
      <span className="mb-1.5 block text-[11px] font-semibold tracking-[0.12em] text-muted uppercase">
        {label}
      </span>
      <div className="relative">
        <select
          value={value}
          onChange={(event) => onChange(event.target.value)}
          className="focus-ring h-10 w-full appearance-none rounded-xl border border-line bg-panel-2/70 px-3 pr-9 text-xs font-medium text-fg transition-colors hover:border-brand/40"
        >
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <ChevronDown className="pointer-events-none absolute top-1/2 right-3 size-3.5 -translate-y-1/2 text-muted" />
      </div>
    </label>
  )
}

function ConfidenceBar({ confidence, band }: { confidence: number; band: string }) {
  const width = Math.max(1.5, Math.min(100, confidence))
  const color =
    band === 'high'
      ? 'from-emerald-400 to-emerald-300'
      : band === 'medium'
        ? 'from-amber-400 to-amber-300'
        : 'from-rose-400 to-rose-300'
  return (
    <div>
      <div className="mb-2 flex items-end justify-between gap-3">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.12em] text-muted uppercase">Calibrated confidence</p>
          <p className="mt-0.5 text-3xl font-extrabold tracking-tight text-fg">{confidence.toFixed(1)}%</p>
        </div>
        <Badge tone={bandTone(band)}>{band}</Badge>
      </div>
      <div className="h-2.5 w-full overflow-hidden rounded-full bg-panel-2">
        <div
          className={cn('h-full rounded-full bg-gradient-to-r transition-[width] duration-500', color)}
          style={{ width: `${width}%` }}
        />
      </div>
      <div className="mt-2 flex justify-between text-[10px] text-muted">
        <span>Low</span>
        <span>Medium</span>
        <span>High</span>
      </div>
    </div>
  )
}

function Top3Bars({ result }: { result: ClassifyResult }) {
  return (
    <div>
      <p className="mb-2 text-[11px] font-semibold tracking-[0.12em] text-muted uppercase">Top-3 probabilities</p>
      <div className="space-y-2">
        {result.top3.map((item, index) => (
          <div key={item.category}>
            <div className="mb-1 flex items-center justify-between gap-3 text-[11px]">
              <span className={cn('truncate font-medium', index === 0 ? 'text-fg' : 'text-muted')}>
                {index + 1}. {item.category}
              </span>
              <span className="shrink-0 font-mono text-muted">{(item.probability * 100).toFixed(1)}%</span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-panel-2">
              <div
                className={cn(
                  'h-full rounded-full',
                  index === 0 ? 'bg-gradient-to-r from-brand to-accent' : 'bg-muted/35',
                )}
                style={{ width: `${Math.max(1, item.probability * 100)}%` }}
              />
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

function TokenChips({ result }: { result: ClassifyResult }) {
  const support = useMemo(
    () => new Map((result.explanation?.supporting ?? []).map((item) => [item.position, item.delta])),
    [result.explanation],
  )
  const oppose = useMemo(
    () => new Map((result.explanation?.opposing ?? []).map((item) => [item.position, item.delta])),
    [result.explanation],
  )

  return (
    <div>
      <div className="mb-2 flex items-center justify-between gap-3">
        <p className="text-[11px] font-semibold tracking-[0.12em] text-muted uppercase">Tokens</p>
        <div className="flex items-center gap-3 text-[10px] text-muted">
          <span className="inline-flex items-center gap-1">
            <span className="size-2 rounded-sm bg-emerald-400/70" /> supports
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="size-2 rounded-sm bg-rose-400/70" /> opposes
          </span>
        </div>
      </div>
      <div className="flex flex-wrap gap-1.5">
        {result.tokens.map((token, position) => {
          const delta = support.get(position) ?? oppose.get(position)
          const tone =
            delta === undefined
              ? 'border-line bg-panel-2/50 text-muted'
              : delta > 0
                ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-400'
                : 'border-rose-500/30 bg-rose-500/10 text-rose-400'
          return (
            <span
              key={`${token}-${position}`}
              title={delta === undefined ? token : `${token}: ${formatDelta(delta)} probability`}
              className={cn('rounded-md border px-1.5 py-0.5 font-mono text-[11px]', tone)}
            >
              {token}
            </span>
          )
        })}
      </div>
      {!result.explanation && (
        <p className="mt-3 text-xs text-muted">No token attribution was returned for this label.</p>
      )}
    </div>
  )
}

function ContributionList({
  title,
  items,
  maxAbs,
}: {
  title: string
  items: { token: string; position: number; delta: number }[]
  maxAbs: number
}) {
  return (
    <div>
      <p className="mb-2 text-[11px] font-semibold tracking-[0.12em] text-muted uppercase">{title}</p>
      {items.length === 0 ? (
        <p className="text-xs text-muted">No tokens in this group.</p>
      ) : (
        <div className="space-y-1.5">
          {items.map((item) => {
            const width = Math.max(2, (Math.abs(item.delta) / maxAbs) * 100)
            return (
              <div key={`${item.token}-${item.position}`} className="grid grid-cols-[minmax(0,1fr)_72px] items-center gap-2">
                <div className="flex items-center gap-2">
                  <span className="w-24 shrink-0 truncate font-mono text-[11px] text-fg">{item.token}</span>
                  <div className="h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-panel-2">
                    <div
                      className={cn('h-full rounded-full', item.delta > 0 ? 'bg-emerald-400/80' : 'bg-rose-400/80')}
                      style={{ width: `${width}%` }}
                    />
                  </div>
                </div>
                <span className="text-right font-mono text-[11px] text-muted">{formatDelta(item.delta)}</span>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}

function StageTrail({ stages, stageUsed }: { stages: StageTrace[]; stageUsed: string }) {
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-2 rounded-xl border border-brand/20 bg-brand/5 px-3 py-2 text-xs">
        <Cpu className="size-3.5 text-brand" />
        <span className="text-muted">Final stage</span>
        <span className="font-semibold text-brand">{labelStage(stageUsed)}</span>
        <span className="font-mono text-[10px] text-muted">({stageUsed})</span>
      </div>
      <ol className="space-y-0">
        {stages.map((stage, index) => {
          const tone = STATUS_TONE[stage.status] ?? 'neutral'
          const isLast = index === stages.length - 1
          return (
            <li key={`${stage.stage}-${index}`} className="relative flex gap-3 pb-4 last:pb-0">
              {!isLast && <span className="absolute top-4 left-[7px] h-full w-px bg-line" aria-hidden />}
              <span className={cn('relative mt-1 size-3.5 shrink-0 rounded-full border-2 border-panel', TONE_DOT[tone])} />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-semibold text-fg">{stage.name}</span>
                  <Badge tone={tone}>{stage.status}</Badge>
                  <span className="ml-auto inline-flex items-center gap-1 font-mono text-[10px] text-muted">
                    <Clock3 className="size-3" />
                    {Math.round(stage.latency_ms)} ms
                  </span>
                </div>
                <p className="mt-1 text-[11px] leading-relaxed text-muted">{stage.detail}</p>
                <p className="mt-0.5 font-mono text-[10px] text-muted/60">{stage.stage}</p>
              </div>
            </li>
          )
        })}
      </ol>
    </div>
  )
}

function ResultDetail({ row, index, total, onBack }: { row: ClassifiedRow; index: number; total: number; onBack?: () => void }) {
  const { result } = row
  const explanation = result.explanation
  const contributions = [...(explanation?.supporting ?? []), ...(explanation?.opposing ?? [])]
  const maxAbs = Math.max(0.0001, ...contributions.map((item) => Math.abs(item.delta)))
  const llmStage = result.trail.find((stage) => stage.stage === 'stage4')
  const llmUsed = result.stage_used === 'llm' || result.llm_suggested

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.16em] text-muted uppercase">
            {total > 1 ? `Result ${index + 1} of ${total}` : 'Full result'}
          </p>
          <p className="mt-1 line-clamp-2 font-mono text-xs text-muted">{row.line}</p>
        </div>
        {onBack && (
          <Button variant="ghost" size="sm" onClick={onBack}>
            Back to batch
          </Button>
        )}
      </div>

      <div className="grid gap-4 xl:grid-cols-[1.35fr_1fr]">
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <ShieldAlert className="size-4 text-brand" />
                Verdict
              </span>
            }
            subtitle="Final label, blended confidence and top-3 model probabilities"
            action={
              <span className="inline-flex items-center gap-1 font-mono text-[10px] text-muted">
                <Clock3 className="size-3" />
                {Math.round(result.latency_ms)} ms
              </span>
            }
          />
          <CardBody className="space-y-5">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={categoryTone(result.category)} className="text-xs normal-case">
                {result.category}
              </Badge>
              <Badge tone={result.abstained ? 'neutral' : severityTone(result.severity)}>
                Severity: {result.abstained ? 'Not assessed' : result.severity}
              </Badge>
              <Badge tone={bandTone(result.band)}>Confidence: {result.band}</Badge>
              <Badge tone={result.stage_used === 'abstain' ? 'violet' : 'brand'}>
                {labelStage(result.stage_used)}
              </Badge>
              {result.needs_review && <Badge tone="warning">Needs review</Badge>}
              {result.abstained && <Badge tone="violet">Abstained</Badge>}
            </div>

            {result.rule && result.stage_used === 'rule' && result.top3[0]?.category !== result.rule.category && (
              <p className="rounded-xl border border-amber-500/25 bg-amber-500/8 px-3 py-2 text-[11px] leading-relaxed text-amber-300">
                Rule <span className="font-mono font-semibold">{result.rule.rule_id}</span> overrode the model&apos;s top
                pick (<span className="font-mono">{result.top3[0]?.category}</span>{' '}
                {((result.top3[0]?.probability ?? 0) * 100).toFixed(1)}%).
              </p>
            )}

            <div className="grid gap-5 sm:grid-cols-[1fr_1.05fr]">
              <div className="space-y-4">
                <ConfidenceBar confidence={result.confidence} band={result.band} />
                <div className="grid grid-cols-2 gap-2">
                  <Metric label="Probability" value={result.probability.toFixed(3)} />
                  <Metric label="SBERT margin" value={sbertMargin(result)} />
                  <Metric label="Entropy" value={result.entropy.toFixed(3)} />
                  <Metric label="OOD distance" value={result.ood_distance.toFixed(3)} />
                </div>
              </div>
              <Top3Bars result={result} />
            </div>

            <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-line pt-3 text-[10px] text-muted">
              <span>model {result.model_version}</span>
              <span>rules {result.rules_version}</span>
              <span>OOD risk {result.ood_risk.toFixed(2)}</span>
              {result.severity_unconfirmed && <span className="text-amber-400">severity unconfirmed</span>}
            </div>
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <ScanText className="size-4 text-brand" />
                Normalized text
              </span>
            }
            subtitle="What the pipeline actually classified"
          />
          <CardBody className="space-y-4">
            <pre className="max-h-40 overflow-auto rounded-xl border border-line bg-panel-2/60 p-3 font-mono text-[11px] leading-relaxed whitespace-pre-wrap break-words text-fg">
              {result.normalized}
            </pre>
            <TokenChips result={result} />
            <p className="text-[10px] leading-relaxed text-muted">
              Masked entities such as <code className="font-mono">__ts__</code>, <code className="font-mono">__num__</code>,{' '}
              <code className="font-mono">__ip__</code> and <code className="font-mono">__id__</code> are produced by the
              backend preprocessor. The UI does not rewrite the text.
            </p>
          </CardBody>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Cpu className="size-4 text-brand" />
                Stage trail
              </span>
            }
            subtitle="Preprocess → regex → SBERT → DBSCAN → LLM"
          />
          <CardBody>
            <StageTrail stages={result.trail} stageUsed={result.stage_used} />
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title="Token contributions"
            subtitle={
              explanation
                ? `Leave-one-out probability change · ${explanation.scanned} tokens scanned`
                : 'Token attribution was not returned'
            }
          />
          <CardBody>
            {explanation ? (
              <div className="space-y-5">
                <ContributionList title="Supporting the label" items={explanation.supporting} maxAbs={maxAbs} />
                <ContributionList title="Opposing the label" items={explanation.opposing} maxAbs={maxAbs} />
                <p className="border-t border-line pt-3 text-[10px] text-muted">
                  Baseline probability {explanation.baseline_probability.toFixed(4)}. Positive values push toward{' '}
                  <span className="font-mono text-fg">{result.category}</span>; negative values push away.
                </p>
              </div>
            ) : (
              <p className="text-xs text-muted">The backend returned no token explanation for this label.</p>
            )}
          </CardBody>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Layers className="size-4 text-brand" />
                Similar training logs
              </span>
            }
            subtitle="Nearest neighbours from the backend index"
          />
          <CardBody>
            {result.similar.length === 0 ? (
              <p className="text-xs text-muted">No similar logs were returned.</p>
            ) : (
              <ul className="space-y-2.5">
                {result.similar.map((item) => (
                  <li key={item.id} className="rounded-xl border border-line bg-panel-2/40 p-3">
                    <div className="flex items-center justify-between gap-3">
                      <span className="font-mono text-[10px] text-brand">{item.id}</span>
                      <div className="flex items-center gap-2">
                        <Badge tone={categoryTone(item.category)} className="normal-case">{item.category}</Badge>
                        <span className="font-mono text-[10px] text-muted">d={item.distance.toFixed(3)}</span>
                      </div>
                    </div>
                    <p className="mt-1.5 line-clamp-2 font-mono text-[11px] text-muted">{item.text}</p>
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
                <Sparkles className="size-4 text-violet" />
                LLM escalation &amp; suggested fix
              </span>
            }
            subtitle="Stage 4 output returned by the pipeline"
          />
          <CardBody className="space-y-3">
            {llmUsed ? (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="violet">LLM-suggested</Badge>
                  <Badge tone="warning">Needs review</Badge>
                </div>
                <p className="text-xs leading-relaxed text-fg">
                  {llmStage?.detail ?? 'The LLM fallback produced the accepted label.'}
                </p>
                <p className="text-[11px] leading-relaxed text-muted">
                  LLM labels are capped at the Medium band and always flagged for review. The classify response does not
                  include separate remediation text for stage-4 labels.
                </p>
              </>
            ) : llmStage ? (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={STATUS_TONE[llmStage.status] ?? 'neutral'}>{llmStage.status}</Badge>
                  <span className="font-mono text-[10px] text-muted">{Math.round(llmStage.latency_ms)} ms</span>
                </div>
                <p className="text-xs leading-relaxed text-fg">{llmStage.detail}</p>
                <p className="text-[11px] leading-relaxed text-muted">
                  The LLM fallback did not return an accepted label, so no LLM explanation or suggested fix is available
                  for this log. The pipeline used its abstain path.
                </p>
              </>
            ) : (
              <>
                <p className="text-xs leading-relaxed text-fg">
                  Not escalated. The pipeline settled this log at the{' '}
                  <span className="font-semibold text-brand">{labelStage(result.stage_used)}</span> stage.
                </p>
                <p className="text-[11px] leading-relaxed text-muted">
                  <code className="font-mono text-fg">POST /logs/classify</code> only runs the LLM stage when the model
                  abstains or is uncertain. When it does not run, the endpoint returns no LLM root cause or suggested
                  fix — the UI does not invent one.
                </p>
              </>
            )}
          </CardBody>
        </Card>
      </div>

      {result.rule && (
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Terminal className="size-4 text-brand" />
                Regex rule match
              </span>
            }
            subtitle="Stage 1 evidence"
          />
          <CardBody>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <Metric label="Rule" value={result.rule.rule_id} mono />
              <Metric label="Specificity" value={result.rule.specificity} />
              <Metric label="Matched text" value={result.rule.matched_text} mono />
              <Metric label="Rule probability" value={result.rule.probability.toFixed(3)} />
            </div>
            <p className="mt-3 text-[11px] leading-relaxed text-muted">
              {result.rule.description} → <span className="font-mono text-fg">{result.rule.category}</span> ·{' '}
              {result.rule.severity}
            </p>
          </CardBody>
        </Card>
      )}
    </div>
  )
}

function Metric({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
      <p className="text-[10px] tracking-wide text-muted uppercase">{label}</p>
      <p className={cn('mt-0.5 truncate text-xs font-semibold text-fg', mono && 'font-mono')}>{value}</p>
    </div>
  )
}

function SortButton({
  label,
  sortKey,
  sort,
  onSort,
}: {
  label: string
  sortKey: SortKey
  sort: { key: SortKey; dir: 'asc' | 'desc' }
  onSort: (key: SortKey) => void
}) {
  const active = sort.key === sortKey
  return (
    <button
      type="button"
      onClick={() => onSort(sortKey)}
      className={cn(
        'focus-ring inline-flex items-center gap-1 text-[10px] font-semibold tracking-[0.1em] uppercase transition-colors',
        active ? 'text-brand' : 'text-muted hover:text-fg',
      )}
    >
      {label}
      <ArrowUpDown className="size-3" />
    </button>
  )
}

function BatchTable({
  rows,
  selected,
  onSelect,
}: {
  rows: ClassifiedRow[]
  selected: number | null
  onSelect: (index: number) => void
}) {
  const [sort, setSort] = useState<{ key: SortKey; dir: 'asc' | 'desc' }>({ key: 'index', dir: 'asc' })

  const sorted = useMemo(() => {
    const copy = rows.map((row, index) => ({ row, index }))
    copy.sort((a, b) => {
      const left = sortValue(a.row, a.index, sort.key)
      const right = sortValue(b.row, b.index, sort.key)
      const compared =
        typeof left === 'number' && typeof right === 'number'
          ? left - right
          : String(left).localeCompare(String(right))
      return sort.dir === 'asc' ? compared : -compared
    })
    return copy
  }, [rows, sort])

  const onSort = (key: SortKey) => {
    setSort((current) =>
      current.key === key ? { key, dir: current.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'asc' },
    )
  }

  return (
    <Card>
      <CardHeader
        title={
          <span className="inline-flex items-center gap-2">
            <Layers className="size-4 text-brand" />
            Batch results
          </span>
        }
        subtitle={`${rows.length} log lines · click a row for the full stage-by-stage result`}
      />
      <CardBody className="p-0">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[820px] text-left text-xs">
            <thead>
              <tr className="border-b border-line text-[10px] text-muted">
                <th className="px-4 py-3">
                  <SortButton label="#" sortKey="index" sort={sort} onSort={onSort} />
                </th>
                <th className="px-4 py-3">Log</th>
                <th className="px-4 py-3">
                  <SortButton label="Category" sortKey="category" sort={sort} onSort={onSort} />
                </th>
                <th className="px-4 py-3">
                  <SortButton label="Severity" sortKey="severity" sort={sort} onSort={onSort} />
                </th>
                <th className="px-4 py-3">
                  <SortButton label="Stage" sortKey="stage" sort={sort} onSort={onSort} />
                </th>
                <th className="px-4 py-3">
                  <SortButton label="Confidence" sortKey="confidence" sort={sort} onSort={onSort} />
                </th>
                <th className="px-4 py-3">
                  <SortButton label="Band" sortKey="band" sort={sort} onSort={onSort} />
                </th>
              </tr>
            </thead>
            <tbody>
              {sorted.map(({ row, index }) => {
                const active = selected === index
                return (
                  <tr
                    key={`${index}-${row.line.slice(0, 12)}`}
                    tabIndex={0}
                    onClick={() => onSelect(index)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault()
                        onSelect(index)
                      }
                    }}
                    className={cn(
                      'cursor-pointer border-b border-line/60 transition-colors last:border-0',
                      active ? 'bg-brand/10' : 'hover:bg-panel-2/60',
                    )}
                  >
                    <td className="px-4 py-3 font-mono text-[10px] text-muted">{index + 1}</td>
                    <td className="max-w-[300px] px-4 py-3">
                      <span className="line-clamp-2 font-mono text-[11px] text-fg">{row.line}</span>
                    </td>
                    <td className="px-4 py-3">
                      <Badge tone={categoryTone(row.result.category)} className="normal-case">{row.result.category}</Badge>
                    </td>
                    <td className="px-4 py-3">
                      <Badge tone={row.result.abstained ? 'neutral' : severityTone(row.result.severity)}>
                        {row.result.abstained ? 'Not assessed' : row.result.severity}
                      </Badge>
                    </td>
                    <td className="px-4 py-3 text-muted">{labelStage(row.result.stage_used)}</td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <div className="h-1.5 w-16 overflow-hidden rounded-full bg-panel-2">
                          <div
                            className={cn(
                              'h-full rounded-full',
                              row.result.band === 'high'
                                ? 'bg-emerald-400'
                                : row.result.band === 'medium'
                                  ? 'bg-amber-400'
                                  : 'bg-rose-400',
                            )}
                            style={{ width: `${Math.max(2, Math.min(100, row.result.confidence))}%` }}
                          />
                        </div>
                        <span className="font-mono text-[10px] text-muted">{row.result.confidence.toFixed(1)}%</span>
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <Badge tone={bandTone(row.result.band)}>{row.result.band}</Badge>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </CardBody>
    </Card>
  )
}

export default function Playground() {
  const [text, setText] = useState('')
  const [level, setLevel] = useState<LogLevel | ''>('')
  const [system, setSystem] = useState('')
  const [sampleId, setSampleId] = useState('')
  const [rows, setRows] = useState<ClassifiedRow[]>([])
  const [selected, setSelected] = useState<number | null>(null)
  const [loading, setLoading] = useState(false)
  const [progress, setProgress] = useState({ done: 0, total: 0 })
  const [error, setError] = useState<string | null>(null)
  const role = useAuthStore((s) => s.user?.role)
  const readOnly = role === 'viewer'

  const lines = useMemo(() => parseLines(text), [text])

  const loadSample = (id: string) => {
    setSampleId(id)
    const sample = SAMPLE_LOGS.find((item) => item.id === id)
    if (!sample) return
    setText(sample.text)
    setLevel(sample.level)
    setSystem(sample.system)
    setRows([])
    setSelected(null)
    setError(null)
    setProgress({ done: 0, total: 0 })
  }

  const clearAll = () => {
    setText('')
    setRows([])
    setSelected(null)
    setError(null)
    setSampleId('')
    setProgress({ done: 0, total: 0 })
  }

  const classify = async () => {
    const batch = parseLines(text)
    if (batch.length === 0) {
      setError('Paste at least one log line, or load a sample from the dropdown.')
      setRows([])
      setSelected(null)
      return
    }

    setLoading(true)
    setError(null)
    setRows([])
    setSelected(null)
    setProgress({ done: 0, total: batch.length })

    const collected: ClassifiedRow[] = new Array(batch.length)
    let cursor = 0
    let done = 0

    const worker = async () => {
      while (true) {
        const index = cursor
        cursor += 1
        if (index >= batch.length) return
        const { data } = await api.post<ClassifyResponse>('/logs/classify', {
          text: batch[index],
          ...(level ? { level } : {}),
          ...(system ? { system } : {}),
          persist: false,
        })
        collected[index] = { line: batch[index], result: data.result }
        done += 1
        setProgress({ done, total: batch.length })
      }
    }

    try {
      await Promise.all(
        Array.from({ length: Math.min(3, batch.length) }, () => worker()),
      )
      const completed = collected.filter(Boolean)
      setRows(completed)
      setSelected(completed.length === 1 ? 0 : null)
    } catch (err) {
      const completed = collected.filter(Boolean)
      if (completed.length > 0) {
        setRows(completed)
        setSelected(0)
      }
      setError(apiErrorMessage(err))
    } finally {
      setLoading(false)
    }
  }

  const selectedRow = selected !== null ? rows[selected] : undefined
  const progressPercent = progress.total > 0 ? Math.round((progress.done / progress.total) * 100) : 0

  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Classifier</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Log Classifier Playground</h1>
          <p className="mt-2 max-w-3xl text-sm text-muted">
            Paste one line for the full stage-by-stage trace, or many lines for a sortable batch. Every label, confidence,
            stage, token and neighbour comes from{' '}
            <code className="rounded bg-panel px-1 py-0.5 font-mono text-[11px] text-brand">POST /api/v1/logs/classify</code>.
          </p>
        </div>
        <Badge tone="brand" dot className="normal-case">
          Live backend
        </Badge>
      </div>

      <Card>
        <CardHeader
          title={
            <span className="inline-flex items-center gap-2">
              <Terminal className="size-4 text-brand" />
              Raw logs
            </span>
          }
          subtitle="One line → full result. Multiple lines → batch table with click-through."
          action={
            <span className="font-mono text-[10px] text-muted">
              {lines.length} line{lines.length === 1 ? '' : 's'}
            </span>
          }
        />
        <CardBody className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-3">
            <SelectField
              label="Load sample logs"
              value={sampleId}
              onChange={loadSample}
              className="sm:col-span-1"
              options={[
                { value: '', label: 'Choose a sample…' },
                ...SAMPLE_LOGS.map((sample) => ({ value: sample.id, label: `${sample.label} — ${sample.hint}` })),
              ]}
            />
            <SelectField
              label="Level"
              value={level}
              onChange={(value) => setLevel(value as LogLevel | '')}
              options={[
                { value: '', label: 'Auto-detect from line' },
                ...LEVELS.map((item) => ({ value: item, label: item })),
              ]}
            />
            <label className="block">
              <span className="mb-1.5 block text-[11px] font-semibold tracking-[0.12em] text-muted uppercase">
                System
              </span>
              <input
                value={system}
                onChange={(event) => setSystem(event.target.value)}
                placeholder="Not specified"
                maxLength={24}
                className="focus-ring h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 text-xs font-medium text-fg transition-colors hover:border-brand/40"
              />
            </label>
          </div>

          <textarea
            value={text}
            onChange={(event) => setText(event.target.value)}
            rows={9}
            maxLength={8000}
            spellCheck={false}
            placeholder={'2026-11-26 10:02:11 ERROR [order-db] deadlock detected while waiting for lock on table orders\n2026-11-26 10:05:00 WARN [auth-proxy] 37 failed login attempts from 203.0.113.9 within 60 seconds'}
            className="focus-ring w-full resize-y rounded-xl border border-line bg-panel-2/60 p-3.5 font-mono text-[12px] leading-relaxed text-fg placeholder:text-muted/50"
          />

          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="max-w-xl text-[11px] leading-relaxed text-muted">
              Blank lines are ignored. Requests use <code className="font-mono text-fg">persist=false</code>, so playground
              calls never create logs, incidents or alerts.
            </p>
            <div className="flex items-center gap-2">
              <span className="mr-1 font-mono text-[10px] text-muted">{text.length}/8000</span>
              <Button variant="ghost" size="sm" leftIcon={<RotateCcw className="size-3.5" />} onClick={clearAll}>
                Clear
              </Button>
              <Button
                size="sm"
                leftIcon={<Play className="size-3.5" />}
                loading={loading}
                disabled={loading || lines.length === 0 || readOnly}
                onClick={() => void classify()}
              >
                {lines.length > 1 ? `Classify ${lines.length} lines` : 'Classify'}
              </Button>
            </div>
          </div>

          {readOnly && (
            <p className="rounded-xl border border-line bg-panel-2/50 px-3 py-2 text-[11px] text-muted">
              Read-only account: classification needs an analyst or admin.
            </p>
          )}
        </CardBody>
      </Card>

      {error && (
        <Card className="border-rose-500/30">
          <CardBody className="flex flex-wrap items-start gap-3">
            <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-rose-500/12 text-rose-400">
              <AlertTriangle className="size-4" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-fg">Classification failed</p>
              <p className="mt-1 text-xs leading-relaxed text-muted">{error}</p>
            </div>
            <Button variant="secondary" size="sm" onClick={() => void classify()}>
              Retry
            </Button>
          </CardBody>
        </Card>
      )}

      {loading && (
        <Card>
          <CardBody className="space-y-4">
            <div className="flex items-center gap-3">
              <Loader2 className="size-4 animate-spin-slow text-brand" />
              <div>
                <p className="text-sm font-semibold text-fg">
                  Classifying {progress.done} of {progress.total || lines.length}…
                </p>
                <p className="text-[11px] text-muted">Running the same hybrid pipeline used by ingestion.</p>
              </div>
              <span className="ml-auto font-mono text-[11px] text-muted">{progressPercent}%</span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-panel-2">
              <div
                className="h-full rounded-full bg-gradient-to-r from-brand to-accent transition-[width] duration-300"
                style={{ width: `${Math.max(2, progressPercent)}%` }}
              />
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <Skeleton className="h-24" />
              <Skeleton className="h-24" />
            </div>
          </CardBody>
        </Card>
      )}

      {!loading && !error && rows.length === 0 && (
        <EmptyState
          icon={<BrainCircuit className="size-5" />}
          title="No classification yet"
          description="Paste a raw log line or load a sample. The unseen-pattern sample is the quickest way to see the OOD abstain path."
          action={
            <Button variant="secondary" size="sm" onClick={() => loadSample('unseen')}>
              Try the abstain example
            </Button>
          }
        />
      )}

      {!loading && rows.length > 1 && (
        <BatchTable rows={rows} selected={selected} onSelect={setSelected} />
      )}

      {!loading && selectedRow && (
        <ResultDetail
          row={selectedRow}
          index={selected ?? 0}
          total={rows.length}
          onBack={rows.length > 1 ? () => setSelected(null) : undefined}
        />
      )}
    </div>
  )
}
