import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useToast } from '../components/Toast.jsx'
import { useConfirm } from '../components/ConfirmDialog.jsx'
import { api } from '../api.js'
import { subscribe } from '../socket.js'

export default function Balancer() {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const [plan, setPlan] = useState(null)
  const [busy, setBusy] = useState(false)
  const [onlyOnline, setOnlyOnline] = useState(true)
  const [params, setParams] = useState({ min_delay: 45, max_delay: 90, max_per_account: 30, mode: 'human', use_reserves: true })
  const [joinByAcc, setJoinByAcc] = useState({})
  const [applyResult, setApplyResult] = useState(null)

  const load = () => api.balancerPlan({ only_online: onlyOnline, max_actions: 500, mode: params.mode, use_reserves: params.use_reserves }).then(setPlan).catch(() => {})
  useEffect(() => { load() }, [onlyOnline, params.mode, params.use_reserves])

  useEffect(() => {
    const ids = (plan?.slots || []).map((s) => s.account_id)
    ids.forEach((id) => api.joinStatus(id).then((js) => {
      setJoinByAcc((prev) => ({ ...prev, [id]: { ...js, account_id: id } }))
    }).catch(() => {}))
  }, [plan?.slots?.length])

  useEffect(() => subscribe((m) => {
    if (m.event === 'join_status' && m.data?.account_id != null) {
      setJoinByAcc((prev) => ({ ...prev, [m.data.account_id]: m.data }))
    }
  }), [])

  const stopAcc = async (id) => {
    try { await api.joinStop(id); load() } catch (e) { toast.error(e.message) }
  }

  const apply = async () => {
    if (!plan?.actions?.length) return
    if (!await confirm({ title: t('balancer.confirmApply', { count: plan.actions.length }), confirmText: t('common.confirm') })) return
    setBusy(true)
    setApplyResult(null)
    try {
      const r = await api.balancerApply(params)
      setApplyResult(r)
      await load()
    } catch (e) { toast.error(e.message) }
    finally { setBusy(false) }
  }

  const anyRunning = useMemo(() => Object.values(joinByAcc).some((js) => js?.running), [joinByAcc])

  const slots = plan?.slots || []
  const actions = plan?.actions || []

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3 flex-wrap">
        <h1 className="text-xl font-semibold">{t('balancer.title')}</h1>
        <span className="text-sm text-zinc-500">{t('balancer.subtitle')}</span>
        <div className="flex-1" />
        <label className="flex items-center gap-2 text-xs text-zinc-400">
          <input type="checkbox" checked={onlyOnline} onChange={(e) => setOnlyOnline(e.target.checked)} />
          {t('balancer.onlyOnline')}
        </label>
        <button onClick={load} className="px-3 py-1.5 rounded bg-zinc-800 hover:bg-zinc-700 text-sm">
          {t('balancer.recompute')}
        </button>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Card label={t('balancer.cards.accounts')} value={slots.length} sub={`${slots.filter((s) => s.online).length} ${t('balancer.cards.online')}`} />
        <Card label={t('balancer.cards.capacityTotal')} value={slots.reduce((a, s) => a + s.max_groups, 0)} />
        <Card label={t('balancer.cards.capacityUsed')} value={slots.reduce((a, s) => a + s.current, 0)} sub={`${slots.reduce((a, s) => a + s.capacity, 0)} ${t('balancer.cards.free')}`} />
        <Card label={t('balancer.cards.unassigned')} value={plan?.unassigned_groups ?? 0} sub={`${actions.length} ${t('balancer.cards.actions')}`} />
      </div>

      <div className="rounded-lg border border-zinc-800 overflow-hidden">
        <div className="bg-zinc-900 px-3 py-2 text-xs uppercase text-zinc-400">{t('balancer.slotsTitle')}</div>
        <table className="w-full text-sm">
          <thead className="bg-zinc-900/60 text-zinc-500 text-xs">
            <tr>
              <th className="text-left px-3 py-2">{t('balancer.col.account')}</th>
              <th className="text-left px-3 py-2 w-24">{t('balancer.col.role')}</th>
              <th className="text-left px-3 py-2 w-24">{t('balancer.col.status')}</th>
              <th className="text-right px-3 py-2 w-28">{t('balancer.col.current')}</th>
              <th className="text-right px-3 py-2 w-28">{t('balancer.col.max')}</th>
              <th className="text-right px-3 py-2 w-28">{t('balancer.col.free')}</th>
              <th className="text-left px-3 py-2 w-40">{t('balancer.col.usage')}</th>
            </tr>
          </thead>
          <tbody>
            {slots.map((s) => {
              const pct = s.max_groups ? Math.round((s.current / s.max_groups) * 100) : 0
              return (
                <tr key={s.account_id} className="border-t border-zinc-800/60">
                  <td className="px-3 py-2 text-zinc-100">#{s.account_id} {s.phone || ''}</td>
                  <td className="px-3 py-2 text-zinc-400">{t(`accounts.roles.${s.role}`, { defaultValue: s.role })}</td>
                  <td className="px-3 py-2"><StatusBadge status={s.status} online={s.online} /></td>
                  <td className="px-3 py-2 text-right">{s.current}</td>
                  <td className="px-3 py-2 text-right text-zinc-400">{s.max_groups}</td>
                  <td className="px-3 py-2 text-right text-emerald-400">{s.capacity}</td>
                  <td className="px-3 py-2">
                    <div className="h-1.5 bg-zinc-800 rounded overflow-hidden">
                      <div className={`h-full ${pct > 90 ? 'bg-rose-500' : pct > 70 ? 'bg-amber-500' : 'bg-emerald-500'}`} style={{ width: `${pct}%` }} />
                    </div>
                    <div className="text-[10px] text-zinc-500 mt-0.5">{pct}%</div>
                  </td>
                </tr>
              )
            })}
            {slots.length === 0 && <tr><td colSpan={7} className="px-3 py-6 text-center text-zinc-500">{t('balancer.noSlots')}</td></tr>}
          </tbody>
        </table>
      </div>

      {slots.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {slots.map((s) => {
            const js = joinByAcc[s.account_id]
            const running = !!js?.running
            const total = js?.total || 0
            const done = js?.done || 0
            const pct = total ? Math.round((done / total) * 100) : 0
            return (
              <div key={s.account_id}
                   className={`rounded-lg border p-3 ${running ? 'border-amber-900/60 bg-amber-950/20' : 'border-zinc-800 bg-zinc-900/40'}`}>
                <div className="flex items-center gap-2 text-sm">
                  <span className="font-medium text-zinc-100">acc#{s.account_id} {s.phone || ''}</span>
                  <span className={`text-[10px] px-1.5 py-0.5 rounded ${running ? 'bg-amber-700 text-amber-100' : 'bg-zinc-800 text-zinc-400'}`}>
                    {running ? t('balancer.live.busy') : t('balancer.live.idle')}
                  </span>
                  {s.role === 'reserve' && (
                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-purple-900/60 text-purple-300">{t('accounts.roles.reserve')}</span>
                  )}
                  {s.warmup && (
                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-sky-900/60 text-sky-300">{t('balancer.live.warmup')}</span>
                  )}
                  {!s.active_now && (
                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-zinc-800 text-zinc-500" title={`${s.active_from}-${s.active_to} UTC`}>{t('balancer.live.outsideHours')}</span>
                  )}
                  <span className="text-[10px] text-zinc-500">{t('balancer.live.quota')}: {s.joins_today}/{s.daily_quota}</span>
                  <div className="flex-1" />
                  {running && (
                    <button onClick={() => stopAcc(s.account_id)}
                            className="text-xs px-2 py-0.5 rounded bg-rose-800 hover:bg-rose-700">
                      {t('balancer.live.stopBtn')}
                    </button>
                  )}
                </div>
                {(running || done > 0) ? (
                  <>
                    <div className="text-xs text-zinc-400 mt-2">
                      {t('balancer.live.progress', { done, total })}
                    </div>
                    <div className="h-1.5 bg-zinc-800 rounded overflow-hidden mt-1">
                      <div className={`h-full ${running ? 'bg-amber-500' : 'bg-zinc-600'}`} style={{ width: `${pct}%` }} />
                    </div>
                    <div className="flex gap-3 text-xs mt-2">
                      <span className="text-emerald-400">✓ {t('balancer.live.joined')}: {js?.joined || 0}</span>
                      <span className="text-zinc-400">{t('balancer.live.skipped')}: {js?.skipped || 0}</span>
                      <span className="text-rose-400">{t('balancer.live.errors')}: {js?.errors || 0}</span>
                    </div>
                    {js?.current && <div className="text-xs text-zinc-300 mt-1 truncate">{t('balancer.live.current', { target: js.current })}</div>}
                    {js?.last_error && <div className="text-xs text-rose-400 mt-1 truncate" title={js.last_error}>⚠ {js.last_error}</div>}
                  </>
                ) : (
                  <div className="text-xs text-zinc-500 mt-2">—</div>
                )}
              </div>
            )
          })}
        </div>
      )}

      <div className="rounded-lg border border-zinc-800 overflow-hidden">
        <div className="bg-zinc-900 px-3 py-2 flex items-center gap-3 flex-wrap">
          <div className="text-xs uppercase text-zinc-400 flex-1">{t('balancer.planTitle')} · {actions.length}</div>
          <label className="text-xs flex items-center gap-1">
            <span className="text-zinc-500">{t('balancer.params.mode')}</span>
            <select value={params.mode} onChange={(e) => setParams({ ...params, mode: e.target.value })}
                    className="px-1.5 py-0.5 bg-zinc-950 border border-zinc-800 rounded text-xs">
              <option value="burst">{t('balancer.modes.burst')}</option>
              <option value="human">{t('balancer.modes.human')}</option>
              <option value="daily_spread">{t('balancer.modes.daily_spread')}</option>
            </select>
          </label>
          <label className="text-xs flex items-center gap-1">
            <input type="checkbox" checked={params.use_reserves} onChange={(e) => setParams({ ...params, use_reserves: e.target.checked })} />
            <span className="text-zinc-500">{t('balancer.params.useReserves')}</span>
          </label>
          <label className="text-xs flex items-center gap-1">
            <span className="text-zinc-500">{t('balancer.params.minDelay')}</span>
            <input type="number" value={params.min_delay} onChange={(e) => setParams({ ...params, min_delay: +e.target.value })}
                   className="w-16 bg-zinc-950 border border-zinc-800 rounded px-1 py-0.5" />
          </label>
          <label className="text-xs flex items-center gap-1">
            <span className="text-zinc-500">{t('balancer.params.maxDelay')}</span>
            <input type="number" value={params.max_delay} onChange={(e) => setParams({ ...params, max_delay: +e.target.value })}
                   className="w-16 bg-zinc-950 border border-zinc-800 rounded px-1 py-0.5" />
          </label>
          <label className="text-xs flex items-center gap-1">
            <span className="text-zinc-500">{t('balancer.params.maxPerAccount')}</span>
            <input type="number" value={params.max_per_account} onChange={(e) => setParams({ ...params, max_per_account: +e.target.value })}
                   className="w-16 bg-zinc-950 border border-zinc-800 rounded px-1 py-0.5" />
          </label>
          <button onClick={apply} disabled={busy || !actions.length || anyRunning}
                  title={anyRunning ? t('balancer.applyResult.noStarted') : ''}
                  className="px-3 py-1 rounded bg-rose-700 hover:bg-rose-600 disabled:opacity-40 text-sm">
            {busy ? '…' : t('balancer.applyBtn')}
          </button>
        </div>
        {applyResult && (
          <div className="px-3 py-2 border-t border-zinc-800 bg-zinc-950/40 text-xs flex flex-wrap gap-3">
            <span className="text-emerald-400">✓ {t('balancer.applyResult.started', { count: applyResult.started?.length || 0 })}</span>
            <span className="text-amber-400">{t('balancer.applyResult.skipped', { count: applyResult.skipped?.length || 0 })}</span>
            <span className="text-zinc-400">{t('balancer.applyResult.total', { count: applyResult.total_actions || 0 })}</span>
            {applyResult.skipped?.length > 0 && applyResult.started?.length === 0 && (
              <span className="text-rose-400">{t('balancer.applyResult.noStarted')}</span>
            )}
          </div>
        )}
        <table className="w-full text-sm">
          <thead className="bg-zinc-900/60 text-zinc-500 text-xs">
            <tr>
              <th className="text-left px-3 py-2 w-24">{t('balancer.col.account')}</th>
              <th className="text-left px-3 py-2">{t('balancer.col.group')}</th>
              <th className="text-left px-3 py-2 w-40">{t('balancer.col.username')}</th>
            </tr>
          </thead>
          <tbody>
            {actions.slice(0, 200).map((a, i) => (
              <tr key={i} className="border-t border-zinc-800/60">
                <td className="px-3 py-2 text-zinc-300">#{a.account_id}</td>
                <td className="px-3 py-2 text-zinc-100 truncate max-w-[420px]">{a.title}</td>
                <td className="px-3 py-2 text-zinc-400">{a.username ? '@' + a.username : '—'}</td>
              </tr>
            ))}
            {actions.length === 0 && <tr><td colSpan={3} className="px-3 py-6 text-center text-zinc-500">{t('balancer.noActions')}</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function Card({ label, value, sub }) {
  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900/40 p-3">
      <div className="text-xs uppercase text-zinc-500">{label}</div>
      <div className="text-2xl font-semibold text-zinc-100">{value}</div>
      {sub && <div className="text-xs text-zinc-500 mt-0.5">{sub}</div>}
    </div>
  )
}

function StatusBadge({ status, online }) {
  const { t } = useTranslation()
  const color = online && status === 'online' ? 'bg-emerald-900/50 text-emerald-300'
              : status === 'flood' ? 'bg-amber-900/50 text-amber-300'
              : status === 'banned' ? 'bg-rose-900/50 text-rose-300'
              : 'bg-zinc-800 text-zinc-400'
  return <span className={`px-2 py-0.5 rounded text-xs ${color}`}>{t(`common.statuses.${status}`, { defaultValue: status })}</span>
}
