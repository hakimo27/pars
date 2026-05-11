import { useTranslation } from 'react-i18next'
import { Sparkles } from 'lucide-react'
import PageHeader from './PageHeader.jsx'

export default function SoonPage({ titleKey, subtitleKey, icon: Icon = Sparkles, features = [] }) {
  const { t } = useTranslation()
  return (
    <div className="space-y-4">
      <PageHeader title={t(titleKey)} subtitle={t(subtitleKey)} badge={t('common.soon')} />
      <div className="rounded-xl border border-ink-800 bg-ink-900/40 p-8 text-center max-w-2xl mx-auto">
        <div className="w-16 h-16 mx-auto rounded-2xl bg-gradient-to-br from-brand-500/20 to-brand-700/20 border border-brand-500/30 flex items-center justify-center text-brand-300 mb-4">
          <Icon size={28} strokeWidth={1.8} />
        </div>
        <h2 className="text-lg font-semibold text-ink-100">{t(titleKey)}</h2>
        <p className="text-sm text-ink-400 mt-2">{t('common.soonHint')}</p>
        {features.length > 0 && (
          <div className="mt-6 grid sm:grid-cols-2 gap-2 text-left">
            {features.map((f) => (
              <div key={f} className="rounded-lg border border-ink-800 bg-ink-950/40 px-3 py-2 text-2xs text-ink-300">
                <span className="text-brand-400 mr-2">→</span>{t(f)}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
