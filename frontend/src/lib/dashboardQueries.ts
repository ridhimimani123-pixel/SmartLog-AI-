import type { QueryClient } from '@tanstack/react-query'

/**
 * Query-key prefixes that back the Dashboard. Keys match the `useAnalytics`
 * helper in Dashboard.tsx, which stores responses as `[path, params]`, so a
 * prefix of `[path]` invalidates every time range / filter variant at once.
 * The Incidents page caches the same resource under `['incidents']`.
 */
export const DASHBOARD_QUERY_KEYS = [
  '/analytics/overview',
  '/analytics/timeseries',
  '/analytics/heatmap',
  '/analytics/categories',
  '/analytics/severity',
  '/analytics/pipeline-stages',
  '/analytics/latency',
  '/incidents',
  'incidents',
] as const

/**
 * Mark every Dashboard query stale and refetch the ones currently on screen.
 * Mounted queries refetch immediately; unmounted ones refetch when reopened.
 */
export function invalidateDashboardQueries(queryClient: QueryClient): Promise<void> {
  return Promise.all(
    DASHBOARD_QUERY_KEYS.map((key) => queryClient.invalidateQueries({ queryKey: [key] })),
  ).then(() => undefined)
}
