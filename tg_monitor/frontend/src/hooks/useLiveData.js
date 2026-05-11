import { useCallback, useEffect, useRef, useState } from 'react'
import { subscribe } from '../socket.js'

/**
 * Унифицированный хук «load + WS-invalidation + safety-net polling».
 *
 * @param {() => Promise<any>} fetcher  — функция загрузки данных.
 * @param {string[] | (msg) => boolean} events  — список имён событий или предикат.
 *        Любое матчащееся WS-сообщение → debounced refetch().
 * @param {object} opts
 *   - intervalMs      safety-net polling, ms (60000 default; 0 чтобы выключить)
 *   - deps            массив зависимостей — рефетч при их смене
 *   - onEvent         (msg, { setData, refetch }) — для patch-in-place без рефетча
 *   - debounceMs      коалесценция бёрстов событий (400ms по умолч.)
 *   - skip            true → не загружать (например пока не готов параметр)
 *   - initialData     значение data до первого fetch
 *
 * @returns { data, setData, error, loading, refetch, connected }
 */
export default function useLiveData(fetcher, events, opts = {}) {
  const {
    intervalMs = 60000,
    deps = [],
    onEvent,
    debounceMs = 400,
    skip = false,
    initialData = null,
  } = opts

  const [data, setData] = useState(initialData)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)
  const [connected, setConnected] = useState(false)

  const fetcherRef = useRef(fetcher)
  const onEventRef = useRef(onEvent)
  const eventsRef = useRef(events)
  const aliveRef = useRef(true)
  const debTimer = useRef(null)
  fetcherRef.current = fetcher
  onEventRef.current = onEvent
  eventsRef.current = events

  const refetch = useCallback(async () => {
    if (skip) return
    setLoading(true)
    try {
      const r = await fetcherRef.current()
      if (aliveRef.current) { setData(r); setError(null) }
    } catch (e) {
      if (aliveRef.current) setError(e)
    } finally {
      if (aliveRef.current) setLoading(false)
    }
  }, [skip])

  const scheduleRefetch = useCallback(() => {
    if (debTimer.current) clearTimeout(debTimer.current)
    debTimer.current = setTimeout(() => { debTimer.current = null; refetch() }, debounceMs)
  }, [refetch, debounceMs])

  // initial + deps fetch
  useEffect(() => {
    aliveRef.current = true
    if (!skip) refetch()
    return () => {
      aliveRef.current = false
      if (debTimer.current) { clearTimeout(debTimer.current); debTimer.current = null }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [skip, ...deps])

  // WS subscribe
  useEffect(() => {
    return subscribe((m) => {
      if (m.event === '__status') {
        setConnected(!!m.data?.connected)
        return
      }
      const evs = eventsRef.current
      const matched = typeof evs === 'function'
        ? evs(m)
        : Array.isArray(evs) ? evs.includes(m.event) : false
      if (!matched) return
      // дать обработчику возможность сделать patch-in-place
      const handled = onEventRef.current?.(m, {
        setData,
        refetch: scheduleRefetch,
      })
      // если onEvent вернул true — он сам обновил data, рефетч не нужен
      if (handled !== true) scheduleRefetch()
    })
  }, [scheduleRefetch])

  // safety-net polling
  useEffect(() => {
    if (!intervalMs || skip) return
    const ti = setInterval(() => { refetch() }, intervalMs)
    return () => clearInterval(ti)
  }, [intervalMs, skip, refetch])

  return { data, setData, error, loading, refetch, connected }
}
