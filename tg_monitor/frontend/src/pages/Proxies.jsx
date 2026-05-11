import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useToast } from '../components/Toast.jsx'
import { useConfirm } from '../components/ConfirmDialog.jsx'
import useSocketStatus from '../hooks/useSocketStatus.js'
import { api } from '../api.js'
import { subscribe } from '../socket.js'

const STATUS_COLOR = {
  alive: 'bg-emerald-900/40 text-emerald-300',
  checking: 'bg-sky-900/40 text-sky-300',
  unknown: 'bg-zinc-800 text-zinc-400',
  dead: 'bg-rose-900/40 text-rose-300',
  timeout: 'bg-amber-900/40 text-amber-300',
  tg_blocked: 'bg-purple-900/40 text-purple-300',
}

function flag(country) {
  if (!country || country.length !== 2) return ''
  const cc = country.toUpperCase()
  return String.fromCodePoint(cc.charCodeAt(0) + 127397) + String.fromCodePoint(cc.charCodeAt(1) + 127397)
}

export default function Proxies() {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const live = useSocketStatus()
  const [items, setItems] = useState([])
  const [stats, setStats] = useState({ total: 0, alive: 0, dead: 0, checking: 0 })
  const [bulkOpen, setBulkOpen] = useState(false)
  const [assignFor, setAssignFor] = useState(null)
  const debRef = useRef(null)

  const load = () => {
    api.proxies().then(setItems).catch(() => {})
    api.proxyStats().then(setStats).catch(() => {})
  }
  useEffect(() => { load(); const ti = setInterval(load, 60000); return () => clearInterval(ti) }, [])

  useEffect(() => subscribe((m) => {
    if (m.event === 'proxy_status') {
      setItems((prev) => prev.map((p) => p.id === m.data.id ? { ...p, status: m.data.status, last_latency_ms: m.data.latency ?? p.last_latency_ms } : p))
      // counters могут поменяться (alive→dead) — лёгкий refetch stats
      api.proxyStats().then(setStats).catch(() => {})
      return
    }
    if (m.event === 'proxy_changed') {
      if (debRef.current) clearTimeout(debRef.current)
      debRef.current = setTimeout(() => { debRef.current = null; load() }, 400)
    }
  }), [])

  const checkOne = async (p) => {
    try { await api.proxyCheck(p.id); load() } catch (e) { toast.error(e.message) }
  }
  const checkAll = async () => {
    try { await api.proxyCheckAll() } catch (e) { toast.error(e.message) }
  }
  const remove = async (p) => {
    if (!await confirm({
      title: t('proxies.confirmDelete', { name: p.label || p.url_masked }),
      kind: 'danger',
      confirmText: t('common.delete'),
    })) return
    try { await api.proxyDelete(p.id); load() } catch (e) { toast.error(e.message) }
  }
  const autoAssign = async () => {
    try {
      const r = await api.proxyAutoAssign({ max_per_proxy: 3, only_alive: true, only_unassigned: true })
      toast.success(t('proxies.autoAssignDone', { assigned: r.assigned, used: r.used }))
      load()
    } catch (e) { toast.error(e.message) }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 flex-wrap">
        <h1 className="text-xl font-semibold">{t('proxies.title')}</h1>
        <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-2xs border ${live ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' : 'border-rose-500/30 bg-rose-500/10 text-rose-300'}`}>
          <span className={`w-1.5 h-1.5 rounded-full ${live ? 'bg-emerald-400 animate-pulse shadow-[0_0_6px_rgba(16,185,129,0.6)]' : 'bg-rose-400'}`} />
          {live ? t('common.live') : t('common.offline')}
        </span>
        <span className="text-sm text-zinc-500">
          {t('proxies.summary', { total: stats.total, alive: stats.alive, dead: stats.dead, checking: stats.checking })}
        </span>
        <div className="flex-1" />
        <button onClick={autoAssign} disabled={!stats.alive} className="px-3 py-1.5 rounded bg-indigo-700 hover:bg-indigo-600 disabled:opacity-50 text-sm">
          {t('proxies.autoAssign')}
        </button>
        <button onClick={checkAll} disabled={!items.length} className="px-3 py-1.5 rounded bg-sky-700 hover:bg-sky-600 disabled:opacity-50 text-sm">
          {t('proxies.checkAll')}
        </button>
        <button onClick={() => setBulkOpen(true)} className="px-3 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 text-sm">
          {t('proxies.bulkAdd')}
        </button>
      </div>

      <div className="rounded-lg border border-zinc-800 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-zinc-900 text-zinc-400 text-xs uppercase">
            <tr>
              <th className="text-left px-2 py-2 w-12">#</th>
              <th className="text-left px-2 py-2 w-20">{t('proxies.col.country')}</th>
              <th className="text-left px-2 py-2 w-32">{t('proxies.col.label')}</th>
              <th className="text-left px-2 py-2">{t('proxies.col.url')}</th>
              <th className="text-left px-2 py-2 w-24">{t('proxies.col.status')}</th>
              <th className="text-right px-2 py-2 w-20">{t('proxies.col.latency')}</th>
              <th className="text-right px-2 py-2 w-20">{t('proxies.col.accounts')}</th>
              <th className="text-left px-2 py-2 w-40">{t('proxies.col.lastCheck')}</th>
              <th className="text-center px-2 py-2 w-32">{t('common.actions')}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((p) => (
              <tr key={p.id} className="border-t border-zinc-800/60">
                <td className="px-2 py-2 text-zinc-400">{p.id}</td>
                <td className="px-2 py-2 text-zinc-300">{flag(p.country)} {p.country || '—'}</td>
                <td className="px-2 py-2 text-zinc-300 truncate max-w-[120px]">{p.label || '—'}</td>
                <td className="px-2 py-2 text-zinc-400 font-mono text-xs truncate max-w-[280px]">{p.url_masked}</td>
                <td className="px-2 py-2">
                  <span className={`px-2 py-0.5 rounded text-xs ${STATUS_COLOR[p.status] || STATUS_COLOR.unknown}`}>{t(`common.proxyStatus.${p.status}`, { defaultValue: p.status })}</span>
                </td>
                <td className="px-2 py-2 text-right text-zinc-300">
                  {p.last_latency_ms != null ? `${p.last_latency_ms} ms` : '—'}
                </td>
                <td className="px-2 py-2 text-right">
                  <button onClick={() => setAssignFor(p)} className="text-sky-400 hover:underline">{p.accounts_count}</button>
                </td>
                <td className="px-2 py-2 text-zinc-400 text-xs">{p.last_check ? new Date(p.last_check).toLocaleString() : '—'}</td>
                <td className="px-2 py-2">
                  <div className="flex gap-1 justify-center">
                    <button onClick={() => checkOne(p)} className="text-xs px-2 py-0.5 rounded bg-sky-800 hover:bg-sky-700">{t('proxies.check')}</button>
                    <button onClick={() => remove(p)} className="text-xs px-2 py-0.5 rounded bg-rose-900/60 hover:bg-rose-800">×</button>
                  </div>
                </td>
              </tr>
            ))}
            {items.length === 0 && (
              <tr><td colSpan={9} className="px-3 py-10 text-center text-zinc-500">{t('proxies.empty')}</td></tr>
            )}
          </tbody>
        </table>
      </div>

      {bulkOpen && <BulkAddModal onClose={() => { setBulkOpen(false); load() }} />}
      {assignFor && <AssignModal proxy={assignFor} onClose={() => { setAssignFor(null); load() }} />}
    </div>
  )
}

