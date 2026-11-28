import type { Tone } from '../components/ui/Badge'
import { parseApiDate } from './format'

/** Values accepted by components.schemas.Category. */
export const CATEGORIES = [
  'database_error',
  'api_failure',
  'login_failure',
  'payment_issue',
  'security_alert',
  'resource_usage',
  'workflow_error',
  'user_action',
  'unknown_anomaly',
] as const

export const SEVERITIES = ['Low', 'Medium', 'High', 'Critical'] as const
export const SEVERITY_RANK: Record<string, number> = { Low: 0, Medium: 1, High: 2, Critical: 3 }

/** components.schemas.IncidentPatch — the API's middle state is "investigating". */
export const INCIDENT_STATUSES = ['open', 'investigating', 'resolved'] as const

export const LEVELS = ['INFO', 'WARN', 'ERROR', 'CRITICAL'] as const

const ACRONYMS = new Set(['api', 'sso', 'url', 'uri', 'json', 'http', 'https', 'pdf', 'cpu', 'db', 'id'])

export function titleCase(value: string): string {
  return value
    .replace(/_/g, ' ')
    .split(' ')
    .map((word) =>
      ACRONYMS.has(word.toLowerCase())
        ? word.toUpperCase()
        : word.replace(/\b\w/g, (letter) => letter.toUpperCase()),
    )
    .join(' ')
}

export function categoryTone(category: string): Tone {
  if (category === 'unknown_anomaly') return 'violet'
  if (category === 'security_alert' || category === 'api_failure') return 'danger'
  if (category === 'user_action') return 'success'
  if (category === 'workflow_error' || category === 'login_failure') return 'brand'
  if (category === 'database_error' || category === 'payment_issue' || category === 'resource_usage') {
    return 'warning'
  }
  return 'neutral'
}

export function severityTone(severity: string): Tone {
  if (severity === 'Critical') return 'danger'
  if (severity === 'High') return 'warning'
  if (severity === 'Medium') return 'brand'
  return 'neutral'
}

export function bandTone(band: string): Tone {
  if (band === 'high') return 'success'
  if (band === 'medium') return 'warning'
  return 'danger'
}

export function statusTone(status: string): Tone {
  if (status === 'resolved') return 'success'
  if (status === 'investigating') return 'warning'
  return 'brand'
}

/**
 * Display-only mapping of a confidence value to the documented bands
 * (High >= 85, Medium 60-85, Low < 60). The backend returns the band per log;
 * this helper is used only where the API exposes an average, never to relabel a
 * per-log prediction.
 */
export function confidenceBand(score: number): 'high' | 'medium' | 'low' {
  if (score >= 85) return 'high'
  if (score >= 60) return 'medium'
  return 'low'
}

export function formatPct(value: number, digits = 1): string {
  return `${(value * 100).toFixed(digits)}%`
}

export function formatMetric(value: number, digits = 3): string {
  return Number.isFinite(value) ? value.toFixed(digits) : '—'
}

export function formatMs(value: number): string {
  return `${Math.round(value)} ms`
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

export function formatTime(value?: string | null): string {
  if (!value) return '—'
  const date = parseApiDate(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

export function formatDuration(start: string, end: string): string {
  const ms = parseApiDate(end).getTime() - parseApiDate(start).getTime()
  if (!Number.isFinite(ms) || ms < 0) return '—'
  if (ms < 1000) return `${Math.round(ms)} ms`
  const seconds = Math.round(ms / 1000)
  if (seconds < 60) return `${seconds} s`
  const minutes = Math.floor(seconds / 60)
  const rest = seconds % 60
  if (minutes < 60) return rest ? `${minutes}m ${rest}s` : `${minutes}m`
  const hours = Math.floor(minutes / 60)
  return `${hours}h ${minutes % 60}m`
}

export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}
