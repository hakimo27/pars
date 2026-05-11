import { useTranslation } from 'react-i18next'
import useSocketStatus from '../hooks/useSocketStatus.js'

/**
 * Унифицированный live/offline индикатор для шапок страниц.
 * Если `connected` не передан — берёт из `useSocketStatus`.
 */
export default function LiveDot({ connected }) {
  const { t } = useTranslation()
  const status = useSocketStatus()
  const isLive = connected ?? status
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-2xs border ${
        isLive
          ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
          : 'border-rose-500/30 bg-rose-500/10 text-rose-300'
      }`}
      title={isLive ? t('common.liveOn') : t('common.liveOff')}
    >
      <span className={`w-1.5 h-1.5 rounded-full ${
        isLive ? 'bg-emerald-400 animate-pulse shadow-[0_0_6px_rgba(16,185,129,0.6)]' : 'bg-rose-400'
      }`} />
      <span className="font-medium tracking-wide">
        {isLive ? t('common.live') : t('common.offline')}
      </span>
    </span>
  )
}
