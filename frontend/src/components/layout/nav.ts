import {
  Activity,
  BellRing,
  BrainCircuit,
  Gauge,
  Globe,
  LayoutDashboard,
  MessagesSquare,
  PlayCircle,
  Radar,
  Settings,
  Siren,
  UploadCloud,
  type LucideIcon,
} from 'lucide-react'
import type { Role } from '../../types/api'

export interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  /** Roles allowed to see the item. Omitted = every signed-in role. */
  roles?: Role[]
  phase: string
}

export const NAV_ITEMS: NavItem[] = [
  { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard, phase: 'Phase 5' },
  { to: '/live', label: 'Live Monitor', icon: Activity, phase: 'Phase 5' },
  { to: '/playground', label: 'Playground', icon: BrainCircuit, phase: 'Phase 5' },
  { to: '/upload', label: 'Upload', icon: UploadCloud, phase: 'Phase 6' },
  {
    to: '/web-import',
    label: 'Web Import',
    icon: Globe,
    roles: ['admin', 'analyst'],
    phase: 'Phase 7a',
  },
  { to: '/incidents', label: 'Incidents', icon: Siren, phase: 'Phase 6' },
  { to: '/anomalies', label: 'Anomalies', icon: Radar, phase: 'Phase 6' },
  { to: '/models', label: 'Model Performance', icon: Gauge, phase: 'Phase 6' },
  { to: '/alerts', label: 'Alerts', icon: BellRing, phase: 'Phase 7b' },
  { to: '/ask', label: 'Ask SmartLog', icon: MessagesSquare, phase: 'Phase 7b' },
  { to: '/demo', label: 'Demo Mode', icon: PlayCircle, phase: 'Phase 7b' },
  { to: '/settings', label: 'Settings', icon: Settings, phase: 'Phase 7b' },
]

export function navForRole(role: Role | undefined): NavItem[] {
  if (!role) return []
  return NAV_ITEMS.filter((item) => !item.roles || item.roles.includes(role))
}
