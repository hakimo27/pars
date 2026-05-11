import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useToast } from '../components/Toast.jsx'
import { useConfirm } from '../components/ConfirmDialog.jsx'
import useSocketStatus from '../hooks/useSocketStatus.js'
import { subscribe } from '../socket.js'
import { api } from '../api.js'

export default function Keywords() {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const live = useSocketStatus()
  const [items, setItems] = useState([])
  const [word, setWord] = useState('')
  const [isRegex, setIsRegex] = useState(false)
  const [isBlacklist, setIsBlacklist] = useState(false)
  const debRef = useRef(null)

  const load = () => api.keywords().then(setItems).catch(() => {})
  useEffect(() => { load() }, [])

  useEffect(() => subscribe((m) => {
    if (m.event !== 'keyword_changed') return
    if (debRef.current) clearTimeout(debRef.current)
    debRef.current = setTimeout(() => { debRef.current = null; load() }, 300)
  }), [])

  const add = async (e) => {
    e.preventDefault()
    if (!word.trim()) return
    try {
      await api.keywordAdd({ word: word.trim(), is_regex: isRegex, is_blacklist: isBlacklist })
      setWord(''); setIsRegex(false); setIsBlacklist(false)
      load()
    } catch (e) { toast.error(e.message) }
  }
  const del = async (id) => { await api.keywordDel(id); load() }

  const wl = items.filter((k) => !k.is_blacklist)
  const bl = items.filter((k) => k.is_blacklist)

  return (
    <div className="space-y-6 max-w-3xl">
      <div className="flex items-center gap-3">
        <h1 className="text-xl font-semibold">{t('keywords.title')}</h1>
        <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-2xs border ${live ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' : 'border-rose-500/30 bg-rose-500/10 text-rose-300'}`}>
          <span className={`w-1.5 h-1.5 rounded-full ${live ? 'bg-emerald-400 animate-pulse shadow-[0_0_6px_rgba(16,185,129,0.6)]' : 'bg-rose-400'}`} />
          {live ? t('common.live') : t('common.offline')}
        </span>
      </div>
      <form onSubmit={add} className="flex flex-wrap items-center gap-2">
        <input value={word} onChange={(e) => setWord(e.target.value)} placeholder={t('keywords.placeholder')}
               className="px-3 py-2 bg-zinc-900 border border-zinc-800 rounded text-sm flex-1 min-w-[200px]" />
        <label className="flex items-center gap-2 px-3 py-2 bg-zinc-900 border border-zinc-800 rounded text-sm cursor-pointer">
          <input type="checkbox" checked={isRegex} onChange={(e) => setIsRegex(e.target.checked)} />
          {t('keywords.regex')}
        </label>
        <label className="flex items-center gap-2 px-3 py-2 bg-zinc-900 border border-zinc-800 rounded text-sm cursor-pointer">
          <input type="checkbox" checked={isBlacklist} onChange={(e) => setIsBlacklist(e.target.checked)} />
          {t('keywords.blacklist')}
        </label>
        <button className="px-4 py-2 rounded bg-emerald-700 hover:bg-emerald-600 text-sm">{t('keywords.add')}</button>
      </form>
      <Section title={t('keywords.whitelist')} items={wl} onDelete={del} accent="emerald" empty={t('keywords.empty')} />
      <Section title={t('keywords.blacklistTitle')} items={bl} onDelete={del} accent="rose" empty={t('keywords.empty')} />
    </div>
  )
}

function Section({ title, items, onDelete, accent, empty }) {
  const cls = accent === 'rose' ? 'bg-rose-900/30 text-rose-300' : 'bg-emerald-900/30 text-emerald-300'
  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900/60">
      <div className="px-4 py-3 border-b border-zinc-800 text-sm font-medium">{title} ({items.length})</div>
      <div className="p-4 flex flex-wrap gap-2">
        {items.length === 0 && <div className="text-sm text-zinc-500">{empty}</div>}
        {items.map((k) => (
          <div key={k.id} className={`flex items-center gap-2 px-3 py-1 rounded text-sm ${cls}`}>
            {k.is_regex && <span className="text-xs opacity-70">re</span>}
            <span>{k.word}</span>
            <button onClick={() => onDelete(k.id)} className="opacity-60 hover:opacity-100">×</button>
          </div>
        ))}
      </div>
    </div>
  )
}
