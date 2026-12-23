import { api } from '@/lib/api'

export type Engine = 'postgresql' | 'mysql' | 'mssql'
export interface Connection {
  id: string; name: string; engine: Engine; host: string; port: number; database_name: string; username: string
  ssl_mode: string; allow_writes: boolean; max_rows: number; timeout_seconds: number; status: string
  last_checked_at: string | null; created_at: string
}
export interface ConnectionInput {
  name: string; engine: Engine; host: string; port: number; database_name: string; username: string
  password: string; ssl_mode: 'disable' | 'require' | 'verify-full'
}
export interface TestResult { ok: boolean; latency_ms: number | null; server_version: string | null; error_code: string | null; message: string | null; warnings: string[] }

export const listConnections = () => api<Connection[]>('/connections')
export const createConnection = (i: ConnectionInput) => api<Connection>('/connections', { method: 'POST', json: i })
export const deleteConnection = (id: string) => api<void>(`/connections/${id}`, { method: 'DELETE' })
export const testSaved = (id: string) => api<TestResult>(`/connections/${id}/test`, { method: 'POST' })
export const testUnsaved = (i: ConnectionInput) => {
  const { name: _name, ...rest } = i
  return api<TestResult>('/connections/test', { method: 'POST', json: rest })
}
