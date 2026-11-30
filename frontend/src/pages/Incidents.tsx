import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  Filter,
  Radio,
  RotateCcw,
  Search,
  Siren,
} from 'lucide-react'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { Input } from '../components/ui/Input'
import { PageSkeleton, Skeleton } from '../components/ui/Skeleton'
import { useSocketEvent, useSocketStatus } from '../hooks/useSocket'
import { api, apiErrorMessage } from '../lib/api'
import { cn } from '../lib/cn'
import {
  CATEGORIES,
  INCIDENT_STATUSES,
  SEVERITIES,
  SEVERITY_RANK,
  categoryTone,
  severityTone,
  statusTone,
  titleCase,
} from '../lib/domain'
import { formatDateTime, parseApiDate } from '../lib/format'
import type { Incident, IncidentListResponse } from '../types/api'

type SortKey = 'created_at' | 'severity' | 'category' | 'status' | 'log_count' | 'avg_confidence' | 'code'
type Sort = { key: SortKey; dir: 'asc' | 'desc' }

const PAGE_SIZE = 12

function sortValue(incident: Incident, key: SortKey): string | number {
  if (key === 'severity') return SEVERITY_RANK[incident.severity] ?? -1
  if (key === 'log_count') return incident.log_count
  if (key === 'avg_confidence') return incident.avg_confidence
  if (key === 'category') return incident.category
  if (key === 'status') return incident.status
  if (key === 'code') return incident.code
  return parseApiDate(incident.created_at).getTime()
}

function SortHeader({
  label,
  sortKey,
  sort,
  onSort,
  className,
}: {
  label: string
  sortKey: SortKey
  sort: Sort
  onSort: (key: SortKey) => void
  className?: string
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
        className,
      )}
    >
      {label}
      <Icon className="size-3" aria-hidden />
    </button>
  )
}

function SelectFilter({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: string
  options: { value: string; label: string }[]
  onChange: (value: string) => void
}) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">{label}</span>
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="focus-ring h-10 w-full rounded-xl border border-line bg-panel-2/70 px-3 text-xs font-medium text-fg transition-colors hover:border-brand/40"
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  )
}

