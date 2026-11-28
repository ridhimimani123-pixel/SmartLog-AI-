import { Component, type ErrorInfo, type ReactNode } from 'react'
import { AlertTriangle, RotateCcw } from 'lucide-react'
import { Button } from './ui/Button'

interface Props {
  children: ReactNode
}

interface State {
  error: Error | null
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('[SmartLog AI] render error', error, info.componentStack)
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children

    return (
      <div className="grid min-h-screen place-items-center bg-bg px-4">
        <div className="w-full max-w-md rounded-3xl border border-line bg-panel p-8 text-center shadow-2xl">
          <div className="mx-auto mb-4 grid size-12 place-items-center rounded-2xl bg-rose-500/12 text-rose-400">
            <AlertTriangle className="size-6" />
          </div>
          <h1 className="text-lg font-bold text-fg">Something broke on this screen</h1>
          <p className="mt-2 text-sm leading-relaxed text-muted">
            The interface hit an unexpected error. Your session is safe — reload to continue.
          </p>
          <pre className="mt-4 max-h-24 overflow-auto rounded-xl border border-line bg-panel-2 p-3 text-left font-mono text-[11px] text-muted">
            {error.message}
          </pre>
          <div className="mt-6 flex gap-2">
            <Button fullWidth onClick={() => window.location.reload()}>
              Reload app
            </Button>
            <Button
              variant="secondary"
              fullWidth
              leftIcon={<RotateCcw className="size-4" />}
              onClick={() => this.setState({ error: null })}
            >
              Try again
            </Button>
          </div>
        </div>
      </div>
    )
  }
}
