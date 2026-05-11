import { createContext, useContext, useState, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { AlertTriangle } from 'lucide-react'

const ConfirmCtx = createContext(null)

export function ConfirmProvider({ children }) {
  const [state, setState] = useState(null)

  const confirm = useCallback((opts) => new Promise((resolve) => {
    setState({ ...opts, resolve })
  }), [])

  const close = (val) => { state?.resolve(val); setState(null) }

  return (
    <ConfirmCtx.Provider value={confirm}>
      {children}
      {state && <Dialog state={state} onClose={close} />}
    </ConfirmCtx.Provider>
  )
}

function Dialog({ state, onClose }) {
  const { t } = useTranslation()
  const danger = state.kind === 'danger'
  return (
    <div className="fixed inset-0 z-[90] flex items-center justify-center bg-black/70 backdrop-blur-sm p-4 animate-[fadeIn_0.15s_ease-out]">
      <div className="bg-ink-900 border border-ink-800 rounded-xl shadow-card max-w-md w-full overflow-hidden">
        <div className="p-5 flex gap-3">
          <div className={`w-10 h-10 rounded-lg flex items-center justify-center shrink-0 ${
            danger ? 'bg-rose-500/15 text-rose-300' : 'bg-brand-500/15 text-brand-300'
          }`}>
            <AlertTriangle size={20} />
          </div>
          <div className="flex-1 min-w-0">
            <h3 className="text-base font-semibold text-ink-100">{state.title}</h3>
            {state.message && <p className="text-sm text-ink-400 mt-1">{state.message}</p>}
          </div>
        </div>
        <div className="bg-ink-950/60 px-5 py-3 flex justify-end gap-2">
          <button onClick={() => onClose(false)}
                  className="px-3 py-1.5 rounded-md bg-ink-800 hover:bg-ink-700 text-sm text-ink-200 transition-colors">
            {state.cancelText || t('common.cancel')}
          </button>
          <button onClick={() => onClose(true)}
                  className={`px-3 py-1.5 rounded-md text-sm text-white font-medium transition-colors ${
                    danger ? 'bg-rose-600 hover:bg-rose-500' : 'bg-brand-600 hover:bg-brand-500'
                  }`}>
            {state.confirmText || t('common.confirm')}
          </button>
        </div>
      </div>
    </div>
  )
}

export function useConfirm() {
  const ctx = useContext(ConfirmCtx)
  if (!ctx) throw new Error('useConfirm must be used inside ConfirmProvider')
  return ctx
}
