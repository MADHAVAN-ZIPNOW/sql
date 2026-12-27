import { api, setAccessToken } from '@/lib/api'
import type { LoginInput, RegisterInput } from './schemas'

export interface Me {
  id: string; email: string; full_name: string; email_verified: boolean; mfa_enabled: boolean
  is_super_admin: boolean; active_organization_id: string | null
  organizations: { id: string; name: string; slug: string; role: string }[]
  permissions: string[]
}

export async function login(input: LoginInput) {
  const body = { email: input.email, password: input.password, mfa_code: input.mfa_code || undefined }
  const r = await api<{ access_token: string }>('/auth/login', { method: 'POST', json: body })
  setAccessToken(r.access_token)
}
export const register = (i: RegisterInput) =>
  api<{ message: string }>('/auth/register', {
    method: 'POST',
    json: { email: i.email, password: i.password, full_name: i.full_name, organization_name: i.organization_name || undefined },
  })
export const fetchSignInOptions = () => api<{ microsoft: boolean; password: boolean }>('/auth/config')
export const fetchMe = () => api<Me>('/auth/me')
export const logout = async () => { await api<void>('/auth/logout', { method: 'POST' }).catch(() => {}); setAccessToken(null) }
export const forgotPassword = (email: string) => api<{ message: string }>('/auth/forgot-password', { method: 'POST', json: { email } })
export const resetPassword = (token: string, new_password: string) =>
  api<{ message: string }>('/auth/reset-password', { method: 'POST', json: { token, new_password } })
export const verifyEmail = (token: string) => api<{ message: string }>('/auth/verify-email', { method: 'POST', json: { token } })
export async function switchOrg(organizationId: string) {
  const r = await api<{ access_token: string }>('/auth/switch-org', { method: 'POST', json: { organization_id: organizationId } })
  setAccessToken(r.access_token)
}
