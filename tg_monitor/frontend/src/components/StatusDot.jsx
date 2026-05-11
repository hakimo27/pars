const COLORS = {
  online:     'bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.6)]',
  connecting: 'bg-amber-400 animate-pulse',
  flood:      'bg-amber-400',
  banned:     'bg-rose-500',
  tg_blocked: 'bg-rose-500',
  error:      'bg-rose-500',
  offline:    'bg-ink-500',
}

export default function StatusDot({ status = 'offline', size = 'sm' }) {
  const cls = COLORS[status] || COLORS.offline
  const dim = size === 'xs' ? 'w-1.5 h-1.5' : size === 'md' ? 'w-2.5 h-2.5' : 'w-2 h-2'
  return <span className={`inline-block rounded-full ${dim} ${cls}`} title={status} />
}
