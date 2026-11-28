import { useEffect, useState } from 'react'
import { connectSocket } from '../lib/socket'

export type SocketStatus = 'connecting' | 'connected' | 'disconnected' | 'error'

export function useSocketStatus(): SocketStatus {
  const [status, setStatus] = useState<SocketStatus>('connecting')

  useEffect(() => {
    const socket = connectSocket()

    const onConnect = () => setStatus('connected')
    const onDisconnect = () => setStatus('disconnected')
    const onConnectError = () => setStatus('error')
    const onReconnectAttempt = () => setStatus('connecting')

    socket.on('connect', onConnect)
    socket.on('disconnect', onDisconnect)
    socket.on('connect_error', onConnectError)
    socket.io.on('reconnect_attempt', onReconnectAttempt)

    if (socket.connected) setStatus('connected')

    return () => {
      socket.off('connect', onConnect)
      socket.off('disconnect', onDisconnect)
      socket.off('connect_error', onConnectError)
      socket.io.off('reconnect_attempt', onReconnectAttempt)
    }
  }, [])

  return status
}

export function useSocketEvent<T = unknown>(event: string, handler: (payload: T) => void): void {
  useEffect(() => {
    const socket = connectSocket()
    const listener = (payload: T) => handler(payload)
    socket.on(event, listener)
    return () => {
      socket.off(event, listener)
    }
  }, [event, handler])
}