function BulkAddModal({ onClose }) {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const [text, setText] = useState('')
  const [country, setCountry] = useState('')
  const [labelPrefix, setLabelPrefix] = useState('')
  const [autoCheck, setAutoCheck] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const submit = async () => {
    const urls = text.split('\n').map((s) => s.trim()).filter(Boolean)
    if (!urls.length) { setError('paste at least one'); return }
    setBusy(true); setError(null)
    try {
      const r = await api.proxyBulk({
        urls,
        country: country.trim().toUpperCase() || undefined,
        label_prefix: labelPrefix.trim() || undefined,
        auto_check: autoCheck,
      })
      toast.success(t('proxies.bulk_modal.added', { count: r.added }))
      onClose()
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }

  return (
    <Modal title={t('proxies.bulk_modal.title')} onClose={onClose} wide>
      <label className="block">
        <div className="text-xs text-zinc-400 mb-1">{t('proxies.bulk_modal.paste')}</div>
        <textarea value={text} onChange={(e) => setText(e.target.value)}
                  rows={8} placeholder={t('proxies.bulk_modal.placeholder')}
                  className="w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm font-mono resize-none" />
      </label>
      <div className="grid grid-cols-2 gap-2">
        <label className="block">
          <div className="text-xs text-zinc-400 mb-1">{t('proxies.bulk_modal.country')}</div>
          <input value={country} onChange={(e) => setCountry(e.target.value.slice(0, 2))} maxLength={2}
                 placeholder="CA" className="w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm" />
        </label>
        <label className="block">
          <div className="text-xs text-zinc-400 mb-1">{t('proxies.bulk_modal.labelPrefix')}</div>
          <input value={labelPrefix} onChange={(e) => setLabelPrefix(e.target.value)}
                 placeholder="ca-v6" className="w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm" />
        </label>
      </div>
      <label className="flex items-center gap-2 text-sm cursor-pointer">
        <input type="checkbox" checked={autoCheck} onChange={(e) => setAutoCheck(e.target.checked)} />
        {t('proxies.bulk_modal.autoCheck')}
      </label>
      {error && <div className="text-sm text-rose-400 bg-rose-950/30 border border-rose-900/40 rounded p-2">{error}</div>}
      <div className="flex gap-2 justify-end">
        <button onClick={onClose} className="px-3 py-1.5 rounded bg-zinc-800 text-sm">{t('common.cancel')}</button>
        <button onClick={submit} disabled={busy} className="px-3 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 text-sm">
          {busy ? '…' : t('proxies.bulk_modal.submit')}
        </button>
      </div>
    </Modal>
  )
}

function AssignModal({ proxy, onClose }) {
  const { t } = useTranslation()
  const [accounts, setAccounts] = useState([])
  const [picked, setPicked] = useState(new Set())
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.accounts().then((all) => {
      setAccounts(all)
      setPicked(new Set(all.filter((a) => a.proxy_id === proxy.id).map((a) => a.id)))
    }).catch(() => {})
  }, [proxy.id])

  const toggle = (id) => {
    const next = new Set(picked)
    next.has(id) ? next.delete(id) : next.add(id)
    setPicked(next)
  }

  const apply = async () => {
    setBusy(true)
    try {
      await api.proxyAssign(proxy.id, { account_ids: Array.from(picked) })
      onClose()
    } catch (e) { toast.error(e.message); setBusy(false) }
  }

  return (
    <Modal title={`${t('proxies.assign_modal.title')} (${proxy.label || proxy.url_masked})`} onClose={onClose} wide>
      <div className="max-h-[50vh] overflow-auto rounded border border-zinc-800">
        <table className="w-full text-sm">
          <tbody>
            {accounts.map((a) => (
              <tr key={a.id} onClick={() => toggle(a.id)}
                  className={`border-t border-zinc-800/60 cursor-pointer ${picked.has(a.id) ? 'bg-emerald-950/20' : 'hover:bg-zinc-800/40'}`}>
                <td className="px-3 py-2 w-10">
                  <input type="checkbox" checked={picked.has(a.id)} readOnly />
                </td>
                <td className="px-3 py-2 text-zinc-300">#{a.id} {a.phone || a.username || '—'}</td>
                <td className="px-3 py-2 text-zinc-500 text-xs">{a.proxy_info?.label || a.proxy_info?.url_masked || '—'}</td>
                <td className="px-3 py-2 text-zinc-400 text-xs">{t(`common.statuses.${a.status}`, { defaultValue: a.status })}</td>
              </tr>
            ))}
            {accounts.length === 0 && <tr><td className="px-3 py-6 text-center text-zinc-500">—</td></tr>}
          </tbody>
        </table>
      </div>
      <div className="flex gap-2 justify-end">
        <button onClick={onClose} className="px-3 py-1.5 rounded bg-zinc-800 text-sm">{t('common.cancel')}</button>
        <button onClick={apply} disabled={busy} className="px-3 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 text-sm">
          {busy ? '…' : t('proxies.assign_modal.apply')}
        </button>
      </div>
    </Modal>
  )
}

function Modal({ title, children, onClose, wide }) {
  return (
    <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-50 p-4">
      <div className={`bg-zinc-900 border border-zinc-800 rounded-lg p-5 w-full ${wide ? 'max-w-3xl' : 'max-w-lg'} space-y-4 max-h-[90vh] overflow-auto`}>
        <div className="flex items-center">
          <h2 className="text-lg font-semibold">{title}</h2>
          <div className="flex-1" />
          <button onClick={onClose} className="text-zinc-500 hover:text-zinc-200">✕</button>
        </div>
        {children}
      </div>
    </div>
  )
}
