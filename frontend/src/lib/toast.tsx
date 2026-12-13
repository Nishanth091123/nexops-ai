import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'
import { CheckCircle2, AlertTriangle, X } from 'lucide-react'
import { cn } from './cn'
import { ApiError } from './api'

type Tone = 'success' | 'error'
interface Toast { id: number; tone: Tone; message: string }
interface ToastApi { success: (message: string) => void; error: (err: unknown) => void; failure: (message: string) => void }

const ToastContext = createContext<ToastApi | null>(null)

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    const detail = err.details.map((d) => d.issue).filter(Boolean).join(' ')
    const base = detail && err.code !== 'validation_error' ? `${err.message} ${detail}` : detail || err.message
    return err.requestId && err.status >= 500 ? `${base} (request ${err.requestId.slice(0, 8)})` : base
  }
  return 'Something went wrong. Please try again.'
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([])
  const push = useCallback((tone: Tone, message: string) => {
    const id = Date.now() + Math.random()
    setToasts((t) => [...t, { id, tone, message }].slice(-3))
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 6000)
  }, [])
  const value: ToastApi = {
    success: useCallback((m: string) => push('success', m), [push]),
    error: useCallback((e: unknown) => push('error', errorMessage(e)), [push]),
    // For messages the app wrote itself (errorMessage hides unknown errors on purpose).
    failure: useCallback((m: string) => push('error', m), [push]),
  }
  return (
    <ToastContext.Provider value={value}>
      {children}
      <div aria-live="polite" className="fixed right-4 bottom-4 z-50 flex w-96 max-w-[calc(100vw-2rem)] flex-col gap-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            role={t.tone === 'error' ? 'alert' : 'status'}
            className={cn(
              'flex items-start gap-3 rounded-card border bg-surface-2 p-3 text-sm shadow-lg',
              t.tone === 'success' ? 'border-success/40' : 'border-danger/50',
            )}
          >
            {t.tone === 'success' ? <CheckCircle2 className="size-5 shrink-0 text-success" /> : <AlertTriangle className="size-5 shrink-0 text-danger" />}
            <p className="flex-1">{t.message}</p>
            <button aria-label="Dismiss" className="text-text-muted hover:text-text" onClick={() => setToasts((x) => x.filter((y) => y.id !== t.id))}>
              <X className="size-4" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext)
  if (!ctx) throw new Error('useToast must be used inside ToastProvider')
  return ctx
}
