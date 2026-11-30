import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Download,
  FileText,
  History,
  Import,
  Layers,
  Loader2,
  Lock,
  Sparkles,
  UploadCloud,
} from 'lucide-react'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { PageSkeleton, Skeleton } from '../components/ui/Skeleton'
import { useSocketEvent } from '../hooks/useSocket'
import { useAuthStore } from '../store/auth'
import { api, apiErrorMessage } from '../lib/api'
import { cn } from '../lib/cn'
import {
  CATEGORIES,
  categoryTone,
  downloadBlob,
  formatBytes,
  severityTone,
  titleCase,
} from '../lib/domain'
import { formatDateTime } from '../lib/format'
import type {
  FeedbackSummary,
  UploadListResponse,
  UploadProgress,
  UploadRecord,
  UploadResultRow,
  UploadResultsResponse,
} from '../types/api'

const MAX_BYTES = 5_000_000
const RESULT_PAGE = 50

type SortKey = 'index' | 'category' | 'severity' | 'confidence' | 'band' | 'level'
type Sort = { key: SortKey; dir: 'asc' | 'desc' }

const BAND_RANK: Record<string, number> = { low: 0, medium: 1, high: 2 }
const SEVERITY_ORDER: Record<string, number> = { Low: 0, Medium: 1, High: 2, Critical: 3 }

function sortValue(row: UploadResultRow, index: number, key: SortKey): string | number {
  if (key === 'index') return index
  if (key === 'confidence') return row.confidence
  if (key === 'band') return BAND_RANK[row.band] ?? -1
  if (key === 'severity') return SEVERITY_ORDER[row.severity] ?? -1
  if (key === 'level') return row.level
  return row.category
}

function SortHeader({
  label,
  sortKey,
  sort,
  onSort,
}: {
  label: string
  sortKey: SortKey
  sort: Sort
  onSort: (key: SortKey) => void
}) {
  const active = sort.key === sortKey
  const Icon = !active ? ArrowUpDown : sort.dir === 'asc' ? ArrowUp : ArrowDown
  return (
    <button
      type="button"
      onClick={() => onSort(sortKey)}
      className={cn(
        'focus-ring inline-flex items-center gap-1 text-[10px] font-semibold tracking-wide uppercase transition-colors',
        active ? 'text-brand' : 'text-muted hover:text-fg',
      )}
    >
      {label}
      <Icon className="size-3" aria-hidden />
    </button>
  )
}

function statusTone(status: string): 'success' | 'danger' | 'warning' | 'neutral' {
  if (status === 'done') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'running' || status === 'queued') return 'warning'
  return 'neutral'
}

