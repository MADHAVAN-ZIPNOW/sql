import { BarChart3, BookMarked, Bot, Code2, Database, History, LayoutDashboard, LayoutGrid, Network, Settings, ShieldCheck, CreditCard, Building2, Users, type LucideIcon } from 'lucide-react'

export interface NavItem { to: string; label: string; icon: LucideIcon; requires?: string }

/** `requires` hides an entry from people who could not use it: a permission code, or 'super_admin'. The API enforces it regardless. */
export const NAV: NavItem[] = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/assistant', label: 'AI SQL Assistant', icon: Bot },
  { to: '/editor', label: 'SQL Editor', icon: Code2 },
  { to: '/connections', label: 'Database Connections', icon: Database },
  { to: '/schema', label: 'Schema Explorer', icon: Network },
  { to: '/history', label: 'Query History', icon: History },
  { to: '/saved', label: 'Saved Queries', icon: BookMarked },
  { to: '/dashboards', label: 'Dashboards', icon: LayoutGrid },
  { to: '/analytics', label: 'Analytics', icon: BarChart3, requires: 'analytics:read' },
  { to: '/audit', label: 'Audit & Security', icon: ShieldCheck, requires: 'audit:read' },
  { to: '/subscription', label: 'Subscription', icon: CreditCard },
  { to: '/team', label: 'Team Management', icon: Users },
  { to: '/settings', label: 'Settings', icon: Settings },
  { to: '/admin', label: 'Platform Admin', icon: Building2, requires: 'super_admin' },
]
