import { useEffect } from 'react'
import { X } from 'lucide-react'

export default function Modal({ title, subtitle, children, onClose, wide, footer }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose?.() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="fixed inset-0 z-[80] bg-black/70 backdrop-blur-sm flex items-center justify-center p-4 animate-[fadeIn_0.15s_ease-out]"
         onClick={(e) => { if (e.target === e.currentTarget) onClose?.() }}>
      <div className={`bg-ink-900 border border-ink-800 rounded-xl shadow-card w-full ${wide ? 'max-w-4xl' : 'max-w-lg'} max-h-[90vh] flex flex-col overflow-hidden`}>
        <div className="px-5 py-4 border-b border-ink-800 flex items-start gap-3">
          <div className="flex-1 min-w-0">
            <h2 className="text-base font-semibold text-ink-100 leading-tight">{title}</h2>
            {subtitle && <p className="text-2xs text-ink-400 mt-1">{subtitle}</p>}
          </div>
          <button onClick={onClose} className="p-1 rounded-md text-ink-500 hover:text-ink-200 hover:bg-ink-800 transition-colors">
            <X size={18} />
          </button>
        </div>

        <div className="flex-1 overflow-auto p-5 space-y-4">
          {children}
        </div>

        {footer && <div className="px-5 py-3 border-t border-ink-800 bg-ink-950/40 flex items-center gap-2 justify-end">{footer}</div>}
      </div>
    </div>
  )
}
