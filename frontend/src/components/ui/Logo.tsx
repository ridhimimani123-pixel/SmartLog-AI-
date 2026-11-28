import { cn } from '../../lib/cn'

export function Logo({
  size = 'md',
  withWordmark = true,
  className,
}: {
  size?: 'sm' | 'md' | 'lg'
  withWordmark?: boolean
  className?: string
}) {
  const box = size === 'lg' ? 'size-12 rounded-2xl' : size === 'sm' ? 'size-8 rounded-xl' : 'size-10 rounded-xl'
  const icon = size === 'lg' ? 'size-6' : size === 'sm' ? 'size-4' : 'size-5'
  const text = size === 'lg' ? 'text-2xl' : size === 'sm' ? 'text-sm' : 'text-base'

  return (
    <div className={cn('flex items-center gap-2.5', className)}>
      <div
        className={cn(
          'relative grid shrink-0 place-items-center bg-gradient-to-br from-brand via-cyan-400 to-accent shadow-lg shadow-accent/30',
          box,
        )}
      >
        <svg viewBox="0 0 24 24" className={cn('text-[#04121a]', icon)} fill="none" aria-hidden>
          <path
            d="M2 15h4l2.2-6.5L11 19l2.4-7.6L15 15h7"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </div>
      {withWordmark && (
        <div className="leading-tight">
          <div className={cn('font-extrabold tracking-tight text-fg', text)}>
            SmartLog <span className="bg-gradient-to-r from-brand to-accent bg-clip-text text-transparent">AI</span>
          </div>
          {size !== 'sm' && (
            <div className="text-[10px] font-medium tracking-[0.18em] text-muted uppercase">
              Incident intelligence
            </div>
          )}
        </div>
      )}
    </div>
  )
}
