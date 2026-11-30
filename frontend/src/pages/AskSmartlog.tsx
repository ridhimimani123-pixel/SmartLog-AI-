import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  Bot,
  MessageSquarePlus,
  MessagesSquare,
  Send,
  Sparkles,
  Trash2,
  User as UserIcon,
  WifiOff,
} from 'lucide-react'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card, CardBody, CardHeader } from '../components/ui/Card'
import { EmptyState } from '../components/ui/EmptyState'
import { Skeleton } from '../components/ui/Skeleton'
import { api, apiErrorMessage } from '../lib/api'
import { cn } from '../lib/cn'
import { formatDateTime } from '../lib/format'
import type {
  ChatAnswer,
  ChatConfig,
  ChatMessageRecord,
  ChatSessionDetail,
  ChatSessionSummary,
} from '../types/api'

const SUGGESTIONS = [
  'Why did billing fail at 3pm?',
  'Which incidents are still open?',
  'What services are affected by payment failures?',
]

export default function AskSmartlog() {
  const queryClient = useQueryClient()
  const [sessionId, setSessionId] = useState<number | null>(null)
  const [messages, setMessages] = useState<ChatMessageRecord[]>([])
  const [input, setInput] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [confirmDelete, setConfirmDelete] = useState<number | null>(null)
  const [provider, setProvider] = useState<string | null>(null)
  const endRef = useRef<HTMLDivElement>(null)

  const config = useQuery({
    queryKey: ['chat-config'],
    queryFn: async () => {
      const { data } = await api.get<ChatConfig>('/chat/config')
      return data
    },
  })

  const sessions = useQuery({
    queryKey: ['chat-sessions'],
    queryFn: async () => {
      const { data } = await api.get<{ items: ChatSessionSummary[] }>('/chat/sessions')
      return data
    },
  })

  const detail = useQuery({
    queryKey: ['chat-session', sessionId],
    queryFn: async () => {
      const { data } = await api.get<ChatSessionDetail>(`/chat/sessions/${sessionId}`)
      return data
    },
    enabled: sessionId !== null,
  })

  useEffect(() => {
    if (detail.data) setMessages(detail.data.messages)
  }, [detail.data])

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages])

  const sendMutation = useMutation({
    mutationFn: async (message: string) => {
      const { data } = await api.post<ChatAnswer>('/chat', {
        message,
        session_id: sessionId,
      })
      return data
    },
    onSuccess: (answer, message) => {
      setError(null)
      setProvider(answer.provider)
      setSessionId(answer.session_id)
      setMessages((current) => [
        ...current,
        {
          id: Date.now(),
          role: 'user',
          content: message,
          citations: [],
          latency_ms: null,
          created_at: new Date().toISOString(),
        },
        {
          id: answer.message_id,
          role: 'assistant',
          content: answer.answer,
          citations: answer.citations,
          latency_ms: answer.latency_ms,
          created_at: new Date().toISOString(),
        },
      ])
      void queryClient.invalidateQueries({ queryKey: ['chat-sessions'] })
      void queryClient.invalidateQueries({ queryKey: ['chat-session', answer.session_id] })
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not send the question.')),
  })

  const deleteMutation = useMutation({
    mutationFn: async (id: number) => {
      await api.delete(`/chat/sessions/${id}`)
      return id
    },
    onSuccess: (id) => {
      setConfirmDelete(null)
      if (sessionId === id) {
        setSessionId(null)
        setMessages([])
        setProvider(null)
      }
      void queryClient.invalidateQueries({ queryKey: ['chat-sessions'] })
    },
    onError: (mutationError) => setError(apiErrorMessage(mutationError, 'Could not delete the session.')),
  })

  const send = (text: string) => {
    const trimmed = text.trim()
    if (!trimmed || sendMutation.isPending) return
    setInput('')
    sendMutation.mutate(trimmed)
  }

  const startNew = () => {
    setSessionId(null)
    setMessages([])
    setProvider(null)
    setError(null)
  }

  const sessionItems = sessions.data?.items ?? []
  const activeSession = sessionItems.find((item) => item.id === sessionId)

  return (
    <div className="animate-fade-up space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">Assistant</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-fg sm:text-3xl">Ask SmartLog</h1>
          <p className="mt-2 max-w-3xl text-sm text-muted">
            Answers are grounded in the incidents stored in this database and cite their real codes. The assistant is
            enabled by a configured LLM and never invents an incident; if the data cannot answer, it says so.
          </p>
        </div>
        <Button size="sm" variant="secondary" leftIcon={<MessageSquarePlus className="size-3.5" />} onClick={startNew}>
          New conversation
        </Button>
      </div>

      {config.data && !config.data.configured && (
        <Card className="border-amber-500/30">
          <CardBody className="flex flex-wrap items-center gap-3 text-xs text-amber-300">
            <AlertTriangle className="size-4 shrink-0" />
            <span className="min-w-0 flex-1">{config.data.message}</span>
          </CardBody>
        </Card>
      )}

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

      <div className="grid gap-6 lg:grid-cols-[280px_1fr]">
        <Card>
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <MessagesSquare className="size-4 text-brand" /> Sessions
              </span>
            }
            subtitle="GET /chat/sessions"
          />
          <CardBody className="p-0">
            {sessions.isError ? (
              <div className="flex items-center gap-2 p-4 text-xs text-muted">
                <AlertTriangle className="size-4 text-rose-400" />
                <span className="flex-1">{apiErrorMessage(sessions.error)}</span>
                <Button variant="secondary" size="sm" onClick={() => void sessions.refetch()}>
                  Retry
                </Button>
              </div>
            ) : sessions.isLoading ? (
              <div className="space-y-2 p-4">
                {Array.from({ length: 4 }).map((_, index) => (
                  <Skeleton key={index} className="h-10" />
                ))}
              </div>
            ) : sessionItems.length === 0 ? (
              <p className="p-4 text-[11px] text-muted">No conversations yet. Ask a question to start one.</p>
            ) : (
              <ul className="divide-y divide-line/60">
                {sessionItems.map((session) => (
                  <li key={session.id} className="flex items-center gap-1 px-2 py-1.5">
                    <button
                      type="button"
                      onClick={() => {
                        setSessionId(session.id)
                        setProvider(null)
                        setError(null)
                      }}
                      className={cn(
                        'focus-ring min-w-0 flex-1 rounded-lg px-2 py-1.5 text-left transition-colors',
                        sessionId === session.id ? 'bg-brand/12' : 'hover:bg-panel-2',
                      )}
                    >
                      <p className="truncate text-[11px] font-semibold text-fg">{session.title}</p>
                      <p className="mt-0.5 text-[10px] text-muted">{formatDateTime(session.created_at)}</p>
                    </button>
                    {confirmDelete === session.id ? (
                      <div className="flex items-center gap-1">
                        <Button
                          variant="danger"
                          size="sm"
                          loading={deleteMutation.isPending}
                          onClick={() => deleteMutation.mutate(session.id)}
                        >
                          Delete
                        </Button>
                        <Button variant="ghost" size="sm" onClick={() => setConfirmDelete(null)}>
                          No
                        </Button>
                      </div>
                    ) : (
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-label="Delete session"
                        onClick={() => setConfirmDelete(session.id)}
                      >
                        <Trash2 className="size-3.5 text-rose-400" />
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </CardBody>
        </Card>

        <Card className="flex min-h-[560px] flex-col">
          <CardHeader
            title={
              <span className="inline-flex items-center gap-2">
                <Sparkles className="size-4 text-violet" /> {activeSession?.title ?? 'New conversation'}
              </span>
            }
            subtitle={
              sessionId !== null
                ? `Session #${sessionId} · POST /chat and GET /chat/sessions/{id}`
                : 'POST /chat without a session_id creates a session'
            }
            action={
              provider && (
                <Badge tone="success" className="normal-case">
                  {provider}
                </Badge>
              )
            }
          />
          <CardBody className="flex flex-1 flex-col gap-4">
            <div className="flex-1 space-y-3 overflow-y-auto">
              {detail.isLoading ? (
                <div className="space-y-2">
                  <Skeleton className="h-16" />
                  <Skeleton className="h-24" />
                </div>
              ) : messages.length === 0 ? (
                <EmptyState
                  icon={<Bot className="size-5" />}
                  title="Ask about a real incident"
                  description="The assistant answers from incidents stored in the database and returns their codes as citations."
                  action={
                    <div className="flex flex-wrap justify-center gap-2">
                      {SUGGESTIONS.map((suggestion) => (
                        <button
                          key={suggestion}
                          type="button"
                          onClick={() => send(suggestion)}
                          className="focus-ring rounded-full border border-line bg-panel-2/50 px-3 py-1.5 text-[11px] text-muted transition-colors hover:border-brand/40 hover:text-brand"
                        >
                          {suggestion}
                        </button>
                      ))}
                    </div>
                  }
                />
              ) : (
                messages.map((message) => (
                  <div
                    key={message.id}
                    className={cn('flex gap-2.5', message.role === 'user' && 'flex-row-reverse')}
                  >
                    <span
                      className={cn(
                        'mt-0.5 grid size-7 shrink-0 place-items-center rounded-lg border border-line',
                        message.role === 'user' ? 'bg-panel-2 text-muted' : 'bg-violet/12 text-violet',
                      )}
                    >
                      {message.role === 'user' ? <UserIcon className="size-3.5" /> : <Bot className="size-3.5" />}
                    </span>
                    <div
                      className={cn(
                        'max-w-[85%] rounded-xl border px-3 py-2',
                        message.role === 'user'
                          ? 'border-brand/25 bg-brand/10'
                          : 'border-line bg-panel-2/40',
                      )}
                    >
                      <p className="whitespace-pre-wrap text-[12px] leading-relaxed text-fg">{message.content}</p>
                      {message.citations.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1.5 border-t border-line/60 pt-2">
                          <span className="text-[10px] text-muted">Sources:</span>
                          {message.citations.map((citation) => (
                            <a
                              key={`${message.id}-${citation.incident_id}`}
                              href={`/incidents/${citation.incident_id}`}
                              className="focus-ring rounded-full border border-brand/25 bg-brand/8 px-2 py-0.5 text-[10px] font-semibold text-brand hover:underline"
                              title={citation.snippet}
                            >
                              {citation.code}
                            </a>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                ))
              )}
              {sendMutation.isPending && (
                <p className="flex items-center gap-2 text-[11px] text-muted">
                  <WifiOff className="size-3.5" /> Answering from stored incidents…
                </p>
              )}
              <div ref={endRef} />
            </div>

            <form
              className="flex items-end gap-2 border-t border-line pt-3"
              onSubmit={(event) => {
                event.preventDefault()
                send(input)
              }}
            >
              <textarea
                value={input}
                onChange={(event) => setInput(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey) {
                    event.preventDefault()
                    send(input)
                  }
                }}
                rows={2}
                placeholder="Why did billing fail at 3pm?"
                className="focus-ring min-h-[44px] flex-1 resize-none rounded-xl border border-line bg-panel-2/70 px-3 py-2 text-sm text-fg placeholder:text-muted/60"
              />
              <Button
                type="submit"
                loading={sendMutation.isPending}
                disabled={!input.trim()}
                leftIcon={<Send className="size-3.5" />}
              >
                Send
              </Button>
            </form>
          </CardBody>
        </Card>
      </div>
    </div>
  )
}
