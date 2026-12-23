import { api } from '@/lib/api'

export const ROLES = ['org_admin', 'db_admin', 'developer', 'analyst', 'viewer'] as const
export type Role = (typeof ROLES)[number]
export interface Member { user_id: string; email: string; full_name: string; role: Role; status: string }
export interface Invitation { id: string; email: string; role: Role; expires_at: string }

export const listMembers = (org: string) => api<Member[]>(`/organizations/${org}/members`)
export const changeRole = (org: string, uid: string, role: Role) => api<Member>(`/organizations/${org}/members/${uid}`, { method: 'PATCH', json: { role } })
export const removeMember = (org: string, uid: string) => api<void>(`/organizations/${org}/members/${uid}`, { method: 'DELETE' })
export const listInvitations = (org: string) => api<Invitation[]>(`/organizations/${org}/invitations`)
export const invite = (org: string, email: string, role: Role) => api<Invitation>(`/organizations/${org}/invitations`, { method: 'POST', json: { email, role } })
export const revokeInvitation = (org: string, id: string) => api<void>(`/organizations/${org}/invitations/${id}`, { method: 'DELETE' })
export const updateOrg = (org: string, name: string) => api<{ id: string; name: string }>(`/organizations/${org}`, { method: 'PATCH', json: { name } })
export const acceptInvite = (token: string) => api<{ id: string; name: string }>('/invitations/accept', { method: 'POST', json: { token } })
