import { api } from '@/lib/api'

function qs(p: object): string {
  const u = new URLSearchParams()
  for (const [k, v] of Object.entries(p)) if (v !== undefined && v !== '' && v !== null) u.set(k, String(v))
  const s = u.toString()
  return s ? `?${s}` : ''
}

// ---------- subscription ----------
export interface Plan { code: string; name: string; price_cents: number; limits: Record<string, number> }
export interface UsageLine { key: string; label: string; used: number; limit: number | null }
export interface Subscription { plan: Plan; status: string; period_start: string; usage: UsageLine[]; payment_provider: string | null }
export const listPlans = () => api<Plan[]>('/subscriptions/plans')
export const getSubscription = () => api<Subscription>('/subscriptions/current')
export const changePlan = (plan_code: string) => api<Subscription>('/subscriptions/change-plan', { method: 'POST', json: { plan_code } })

// ---------- analytics ----------
export interface Totals { queries: number; succeeded: number; failed: number; blocked: number; success_rate: number | null; avg_duration_ms: number | null; ai_generated: number }
export interface DayPoint { day: string; success: number; error: number; timeout: number; blocked: number }
export interface NamedCount { name: string; count: number }
export interface Analytics { days: number; totals: Totals; daily: DayPoint[]; by_source: NamedCount[]; by_connection: NamedCount[]; top_users: NamedCount[] | null }
export interface UsageMetric { metric: string; label: string; this_month: number; last_month: number }
export interface MonitorItem { id: string; created_at: string; user_name: string; connection_name: string; status: string; error_code: string | null; duration_ms: number | null; sql_text: string }
export interface Monitor { days: number; slowest: MonitorItem[]; failing: MonitorItem[] }
export const getAnalytics = (days: number) => api<Analytics>(`/analytics/dashboard${qs({ days })}`)
export const getUsage = () => api<{ month: string; metrics: UsageMetric[] }>('/analytics/usage')
export const getMonitor = (days: number) => api<Monitor>(`/analytics/query-monitor${qs({ days })}`)

// ---------- audit & security ----------
export interface AuditItem {
  id: string; created_at: string; action: string; actor_id: string | null; actor_name: string | null; resource_type: string | null
  resource_id: string | null; ip: string | null; user_agent: string | null; request_id: string | null; metadata: Record<string, unknown>
}
export interface SecurityItem { id: string; created_at: string; type: string; severity: 'info' | 'warning' | 'critical'; user_id: string | null; user_name: string | null; details: Record<string, unknown> }
export interface Feed<T> { items: T[]; next_cursor: string | null }
export interface AuditParams { action?: string; since?: string; until?: string; cursor?: string; limit?: number }
export interface SecurityParams { type?: string; severity?: string; since?: string; until?: string; cursor?: string; limit?: number }
export const listAudit = (p: AuditParams) => api<Feed<AuditItem>>(`/admin/audit-logs${qs(p)}`)
export const listAuditActions = () => api<string[]>('/admin/audit-logs/actions')
export const listSecurity = (p: SecurityParams) => api<Feed<SecurityItem>>(`/admin/security-events${qs(p)}`)
export const listSecurityTypes = () => api<string[]>('/admin/security-events/types')

// ---------- platform ----------
export interface PlatformOrg { id: string; name: string; slug: string; owner_email: string; created_at: string; plan: string; members: number; connections: number; queries_this_month: number; ai_this_month: number }
export interface PlatformUser { id: string; email: string; full_name: string; is_active: boolean; email_verified: boolean; is_super_admin: boolean; organizations: number; last_login_at: string | null; created_at: string }
export interface PlatformSummary { organizations: number; users: number; active_users_30d: number; queries_this_month: number; ai_requests_this_month: number; ai_tokens_this_month: number; plans: NamedCount[] }
export const getPlatformSummary = () => api<PlatformSummary>('/admin/platform/summary')
export const listPlatformOrgs = (p: { q?: string; limit: number; offset: number }) => api<{ items: PlatformOrg[]; total: number }>(`/admin/platform/organizations${qs(p)}`)
export const listPlatformUsers = (p: { q?: string; limit: number; offset: number }) => api<{ items: PlatformUser[]; total: number }>(`/admin/platform/users${qs(p)}`)
export const setUserActive = (id: string, is_active: boolean) => api<void>(`/admin/platform/users/${id}`, { method: 'PATCH', json: { is_active } })
