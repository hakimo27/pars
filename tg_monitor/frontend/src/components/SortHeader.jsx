import { ArrowDown, ArrowUp, ArrowUpDown } from 'lucide-react'

/**
 * Сортируемая колонка таблицы.
 *   <SortHeader name="last_seen" sort={sort} onSort={setSort}>Активность</SortHeader>
 *
 * sort: { by: 'last_seen', dir: 'desc' } | null
 */
export default function SortHeader({ name, sort, onSort, children, align = 'left', className = '' }) {
  const active = sort?.by === name
  const dir = active ? sort.dir : null

  const next = () => {
    if (!active) return onSort({ by: name, dir: 'desc' })
    if (dir === 'desc') return onSort({ by: name, dir: 'asc' })
    return onSort(null)
  }

  return (
    <th className={`px-3 py-2 text-${align} ${className}`}>
      <button
        type="button"
        onClick={next}
        className={`inline-flex items-center gap-1 transition-colors hover:text-ink-100 ${active ? 'text-ink-100' : 'text-ink-400'}`}
      >
        <span>{children}</span>
        {dir === 'asc'  ? <ArrowUp size={11} className="text-brand-400" /> :
         dir === 'desc' ? <ArrowDown size={11} className="text-brand-400" /> :
                          <ArrowUpDown size={11} className="opacity-40 group-hover:opacity-100" />}
      </button>
    </th>
  )
}
