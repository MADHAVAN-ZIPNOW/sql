import { useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { refreshSession, setSessionExpiredHandler } from '@/lib/api'
import * as authApi from './api'
import type { LoginInput } from './schemas'

type Status = 'loading' | 'authenticated' | 'anonymous'
interface AuthValue {
  status: Status
  me: authApi.Me | null
  signIn: (i: LoginInput) => Promise<void>
  signOut: () => Promise<void>
  can: (permission: string) => boolean
  reload: () => Promise<void>
  switchOrganization: (organizationId: string) => Promise<void>
}

const Ctx = createContext<AuthValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>('loading')
  const [me, setMe] = useState<authApi.Me | null>(null)
  const qc = useQueryClient()

  const clear = useCallback(() => { setMe(null); setStatus('anonymous'); qc.clear() }, [qc])

  const loadMe = useCallback(async () => {
    setMe(await authApi.fetchMe())
    setStatus('authenticated')
  }, [])

  useEffect(() => {
    setSessionExpiredHandler(clear)
    let cancelled = false
    ;(async () => {
      if (await refreshSession()) { try { await loadMe(); return } catch { /* fall through */ } }
      if (!cancelled) setStatus('anonymous')
    })()
    return () => { cancelled = true; setSessionExpiredHandler(null) }
  }, [clear, loadMe])

  const value = useMemo<AuthValue>(() => ({
    status, me,
    signIn: async (i) => { await authApi.login(i); await loadMe() },
    signOut: async () => { await authApi.logout(); clear() },
    // UI hint only; the backend enforces permissions.
    can: (p) => !!me?.permissions.includes(p),
    reload: loadMe,
    switchOrganization: async (id) => { await authApi.switchOrg(id); qc.clear(); await loadMe() },
  }), [status, me, loadMe, clear, qc])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useAuth() {
  const v = useContext(Ctx)
  if (!v) throw new Error('useAuth must be used inside AuthProvider')
  return v
}
