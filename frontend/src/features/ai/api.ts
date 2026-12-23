import { api, ApiError } from '@/lib/api'

export interface AIResult {
  connection_id: string; task: 'generate' | 'explain' | 'optimize' | 'fix'
  sql: string | null; explanation: string; assumptions: string[]; suggestions: string[]; tables_used: string[]
  is_read_only: boolean; warnings: string[]
  usage: { model: string; input_tokens: number; output_tokens: number }
  context: { tables_in_prompt: number; total_tables: number; narrowed: boolean }
}
export interface HistoryTurn { role: 'user' | 'assistant'; content: string }

const post = <T>(id: string, path: string, body: unknown) =>
  api<T>(`/connections/${id}/ai/${path}`, { method: 'POST', json: body })

export const generateSql = (id: string, question: string, history: HistoryTurn[]) => post<AIResult>(id, 'generate', { question, history })
export const explainSql = (id: string, sql: string) => post<AIResult>(id, 'explain', { sql })
export const optimizeSql = (id: string, sql: string) => post<AIResult>(id, 'optimize', { sql })
export interface ChatMessage {
  id: string; role: 'user' | 'assistant'; task: AIResult['task']; content: string; question: string | null
  result: AIResult | null; created_at: string
}
/** The signed-in user's saved conversation with the assistant on one connection (stored in the database). */
export const getChat = (id: string) => api<ChatMessage[]>(`/connections/${id}/ai/chat`)
export const clearChat = (id: string) => api<void>(`/connections/${id}/ai/chat`, { method: 'DELETE' })
export const fixSql = (id: string, sql: string, error: string) => post<AIResult>(id, 'fix', { sql, error })

/** Message for the user; never exposes server internals (the backend already sanitizes them). */
export const isQuotaError = (e: unknown) => e instanceof ApiError && e.code === 'QUOTA_EXCEEDED'

export function aiErrorMessage(e: unknown): string {
  if (!(e instanceof ApiError)) return 'Something went wrong. Please try again.'
  if (e.code === 'AI_UNAVAILABLE' && e.details.reason === 'not_configured')
    return 'The AI assistant is not configured on this server. Ask an administrator to set the Anthropic API key.'
  if (e.status === 429) return 'You are sending requests too quickly. Please wait a moment.'
  if (e.status === 403) return 'You do not have permission to use the AI assistant.'
  return e.message
}

/** How a finished answer is replayed to the model as conversation history (mirrors the backend's output contract). */
export const assistantTurn = (r: AIResult): HistoryTurn => ({ role: 'assistant', content: JSON.stringify({ sql: r.sql, explanation: r.explanation }) })
