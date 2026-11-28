import { io, type Socket } from 'socket.io-client'
import { getAccessToken } from './authStorage'

function socketBase(): string {
  const api = import.meta.env.VITE_API_URL ?? '/api/v1'
  if (/^https?:\/\//.test(api)) {
    return api.replace(/\/api\/v1\/?$/, '')
  }
  if (typeof window !== 'undefined') return window.location.origin
  return 'http://127.0.0.1:8000'
}

let socket: Socket | null = null

export function getSocket(): Socket {
  if (socket) return socket
  socket = io(socketBase(), {
    path: '/socket.io',
    transports: ['websocket', 'polling'],
    autoConnect: false,
    reconnection: true,
    reconnectionAttempts: Infinity,
    reconnectionDelay: 800,
    reconnectionDelayMax: 5000,
    timeout: 10000,
    auth: (cb) => {
      cb({ token: getAccessToken() })
    },
  })
  return socket
}

export function connectSocket(): Socket {
  const s = getSocket()
  if (!s.connected && !s.active) s.connect()
  return s
}

export function disconnectSocket(): void {
  if (socket) {
    socket.disconnect()
    socket = null
  }
}
