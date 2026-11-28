export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) return '?'
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase()
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase()
}

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/
const TIMEZONE_SUFFIX = /(?:z|[+-]\d{2}:?\d{2})$/i

/**
 * The API serialises naive UTC timestamps ("2026-11-28T04:44:45.917533") with no
 * "Z" and no offset, which `new Date` would read as local time. Add the missing
 * UTC designator so every helper renders the real instant in the viewer's zone.
 */
export function parseApiDate(value: string): Date {
  const text = value.trim()
  if (TIMEZONE_SUFFIX.test(text)) return new Date(text)
  if (DATE_ONLY.test(text)) return new Date(`${text}T00:00:00Z`)
  return new Date(`${text}Z`)
}

/**
 * The /analytics/heatmap payload buckets by UTC hour only (no date attached), so the
 * offset has to come from the current local zone. A constant shift maps each UTC
 * hour to exactly one local hour, which is what the heatmap columns show.
 */
export function localHour(utcHour: number): number {
  const now = new Date()
  const d = new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate(), utcHour))
  return d.getHours()
}

export function formatDate(value?: string | null): string {
  if (!value) return '—'
  const d = parseApiDate(value)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}

export function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  const d = parseApiDate(value)
  if (Number.isNaN(d.getTime())) return '—'
  // timeZoneName makes the shown zone explicit instead of an ambiguous local time.
  return d.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZoneName: 'short',
  })
}

export function passwordStrength(password: string): { score: 0 | 1 | 2 | 3 | 4; label: string } {
  let score = 0
  if (password.length >= 8) score++
  if (password.length >= 12) score++
  if (/[A-Z]/.test(password) && /[a-z]/.test(password)) score++
  if (/\d/.test(password) && /[^A-Za-z0-9]/.test(password)) score++
  if (!password) score = 0
  const labels = ['Empty', 'Weak', 'Fair', 'Good', 'Strong']
  return { score: score as 0 | 1 | 2 | 3 | 4, label: labels[score] }
}
