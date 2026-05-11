import { useTranslation } from 'react-i18next'

const SPECS = {
  user:       { icon: '👤', cls: 'text-amber-300 border-amber-500/30 bg-amber-500/10', key: 'user' },
  group:      { icon: '👥', cls: 'text-emerald-300 border-emerald-500/30 bg-emerald-500/10', key: 'group' },
  supergroup: { icon: '🏘',  cls: 'text-violet-300 border-violet-500/30 bg-violet-500/10', key: 'supergroup' },
  channel:    { icon: '📢', cls: 'text-sky-300 border-sky-500/30 bg-sky-500/10', key: 'channel' },
  unknown:    { icon: '·',  cls: 'text-ink-400 border-ink-700 bg-ink-800/40', key: 'unknown' },
}

export default function ChatTypeBadge({ type, withLabel = true, size = 'sm' }) {
  const { t } = useTranslation()
  const spec = SPECS[type] || SPECS.unknown
  const sizing = size === 'xs' ? 'text-2xs px-1.5 py-0' : 'text-2xs px-2 py-0.5'
  return (
    <span className={`pill ${sizing} ${spec.cls}`} title={t(`chatType.${spec.key}`)}>
      <span aria-hidden>{spec.icon}</span>
      {withLabel && <span>{t(`chatType.${spec.key}`)}</span>}
    </span>
  )
}
