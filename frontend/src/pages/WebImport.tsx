import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileCode2,
  Globe,
  Link2,
  ListTree,
  Loader2,
  Lock,
  Save,
  ShieldCheck,
} from 'lucide-react'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { Input } from '../components/ui/Input'
import { Skeleton } from '../components/ui/Skeleton'
import { useAuthStore } from '../store/auth'
import { api, apiErrorMessage } from '../lib/api'
import { severityTone, titleCase } from '../lib/domain'
import { formatDateTime } from '../lib/format'
import type {
  WebIngestResponse,
  WebPreviewResponse,
  WebProvenance,
} from '../types/api'

const SEVERITY_ORDER: Record<string, number> = { Low: 0, Medium: 1, High: 2, Critical: 3 }
const BAND_ORDER: Record<string, number> = { high: 0, medium: 1, low: 2 }
const IMPORT_HISTORY_KEY = 'smartlog.webImport.history'

/** Best-effort record of imported URLs so a repeat import can be flagged. */
function loadImportHistory(): Record<string, string> {
  try {
    const raw = window.localStorage.getItem(IMPORT_HISTORY_KEY)
    const parsed = raw ? (JSON.parse(raw) as unknown) : null
    return parsed && typeof parsed === 'object' ? (parsed as Record<string, string>) : {}
  } catch {
    return {}
  }
}

function saveImportHistory(map: Record<string, string>): void {
  try {
    window.localStorage.setItem(IMPORT_HISTORY_KEY, JSON.stringify(map))
  } catch {
    // Duplicate tracking is best-effort; ignore storage failures.
  }
}

function Provenance({ data }: { data: WebProvenance }) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-[11px]">
      <span
        title={
          data.url && data.url !== data.requested_url
            ? `${data.requested_url}\nResolved to: ${data.url}`
            : data.requested_url
        }
        className="inline-flex max-w-full min-w-0 items-center gap-1.5 rounded-full border border-brand/25 bg-brand/12 px-2.5 py-0.5 text-[11px] font-semibold text-brand sm:max-w-[26rem]"
      >
        <Link2 className="size-3 shrink-0" />
        {/* The URL exactly as requested, truncated here and complete on hover. */}
        <span className="truncate">{data.requested_url}</span>
      </span>
      <Badge tone="neutral" className="normal-case">
        {data.content_type || 'unknown'}
      </Badge>
      <Badge tone={data.robots_allowed ? 'success' : 'danger'} className="normal-case">
        {data.robots_allowed ? 'robots.txt allowed' : 'robots.txt blocked'}
      </Badge>
      <span className="text-muted">Fetched {formatDateTime(data.fetched_at)}</span>
    </div>
  )
}