export default function Upload() {
  const queryClient = useQueryClient()
  const role = useAuthStore((s) => s.user?.role)
  const canWrite = role === 'admin' || role === 'analyst'
  const inputRef = useRef<HTMLInputElement>(null)
  const uploadingRef = useRef(false)

  const [dragging, setDragging] = useState(false)
  const [pending, setPending] = useState(false)
  const [progress, setProgress] = useState<UploadProgress | null>(null)
  const [activeId, setActiveId] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)
  const [sort, setSort] = useState<Sort>({ key: 'index', dir: 'asc' })
  const [page, setPage] = useState(1)

  const history = useQuery({
    queryKey: ['uploads'],
    queryFn: async () => {
      const response = await api.get<UploadListResponse>('/uploads', { params: { size: 20 } })
      return response.data
    },
  })

  const results = useQuery({
    queryKey: ['upload-results', activeId],
    queryFn: async () => {
      const response = await api.get<UploadResultsResponse>(`/uploads/${activeId}/results`, {
        params: { size: 5000 },
      })
      return response.data
    },
    enabled: activeId !== null,
  })

  const feedback = useQuery({
    queryKey: ['feedback-summary'],
    queryFn: async () => {
      const response = await api.get<FeedbackSummary>('/feedback/summary')
      return response.data
    },
  })

  const onProgress = useCallback((payload: UploadProgress) => {
    if (!uploadingRef.current) return
    setProgress(payload)
  }, [])
  useSocketEvent<UploadProgress>('upload.progress', onProgress)

  const uploadFile = useCallback(
    async (file: File) => {
      if (uploadingRef.current) return
      setError(null)
      setNotice(null)
      setProgress(null)
      if (!/\.(log|txt|csv)$/i.test(file.name)) {
        setError('Only .log, .txt and .csv files are supported by POST /uploads.')
        return
      }
      if (file.size > MAX_BYTES) {
        setError(`This file is ${formatBytes(file.size)}; the API limit is ${formatBytes(MAX_BYTES)}.`)
        return
      }
      const form = new FormData()
      form.append('file', file)
      uploadingRef.current = true
      setPending(true)
      // The endpoint classifies every row before responding. A hard ceiling keeps
      // a stalled request from leaving the spinner running forever.
      const controller = new AbortController()
      const timer = window.setTimeout(() => controller.abort(), 300_000)
      try {
        const { data } = await api.post<UploadRecord>('/uploads', form, {
          timeout: 0,
          signal: controller.signal,
        })
        setActiveId(data.id)
        setProgress({ upload_id: data.id, processed: data.rows_total, total: data.rows_total, percent: 100 })
        setNotice(`${data.filename}: ${data.rows_ok} of ${data.rows_total} rows classified.`)
        void queryClient.invalidateQueries({ queryKey: ['uploads'] })
        void queryClient.invalidateQueries({ queryKey: ['upload-results', data.id] })
      } catch (uploadError) {
        setError(
          controller.signal.aborted
            ? 'The upload took longer than 5 minutes and was cancelled. Try a smaller file or check the backend logs.'
            : apiErrorMessage(uploadError, 'The upload failed.'),
        )
      } finally {
        window.clearTimeout(timer)
        uploadingRef.current = false
        setPending(false)
      }
    },
    [queryClient],
  )

  useEffect(() => {
    setPage(1)
  }, [activeId, sort])

  const activeUpload: UploadRecord | null =
    results.data?.upload ?? history.data?.items.find((item) => item.id === activeId) ?? null

  const rows = results.data?.items ?? []

  const sortedRows = useMemo(() => {
    const decorated = rows.map((row, index) => ({ row, index }))
    decorated.sort((left, right) => {
      const a = sortValue(left.row, left.index, sort.key)
      const b = sortValue(right.row, right.index, sort.key)
      const compared = typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b))
      return sort.dir === 'asc' ? compared : -compared
    })
    return decorated
  }, [rows, sort])

  const totalPages = Math.max(1, Math.ceil(sortedRows.length / RESULT_PAGE))
  const currentPage = Math.min(page, totalPages)
  const pageRows = sortedRows.slice((currentPage - 1) * RESULT_PAGE, currentPage * RESULT_PAGE)

  const onSort = (key: SortKey) => {
    setSort((current) =>
      current.key === key ? { key, dir: current.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'asc' },
    )
  }

  const [correcting, setCorrecting] = useState<number | null>(null)
  const submitCorrection = async (row: UploadResultRow, category: string) => {
    if (!category) return
    setCorrecting(row.log_id)
    setError(null)
    try {
      await api.post('/feedback', { log_id: row.log_id, action: 'correct', corrected_category: category })
      setNotice(`Correction stored for log ${row.log_id}: ${row.category} → ${category}.`)
      void queryClient.invalidateQueries({ queryKey: ['upload-results', activeId] })
      void queryClient.invalidateQueries({ queryKey: ['feedback-summary'] })
    } catch (correctionError) {
      setError(apiErrorMessage(correctionError, 'Could not store the correction.'))
    } finally {
      setCorrecting(null)
    }
  }

  const exportCsv = async () => {
    if (!activeUpload) return
    setExporting(true)
    setError(null)
    try {
      const response = await api.get(`/uploads/${activeUpload.id}/export.csv`, { responseType: 'blob' })
      downloadBlob(response.data as Blob, `upload-${activeUpload.id}.csv`)
    } catch (exportError) {
      setError(apiErrorMessage(exportError, 'Could not download the CSV export.'))
    } finally {
      setExporting(false)
    }
  }

  const summary = activeUpload?.summary ?? null
  const summaryTotal = summary ? Object.values(summary.categories).reduce((sum, count) => sum + count, 0) : 0

  if (history.isLoading && history.data === undefined) return <PageSkeleton />

  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Ingestion</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Batch upload</h1>
          <p className="mt-2 max-w-3xl text-sm text-muted">
            Drop a <code className="font-mono text-[11px] text-brand">.log</code>,{' '}
            <code className="font-mono text-[11px] text-brand">.txt</code> or{' '}
            <code className="font-mono text-[11px] text-brand">.csv</code> export. Every row runs through the same
            pipeline as ingestion; the summary and table come from{' '}
            <code className="rounded bg-panel px-1 py-0.5 font-mono text-[11px] text-brand">GET /api/v1/uploads</code>.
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

      <Card>
        <CardHeader
          title={
            <span className="inline-flex items-center gap-2">
              <UploadCloud className="size-4 text-brand" /> Upload a log file
            </span>
          }
          subtitle={`Limits enforced by the API: ${formatBytes(MAX_BYTES)} per file, 5,000 rows, and any row that fails is counted in rows_failed.`}
        />
        <CardBody className="space-y-4">
          <input
            ref={inputRef}
            type="file"
            accept=".log,.txt,.csv"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0]
              if (file) void uploadFile(file)
              event.target.value = ''
            }}
          />
          <button
            type="button"
            disabled={!canWrite || pending}
            onClick={() => inputRef.current?.click()}
            onDragOver={(event) => {
              event.preventDefault()
              if (canWrite) setDragging(true)
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault()
              setDragging(false)
              if (!canWrite) return
              const file = event.dataTransfer.files?.[0]
              if (file) void uploadFile(file)
            }}
            className={cn(
              'focus-ring flex w-full flex-col items-center justify-center gap-3 rounded-2xl border border-dashed px-6 py-10 text-center transition-colors',
              dragging ? 'border-brand bg-brand/10' : 'border-line bg-panel-2/30 hover:border-brand/50',
              !canWrite && 'cursor-not-allowed opacity-60',
            )}
          >
            <span className="grid size-12 place-items-center rounded-2xl border border-line bg-panel text-brand">
              {pending ? <Loader2 className="size-5 animate-spin-slow" /> : <UploadCloud className="size-5" />}
            </span>
            <span className="text-sm font-semibold text-fg">
              {pending ? 'Classifying every row…' : 'Drop a file here or click to browse'}
            </span>
            <span className="text-[11px] text-muted">
              {canWrite
                ? 'POST /api/v1/uploads · progress arrives over the upload.progress socket event'
                : 'Read-only account: uploading needs an analyst or admin.'}
            </span>
          </button>

          {pending && (
            <div className="space-y-2">
              <div className="flex items-center justify-between text-[11px] text-muted">
                <span>
                  {progress ? `${progress.processed} of ${progress.total} rows` : 'Waiting for the first progress event…'}
                </span>
                <span className="font-mono">{progress ? `${progress.percent}%` : '—'}</span>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-full bg-panel-2">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-brand to-accent transition-[width] duration-300"
                  style={{ width: `${Math.max(2, progress?.percent ?? 0)}%` }}
                />
              </div>
            </div>
          )}
        </CardBody>
      </Card>

      {activeUpload && (
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Sparkles className="size-4 text-brand" /> Summary
              </span>
            }
            subtitle={`${activeUpload.filename} · ${formatDateTime(activeUpload.created_at)}`}
            action={
              <div className="flex items-center gap-2">
                <Badge tone={statusTone(activeUpload.status)}>{titleCase(activeUpload.status)}</Badge>
                <Button
                  variant="secondary"
                  size="sm"
                  loading={exporting}
                  leftIcon={<Download className="size-3.5" />}
                  onClick={() => void exportCsv()}
                >
                  CSV
                </Button>
              </div>
            }
          />
          <CardBody className="space-y-4">
            {activeUpload.error && (
              <p className="rounded-xl border border-rose-500/25 bg-rose-500/8 px-3 py-2 text-[11px] text-rose-300">
                {activeUpload.error}
              </p>
            )}
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
              {[
                { label: 'Rows total', value: activeUpload.rows_total.toLocaleString() },
                { label: 'Rows classified', value: activeUpload.rows_ok.toLocaleString() },
                { label: 'Rows failed', value: activeUpload.rows_failed.toLocaleString() },
                {
                  label: 'Avg confidence',
                  value: summary ? `${summary.avg_confidence.toFixed(1)}%` : '—',
                },
                {
                  label: 'Duration',
                  value: summary ? `${summary.duration_seconds.toFixed(1)} s` : '—',
                },
              ].map((stat) => (
                <div key={stat.label} className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
                  <p className="text-[10px] tracking-wide text-muted uppercase">{stat.label}</p>
                  <p className="mt-0.5 text-lg font-bold text-fg">{stat.value}</p>
                </div>
              ))}
            </div>

            {summary ? (
              <div className="grid gap-4 lg:grid-cols-2">
                <div>
                  <p className="mb-2 text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">
                    Categories · {summaryTotal} classified rows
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
              </div>
            ) : (
              <p className="text-[11px] text-muted">This upload has no summary block.</p>
            )}

            <p className="border-t border-line pt-3 text-[10px] leading-relaxed text-muted">
              {summary ? `Summary counts ${summaryTotal} classified rows; the results table reports ${results.data?.total ?? 0}. ` : ''}
              PDF export is not offered: /openapi.json exposes no PDF route for uploads. The CSV export above is generated
              server-side by GET /uploads/{'{id}'}/export.csv.
            </p>
          </CardBody>
        </Card>
      )}

      <Card>
        <CardHeader
          title={
            <span className="inline-flex items-center gap-2">
              <History className="size-4 text-brand" /> Upload history
            </span>
          }
          subtitle="GET /api/v1/uploads · newest first"
          action={<span className="font-mono text-[10px] text-muted">{history.data?.total ?? 0} total</span>}
        />
        <CardBody className="p-0">
          {history.isError ? (
            <div className="flex flex-wrap items-center gap-3 p-5 text-xs text-muted">
              <AlertTriangle className="size-4 text-rose-400" />
              <span className="flex-1">{apiErrorMessage(history.error)}</span>
              <Button variant="secondary" size="sm" onClick={() => void history.refetch()}>
                Retry
              </Button>
            </div>
          ) : (history.data?.items.length ?? 0) === 0 ? (
            <div className="p-5">
              <EmptyState
                icon={<Import className="size-5" />}
                title="No uploads yet"
                description="Upload a log file above to see its summary, sortable results and CSV export here."
              />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] text-left text-xs">
                <thead>
                  <tr className="border-b border-line text-[10px] tracking-wide text-muted uppercase">
                    <th className="px-4 py-3 font-semibold">File</th>
                    <th className="px-4 py-3 font-semibold">Status</th>
                    <th className="px-4 py-3 font-semibold">Rows</th>
                    <th className="px-4 py-3 font-semibold">Failed</th>
                    <th className="px-4 py-3 font-semibold">Created</th>
                    <th className="px-4 py-3" />
                  </tr>
                </thead>
                <tbody>
                  {history.data?.items.map((item) => (
                    <tr
                      key={item.id}
                      className={cn(
                        'border-b border-line/60 last:border-0',
                        activeId === item.id ? 'bg-brand/10' : 'hover:bg-panel-2/50',
                      )}
                    >
                      <td className="px-4 py-3">
                        <span className="flex items-center gap-2 font-medium text-fg">
                          <FileText className="size-3.5 text-brand" /> {item.filename}
                        </span>
                        <span className="mt-0.5 block font-mono text-[10px] text-muted">
                          {formatBytes(item.size_bytes)} · upload #{item.id}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <Badge tone={statusTone(item.status)}>{titleCase(item.status)}</Badge>
                      </td>
                      <td className="px-4 py-3 font-mono text-[11px] text-muted">
                        {item.rows_ok}/{item.rows_total}
                      </td>
                      <td className="px-4 py-3 font-mono text-[11px] text-muted">{item.rows_failed}</td>
                      <td className="px-4 py-3 text-[11px] text-muted">{formatDateTime(item.created_at)}</td>
                      <td className="px-4 py-3 text-right">
                        <Button variant="ghost" size="sm" onClick={() => setActiveId(item.id)}>
                          View results
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardBody>
      </Card>

      {activeId !== null && (
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Layers className="size-4 text-brand" /> Classification results
              </span>
            }
            subtitle={
              results.isLoading
                ? 'Loading rows…'
                : `${results.data?.total ?? 0} rows · sorted by ${sort.key} (${sort.dir}) · page ${currentPage}/${totalPages}`
            }
            action={
              activeUpload && (
                <Button
                  variant="secondary"
                  size="sm"
                  loading={exporting}
                  leftIcon={<Download className="size-3.5" />}
                  onClick={() => void exportCsv()}
                >
                  Export CSV
                </Button>
              )
            }
          />
          <CardBody className="p-0">
            {results.isError ? (
              <div className="flex flex-wrap items-center gap-3 p-5 text-xs text-muted">
                <AlertTriangle className="size-4 text-rose-400" />
                <span className="flex-1">{apiErrorMessage(results.error)}</span>
                <Button variant="secondary" size="sm" onClick={() => void results.refetch()}>
                  Retry
                </Button>
              </div>
            ) : results.isLoading ? (
              <div className="space-y-2 p-5">
                {Array.from({ length: 6 }).map((_, index) => (
                  <Skeleton key={index} className="h-10" />
                ))}
              </div>
            ) : rows.length === 0 ? (
              <div className="p-5">
                <EmptyState
                  icon={<Layers className="size-5" />}
                  title="No result rows"
                  description="The upload finished without any persisted log rows."
                />
              </div>
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[960px] text-left text-xs">
                    <thead>
                      <tr className="border-b border-line">
                        <th className="px-4 py-3">
                          <SortHeader label="#" sortKey="index" sort={sort} onSort={onSort} />
                        </th>
                        <th className="px-4 py-3 text-[10px] font-semibold tracking-wide text-muted uppercase">Log</th>
                        <th className="px-4 py-3">
                          <SortHeader label="Level" sortKey="level" sort={sort} onSort={onSort} />
                        </th>
                        <th className="px-4 py-3">
                          <SortHeader label="Category" sortKey="category" sort={sort} onSort={onSort} />
                        </th>
                        <th className="px-4 py-3">
                          <SortHeader label="Severity" sortKey="severity" sort={sort} onSort={onSort} />
                        </th>
                        <th className="px-4 py-3">
                          <SortHeader label="Confidence" sortKey="confidence" sort={sort} onSort={onSort} />
                        </th>
                        <th className="px-4 py-3">
                          <SortHeader label="Band" sortKey="band" sort={sort} onSort={onSort} />
                        </th>
                        {canWrite && (
                          <th className="px-4 py-3 text-[10px] font-semibold tracking-wide text-muted uppercase">
                            Correct label
                          </th>
                        )}
                      </tr>
                    </thead>
                    <tbody>
                      {pageRows.map(({ row, index: absoluteIndex }) => {
                        return (
                          <tr key={row.log_id} className="border-b border-line/60 last:border-0 hover:bg-panel-2/40">
                            <td className="px-4 py-3 font-mono text-[10px] text-muted">{absoluteIndex + 1}</td>
                            <td className="max-w-[340px] px-4 py-3">
                              <span className="line-clamp-2 font-mono text-[11px] text-fg">{row.raw_text}</span>
                            </td>
                            <td className="px-4 py-3">
                              <Badge tone="neutral">{row.level}</Badge>
                            </td>
                            <td className="px-4 py-3">
                              <Badge tone={categoryTone(row.category)} className="normal-case">
                                {row.category}
                              </Badge>
                            </td>
                            <td className="px-4 py-3">
                              <Badge tone={row.abstained ? 'neutral' : severityTone(row.severity)}>
                                {row.abstained ? 'Not assessed' : row.severity}
                              </Badge>
                            </td>
                            <td className="px-4 py-3 font-mono text-[11px] text-fg">{row.confidence.toFixed(1)}%</td>
                            <td className="px-4 py-3 text-[11px] text-muted">{row.band}</td>
                            {canWrite && (
                              <td className="px-4 py-3">
                                <select
                                  value=""
                                  disabled={correcting === row.log_id}
                                  onChange={(event) => void submitCorrection(row, event.target.value)}
                                  className="focus-ring h-8 w-40 rounded-lg border border-line bg-panel-2/70 px-2 text-[11px] text-fg"
                                  aria-label={`Correct the label for log ${row.log_id}`}
                                >
                                  <option value="">
                                    {correcting === row.log_id ? 'Saving…' : 'Correct…'}
                                  </option>
                                  {CATEGORIES.map((category) => (
                                    <option key={category} value={category}>
                                      {titleCase(category)}
                                    </option>
                                  ))}
                                </select>
                              </td>
                            )}
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
                {sortedRows.length > RESULT_PAGE && (
                  <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-5 py-3">
                    <p className="text-[11px] text-muted">
                      Showing {(currentPage - 1) * RESULT_PAGE + 1}–{Math.min(currentPage * RESULT_PAGE, sortedRows.length)} of{' '}
                      {sortedRows.length}
                    </p>
                    <div className="flex items-center gap-2">
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={currentPage <= 1}
                        leftIcon={<ChevronLeft className="size-3.5" />}
                        onClick={() => setPage((value) => Math.max(1, value - 1))}
                      >
                        Previous
                      </Button>
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={currentPage >= totalPages}
                        onClick={() => setPage((value) => Math.min(totalPages, value + 1))}
                      >
                        Next <ChevronRight className="size-3.5" />
                      </Button>
                    </div>
                  </div>
                )}
              </>
            )}
          </CardBody>
        </Card>
      )}

      <Card>
        <CardHeader
          title={
            <span className="inline-flex items-center gap-2">
              <Sparkles className="size-4 text-violet" /> Feedback from corrections
            </span>
          }
          subtitle="GET /api/v1/feedback/summary · corrections above feed the retrain queue"
        />
        <CardBody>
          {feedback.isError ? (
            <div className="flex items-center gap-3 text-xs text-muted">
              <AlertTriangle className="size-4 text-rose-400" />
              <span className="flex-1">{apiErrorMessage(feedback.error)}</span>
              <Button variant="secondary" size="sm" onClick={() => void feedback.refetch()}>
                Retry
              </Button>
            </div>
          ) : feedback.data === undefined ? (
            <Skeleton className="h-16" />
          ) : feedback.data.total === 0 ? (
            <p className="text-xs text-muted">
              No feedback rows yet. Correcting a label in the results table writes one via POST /feedback.
            </p>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
                <p className="text-[10px] tracking-wide text-muted uppercase">Total feedback</p>
                <p className="mt-0.5 text-lg font-bold text-fg">{feedback.data.total}</p>
              </div>
              <div className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
                <p className="text-[10px] tracking-wide text-muted uppercase">Pending for retrain</p>
                <p className="mt-0.5 text-lg font-bold text-fg">{feedback.data.pending_for_retrain}</p>
              </div>
              {Object.entries(feedback.data.by_action).map(([action, count]) => (
                <div key={action} className="rounded-xl border border-line bg-panel-2/40 px-3 py-2">
                  <p className="text-[10px] tracking-wide text-muted uppercase">{titleCase(action)}</p>
                  <p className="mt-0.5 text-lg font-bold text-fg">{count}</p>
                </div>
              ))}
            </div>
          )}
        </CardBody>
      </Card>
    </div>
  )
}
