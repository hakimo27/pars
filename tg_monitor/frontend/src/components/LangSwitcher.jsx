import { useTranslation } from 'react-i18next'
import { SUPPORTED } from '../i18n.js'

export default function LangSwitcher({ compact = false }) {
  const { i18n } = useTranslation()
  const current = i18n.language?.split('-')[0] || 'ru'
  return (
    <div
      role="group"
      aria-label="Language"
      className={`flex items-center gap-0.5 p-0.5 rounded-md border border-ink-800 bg-ink-950/60 ${compact ? '' : 'w-full'}`}
    >
      {SUPPORTED.map((l) => {
        const active = current === l.code
        return (
          <button
            key={l.code}
            type="button"
            onClick={() => i18n.changeLanguage(l.code)}
            title={l.label}
            aria-pressed={active}
            className={`flex-1 text-[10px] font-semibold uppercase tracking-wider px-1.5 py-1 rounded transition-colors ${
              active
                ? 'bg-brand-500/20 text-brand-200 ring-1 ring-inset ring-brand-500/30'
                : 'text-ink-400 hover:text-ink-100 hover:bg-ink-800/60'
            }`}
          >
            {l.code}
          </button>
        )
      })}
    </div>
  )
}
