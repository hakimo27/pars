import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useToast } from '../components/Toast.jsx'
import { useConfirm } from '../components/ConfirmDialog.jsx'
import useSocketStatus from '../hooks/useSocketStatus.js'
import { api } from '../api.js'
import { subscribe } from '../socket.js'

export default function Messages() {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const liveOn = useSocketStatus()
  const [items, setItems] = useState([])
  const [q, setQ] = useState('')
  const [keyword, setKeyword] = useState('')
  const [hours, setHours] = useState('')
  const [leadsOnly, setLeadsOnly] = useState(false)
  const live = useRef(true)

  const load = async () => {
    const data = await api.messages({
      q: q || undefined, keyword: keyword || undefined,
      hours: hours || undefined, leads_only: leadsOnly || undefined, limit: 200,
    })
    setItems(data)
  }

  useEffect(() => { load() }, [q, keyword, hours, leadsOnly])

  useEffect(() => subscribe((m) => {
    if (!live.current) return
    if (m.event === 'message' || m.event === 'lead') {
      if (leadsOnly && !m.data.keyword) return
      if (keyword && m.data.keyword !== keyword) return
      if (q && !(m.data.text || '').toLowerCase().includes(q.toLowerCase())) return
      setItems((prev) => [{ ...m.data, _live: true }, ...prev].slice(0, 500))
    }
  }), [q, keyword, hours, leadsOnly])

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <h1 className="text-xl font-semibold">{t('messages.title')}</h1>
        <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-2xs border ${liveOn ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' : 'border-rose-500/30 bg-rose-500/10 text-rose-300'}`}>
          <span className={`w-1.5 h-1.5 rounded-full ${liveOn ? 'bg-emerald-400 animate-pulse shadow-[0_0_6px_rgba(16,185,129,0.6)]' : 'bg-rose-400'}`} />
          {liveOn ? t('common.live') : t('common.offline')}
        </span>
        <div className="flex-1" />
        <a href={api.exportCsvUrl({ leads_only: true })} className="px-3 py-1.5 rounded bg-zinc-800 hover:bg-zinc-700 text-sm">
          {t('messages.exportCsv')}
        </a>
      </div>

      <div className="flex flex-wrap gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('messages.searchText')}
               className="px-3 py-2 bg-zinc-900 border border-zinc-800 rounded text-sm flex-1 min-w-[200px]" />
        <input value={keyword} onChange={(e) => setKeyword(e.target.value)} placeholder={t('messages.keyword')}
               className="px-3 py-2 bg-zinc-900 border border-zinc-800 rounded text-sm w-40" />
        <select value={hours} onChange={(e) => setHours(e.target.value)} className="px-3 py-2 bg-zinc-900 border border-zinc-800 rounded text-sm">
          <option value="">{t('messages.allTime')}</option>
          <option value="1">{t('messages.hour')}</option>
          <option value="6">{t('messages.hours6')}</option>
          <option value="24">{t('messages.hours24')}</option>
          <option value="168">{t('messages.week')}</option>
        </select>
        <label className="flex items-center gap-2 px-3 py-2 bg-zinc-900 border border-zinc-800 rounded text-sm cursor-pointer">
          <input type="checkbox" checked={leadsOnly} onChange={(e) => setLeadsOnly(e.target.checked)} />
          {t('messages.leadsOnly')}
        </label>
      </div>

      <div className="rounded-lg border border-zinc-800 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-zinc-900 text-zinc-400 text-xs uppercase">
            <tr>
              <th className="text-left px-3 py-2 w-40">{t('messages.time')}</th>
              <th className="text-left px-3 py-2 w-56">{t('messages.group')}</th>
              <th className="text-left px-3 py-2 w-32">{t('messages.kw')}</th>
              <th className="text-left px-3 py-2">{t('messages.text')}</th>
              <th className="text-left px-3 py-2 w-12"></th>
            </tr>
          </thead>
          <tbody>
            {items.map((m, i) => (
              <tr key={(m.id ?? `live-${i}`)} className={`border-t border-zinc-800/60 ${m._live ? 'bg-emerald-950/10' : ''}`}>
                <td className="px-3 py-2 text-zinc-400 whitespace-nowrap">{new Date(m.date).toLocaleString()}</td>
                <td className="px-3 py-2 text-zinc-200 truncate max-w-[220px]">
                  {m.chat_title}{m.chat_username && <span className="text-zinc-500"> @{m.chat_username}</span>}
                </td>
                <td className="px-3 py-2">
                  {m.keyword && <span className="px-2 py-0.5 rounded bg-emerald-900/40 text-emerald-300 text-xs">{m.keyword}</span>}
                </td>
                <td className="px-3 py-2 text-zinc-200">{m.text}</td>
                <td className="px-3 py-2">
                  {m.link && <a href={m.link} target="_blank" rel="noreferrer" className="text-sky-400">↗</a>}
                </td>
              </tr>
            ))}
            {items.length === 0 && <tr><td colSpan={5} className="px-3 py-6 text-center text-zinc-500">{t('messages.nothingFound')}</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  )
}
