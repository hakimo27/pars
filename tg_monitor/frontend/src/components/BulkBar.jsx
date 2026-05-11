import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

/**
 * Прилипающая нижняя панель массовых действий.
 * Появляется когда selection.size > 0.
 *
 *   <BulkBar selection={sel}
 *            actions={[
 *              { label: 'Удалить', variant: 'danger', icon: <Trash size={14}/>, onClick: handleBulkDel },
 *              { label: 'Включить', onClick: handleBulkEnable },
 *            ]}
 *   />
 */
export default function BulkBar({ selection, actions = [], extra }) {
  const { t } = useTranslation()
  if (!selection || selection.size === 0) return null

  return (
    <div className="fixed bottom-4 left-1/2 -translate-x-1/2 z-40 animate-[fadeIn_0.15s_ease-out]">
      <div className="flex items-center gap-2 px-3 py-2 rounded-xl border border-brand-500/30 bg-ink-900/95 backdrop-blur-md shadow-[0_4px_24px_-4px_rgb(99_102_241_/_0.4)] ring-1 ring-inset ring-brand-500/10">
        <button
          onClick={selection.clear}
          title={t('common.cancel')}
          className="p-1.5 rounded-md text-ink-400 hover:text-ink-100 hover:bg-ink-800 transition-colors"
        >
          <X size={14} />
        </button>
        <div className="text-sm">
          <span className="text-ink-100 font-semibold tabular">{selection.size}</span>
          <span className="text-ink-400 ml-1">{t('bulk.selected')}</span>
        </div>
        {extra && <div className="border-l border-ink-800 pl-2 ml-1">{extra}</div>}
        <div className="border-l border-ink-800 pl-2 ml-1 flex items-center gap-1.5">
          {actions.map((a, i) => (
            <button
              key={i}
              onClick={() => a.onClick(selection)}
              disabled={a.disabled}
              title={a.title}
              className={`px-2.5 py-1 rounded-md text-xs font-medium inline-flex items-center gap-1.5 transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${
                a.variant === 'danger'  ? 'bg-rose-700/80 hover:bg-rose-600 text-white' :
                a.variant === 'success' ? 'bg-emerald-700/80 hover:bg-emerald-600 text-white' :
                a.variant === 'warning' ? 'bg-amber-700/80 hover:bg-amber-600 text-white' :
                a.variant === 'primary' ? 'bg-brand-600 hover:bg-brand-500 text-white' :
                                          'bg-ink-800 hover:bg-ink-700 text-ink-100'
              }`}
            >
              {a.icon}
              {a.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}

/** Чекбокс ячейки в стиле проекта. */
export function SelCheckbox({ checked, onChange, indeterminate }) {
  return (
    <input
      type="checkbox"
      checked={!!checked}
      ref={(el) => { if (el) el.indeterminate = !!indeterminate }}
      onChange={onChange}
      onClick={(e) => e.stopPropagation()}
      className="accent-brand-500 cursor-pointer w-3.5 h-3.5"
    />
  )
}
