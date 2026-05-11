import { createContext, useContext, useState, useCallback, useEffect } from 'react'
import { CheckCircle2, AlertTriangle, Info, XCircle, X } from 'lucide-react'

const ToastCtx = createContext(null)

const ICONS = {
  success: { Icon: CheckCircle2, cls: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200' },
  error:   { Icon: XCircle,      cls: 'border-rose-500/40 bg-rose-500/10 text-rose-200' },
  warning: { Icon: AlertTriangle,cls: 'border-amber-500/40 bg-amber-500/10 text-amber-200' },
  info:    { Icon: Info,         cls: 'border-brand-500/40 bg-brand-500/10 text-brand-200' },
}

let _id = 0

export function ToastProvider({ children }) {
  const [items, setItems] = useState([])

  const push = useCallback((kind, message, opts = {}) => {
    const id = ++_id
    const ttl = opts.ttl ?? (kind === 'error' ? 6000 : 3500)
    setItems((prev) => [...prev, { id, kind, message, ttl, action: opts.action }])
    if (ttl > 0) setTimeout(() => setItems((p) => p.filter((x) => x.id !== id)), ttl)
    return id
  }, [])

  const dismiss = useCallback((id) => setItems((p) => p.filter((x) => x.id !== id)), [])

  const api = {
    success: (m, o) => push('success', m, o),
    error:   (m, o) => push('error', m, o),
    warning: (m, o) => push('warning', m, o),
    info:    (m, o) => push('info', m, o),
    dismiss,
  }

  return (
    <ToastCtx.Provider value={api}>
      {children}
      <div className="fixed top-4 right-4 z-[100] flex flex-col gap-2 max-w-sm pointer-events-none">
        {items.map((t) => {
          const { Icon, cls } = ICONS[t.kind] || ICONS.info
          return (
            <div key={t.id}
                 className={`pointer-events-auto rounded-lg border ${cls} backdrop-blur shadow-card px-3 py-2.5 flex items-start gap-2.5 min-w-[280px] animate-[slideIn_0.2s_ease-out]`}>
              <Icon size={16} className="mt-0.5 shrink-0" />
              <div className="flex-1 text-sm leading-snug">{t.message}</div>
              {t.action && (
                <button onClick={() => { t.action.onClick(); dismiss(t.id) }}
                        className="text-xs font-medium underline underline-offset-2 hover:no-underline shrink-0">
                  {t.action.label}
                </button>
              )}
              <button onClick={() => dismiss(t.id)} className="text-current/60 hover:text-current shrink-0">
                <X size={14} />
              </button>
            </div>
          )
        })}
      </div>
    </ToastCtx.Provider>
  )
}

export function useToast() {
  const ctx = useContext(ToastCtx)
  if (!ctx) throw new Error('useToast must be used inside ToastProvider')
  return ctx
}
