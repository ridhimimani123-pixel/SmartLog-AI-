import { Link } from 'react-router-dom'
import { ArrowLeft, Compass } from 'lucide-react'
import { Button } from '../components/ui/Button'
import { Logo } from '../components/ui/Logo'

export default function NotFound() {
  return (
    <div className="animate-fade-up mx-auto flex min-h-[70vh] max-w-lg flex-col items-center justify-center text-center">
      <Logo size="md" className="mb-8" />
      <p className="bg-gradient-to-r from-brand to-accent bg-clip-text text-7xl font-extrabold text-transparent">
        404
      </p>
      <h1 className="mt-3 text-xl font-bold text-fg">This route is not in the log</h1>
      <p className="mt-2 text-sm leading-relaxed text-muted">
        The page you asked for does not exist — it may have been renamed, or it belongs to a later phase.
      </p>
      <div className="mt-7 flex flex-wrap justify-center gap-2">
        <Link to="/dashboard">
          <Button leftIcon={<ArrowLeft className="size-4" />}>Back to dashboard</Button>
        </Link>
        <Link to="/playground">
          <Button variant="secondary" leftIcon={<Compass className="size-4" />}>
            Open playground
          </Button>
        </Link>
      </div>
    </div>
  )
}
