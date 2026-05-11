import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useToast } from '../components/Toast.jsx'
import { useConfirm } from '../components/ConfirmDialog.jsx'
import { usePrompt } from '../components/PromptDialog.jsx'
import useSocketStatus from '../hooks/useSocketStatus.js'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { subscribe } from '../socket.js'
import ChatTypeBadge from '../components/ChatTypeBadge.jsx'

export default function Groups() {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const askPrompt = usePrompt()
  const live = useSocketStatus()
  const [items, setItems] = useState([])
  const [tags, setTags] = useState([])
  const [accounts, setAccounts] = useState([])
  const [q, setQ] = useState('')
  const [tag, setTag] = useState('')
  const [view, setView] = useState('all')
  const [category, setCategory] = useState('bots')  // bots | all | queue
  const [queue, setQueue] = useState({ actions: [], unassigned_groups: 0, slots: [] })
  const [batchOpen, setBatchOpen] = useState(false)
  const [accId, setAccId] = useState(null)
  const [selected, setSelected] = useState(new Set())
  const [bulkBusy, setBulkBusy] = useState(false)
  const [join, setJoin] = useState({ running: false, total: 0, done: 0, joined: 0, skipped: 0, errors: 0, current: null, last_error: null, account_id: null })
  const debRef = useRef(null)

  const loadQueue = () => api.balancerPlan({ only_online: true, max_actions: 1000 }).then(setQueue).catch(() => {})

  const load = () => api.groups({ q, tag, real_only: view === 'real', stubs_only: view === 'stubs', bots_only: category === 'bots', limit: 5000 }).then(setItems).catch(() => {})
  const loadTags = () => api.groupTags().then(setTags).catch(() => {})
  const loadAccs = () => api.accounts().then((a) => {
    setAccounts(a)
    if (!accId && a.length) setAccId(a.find((x) => x.status === 'online')?.id || a[0].id)
  }).catch(() => {})

  useEffect(() => { const ti = setTimeout(load, 250); return () => clearTimeout(ti) }, [q, tag, view, category])
  useEffect(() => { loadTags(); loadAccs() }, [])
  useEffect(() => { if (category === 'queue') loadQueue() }, [category])
  useEffect(() => { if (accId) api.joinStatus(accId).then(setJoin).catch(() => {}) }, [accId])
  useEffect(() => subscribe((m) => {
    if (m.event === 'join_status' && m.data?.account_id === accId) {
      setJoin(m.data)
      return
    }
    if (m.event === 'group_changed') {
      if (debRef.current) clearTimeout(debRef.current)
      debRef.current = setTimeout(() => { debRef.current = null; load(); loadTags() }, 400)
    }
  }), [accId])

  const toggle = async (g, field) => { await api.groupPatch(g.chat_id, { [field]: !g[field] }); load() }
  const editTags = async (g) => {
    const v = await askPrompt({
      title: t('groups.tagsPrompt'),
      defaultValue: (g.tags || []).join(','),
      hint: 'москва, новостройки, услуги',
      validate: () => true,
    })
    if (v === null) return
    await api.groupPatch(g.chat_id, { tags: v }); load(); loadTags()
  }
  const joinOne = async (g) => {
    if (!accId) { toast.info(t('groups.noAccount')); return }
    try {
      const r = await api.joinOne(accId, g.chat_id)
      if (r.ok) load(); else toast.error(r.reason)
    } catch (e) { toast.error(e.message) }
  }
  const stop = async () => { if (accId) { await api.joinStop(accId) } }

  const isSelected = (g) => selected.has(g.chat_id)
  const toggleSelect = (g) => {
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(g.chat_id)) next.delete(g.chat_id); else next.add(g.chat_id)
      return next
    })
  }
  const selectAllVisible = () => setSelected(new Set(visibleItems.map((g) => g.chat_id)))
  const clearSelection = () => setSelected(new Set())

  const bulkLeave = async () => {
    if (!accId) { toast.info(t('groups.bulk.pickAccount')); return }
    const ids = Array.from(selected)
    if (!ids.length) return
    const acc = accounts.find((a) => a.id === accId)
    if (!await confirm({ title: t('groups.bulk.confirmLeave', { account: acc?.phone || `#${accId}`, count: ids.length }), kind: 'danger', confirmText: t('common.confirm') })) return
    setBulkBusy(true)
    let ok = 0, err = 0
    for (const cid of ids) {
      try { await api.leaveOne(accId, cid); ok++ } catch { err++ }
    }
    setBulkBusy(false)
    clearSelection()
    load()
    toast.success(t('groups.bulk.leftDone', { ok, err }))
  }

  const bulkRetag = async () => {
    const ids = Array.from(selected)
    if (!ids.length) return
    const v = await askPrompt({
      title: t('groups.tagsPrompt'),
      defaultValue: '',
      hint: 'москва, новостройки',
      validate: () => true,
    })
    if (v === null) return
    setBulkBusy(true)
    try {
      await api.groupsBulkPatch({ chat_ids: ids, set_tags: v })
      toast.success(t('bulk.actionDone', { action: 'tags', count: ids.length }))
    } catch (e) { toast.error(e.message) }
    setBulkBusy(false)
    clearSelection(); load(); loadTags()
  }

  const bulkEnable = async (enabled) => {
    const ids = Array.from(selected)
    if (!ids.length) return
    setBulkBusy(true)
    try {
      const r = await api.groupsBulkPatch({ chat_ids: ids, enabled })
      toast.success(t('bulk.actionDone', { action: enabled ? t('bulk.enable') : t('bulk.disable'), count: r.affected }))
    } catch (e) { toast.error(e.message) }
    setBulkBusy(false)
    clearSelection(); load()
  }

  const bulkMute = async (muted) => {
    const ids = Array.from(selected)
    if (!ids.length) return
    setBulkBusy(true)
    try {
      const r = await api.groupsBulkPatch({ chat_ids: ids, muted })
      toast.success(t('bulk.actionDone', { action: muted ? 'mute' : 'unmute', count: r.affected }))
    } catch (e) { toast.error(e.message) }
    setBulkBusy(false)
    clearSelection(); load()
  }

  const visibleItems = useMemo(() => items, [items])

  const selCount = selected.size
  const allVisibleSelected = visibleItems.length > 0 && visibleItems.every((g) => selected.has(g.chat_id))

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 flex-wrap">
        <h1 className="text-xl font-semibold">{t('groups.title')}</h1>
        <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-2xs border ${live ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' : 'border-rose-500/30 bg-rose-500/10 text-rose-300'}`}>
          <span className={`w-1.5 h-1.5 rounded-full ${live ? 'bg-emerald-400 animate-pulse shadow-[0_0_6px_rgba(16,185,129,0.6)]' : 'bg-rose-400'}`} />
          {live ? t('common.live') : t('common.offline')}
        </span>
        <span className="text-sm text-zinc-500">
          {category === 'queue'
            ? t('groups.queue.totalActions', { count: queue.actions?.length || 0 })
            : category === 'bots'
              ? t('groups.bots.totalBotGroups', { count: items.length })
              : t('groups.shown', { count: visibleItems.length })}
        </span>
        <div className="flex-1" />
        <select value={accId || ''} onChange={(e) => setAccId(+e.target.value || null)}
                className="px-3 py-1.5 rounded bg-zinc-900 border border-zinc-800 text-sm">
          <option value="">{t('groups.noAccount')}</option>
          {accounts.map((a) => (
            <option key={a.id} value={a.id}>#{a.id} {a.phone || a.username || ''} · {t(`common.statuses.${a.status}`, { defaultValue: a.status })}</option>
          ))}
        </select>
        <button onClick={() => setBatchOpen(true)} disabled={!accId || join.running} className="px-3 py-1.5 rounded bg-rose-700 hover:bg-rose-600 disabled:opacity-50 text-sm">
          {t('groups.batchJoin')}
        </button>
        {join.running && <button onClick={stop} className="px-3 py-1.5 rounded bg-amber-700 hover:bg-amber-600 text-sm">{t('common.stop')}</button>}
      </div>

      {(join.running || join.done > 0) && (
        <div className="rounded-lg border border-amber-900/60 bg-amber-950/30 p-3 text-sm flex items-center gap-4 flex-wrap">
          <span className={`px-2 py-0.5 rounded text-xs ${join.running ? 'bg-amber-700 text-amber-100' : 'bg-zinc-800 text-zinc-400'}`}>
            acc#{join.account_id || accId} · {join.running ? t('common.running') : t('common.stopped')}
          </span>
          <span>{t('groups.progress.total')}: {join.done}/{join.total}</span>
          <span className="text-emerald-400">✓ {t('groups.progress.joined')}: {join.joined}</span>
          <span className="text-zinc-400">{t('groups.progress.skipped')}: {join.skipped}</span>
          <span className="text-rose-400">{t('groups.progress.errors')}: {join.errors}</span>
          {join.current && <span className="text-zinc-300">{t('join_panel.now', { target: join.current })}</span>}
          {join.last_error && <span className="text-rose-400 truncate max-w-[40ch]" title={join.last_error}>⚠ {join.last_error}</span>}
        </div>
      )}

      <div className="flex gap-2 bg-zinc-900/60 border border-zinc-800 rounded p-1 w-fit">
        {[
          ['bots', t('groups.tabs.bots')],
          ['all', t('groups.tabs.all')],
          ['queue', t('groups.tabs.queue')],
        ].map(([k, label]) => (
          <button key={k} onClick={() => setCategory(k)}
                  className={`px-3 py-1 rounded text-sm ${category === k ? 'bg-zinc-800 text-white' : 'text-zinc-400 hover:text-zinc-200'}`}>
            {label}
          </button>
        ))}
      </div>

      <div className={`flex gap-2 flex-wrap ${category === 'queue' ? 'hidden' : ''}`}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('common.search')}
               className="px-3 py-2 bg-zinc-900 border border-zinc-800 rounded text-sm flex-1 min-w-[200px]" />
        <select value={tag} onChange={(e) => setTag(e.target.value)} className="px-3 py-2 bg-zinc-900 border border-zinc-800 rounded text-sm">
          <option value="">{t('groups.allTags', { count: tags.length })}</option>
          {tags.map((tg) => <option key={tg.tag} value={tg.tag}>{tg.tag} ({tg.count})</option>)}
        </select>
        <div className="flex gap-1 bg-zinc-900 border border-zinc-800 rounded p-0.5">
          {[
            ['all', t('groups.viewAll')],
            ['real', t('groups.viewReal')],
            ['stubs', t('groups.viewStubs')],
          ].map(([v, lbl]) => (
            <button key={v} onClick={() => setView(v)} className={`px-3 py-1 text-xs rounded ${view === v ? 'bg-zinc-800' : 'text-zinc-400'}`}>
              {lbl}
            </button>
          ))}
        </div>
      </div>

      {selCount > 0 && (
        <div className="sticky top-0 z-10 rounded-lg border border-sky-900/60 bg-sky-950/40 p-3 flex items-center gap-2 flex-wrap text-sm">
          <span className="text-sky-200">{t('groups.bulk.selected', { count: selCount })}</span>
          <div className="flex-1" />
          <button onClick={() => bulkEnable(true)} disabled={bulkBusy} className="px-2 py-1 rounded bg-emerald-800 hover:bg-emerald-700 text-xs">{t('bulk.enable')}</button>
          <button onClick={() => bulkEnable(false)} disabled={bulkBusy} className="px-2 py-1 rounded bg-zinc-800 hover:bg-zinc-700 text-xs">{t('bulk.disable')}</button>
          <button onClick={bulkRetag} disabled={bulkBusy} className="px-2 py-1 rounded bg-zinc-800 hover:bg-zinc-700 text-xs">{t('groups.bulk.retag')}</button>
          <button onClick={() => bulkMute(true)} disabled={bulkBusy} className="px-2 py-1 rounded bg-zinc-800 hover:bg-zinc-700 text-xs">{t('groups.bulk.mute')}</button>
          <button onClick={() => bulkMute(false)} disabled={bulkBusy} className="px-2 py-1 rounded bg-zinc-800 hover:bg-zinc-700 text-xs">{t('groups.bulk.unmute')}</button>
          <button onClick={bulkLeave} disabled={bulkBusy || !accId} className="px-2 py-1 rounded bg-rose-800 hover:bg-rose-700 disabled:opacity-50 text-xs">{t('groups.bulk.leave')}</button>
          <button onClick={clearSelection} className="px-2 py-1 rounded bg-zinc-800 text-zinc-400 text-xs">{t('groups.bulk.clear')}</button>
        </div>
      )}

      {category === 'queue' && (
        <div className="rounded-lg border border-zinc-800 overflow-hidden">
          <div className="bg-zinc-900 px-3 py-2 flex items-center gap-3 flex-wrap">
            <div className="text-xs uppercase text-zinc-400 flex-1">
              {t('groups.queue.totalActions', { count: queue.actions?.length || 0 })}
            </div>
            <Link to="/balancer" className="text-xs px-2 py-1 rounded bg-zinc-800 hover:bg-zinc-700 text-zinc-300">
              {t('groups.queue.goToBalancer')}
            </Link>
          </div>
          <table className="w-full text-sm">
            <thead className="bg-zinc-900/60 text-zinc-500 text-xs">
              <tr>
                <th className="text-left px-3 py-2 w-24">{t('balancer.col.account')}</th>
                <th className="text-left px-3 py-2">{t('balancer.col.group')}</th>
                <th className="text-left px-3 py-2 w-44">{t('balancer.col.username')}</th>
              </tr>
            </thead>
            <tbody>
              {(queue.actions || []).slice(0, 500).map((a, i) => (
                <tr key={i} className="border-t border-zinc-800/60">
                  <td className="px-3 py-2 text-zinc-300">#{a.account_id}</td>
                  <td className="px-3 py-2 text-zinc-100 truncate max-w-[420px]">{a.title || '—'}</td>
                  <td className="px-3 py-2 text-zinc-400">{a.username ? '@' + a.username : '—'}</td>
                </tr>
              ))}
              {(!queue.actions || queue.actions.length === 0) && (
                <tr><td colSpan={3} className="px-3 py-6 text-center text-zinc-500">{t('groups.queue.noPlan')}</td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {category !== 'queue' && (
      <div className="rounded-lg border border-zinc-800 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-zinc-900 text-zinc-400 text-xs uppercase">
            <tr>
              <th className="text-center px-2 py-2 w-8">
                <input type="checkbox" checked={allVisibleSelected}
                       onChange={() => allVisibleSelected ? clearSelection() : selectAllVisible()} />
              </th>
              <th className="text-left px-3 py-2">{t('groups.title_col')}</th>
              <th className="text-left px-3 py-2 w-36">{t('groups.username_col')}</th>
              <th className="text-left px-3 py-2">{t('groups.tags_col')}</th>
              <th className="text-left px-3 py-2 w-32">{t('groups.accounts_col')}</th>
              <th className="text-right px-3 py-2 w-16">{t('groups.messages_col')}</th>
              <th className="text-center px-3 py-2 w-14">{t('groups.on_col')}</th>
              <th className="text-center px-3 py-2 w-14">{t('groups.mute_col')}</th>
              <th className="text-center px-3 py-2 w-20">{t('groups.join_col')}</th>
              <th className="text-center px-3 py-2 w-24"></th>
            </tr>
          </thead>
          <tbody>
            {visibleItems.map((g) => {
              const isStub = g.chat_id < 0 && g.chat_id > -10000
              const hasAccount = g.account_ids?.length > 0
              return (
                <tr key={g.chat_id} className={`border-t border-zinc-800/60 ${isStub ? 'opacity-70' : ''} ${isSelected(g) ? 'bg-sky-950/30' : ''}`}>
                  <td className="px-2 py-2 text-center">
                    <input type="checkbox" checked={isSelected(g)} onChange={() => toggleSelect(g)} />
                  </td>
                  <td className="px-3 py-2 text-zinc-100 truncate max-w-[260px]">
                    <span className="inline-flex items-center gap-2">
                      <ChatTypeBadge type={g.chat_type} withLabel={false} size="xs" />
                      <span className="truncate">{g.title}</span>
                      {isStub && <span className="ml-1 text-xs text-zinc-500">{t('groups.stub')}</span>}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-zinc-400">{g.username ? '@' + g.username : '—'}</td>
                  <td className="px-3 py-2">
                    <button onClick={() => editTags(g)} className="text-left">
                      {g.tags?.length ? g.tags.map((tg) => (
                        <span key={tg} className="inline-block mr-1 px-1.5 py-0.5 rounded bg-zinc-800 text-zinc-300 text-xs">{tg}</span>
                      )) : <span className="text-xs text-zinc-600">{t('groups.addTag')}</span>}
                    </button>
                  </td>
                  <td className="px-3 py-2">
                    {hasAccount
                      ? <span className="text-xs text-emerald-400">{g.account_ids.map((id) => `#${id}`).join(' ')}</span>
                      : <span className="text-xs text-zinc-600">—</span>}
                  </td>
                  <td className="px-3 py-2 text-right text-zinc-300 text-xs">{g.message_count}</td>
                  <td className="px-3 py-2 text-center">
                    <button disabled={isStub} onClick={() => toggle(g, 'enabled')}
                            className={`px-2 py-0.5 rounded text-xs disabled:opacity-40 ${g.enabled ? 'bg-emerald-900/50 text-emerald-300' : 'bg-zinc-800 text-zinc-400'}`}>
                      {g.enabled ? 'on' : 'off'}
                    </button>
                  </td>
                  <td className="px-3 py-2 text-center">
                    <button onClick={() => toggle(g, 'muted')} className={`px-2 py-0.5 rounded text-xs ${g.muted ? 'bg-amber-900/50 text-amber-300' : 'bg-zinc-800 text-zinc-400'}`}>
                      {g.muted ? 'm' : 'on'}
                    </button>
                  </td>
                  <td className="px-3 py-2 text-center">
                    {isStub && g.username && accId ? (
                      <button onClick={() => joinOne(g)} disabled={join.running}
                              className="text-xs px-2 py-0.5 rounded bg-sky-800 hover:bg-sky-700 disabled:opacity-40">Join</button>
                    ) : <span className="text-xs text-zinc-600">—</span>}
                  </td>
                  <td className="px-3 py-2 text-center">
                    {hasAccount && (
                      <Link to={`/inbox?chat_id=${g.chat_id}`}
                            className="text-xs px-2 py-0.5 rounded bg-zinc-800 hover:bg-zinc-700 text-zinc-300">
                        {t('groups.openInbox')}
                      </Link>
                    )}
                  </td>
                </tr>
              )
            })}
            {visibleItems.length === 0 && <tr><td colSpan={10} className="px-3 py-6 text-center text-zinc-500">{category === 'bots' ? t('groups.bots.noBots') : t('messages.nothingFound')}</td></tr>}
          </tbody>
        </table>
      </div>
      )}

      {batchOpen && <BatchJoinModal accountId={accId} tag={tag} accounts={accounts} onClose={() => setBatchOpen(false)} />}
    </div>
  )
}

function BatchJoinModal({ accountId, tag, accounts, onClose }) {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const [maxJoins, setMaxJoins] = useState(20)
  const [minDelay, setMinDelay] = useState(45)
  const [maxDelay, setMaxDelay] = useState(90)
  const [busy, setBusy] = useState(false)
  const acc = accounts.find((a) => a.id === accountId)

  const start = async () => {
    setBusy(true)
    try {
      const r = await api.joinBatch(accountId, { tag: tag || undefined, min_delay: minDelay, max_delay: maxDelay, max_joins: maxJoins })
      onClose()
      toast.success(t('groups.batch_modal.started', { queued: r.queued, max: r.max_joins }))
    } catch (e) { toast.error(e.message); setBusy(false) }
  }

  return (
    <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-50 p-4">
      <div className="bg-zinc-900 border border-zinc-800 rounded-lg p-5 max-w-lg w-full space-y-4">
        <h2 className="text-lg font-semibold text-rose-400">{t('groups.batch_modal.title')}</h2>
        <div className="text-sm text-zinc-300 space-y-2">
          <p>{t('groups.batch_modal.account', { id: acc?.id, phone: acc?.phone || '', status: acc?.status })}</p>
          {!acc?.proxy && <p className="text-amber-400">{t('groups.batch_modal.noProxyWarn')}</p>}
          {tag
            ? <p>{t('groups.batch_modal.byTag', { tag })}</p>
            : <p>{t('groups.batch_modal.noTag')}</p>}
        </div>
        <div className="grid grid-cols-3 gap-2 text-sm">
          <label className="flex flex-col gap-1">
            <span className="text-zinc-400 text-xs">{t('groups.batch_modal.maxJoins')}</span>
            <input type="number" value={maxJoins} onChange={(e) => setMaxJoins(+e.target.value)} className="bg-zinc-950 border border-zinc-800 rounded px-2 py-1" />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-zinc-400 text-xs">{t('groups.batch_modal.minDelay')}</span>
            <input type="number" value={minDelay} onChange={(e) => setMinDelay(+e.target.value)} className="bg-zinc-950 border border-zinc-800 rounded px-2 py-1" />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-zinc-400 text-xs">{t('groups.batch_modal.maxDelay')}</span>
            <input type="number" value={maxDelay} onChange={(e) => setMaxDelay(+e.target.value)} className="bg-zinc-950 border border-zinc-800 rounded px-2 py-1" />
          </label>
        </div>
        <div className="flex gap-2 justify-end">
          <button onClick={onClose} className="px-3 py-1.5 rounded bg-zinc-800 text-sm">{t('common.cancel')}</button>
          <button onClick={start} disabled={busy} className="px-3 py-1.5 rounded bg-rose-700 hover:bg-rose-600 disabled:opacity-50 text-sm">
            {busy ? '…' : t('groups.batch_modal.start')}
          </button>
        </div>
      </div>
    </div>
  )
}
