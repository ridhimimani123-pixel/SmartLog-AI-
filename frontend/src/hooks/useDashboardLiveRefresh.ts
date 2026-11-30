import { useCallback, useEffect, useRef } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { invalidateDashboardQueries } from '../lib/dashboardQueries'
import { useSocketEvent } from './useSocket'

/**
 * Socket events that mean the dashboard aggregates may have changed. They are
 * emitted by the backend for persisted logs, correlated incidents and incident
 * status/comment updates.
 */
const LIVE_EVENTS = ['log.classified', 'incident.created', 'incident.updated'] as const

/**
 * A busy simulator emits one `log.classified` per stored line, so coalesce
 * bursts into a single round of dashboard refetches.
 */
const COALESCE_MS = 3000

/**
 * Invalidate the Dashboard queries when new logs or incidents arrive over the
 * existing singleton Socket.IO connection. Listeners and the pending timer are
 * removed on unmount, so navigating away leaves no subscriptions behind.
 */
export function useDashboardLiveRefresh(): void {
  const queryClient = useQueryClient()
  const timer = useRef<number | null>(null)

  const scheduleRefresh = useCallback(() => {
    if (timer.current !== null) return
    timer.current = window.setTimeout(() => {
      timer.current = null
      void invalidateDashboardQueries(queryClient)
    }, COALESCE_MS)
  }, [queryClient])

  useEffect(() => {
    return () => {
      if (timer.current !== null) window.clearTimeout(timer.current)
      timer.current = null
    }
  }, [])

  useSocketEvent(LIVE_EVENTS[0], scheduleRefresh)
  useSocketEvent(LIVE_EVENTS[1], scheduleRefresh)
  useSocketEvent(LIVE_EVENTS[2], scheduleRefresh)
}
