import { useCallback, useEffect, useState } from 'react'

/**
 * Синхронизация состояния с querystring — фильтры и табы переживают F5.
 *
 *   const [status, setStatus] = useUrlState('status', '')
 *   const [page, setPage] = useUrlState('page', 1, { parse: Number })
 *
 * Все ключи с префиксом `key` пишутся в URL без изменения остальных.
 */
export default function useUrlState(key, defaultValue, opts = {}) {
  const parse = opts.parse || ((v) => v)
  const serialize = opts.serialize || ((v) => (v == null || v === '' ? '' : String(v)))

  const read = () => {
    const u = new URL(window.location.href)
    const raw = u.searchParams.get(key)
    if (raw === null || raw === '') return defaultValue
    try { return parse(raw) } catch { return defaultValue }
  }

  const [value, setValue] = useState(read)

  const update = useCallback((next) => {
    setValue(next)
    const u = new URL(window.location.href)
    const s = serialize(next)
    if (!s || s === serialize(defaultValue)) {
      u.searchParams.delete(key)
    } else {
      u.searchParams.set(key, s)
    }
    window.history.replaceState({}, '', u.toString())
  }, [key, serialize, defaultValue])

  // Реагируем на pop/push (back/forward)
  useEffect(() => {
    const onPop = () => setValue(read())
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
    // eslint-disable-next-line
  }, [])

  return [value, update]
}
