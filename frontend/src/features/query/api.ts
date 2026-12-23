import { api, ApiError } from '@/lib/api'

export interface Issue { code: string; message: string }
export interface Validation { valid: boolean; kind: string | null; errors: Issue[]; warnings: string[]; tables: string[] }
export interface QueryResult {
  connection_id: string; columns: { name: string; type: string }[]; rows: unknown[][]
  row_count: number; truncated: boolean; truncated_reason: 'row_limit' | 'size_limit' | null
  max_rows: number; duration_ms: number; warnings: string[]
}

export const validateSql = (id: string, sql: string) => api<Validation>(`/connections/${id}/query/validate`, { method: 'POST', json: { sql } })
/** `meta` only labels the run in the user's history (AI-generated vs typed); it has no effect on validation. */
export const executeSql = (id: string, sql: string, meta?: { source: 'ai' | 'manual'; question?: string | null }) =>
  api<QueryResult>(`/connections/${id}/query/execute`, { method: 'POST', json: meta?.source === 'ai' ? { sql, source: 'ai', question: meta.question ?? null } : { sql } })

export interface QueryProblem { kind: 'rejected' | 'failed' | 'timeout' | 'quota' | 'other'; message: string; issues: Issue[] }

/** Turns an execution error into something the editor can show; DB messages are already sanitized by the backend. */
export function describeQueryError(e: unknown): QueryProblem {
  if (!(e instanceof ApiError)) return { kind: 'other', message: 'Something went wrong. Please try again.', issues: [] }
  if (e.code === 'QUERY_REJECTED') {
    const issues = (e.details.issues as Issue[] | undefined) ?? []
    return { kind: 'rejected', message: 'This query was blocked by the safety checks and was not run.', issues }
  }
  if (e.code === 'QUERY_FAILED') return { kind: 'failed', message: e.message, issues: [] }
  if (e.code === 'QUOTA_EXCEEDED') return { kind: 'quota', message: e.message, issues: [] }
  if (e.code === 'QUERY_TIMEOUT') return { kind: 'timeout', message: e.message, issues: [] }
  if (e.code === 'DB_UNAVAILABLE') return { kind: 'other', message: 'Could not reach the database. Check the connection and try again.', issues: [] }
  if (e.status === 429) return { kind: 'other', message: 'You are running queries too quickly. Please wait a moment.', issues: [] }
  if (e.status === 403) return { kind: 'other', message: 'You do not have permission to run queries.', issues: [] }
  return { kind: 'other', message: e.message, issues: [] }
}

/** Render a cell for display only (the backend sends JSON-safe values; big numbers arrive as strings). */
export function formatCell(v: unknown): string {
  if (v === null || v === undefined) return 'NULL'
  if (typeof v === 'object') return JSON.stringify(v)
  return String(v)
}