export default function Incidents() {
  const queryClient = useQueryClient()
  const socketStatus = useSocketStatus()
  const [severity, setSeverity] = useState('')
  const [category, setCategory] = useState('')
  const [status, setStatus] = useState('')
  const [system, setSystem] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<Sort>({ key: 'created_at', dir: 'desc' })
  const [page, setPage] = useState(1)

  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['incidents'],
    queryFn: async () => {
      const response = await api.get<IncidentListResponse>('/incidents', { params: { size: 500 } })
      return response.data
    },
    staleTime: 15_000,
  })

  const refresh = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ['incidents'] })
  }, [queryClient])
  useSocketEvent('incident.created', refresh)
  useSocketEvent('incident.updated', refresh)

  const items = data?.items ?? []

  const systems = useMemo(() => {
    const seen = new Set<string>()
    for (const incident of items) for (const service of incident.services) seen.add(service)
    return [...seen].sort()
  }, [items])

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase()
    const fromTs = from ? new Date(`${from}T00:00:00`).getTime() : null
    const toTs = to ? new Date(`${to}T23:59:59`).getTime() : null
    return items.filter((incident) => {
      if (severity && incident.severity !== severity) return false
      if (category && incident.category !== category) return false
      if (status && incident.status !== status) return false
      if (system && !incident.services.includes(system)) return false
      const start = parseApiDate(incident.window_start).getTime()
      if (fromTs !== null && start < fromTs) return false
      if (toTs !== null && start > toTs) return false
      if (needle && !`${incident.code} ${incident.title} ${incident.category}`.toLowerCase().includes(needle)) {
        return false
      }
      return true
    })
  }, [items, severity, category, status, system, from, to, query])

  const sorted = useMemo(() => {
    const copy = [...filtered]
    copy.sort((left, right) => {
      const a = sortValue(left, sort.key)
      const b = sortValue(right, sort.key)
      const compared = typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b))
      return sort.dir === 'asc' ? compared : -compared
    })
    return copy
  }, [filtered, sort])

  useEffect(() => {
    setPage(1)
  }, [severity, category, status, system, from, to, query])

  const totalPages = Math.max(1, Math.ceil(sorted.length / PAGE_SIZE))
  const currentPage = Math.min(page, totalPages)
  const pageRows = sorted.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE)

  const counts = useMemo(
    () => ({
      open: filtered.filter((incident) => incident.status === 'open').length,
      investigating: filtered.filter((incident) => incident.status === 'investigating').length,
      resolved: filtered.filter((incident) => incident.status === 'resolved').length,
      critical: filtered.filter((incident) => incident.severity === 'Critical').length,
    }),
    [filtered],
  )

  const hasFilters = Boolean(severity || category || status || system || from || to || query)
  const resetFilters = () => {
    setSeverity('')
    setCategory('')
    setStatus('')
    setSystem('')
    setFrom('')
    setTo('')
    setQuery('')
  }

  const onSort = (key: SortKey) => {
    setSort((current) =>
      current.key === key ? { key, dir: current.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'asc' },
    )
  }

  if (isLoading) return <PageSkeleton />

  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Triage</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Incidents</h1>
          <p className="mt-2 max-w-3xl text-sm text-muted">
            Correlated log bursts with severity, category and the open → investigating → resolved workflow. Filters and
            sorting run over the incidents returned by{' '}
            <code className="rounded bg-panel px-1 py-0.5 font-mono text-[11px] text-brand">GET /api/v1/incidents</code>;
            new incidents arrive over Socket.IO.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone={socketStatus === 'connected' ? 'success' : 'neutral'} dot>
            <Radio className="size-3" /> {socketStatus}
          </Badge>
          <Button
            variant="secondary"
            size="sm"
            loading={isFetching}
            leftIcon={<RotateCcw className="size-3.5" />}
            onClick={() => void refetch()}
          >
            Refresh
          </Button>
        </div>
      </div>

      {isError ? (
        <Card className="border-rose-500/30">
          <CardBody className="flex flex-wrap items-start gap-3">
            <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-rose-500/12 text-rose-400">
              <AlertTriangle className="size-4" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-fg">Could not load incidents</p>
              <p className="mt-1 text-xs leading-relaxed text-muted">{apiErrorMessage(error)}</p>
            </div>
            <Button variant="secondary" size="sm" onClick={() => void refetch()}>
              Retry
            </Button>
          </CardBody>
        </Card>
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {[
              { label: 'Open', value: counts.open, tone: 'brand' as const },
              { label: 'Investigating', value: counts.investigating, tone: 'warning' as const },
              { label: 'Resolved', value: counts.resolved, tone: 'success' as const },
              { label: 'Critical severity', value: counts.critical, tone: 'danger' as const },
            ].map((stat) => (
              <Card key={stat.label} className="p-4">
                <div className="flex items-center justify-between gap-2">
                  <p className="text-[10px] font-semibold tracking-[0.12em] text-muted uppercase">{stat.label}</p>
                  <Badge tone={stat.tone} dot>
                    {filtered.length ? stat.value : 0}
                  </Badge>
                </div>
                <p className="mt-2 text-2xl font-extrabold tracking-tight text-fg">{stat.value}</p>
              </Card>
            ))}
          </div>

          <Card>
            <CardHeader
              title={
                <span className="inline-flex items-center gap-2">
                  <Filter className="size-4 text-brand" /> Filters
                </span>
              }
              subtitle={
                hasFilters
                  ? `${filtered.length} of ${items.length} loaded incidents match`
                  : `${items.length} loaded incidents`
              }
              action={
                hasFilters ? (
                  <Button variant="ghost" size="sm" onClick={resetFilters}>
                    Clear filters
                  </Button>
                ) : undefined
              }
            />
            <CardBody className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7">
              <SelectFilter
                label="Severity"
                value={severity}
                onChange={setSeverity}
                options={[{ value: '', label: 'Any severity' }, ...SEVERITIES.map((item) => ({ value: item, label: item }))]}
              />
              <SelectFilter
                label="Category"
                value={category}
                onChange={setCategory}
                options={[
                  { value: '', label: 'Any category' },
                  ...CATEGORIES.map((item) => ({ value: item, label: titleCase(item) })),
                ]}
              />
              <SelectFilter
                label="Status"
                value={status}
                onChange={setStatus}
                options={[
                  { value: '', label: 'Any status' },
                  ...INCIDENT_STATUSES.map((item) => ({ value: item, label: titleCase(item) })),
                ]}
              />
              <SelectFilter
                label="System"
                value={system}
                onChange={setSystem}
                options={[{ value: '', label: 'Any system' }, ...systems.map((item) => ({ value: item, label: item }))]}
              />
              <Input
                label="From"
                type="date"
                value={from}
                max={to || undefined}
                onChange={(event) => setFrom(event.target.value)}
              />
              <Input
                label="To"
                type="date"
                value={to}
                min={from || undefined}
                onChange={(event) => setTo(event.target.value)}
              />
              <Input
                label="Search"
                value={query}
                placeholder="code or title"
                leftIcon={<Search className="size-3.5" />}
                onChange={(event) => setQuery(event.target.value)}
              />
            </CardBody>
          </Card>

          <Card>
            <CardHeader
              title={
                <span className="inline-flex items-center gap-2">
                  <Siren className="size-4 text-brand" /> Incident queue
                </span>
              }
              subtitle={
                data && data.total > items.length
                  ? `Showing the newest ${items.length} of ${data.total} incidents returned by the API`
                  : 'Click a row for the full incident workspace'
              }
              action={
                <span className="font-mono text-[10px] text-muted">
                  {sorted.length} filtered · page {currentPage}/{totalPages}
                </span>
              }
            />
            <CardBody className="p-0">
              {pageRows.length === 0 ? (
                <div className="p-5">
                  <EmptyState
                    icon={<Siren className="size-5" />}
                    title={items.length === 0 ? 'No incidents recorded yet' : 'No incidents match these filters'}
                    description={
                      items.length === 0
                        ? 'Incidents appear here when ingested logs are correlated into a burst via Batch Upload, Web Import, POST /api/v1/ingest or tools/tail_logs.py.'
                        : 'Loosen one of the filters above to widen the queue.'
                    }
                    action={
                      hasFilters ? (
                        <Button variant="secondary" size="sm" onClick={resetFilters}>
                          Clear filters
                        </Button>
                      ) : undefined
                    }
                  />
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[980px] text-left text-xs">
                    <thead>
                      <tr className="border-b border-line">
                        <th className="px-4 py-3">
                          <SortHeader label="Incident" sortKey="code" sort={sort} onSort={onSort} />
                        </th>
                        <th className="px-4 py-3">
                          <SortHeader label="Severity" sortKey="severity" sort={sort} onSort={onSort} />
                        </th>
                        <th className="px-4 py-3">
                          <SortHeader label="Category" sortKey="category" sort={sort} onSort={onSort} />
                        </th>
                        <th className="px-4 py-3">
                          <SortHeader label="Status" sortKey="status" sort={sort} onSort={onSort} />
                        </th>
                        <th className="px-4 py-3">
                          <SortHeader label="Logs" sortKey="log_count" sort={sort} onSort={onSort} />
                        </th>
                        <th className="px-4 py-3">
                          <SortHeader label="Avg confidence" sortKey="avg_confidence" sort={sort} onSort={onSort} />
                        </th>
                        <th className="px-4 py-3">
                          <SortHeader label="Window start" sortKey="created_at" sort={sort} onSort={onSort} />
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {pageRows.map((incident) => (
                        <tr key={incident.id} className="border-b border-line/60 transition-colors last:border-0 hover:bg-panel-2/50">
                          <td className="px-4 py-3">
                            <Link to={`/incidents/${incident.id}`} className="focus-ring block max-w-[340px]">
                              <span className="font-mono text-[10px] text-brand">{incident.code}</span>
                              <span className="mt-0.5 block truncate font-medium text-fg">{incident.title}</span>
                              <span className="mt-0.5 block truncate text-[10px] text-muted">
                                {incident.services.join(', ') || 'no service'}
                              </span>
                            </Link>
                          </td>
                          <td className="px-4 py-3">
                            <Badge tone={severityTone(incident.severity)}>{incident.severity}</Badge>
                          </td>
                          <td className="px-4 py-3">
                            <Badge tone={categoryTone(incident.category)} className="normal-case">
                              {incident.category}
                            </Badge>
                          </td>
                          <td className="px-4 py-3">
                            <Badge tone={statusTone(incident.status)}>{titleCase(incident.status)}</Badge>
                          </td>
                          <td className="px-4 py-3 font-mono text-[11px] text-muted">{incident.log_count}</td>
                          <td className="px-4 py-3">
                            <span className="font-mono text-[11px] text-fg">{incident.avg_confidence.toFixed(1)}%</span>
                          </td>
                          <td className="px-4 py-3 text-[11px] text-muted">{formatDateTime(incident.window_start)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardBody>
            {sorted.length > PAGE_SIZE && (
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-5 py-3">
                <p className="text-[11px] text-muted">
                  Showing {(currentPage - 1) * PAGE_SIZE + 1}–{Math.min(currentPage * PAGE_SIZE, sorted.length)} of{' '}
                  {sorted.length}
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
          </Card>

          {isFetching && (
            <div className="flex items-center gap-2 text-[11px] text-muted">
              <Skeleton className="h-3 w-24" /> Refreshing incidents…
            </div>
          )}
        </>
      )}
    </div>
  )
}
