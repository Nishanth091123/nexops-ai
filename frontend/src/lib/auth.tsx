import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, applySession, refreshSession, setSessionListener } from './api'
import type { CurrentUser, TokenResponse } from './types'

interface AuthState {
  user: CurrentUser | null
  ready: boolean
  login: (email: string, password: string) => Promise<CurrentUser>
  acceptSession: (session: TokenResponse) => void
  logout: () => Promise<void>
  setUser: (user: CurrentUser) => void
  can: (...permissions: string[]) => boolean
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<CurrentUser | null>(null)
  const [ready, setReady] = useState(false)
  const queryClient = useQueryClient()

  useEffect(() => {
    setSessionListener((session) => setUser(session?.user ?? null))
    // Restore the session after a reload using the HttpOnly refresh cookie.
    void refreshSession().finally(() => setReady(true))
  }, [])

  // Refresh the short-lived access token shortly before it expires.
  useEffect(() => {
    if (!user) return
    const timer = window.setInterval(() => void refreshSession(), 12 * 60 * 1000)
    return () => window.clearInterval(timer)
  }, [user])

  const login = useCallback(async (email: string, password: string) => {
    const session = await api.post<TokenResponse>('/auth/login', { email, password })
    applySession(session)
    return session.user
  }, [])

  const acceptSession = useCallback((session: TokenResponse) => applySession(session), [])

  const logout = useCallback(async () => {
    try {
      await api.post('/auth/logout')
    } finally {
      applySession(null)
      queryClient.clear()
    }
  }, [queryClient])

  const can = useCallback((...permissions: string[]) => !!user && permissions.some((p) => user.permissions.includes(p)), [user])

  const value = useMemo(() => ({ user, ready, login, acceptSession, logout, setUser, can }), [user, ready, login, acceptSession, logout, can])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