export default function WebImport() {
  const queryClient = useQueryClient()
  const role = useAuthStore((s) => s.user?.role)
  const canWrite = role === 'admin' || role === 'analyst'

  const [url, setUrl] = useState('')
  const [previewing, setPreviewing] = useState(false)
  const [preview, setPreview] = useState<WebPreviewResponse | null>(null)
  const [previewError, setPreviewError] = useState<string | null>(null)

  const [persist, setPersist] = useState(false)
  const [ingesting, setIngesting] = useState(false)
  const [ingest, setIngest] = useState<WebIngestResponse | null>(null)
  const [ingestError, setIngestError] = useState<string | null>(null)
  const [importHistory, setImportHistory] = useState<Record<string, string>>(() => loadImportHistory())
  const [duplicate, setDuplicate] = useState<{ url: string; at: string } | null>(null)

  const runPreview = async () => {
    const target = url.trim()
    setPreviewError(null)
    setIngest(null)
    setIngestError(null)
    if (!/^https?:\/\//i.test(target)) {
      setPreviewError('Enter a full public URL starting with http:// or https://.')
      return
    }
    setPreviewing(true)
    try {
      const { data } = await api.post<WebPreviewResponse>('/web/preview', { url: target })
      setPreview(data)
    } catch (error) {
      setPreview(null)
      setPreviewError(apiErrorMessage(error, 'Could not preview that URL.'))
    } finally {
      setPreviewing(false)
    }
  }

  const runIngest = async (force = false) => {
    if (ingesting) return
    const target = (preview?.requested_url ?? url).trim()
    setIngestError(null)
    if (!/^https?:\/\//i.test(target)) {
      setIngestError('Preview a URL first so the page has been fetched and checked.')
      return
    }
    if (!force && importHistory[target]) {
      // Warn before re-importing the same page; a second click confirms.
      setDuplicate({ url: target, at: importHistory[target] })
      return
    }
    setDuplicate(null)
    setIngesting(true)
    // Up to 500 lines run through the pipeline. Keep a hard ceiling so a stuck
    // request can never leave the spinner running forever.
    const controller = new AbortController()
    const timer = window.setTimeout(() => controller.abort(), 120_000)
    try {
      const { data } = await api.post<WebIngestResponse>(
        '/web/ingest',
        { url: target, persist },
        { timeout: 0, signal: controller.signal },
      )
      setIngest(data)
      setImportHistory((current) => {
        const next = { ...current, [target]: new Date().toISOString() }
        saveImportHistory(next)
        return next
      })
      if (persist) {
        // The dashboard and incident list cache their own query keys, so refresh
        // every cached view after the import instead of guessing key prefixes.
        void queryClient.invalidateQueries()
      }
    } catch (error) {
      setIngest(null)
      setIngestError(
        controller.signal.aborted
          ? 'The import took longer than 2 minutes and was cancelled. Try a smaller page or check the backend logs.'
          : apiErrorMessage(error, 'Could not import that page.'),
      )
    } finally {
      window.clearTimeout(timer)
      setIngesting(false)
    }
  }

  const summary = ingest?.summary
  const summaryTotal = summary
    ? Object.values(summary.categories).reduce((sum, count) => sum + count, 0)
    : 0

  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Ingestion</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Web Import</h1>
          <p className="mt-2 max-w-3xl text-sm text-muted">
            Paste the public URL of a log or error page. The backend fetches it safely, extracts the
            log lines and classifies every line through the same pipeline as ingestion. Pages larger
            than <strong className="text-fg">1 MB</strong> are rejected.
          </p>
        </div>
        {!canWrite && (
          <Badge tone="neutral">
            <Lock className="size-3" /> Read-only account
          </Badge>
        )}
      </div>

      <Card className="border-brand/20">
        <CardBody className="flex items-start gap-3 text-xs text-muted">
          <ShieldCheck className="mt-0.5 size-4 shrink-0 text-brand" />
          <p>
            Only public pages. robots.txt is respected. No login-protected or personal data.
          </p>
        </CardBody>
      </Card>

      <Card>
        <CardHeader
          title={
            <span className="inline-flex items-center gap-2">
              <Globe className="size-4 text-brand" /> Fetch a public log page
            </span>
          }
          subtitle="POST /api/v1/web/preview · http/https only, 10 s timeout, 1 MB cap, 3 redirects, private addresses refused."
        />
        <CardBody className="space-y-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <Input
              label="Log or error page URL"
              placeholder="https://example.com/status/incident.log"
              value={url}
              disabled={!canWrite || previewing}
              leftIcon={<Link2 className="size-4" />}
              onChange={(event) => {
                setUrl(event.target.value)
                setDuplicate(null)
              }}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && canWrite && !previewing) void runPreview()
              }}
              hint={
                canWrite
                  ? 'The page is fetched and parsed now; a preview saves nothing.'
                  : 'Viewer accounts can read results but cannot fetch or import.'
              }
            />
            <Button
              className="sm:mb-5"
              disabled={!canWrite || previewing}
              loading={previewing}
              leftIcon={<FileCode2 className="size-4" />}
              onClick={() => void runPreview()}
            >
              Preview
            </Button>
          </div>

          {previewError && (
            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-rose-500/25 bg-rose-500/8 px-3 py-2 text-[11px] text-rose-300">
              <AlertTriangle className="size-4 shrink-0" />
              <span className="min-w-0 flex-1">{previewError}</span>
              <Button variant="ghost" size="sm" onClick={() => setPreviewError(null)}>
                Dismiss
              </Button>
            </div>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader
          title={
            <span className="inline-flex items-center gap-2">
              <ListTree className="size-4 text-brand" /> Extracted lines
            </span>
          }
          subtitle="script/style blocks are stripped; <pre> and <code> are preferred, blank and duplicate lines dropped, maximum 500."
          action={
            preview ? (
              <Badge tone="neutral">{preview.line_count} lines</Badge>
            ) : undefined
          }
        />
        <CardBody>
          {previewing ? (
            <div className="space-y-2">
              {Array.from({ length: 6 }).map((_, index) => (
                <Skeleton key={index} className="h-5" />
              ))}
            </div>
          ) : preview ? (
            <div className="space-y-3">
              <Provenance data={preview} />
              <div className="max-h-[420px] overflow-auto rounded-xl border border-line bg-panel-2/40">
                <ol className="divide-y divide-line/60 font-mono text-[11px]">
                  {preview.lines.map((line, index) => (
                    <li key={`${index}-${line.slice(0, 24)}`} className="flex gap-3 px-3 py-1.5">
                      <span className="w-8 shrink-0 text-right text-muted/70 select-none">{index + 1}</span>
                      <span className="break-all text-fg">{line}</span>
                    </li>
                  ))}
                </ol>
              </div>
            </div>
          ) : (
            <EmptyState
              icon={<Globe className="size-5" />}
              title="Nothing fetched yet"
              description="Enter a public URL above and press Preview to see the lines that would be classified."
            />
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader
          title={
            <span className="inline-flex items-center gap-2">
              <Save className="size-4 text-brand" /> Classify the extracted lines
            </span>
          }
          subtitle="POST /api/v1/web/ingest · same classify pipeline, source “web”."
        />
        <CardBody className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <button
                type="button"
                role="switch"
                aria-checked={persist}
                aria-label="Save as incidents"
                disabled={!canWrite || ingesting}
                onClick={() => setPersist((value) => !value)}
                className="focus-ring inline-flex items-center gap-3 disabled:cursor-not-allowed disabled:opacity-55"
              >
                <span
                  className={`relative h-6 w-11 rounded-full border transition-colors ${
                    persist ? 'border-brand/60 bg-brand/30' : 'border-line bg-panel-2'
                  }`}
                >
                  <span
                    className={`absolute top-0.5 size-4.5 rounded-full transition-all ${
                      persist ? 'left-5 bg-brand' : 'left-0.5 bg-muted'
                    }`}
                  />
                </span>
                <span className="text-sm font-medium text-fg">Save as incidents</span>
                <Badge tone={persist ? 'success' : 'neutral'}>{persist ? 'on' : 'off'}</Badge>
              </button>
            </div>
            <Button
              disabled={!canWrite || !preview || ingesting}
              loading={ingesting}
              leftIcon={<ArrowRight className="size-4" />}
              onClick={() => void runIngest()}
            >
              Ingest
            </Button>
          </div>
          <p className="text-[11px] leading-relaxed text-muted">
            {persist
              ? 'On: the classified lines are stored as logs, alert rules are evaluated and recent lines are correlated into incidents.'
              : 'Off: lines are classified for the summary only — nothing is written to the database.'}
          </p>

          {duplicate && (
            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-amber-500/30 bg-amber-500/8 px-3 py-2 text-[11px] text-amber-300">
              <AlertTriangle className="size-4 shrink-0" />
              <span className="min-w-0 flex-1">
                Already imported at {formatDateTime(duplicate.at)}, import again?
              </span>
              <Button
                size="sm"
                variant="secondary"
                disabled={ingesting}
                loading={ingesting}
                onClick={() => void runIngest(true)}
              >
                Import again
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setDuplicate(null)}>
                Cancel
              </Button>
            </div>
          )}

          {ingestError && (
            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-rose-500/25 bg-rose-500/8 px-3 py-2 text-[11px] text-rose-300">
              <AlertTriangle className="size-4 shrink-0" />
              <span className="min-w-0 flex-1">{ingestError}</span>
              <Button variant="ghost" size="sm" onClick={() => setIngestError(null)}>
                Dismiss
              </Button>
            </div>
          )}
        </CardBody>
      </Card>

      {ingest && summary && (
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <CheckCircle2 className="size-4 text-brand" /> Results summary
              </span>
            }
            subtitle={`${ingest.rows_ok} of ${ingest.rows_total} lines classified · ${
              ingest.persisted ? 'saved as logs' : 'not saved'
            }`}
            action={
              <Badge tone={ingest.persisted ? 'success' : 'neutral'}>
                {ingest.persisted ? 'Persisted' : 'Preview only'}
              </Badge>
            }
          />
          <CardBody className="space-y-4">
            <Provenance data={ingest} />

            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
              {[
                { label: 'Lines total', value: ingest.rows_total.toLocaleString() },
                { label: 'Classified', value: ingest.rows_ok.toLocaleString() },
                { label: 'Failed', value: ingest.rows_failed.toLocaleString() },
                { label: 'Abstained', value: summary.abstained.toLocaleString() },
                { label: 'Avg confidence', value: `${summary.avg_confidence.toFixed(1)}%` },
              ].map((stat) => (
                <div key={stat.label} className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
                  <p className="text-[10px] tracking-wide text-muted uppercase">{stat.label}</p>
                  <p className="mt-0.5 text-lg font-bold text-fg">{stat.value}</p>
                </div>
              ))}
            </div>

            <div className="grid gap-4 lg:grid-cols-2">
              <div>
                <p className="mb-2 text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">
                  Categories · {summaryTotal} classified lines
                </p>
                <div className="space-y-1.5">
                  {Object.entries(summary.categories)
                    .sort((a, b) => b[1] - a[1])
                    .map(([name, count]) => (
                      <div key={name} className="flex items-center gap-2">
                        <span className="w-36 truncate text-[11px] text-muted">{titleCase(name)}</span>
                        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-panel-2">
                          <div
                            className="h-full rounded-full bg-brand/70"
                            style={{ width: `${Math.max(2, (count / Math.max(1, summaryTotal)) * 100)}%` }}
                          />
                        </div>
                        <span className="w-10 text-right font-mono text-[10px] text-fg">{count}</span>
                      </div>
                    ))}
                </div>
              </div>
              <div className="space-y-4">
                <div>
                  <p className="mb-2 text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">Severities</p>
                  <div className="grid grid-cols-2 gap-2">
                    {Object.entries(summary.severities)
                      .sort((a, b) => (SEVERITY_ORDER[a[0]] ?? 0) - (SEVERITY_ORDER[b[0]] ?? 0))
                      .map(([name, count]) => (
                        <div key={name} className="flex items-center justify-between rounded-xl border border-line px-3 py-2">
                          <Badge tone={severityTone(name)}>{name}</Badge>
                          <span className="font-mono text-[11px] text-fg">{count}</span>
                        </div>
                      ))}
                  </div>
                </div>
                <div>
                  <p className="mb-2 text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">Confidence bands</p>
                  <div className="grid grid-cols-3 gap-2">
                    {Object.entries(summary.bands)
                      .sort((a, b) => (BAND_ORDER[a[0]] ?? 0) - (BAND_ORDER[b[0]] ?? 0))
                      .map(([band, count]) => (
                        <div key={band} className="rounded-xl border border-line px-3 py-2">
                          <p className="text-[10px] tracking-wide text-muted uppercase">{band}</p>
                          <p className="mt-0.5 font-mono text-[11px] text-fg">{count}</p>
                        </div>
                      ))}
                  </div>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-4 border-t border-line pt-3 text-[11px] text-muted">
              <span>Duration {summary.duration_seconds.toFixed(1)} s</span>
              <span className="font-mono">{summaryTotal.toLocaleString()} classified lines</span>
            </div>

            <div className="space-y-2 border-t border-line pt-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">Created incidents</p>
                {ingest.persisted && ingest.incidents.length > 0 && (
                  <Link to="/incidents" className="focus-ring inline-flex items-center gap-1 text-[11px] font-medium text-brand hover:underline">
                    Open incidents <ArrowRight className="size-3" />
                  </Link>
                )}
              </div>
              {!ingest.persisted ? (
                <p className="text-[11px] text-muted">
                  “Save as incidents” was off, so no logs or incidents were written.
                </p>
              ) : ingest.incidents.length === 0 ? (
                <p className="text-[11px] text-muted">
                  Logs were saved, but no incident was correlated. Correlation needs at least 4 similar
                  lines from the same service within 15 minutes.
                </p>
              ) : (
                <ul className="space-y-1.5">
                  {ingest.incidents.map((incident) => (
                    <li key={incident.id}>
                      <Link
                        to={`/incidents/${incident.id}`}
                        className="focus-ring flex flex-wrap items-center gap-2 rounded-xl border border-line px-3 py-2 text-[11px] transition-colors hover:border-brand/40 hover:bg-panel-2/60"
                      >
                        <span className="font-mono font-semibold text-brand">{incident.code}</span>
                        <span className="min-w-0 flex-1 truncate text-fg">{incident.title}</span>
                        <Badge tone={severityTone(incident.severity)}>{incident.severity}</Badge>
                        <span className="font-mono text-muted">{incident.log_count} logs</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </CardBody>
        </Card>
      )}

      {ingesting && (
        <Card>
          <CardBody className="flex items-center gap-3 text-xs text-muted">
            <Loader2 className="size-4 animate-spin-slow text-brand" />
            Classifying every extracted line — up to 500 lines run through the hybrid pipeline.
          </CardBody>
        </Card>
      )}
    </div>
  )
}
