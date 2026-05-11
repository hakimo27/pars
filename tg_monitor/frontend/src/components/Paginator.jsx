import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'

/**
 * offset/limit пагинация. Показывает диапазон + prev/next.
 *   <Paginator offset={offset} limit={limit} total={total} onChange={setOffset} />
 */
export default function Paginator({ offset, limit, total, onChange, sticky = false }) {
  const { t } = useTranslation()
  const page = Math.floor(offset / limit) + 1
  const lastPage = Math.max(1, Math.ceil((total || 0) / limit))
  const hasPrev = offset > 0
  const hasNext = offset + limit < (total || 0)
  const from = total === 0 ? 0 : offset + 1
  const to = Math.min(offset + limit, total || 0)

  if ((total || 0) <= limit && offset === 0) return null  // нечего листать

  return (
    <div className={`flex items-center justify-between gap-3 px-4 py-2 text-xs text-ink-400 ${sticky ? 'sticky bottom-0 bg-ink-900/80 backdrop-blur border-t border-ink-800' : ''}`}>
      <div className="tabular">
        {t('pagination.range', { from, to, total: total ?? '—' })}
      </div>
      <div className="flex items-center gap-1">
        <button
          disabled={!hasPrev}
          onClick={() => onChange(Math.max(0, offset - limit))}
          className="p-1 rounded text-ink-300 hover:text-ink-100 hover:bg-ink-800 disabled:opacity-40 disabled:cursor-not-allowed"
          title={t('pagination.prev')}
        >
          <ChevronLeft size={14} />
        </button>
        <span className="tabular px-2 text-ink-300">{page} / {lastPage}</span>
        <button
          disabled={!hasNext}
          onClick={() => onChange(offset + limit)}
          className="p-1 rounded text-ink-300 hover:text-ink-100 hover:bg-ink-800 disabled:opacity-40 disabled:cursor-not-allowed"
          title={t('pagination.next')}
        >
          <ChevronRight size={14} />
        </button>
      </div>
    </div>
  )
}
