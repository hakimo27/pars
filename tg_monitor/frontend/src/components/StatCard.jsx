export default function StatCard({ label, value, hint, accent = 'default', icon, trend }) {
  const accents = {
    default: 'text-ink-100',
    brand:   'text-brand-400',
    success: 'text-emerald-400',
    warning: 'text-amber-400',
    danger:  'text-rose-400',
    info:    'text-sky-400',
  }
  return (
    <div className="rounded-xl border border-ink-800 bg-ink-900/60 p-4 shadow-card hover:border-ink-700 transition-colors">
      <div className="flex items-start justify-between gap-2">
        <div className="text-2xs uppercase tracking-wider text-ink-400 font-medium">{label}</div>
        {icon && <div className="text-ink-500">{icon}</div>}
      </div>
      <div className={`mt-2 text-2xl font-semibold tabular ${accents[accent] || accents.default}`}>
        {value ?? '—'}
      </div>
      {(hint || trend) && (
        <div className="mt-1 flex items-center gap-2 text-2xs text-ink-400">
          {trend && (
            <span className={trend.dir === 'up' ? 'text-emerald-400' : trend.dir === 'down' ? 'text-rose-400' : 'text-ink-400'}>
              {trend.dir === 'up' ? '↗' : trend.dir === 'down' ? '↘' : '·'} {trend.value}
            </span>
          )}
          {hint && <span>{hint}</span>}
        </div>
      )}
    </div>
  )
}
