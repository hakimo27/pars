import { useCallback, useMemo, useState } from 'react'

/**
 * Универсальный хук для multi-select в таблицах/списках.
 *
 *   const sel = useBulkSelection(items, 'id')
 *   sel.toggle(item)         // переключить выбор одного
 *   sel.toggleAllVisible()   // shift-style: текущая видимая страница
 *   sel.clear()
 *   sel.isSelected(item)
 *   sel.allVisibleSelected   // bool — все ли видимые выбраны
 *   sel.selected             // Set ID-шников
 *   sel.size                 // number
 *   sel.ids                  // массив выбранных id (для bulk API)
 *   sel.items                // массив выбранных объектов
 */
export default function useBulkSelection(items = [], idKey = 'id') {
  const [selected, setSelected] = useState(() => new Set())

  const ids = useMemo(() => Array.from(selected), [selected])
  const itemMap = useMemo(() => {
    const m = new Map()
    for (const it of items) m.set(it[idKey], it)
    return m
  }, [items, idKey])

  const selectedItems = useMemo(
    () => ids.map((id) => itemMap.get(id)).filter(Boolean),
    [ids, itemMap],
  )

  const isSelected = useCallback((it) => selected.has(it[idKey]), [selected, idKey])

  const toggle = useCallback((it) => {
    setSelected((prev) => {
      const next = new Set(prev)
      const id = it[idKey]
      if (next.has(id)) next.delete(id); else next.add(id)
      return next
    })
  }, [idKey])

  const visibleIds = useMemo(() => items.map((i) => i[idKey]), [items, idKey])
  const allVisibleSelected = visibleIds.length > 0 && visibleIds.every((id) => selected.has(id))
  const someVisibleSelected = visibleIds.some((id) => selected.has(id))

  const toggleAllVisible = useCallback(() => {
    setSelected((prev) => {
      const next = new Set(prev)
      if (allVisibleSelected) {
        for (const id of visibleIds) next.delete(id)
      } else {
        for (const id of visibleIds) next.add(id)
      }
      return next
    })
  }, [allVisibleSelected, visibleIds])

  const clear = useCallback(() => setSelected(new Set()), [])

  const setMany = useCallback((idArr) => setSelected(new Set(idArr)), [])

  return {
    selected, ids, items: selectedItems,
    size: selected.size,
    isSelected, toggle, toggleAllVisible, clear, setMany,
    allVisibleSelected, someVisibleSelected,
  }
}
