import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

const PromptCtx = createContext(null)

/**
 * Замена нативному prompt() — модальный ввод одной строки с валидацией.
 *
 *   const ask = usePrompt()
 *   const v = await ask({
 *     title: 'Имя списка',
 *     placeholder: 'Москва — застройщики',
 *     defaultValue: '',
 *     confirmText: 'Создать',
 *     validate: (v) => v.trim().length >= 2,
 *   })
 *   if (v == null) return  // отменили
 */
export function PromptProvider({ children }) {
  const [state, setState] = useState(null)

  const prompt = useCallback((opts) => new Promise((resolve) => {
    setState({ ...opts, resolve })
  }), [])

  const close = (val) => { state?.resolve(val); setState(null) }

  return (
    <PromptCtx.Provider value={prompt}>
      {children}
      {state && <Dialog state={state} onClose={close} />}
    </PromptCtx.Provider>
  )
}

function Dialog({ state, onClose }) {
  const { t } = useTranslation()
  const [val, setVal] = useState(state.defaultValue ?? '')
  const [touched, setTouched] = useState(false)
  const valid = state.validate ? state.validate(val) : (val ?? '').trim().length > 0

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') onClose(null)
      if (e.key === 'Enter' && !state.multiline && valid) onClose(val)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [val, valid, state.multiline])

  const Field = state.multiline ? 'textarea' : 'input'
  const danger = state.kind === 'danger'

  return (
    <div className="fixed inset-0 z-[90] flex items-center justify-center bg-black/70 backdrop-blur-sm p-4 animate-[fadeIn_0.15s_ease-out]"
         onClick={(e) => { if (e.target === e.currentTarget) onClose(null) }}>
      <div className="bg-ink-900 border border-ink-800 rounded-xl shadow-card max-w-md w-full overflow-hidden">
        <div className="p-5 space-y-3">
          <div>
            <h3 className="text-base font-semibold text-ink-100">{state.title}</h3>
            {state.message && <p className="text-sm text-ink-400 mt-1">{state.message}</p>}
          </div>
          <Field
            type={state.type || 'text'}
            value={val}
            autoFocus
            rows={state.multiline ? 4 : undefined}
            placeholder={state.placeholder || ''}
            onChange={(e) => { setVal(e.target.value); setTouched(true) }}
            className={`w-full px-3 py-2 bg-ink-950/60 border rounded-md text-sm text-ink-100 placeholder:text-ink-500 focus:outline-none ${
              touched && !valid ? 'border-rose-500/50 focus:border-rose-500' : 'border-ink-800 focus:border-brand-500'
            } ${state.multiline ? 'resize-none font-mono' : ''}`}
          />
          {state.hint && <div className="text-2xs text-ink-500">{state.hint}</div>}
        </div>
        <div className="bg-ink-950/60 px-5 py-3 flex justify-end gap-2">
          <button onClick={() => onClose(null)}
                  className="px-3 py-1.5 rounded-md bg-ink-800 hover:bg-ink-700 text-sm text-ink-200 transition-colors">
            {state.cancelText || t('common.cancel')}
          </button>
          <button onClick={() => onClose(val)}
                  disabled={!valid}
                  className={`px-3 py-1.5 rounded-md text-sm text-white font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${
                    danger ? 'bg-rose-600 hover:bg-rose-500' : 'bg-brand-600 hover:bg-brand-500'
                  }`}>
            {state.confirmText || t('common.confirm')}
          </button>
        </div>
      </div>
    </div>
  )
}

export function usePrompt() {
  const ctx = useContext(PromptCtx)
  if (!ctx) throw new Error('usePrompt must be used inside PromptProvider')
  return ctx
}
