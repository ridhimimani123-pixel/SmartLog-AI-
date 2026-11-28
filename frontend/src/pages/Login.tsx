import { useState, type FormEvent } from 'react'
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import toast from 'react-hot-toast'
import { ArrowRight, Info, LockKeyhole, Mail, ShieldCheck, Sparkles, TriangleAlert } from 'lucide-react'
import { AuthAside } from '../components/auth/AuthAside'
import { Button } from '../components/ui/Button'
import { Input, PasswordInput } from '../components/ui/Input'
import { Logo } from '../components/ui/Logo'
import { isRemembered } from '../lib/authStorage'
import { useAuthStore } from '../store/auth'

const DEMO = { email: 'admin@smartlog.ai', password: 'Admin@123' }
const DEMO_VIEWER = { email: 'viewer@smartlog.ai', password: 'Viewer@123' }
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

interface FromState {
  from?: { pathname?: string; search?: string }
}

export default function Login() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [remember, setRemember] = useState(() => isRemembered())
  const [errors, setErrors] = useState<{ email?: string; password?: string }>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [viewerLoading, setViewerLoading] = useState(false)

  const login = useAuthStore((s) => s.login)
  const user = useAuthStore((s) => s.user)
  const navigate = useNavigate()
  const location = useLocation()
  const [params] = useSearchParams()

  const expired = params.get('expired') === '1'
  const next = params.get('next') || (location.state as FromState | null)?.from?.pathname || '/dashboard'

  if (user) return <Navigate to={next} replace />

  const validate = () => {
    const nextErrors: typeof errors = {}
    if (!email.trim()) nextErrors.email = 'Email is required.'
    else if (!EMAIL_RE.test(email.trim())) nextErrors.email = 'Enter a valid email address.'
    if (!password) nextErrors.password = 'Password is required.'
    setErrors(nextErrors)
    return Object.keys(nextErrors).length === 0
  }

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    setFormError(null)
    if (!validate()) return
    setSubmitting(true)
    try {
      const signedIn = await login(email, password, remember)
      toast.success(`Welcome back, ${signedIn.full_name.split(' ')[0]}`, { icon: '👋' })
      navigate(next, { replace: true })
    } catch (error) {
      setFormError(error instanceof Error ? error.message : 'Unable to sign in right now.')
    } finally {
      setSubmitting(false)
    }
  }

  const fillDemo = () => {
    setEmail(DEMO.email)
    setPassword(DEMO.password)
    setErrors({})
    setFormError(null)
    toast.success('Demo credentials filled — press Sign in', { id: 'demo-fill' })
  }

  const continueAsViewer = async () => {
    setFormError(null)
    setViewerLoading(true)
    try {
      const signedIn = await login(DEMO_VIEWER.email, DEMO_VIEWER.password, false)
      toast.success(`Signed in as ${signedIn.full_name} (viewer)`, { icon: '👁️' })
      navigate('/dashboard', { replace: true })
    } catch (error) {
      setFormError(error instanceof Error ? error.message : 'Unable to start the viewer demo.')
    } finally {
      setViewerLoading(false)
    }
  }

  return (
    <div className="grid min-h-screen bg-bg lg:grid-cols-[1.05fr_1fr]">
      <AuthAside />

      <div className="relative flex min-h-screen flex-col justify-center px-5 py-10 sm:px-10">
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(90%_60%_at_80%_0%,rgba(99,102,241,0.12),transparent_60%)]" />

        <div className="relative mx-auto w-full max-w-[27rem]">
          <div className="animate-fade-up mb-8 flex items-center justify-between lg:hidden">
            <Logo size="md" />
            <Link to="/register" className="text-xs font-semibold text-brand hover:underline">
              Create account
            </Link>
          </div>

          <div className="animate-fade-up delay-1">
            <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">
              Secure workspace
            </p>
            <h2 className="mt-2 text-[1.75rem] font-extrabold tracking-tight text-fg">Welcome back</h2>
            <p className="mt-1.5 text-sm text-muted">
              Sign in to review incidents, confidence bands and model behaviour.
            </p>
          </div>

          {expired && (
            <div className="animate-fade-in mt-5 flex items-start gap-2.5 rounded-xl border border-amber-500/25 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-300">
              <Info className="mt-0.5 size-4 shrink-0" />
              Your session expired. Please sign in again to continue.
            </div>
          )}

          <form
            onSubmit={handleSubmit}
            noValidate
            className="animate-fade-up delay-2 glass mt-6 rounded-3xl p-6 shadow-[0_30px_80px_-40px_rgba(2,8,23,0.9)] sm:p-7"
          >
            <div className="space-y-4">
              <Input
                label="Work email"
                type="email"
                autoComplete="email"
                placeholder="you@company.com"
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value)
                  if (errors.email) setErrors((prev) => ({ ...prev, email: undefined }))
                }}
                error={errors.email}
                leftIcon={<Mail className="size-4" />}
                disabled={submitting}
              />

              <PasswordInput
                label="Password"
                autoComplete="current-password"
                placeholder="••••••••"
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value)
                  if (errors.password) setErrors((prev) => ({ ...prev, password: undefined }))
                }}
                error={errors.password}
                leftIcon={<LockKeyhole className="size-4" />}
                disabled={submitting}
              />
            </div>

            <div className="mt-4 flex items-center justify-between gap-3">
              <label className="flex cursor-pointer items-center gap-2 text-xs text-muted select-none">
                <input
                  type="checkbox"
                  checked={remember}
                  onChange={(e) => setRemember(e.target.checked)}
                  className="focus-ring size-4 rounded border-line accent-[var(--sl-brand)]"
                />
                Remember me for 7 days
              </label>
              <Link
                to="/login"
                onClick={(e) => {
                  e.preventDefault()
                  toast('Password resets are handled by an administrator in Phase 7.', { icon: '🔐' })
                }}
                className="text-xs font-medium text-brand hover:underline"
              >
                Forgot password?
              </Link>
            </div>

            {formError && (
              <div
                role="alert"
                className="animate-fade-in mt-4 flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-300"
              >
                <TriangleAlert className="mt-0.5 size-4 shrink-0" />
                <span>{formError}</span>
              </div>
            )}

            <Button type="submit" size="lg" fullWidth loading={submitting} className="mt-5">
              {submitting ? 'Signing in…' : 'Sign in'}
              {!submitting && <ArrowRight className="size-4" />}
            </Button>

            <div className="mt-5 rounded-2xl border border-line bg-panel-2/50 p-3.5">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-fg uppercase">
                    <Sparkles className="size-3.5 text-brand" /> Demo credentials
                  </p>
                  <p className="mt-1 font-mono text-[11px] text-muted">
                    admin@smartlog.ai <span className="text-muted/50">/</span> Admin@123
                  </p>
                </div>
                <button
                  type="button"
                  onClick={fillDemo}
                  className="focus-ring shrink-0 rounded-lg border border-brand/30 bg-brand/10 px-2.5 py-1.5 text-[11px] font-semibold text-brand transition-colors hover:bg-brand/20"
                >
                  Click to fill
                </button>
              </div>
              <button
                type="button"
                onClick={continueAsViewer}
                disabled={viewerLoading || submitting}
                className="focus-ring mt-3 flex w-full items-center justify-center gap-1.5 rounded-xl border border-line bg-panel px-3 py-2 text-[11px] font-semibold text-muted transition-colors hover:border-brand/40 hover:text-fg disabled:opacity-60"
              >
                <ShieldCheck className="size-3.5" />
                {viewerLoading ? 'Opening viewer session…' : 'Continue as demo viewer (read-only)'}
              </button>
            </div>
          </form>

          <p className="animate-fade-up delay-3 mt-6 text-center text-xs text-muted">
            New to SmartLog AI?{' '}
            <Link to="/register" className="font-semibold text-brand hover:underline">
              Create an account
            </Link>
          </p>
        </div>
      </div>
    </div>
  )
}
