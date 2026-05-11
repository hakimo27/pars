import { useTranslation } from 'react-i18next'

export default function ProgressCard({
  title, subtitle, status = 'idle',
  current = 0, total = 0,
  eta, currentItem,
  actions, children, dense = false,
}) {
  const pct = total > 0 ? Math.min(100, Math.round((current / total) * 100)) : 0
  const tones = {
    idle:    { bar: 'bg-ink-700',          dot: 'bg-ink-500',                                                 ring: 'border-ink-800' },
    running: { bar: 'bg-brand-500',        dot: 'bg-brand-500 animate-pulse shadow-[0_0_8px_rgba(99,102,241,0.7)]', ring: 'border-brand-500/30 bg-brand-500/[0.03]' },
    success: { bar: 'bg-emerald-500',      dot: 'bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.6)]',           ring: 'border-emerald-500/30 bg-emerald-500/[0.03]' },
    paused:  { bar: 'bg-amber-500',        dot: 'bg-amber-500',                                                 ring: 'border-amber-500/30 bg-amber-500/[0.03]' },
    error:   { bar: 'bg-rose-500',         dot: 'bg-rose-500',                                                  ring: 'border-rose-500/30 bg-rose-500/[0.03]' },
  }
  const tone = tones[status] || tones.idle

  return (
    <div className={`rounded-xl border ${tone.ring} shadow-card ${dense ? 'p-3' : 'p-4'}`}>
      <div className="flex items-center gap-2.5 mb-2">
        <span className={`w-2 h-2 rounded-full shrink-0 ${tone.dot}`} />
        <div className="flex-1 min-w-0">
          <div className="text-sm font-medium text-ink-100 truncate">{title}</div>
          {subtitle && <div className="text-2xs text-ink-400 mt-0.5 truncate">{subtitle}</div>}
        </div>
        {actions}
      </div>

      {total > 0 && (
        <>
          <div className="h-1.5 rounded-full bg-ink-800 overflow-hidden mb-1.5">
            <div className={`h-full ${tone.bar} transition-all duration-300`} style={{ width: `${pct}%` }} />
          </div>
          <div className="flex items-center justify-between text-2xs text-ink-400 tabular">
            <span>{current} / {total} ({pct}%)</span>
            {eta && <span>ETA {eta}</span>}
          </div>
        </>
      )}

      {currentItem && (
        <div className="text-2xs text-ink-300 truncate mt-1.5">
          <span className="text-ink-500">→ </span>{currentItem}
        </div>
      )}

      {children}
    </div>
  )
}
