/**
 * The only module that performs network calls. The access token lives in memory (never localStorage);
 * the refresh token is an httpOnly cookie the browser sends automatically.
 */
const BASE = '/api/v1'

export class ApiError extends Error {
  status: number
  code: string
  details: Record<string, unknown>
  constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

let accessToken: string | null = null
let refreshing: Promise<boolean> | null = null
let onSessionExpired: (() => void) | null = null

export const setAccessToken = (t: string | null) => { accessToken = t }
export const getAccessToken = () => accessToken
export const setSessionExpiredHandler = (fn: (() => void) | null) => { onSessionExpired = fn }

async function raw(path: string, init: RequestInit & { json?: unknown } = {}): Promise<Response> {
  const headers = new Headers(init.headers)
  if (init.json !== undefined) headers.set('Content-Type', 'application/json')
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)
  return fetch(BASE + path, {
    ...init, headers, credentials: 'same-origin',
    body: init.json !== undefined ? JSON.stringify(init.json) : init.body,
  })
}

async function parse<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T
  const body = await res.json().catch(() => null)
  if (!res.ok) {
    const e = body?.error
    throw new ApiError(res.status, e?.code ?? 'UNKNOWN', e?.message ?? 'Something went wrong', e?.details ?? {})
  }
  return body as T
}

/** Exchange the refresh cookie for a new access token. Concurrent callers share one request. */
export function refreshSession(): Promise<boolean> {
  refreshing ??= (async () => {
    try {
      const res = await raw('/auth/refresh', { method: 'POST' })
      if (!res.ok) { accessToken = null; return false }
      accessToken = (await res.json()).access_token
      return true
    } catch { return false } finally { refreshing = null }
  })()
  return refreshing
}

async function send(path: string, init: RequestInit & { json?: unknown }): Promise<Response> {
  let res = await raw(path, init)
  const isAuthRoute = path.startsWith('/auth/login') || path.startsWith('/auth/refresh')
  if (res.status === 401 && !isAuthRoute && accessToken) {
    if (await refreshSession()) res = await raw(path, init)
    else onSessionExpired?.()
  }
  return res
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  return parse<T>(await send(path, init))
}

/** Authenticated file download (the token lives in memory, so a plain <a href> cannot be used). */
export async function apiBlob(path: string, init: RequestInit & { json?: unknown } = {}): Promise<{ blob: Blob; headers: Headers }> {
  const res = await send(path, init)
  if (!res.ok) await parse<never>(res)
  return { blob: await res.blob(), headers: res.headers }
}
