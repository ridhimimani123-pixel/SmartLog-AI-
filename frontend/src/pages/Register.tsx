import { useState, type FormEvent } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { ArrowRight, LockKeyhole, Mail, TriangleAlert, UserRound } from 'lucide-react'
import { AuthAside } from '../components/auth/AuthAside'
import { Button } from '../components/ui/Button'
import { Input, PasswordInput } from '../components/ui/Input'
import { Logo } from '../components/ui/Logo'
import { cn } from '../lib/cn'
import { passwordStrength } from '../lib/format'
import { useAuthStore } from '../store/auth'

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

interface Errors {
  fullName?: string
  email?: string
  password?: string
  confirm?: string
}

export default function Register() {
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [terms, setTerms] = useState(false)
  const [errors, setErrors] = useState<Errors>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const register = useAuthStore((s) => s.register)
  const user = useAuthStore((s) => s.user)
  const navigate = useNavigate()
  const strength = passwordStrength(password)

  if (user) return <Navigate to="/dashboard" replace />

  const validate = () => {
    const next: Errors = {}
    if (!fullName.trim()) next.fullName = 'Your name is required.'
    else if (fullName.trim().length < 2) next.fullName = 'Use at least 2 characters.'
    if (!email.trim()) next.email = 'Email is required.'
    else if (!EMAIL_RE.test(email.trim())) next.email = 'Enter a valid email address.'
    if (!password) next.password = 'Password is required.'
    else if (password.length < 8) next.password = 'Use at least 8 characters.'
    else if (password.length > 72) next.password = 'Use 72 characters or fewer.'
    if (!confirm) next.confirm = 'Confirm your password.'
    else if (confirm !== password) next.confirm = 'Passwords do not match.'
    if (!terms) next.confirm = next.confirm ?? 'Accept the demo terms to continue.'
    setErrors(next)
    return Object.keys(next).length === 0
  }

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    setFormError(null)
    if (!validate()) return
    setSubmitting(true)
    try {
      const created = await register(fullName, email, password, true)
      toast.success(`Account created — welcome, ${created.full_name.split(' ')[0]}`, { icon: '🎉' })
      navigate('/dashboard', { replace: true })
    } catch (error) {
      setFormError(error instanceof Error ? error.message : 'Unable to create your account right now.')
    } finally {
      setSubmitting(false)
    }
  }

  const barColors = ['bg-line', 'bg-rose-400', 'bg-amber-400', 'bg-sky-400', 'bg-emerald-400']

  return (
    <div className="grid min-h-screen bg-bg lg:grid-cols-[1.05fr_1fr]">
      <AuthAside />

      <div className="relative flex min-h-screen flex-col justify-center px-5 py-10 sm:px-10">
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(90%_60%_at_80%_0%,rgba(34,211,238,0.1),transparent_60%)]" />

        <div className="relative mx-auto w-full max-w-[27rem]">
          <div className="animate-fade-up mb-8 flex items-center justify-between lg:hidden">
            <Logo size="md" />
            <Link to="/login" className="text-xs font-semibold text-brand hover:underline">
              Sign in
            </Link>
          </div>

          <div className="animate-fade-up delay-1">
            <p className="text-[11px] font-semibold tracking-[0.18em] text-brand uppercase">
              Create your workspace
            </p>
            <h2 className="mt-2 text-[1.75rem] font-extrabold tracking-tight text-fg">Get started</h2>
            <p className="mt-1.5 text-sm text-muted">
              New accounts join as <span className="font-semibold text-fg">viewers</span>. An admin can promote you
              to analyst.
            </p>
          </div>

          <form
            onSubmit={handleSubmit}
            noValidate
            className="animate-fade-up delay-2 glass mt-6 rounded-3xl p-6 shadow-[0_30px_80px_-40px_rgba(2,8,23,0.9)] sm:p-7"
          >
            <div className="space-y-4">
              <Input
                label="Full name"
                autoComplete="name"
                placeholder="Ridhi Mimani"
                value={fullName}
                onChange={(e) => {
                  setFullName(e.target.value)
                  if (errors.fullName) setErrors((prev) => ({ ...prev, fullName: undefined }))
                }}
                error={errors.fullName}
                leftIcon={<UserRound className="size-4" />}
                disabled={submitting}
              />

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

              <div>
                <PasswordInput
                  label="Password"
                  autoComplete="new-password"
                  placeholder="At least 8 characters"
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value)
                    if (errors.password) setErrors((prev) => ({ ...prev, password: undefined }))
                  }}
                  error={errors.password}
                  leftIcon={<LockKeyhole className="size-4" />}
                  disabled={submitting}
                />
                {password && (
                  <div className="mt-2">
                    <div className="flex gap-1.5">
                      {[1, 2, 3, 4].map((step) => (
                        <span
                          key={step}
                          className={cn(
                            'h-1 flex-1 rounded-full transition-colors duration-300',
                            strength.score >= step ? barColors[strength.score] : 'bg-line',
                          )}
                        />
                      ))}
                    </div>
                    <p className="mt-1 text-[11px] text-muted">
                      Strength: <span className="font-semibold text-fg">{strength.label}</span> · mix upper/lower
                      case, a number and a symbol.
                    </p>
                  </div>
                )}
              </div>

              <PasswordInput
                label="Confirm password"
                autoComplete="new-password"
                placeholder="Repeat your password"
                value={confirm}
                onChange={(e) => {
                  setConfirm(e.target.value)
                  if (errors.confirm) setErrors((prev) => ({ ...prev, confirm: undefined }))
                }}
                error={errors.confirm}
                leftIcon={<LockKeyhole className="size-4" />}
                disabled={submitting}
              />
            </div>

            <label className="mt-5 flex cursor-pointer items-start gap-2.5 text-[11px] leading-relaxed text-muted select-none">
              <input
                type="checkbox"
                checked={terms}
                onChange={(e) => {
                  setTerms(e.target.checked)
                  if (errors.confirm === 'Accept the demo terms to continue.') {
                    setErrors((prev) => ({ ...prev, confirm: undefined }))
                  }
                }}
                className="focus-ring mt-0.5 size-4 rounded border-line accent-[var(--sl-brand)]"
              />
              I understand this is an academic demo and seeded data may be reset by an administrator.
            </label>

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
              {submitting ? 'Creating account…' : 'Create account'}
              {!submitting && <ArrowRight className="size-4" />}
            </Button>
          </form>

          <p className="animate-fade-up delay-3 mt-6 text-center text-xs text-muted">
            Already have an account?{' '}
            <Link to="/login" className="font-semibold text-brand hover:underline">
              Sign in
            </Link>
          </p>
        </div>
      </div>
    </div>
  )
}
