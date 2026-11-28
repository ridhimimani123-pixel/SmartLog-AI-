import { BrainCircuit, ShieldCheck, Zap } from 'lucide-react'
import { Logo } from '../ui/Logo'

const FEATURES = [
  {
    icon: ShieldCheck,
    title: 'Confidence-aware triage',
    body: 'Every prediction carries a calibrated confidence band, so High, Medium and Low never blur together.',
  },
  {
    icon: Zap,
    title: 'Hybrid by design',
    body: 'Regex rules, SBERT embeddings and an LLM escalation stage agree — or hand off — inside one pipeline.',
  },
  {
    icon: BrainCircuit,
    title: 'Built for real noise',
    body: 'OOD detection, abstention and human feedback keep unknown incidents visible instead of guessed.',
  },
]

const NODES = [
  { x: 58, y: 132, r: 3 },
  { x: 152, y: 72, r: 2.4 },
  { x: 208, y: 168, r: 3.4 },
  { x: 96, y: 232, r: 2.6 },
  { x: 268, y: 74, r: 2.2 },
  { x: 320, y: 214, r: 3 },
  { x: 400, y: 120, r: 2.6 },
  { x: 448, y: 236, r: 2.2 },
  { x: 372, y: 300, r: 2.8 },
  { x: 168, y: 330, r: 2.4 },
  { x: 246, y: 268, r: 2.2 },
]

const EDGES: [number, number][] = [
  [0, 1],
  [1, 2],
  [0, 3],
  [2, 4],
  [2, 5],
  [4, 5],
  [5, 6],
  [6, 7],
  [5, 8],
  [3, 9],
  [9, 10],
  [10, 5],
  [1, 4],
]

export function AuthAside() {
  return (
    <aside className="relative hidden overflow-hidden bg-[#050912] lg:flex lg:flex-col">
      {/* layered gradients */}
      <div className="absolute inset-0 bg-[radial-gradient(120%_90%_at_15%_0%,rgba(34,211,238,0.18),transparent_55%),radial-gradient(90%_80%_at_90%_100%,rgba(99,102,241,0.28),transparent_60%)]" />
      <div className="animate-blob absolute -top-32 -left-24 size-[26rem] rounded-full bg-cyan-500/20 blur-[110px]" />
      <div className="animate-blob absolute -right-28 bottom-0 size-[30rem] rounded-full bg-indigo-600/25 blur-[120px] [animation-delay:6s]" />

      {/* grid */}
      <div
        className="absolute inset-0 opacity-[0.14]"
        style={{
          backgroundImage:
            'linear-gradient(to right, rgba(255,255,255,0.55) 1px, transparent 1px), linear-gradient(to bottom, rgba(255,255,255,0.55) 1px, transparent 1px)',
          backgroundSize: '56px 56px',
          maskImage: 'radial-gradient(ellipse at 40% 40%, black 35%, transparent 78%)',
          WebkitMaskImage: 'radial-gradient(ellipse at 40% 40%, black 35%, transparent 78%)',
        }}
      />

      {/* network */}
      <svg
        viewBox="0 0 520 420"
        className="absolute inset-0 h-full w-full opacity-70"
        aria-hidden
        preserveAspectRatio="xMidYMid slice"
      >
        <defs>
          <linearGradient id="edge" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#22d3ee" stopOpacity="0.55" />
            <stop offset="100%" stopColor="#6366f1" stopOpacity="0.25" />
          </linearGradient>
        </defs>
        {EDGES.map(([a, b], index) => (
          <line
            key={index}
            x1={NODES[a].x}
            y1={NODES[a].y}
            x2={NODES[b].x}
            y2={NODES[b].y}
            stroke="url(#edge)"
            strokeWidth="1"
            className="animate-dash"
            style={{ animationDelay: `${index * 0.4}s` }}
          />
        ))}
        {NODES.map((node, index) => (
          <circle
            key={index}
            cx={node.x}
            cy={node.y}
            r={node.r}
            fill={index % 3 === 1 ? '#a78bfa' : '#22d3ee'}
            style={{ animation: `sl-pulse-node ${4 + (index % 4)}s ease-in-out ${index * 0.35}s infinite` }}
          />
        ))}
      </svg>

      <div className="relative z-10 flex h-full flex-col justify-between p-12 xl:p-16">
        <div className="animate-fade-up">
          <Logo size="md" />
        </div>

        <div className="max-w-xl">
          <p className="animate-fade-up delay-1 mb-4 inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/5 px-3 py-1 text-[11px] font-medium tracking-wide text-cyan-200/90">
            <span className="size-1.5 animate-pulse rounded-full bg-cyan-300" />
            Hybrid AI incident classification
          </p>
          <h1 className="animate-fade-up delay-2 text-4xl leading-[1.12] font-extrabold tracking-tight text-white xl:text-[2.9rem]">
            Turn noisy logs into
            <span className="bg-gradient-to-r from-cyan-300 via-sky-300 to-indigo-300 bg-clip-text text-transparent">
              {' '}
              clear, actionable incidents.
            </span>
          </h1>
          <p className="animate-fade-up delay-3 mt-5 max-w-lg text-sm leading-relaxed text-slate-300/90">
            SmartLog AI reads enterprise log streams, classifies each line with a calibrated hybrid
            pipeline, correlates bursts into incidents and explains every decision.
          </p>

          <ul className="mt-9 space-y-5">
            {FEATURES.map(({ icon: Icon, title, body }, index) => (
              <li
                key={title}
                className={`animate-fade-up delay-${index + 3} flex gap-3.5`}
              >
                <span className="mt-0.5 grid size-9 shrink-0 place-items-center rounded-xl border border-white/10 bg-white/5 text-cyan-300">
                  <Icon className="size-4" />
                </span>
                <div>
                  <p className="text-sm font-semibold text-white">{title}</p>
                  <p className="mt-0.5 max-w-md text-[13px] leading-relaxed text-slate-400">{body}</p>
                </div>
              </li>
            ))}
          </ul>
        </div>

        <div className="animate-fade-up delay-5 flex flex-wrap items-center gap-x-8 gap-y-3 border-t border-white/10 pt-6 text-[11px] font-medium tracking-wide text-slate-400 uppercase">
          <span>9 incident categories</span>
          <span>45+ rule patterns</span>
          <span>4-stage pipeline</span>
        </div>
      </div>
    </aside>
  )
}
