import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import {
  RefreshCw, Settings as SettingsIcon, Activity, Shield, Zap,
  AlertTriangle, BookOpen, PlayCircle, Cpu, Network,
  Pause, Play, RotateCcw, Wand2,
} from 'lucide-react'

import PageHeader from '../components/PageHeader.jsx'
import Card from '../components/Card.jsx'
import Button from '../components/Button.jsx'
import Modal from '../components/Modal.jsx'
import { useToast } from '../components/Toast.jsx'
import useSocketStatus from '../hooks/useSocketStatus.js'
import { subscribe } from '../socket.js'
import { api } from '../api.js'

export default function Orchestrator() {
  const { t } = useTranslation()
  const toast = useToast()
  const live = useSocketStatus()
  const [status, setStatus] = useState(null)
  const [plan, setPlan] = useState(null)
  const [cfg, setCfg] = useState(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const debRef = useRef(null)

  const load = async () => {
    try {
      const [st, pl, c] = await Promise.all([
        api.orchestratorStatus(),
        api.orchestratorCoveragePreview(),
        api.orchestratorSettings(),
      ])
      setStatus(st); setPlan(pl); setCfg(c)
    } catch (e) { toast.error(e.message) }
  }

  useEffect(() => { load(); const ti = setInterval(load, 60000); return () => clearInterval(ti) }, [])

  // realtime: рефетч при любом orchestrator-событии
  useEffect(() => subscribe((m) => {
    if (!['orchestrator_status','coverage_alert','failover_event','orchestrator_join_session',
          'orchestrator_settings_changed','account_status','account_changed','warmup_session']
        .includes(m.event)) return
    if (debRef.current) clearTimeout(debRef.current)
    debRef.current = setTimeout(() => { debRef.current = null; load() }, 500)
  }), [])

  const recompute = async () => {
    setBusy(true)
    try { await api.orchestratorCoverageTick(); toast.success(t('orchestrator.recomputed')); await load() }
    catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }

  const applyBurst = async () => {
    setBusy(true)
    try {
      const r = await api.orchestratorCoverageApply('burst')
      toast.success(t('orchestrator.appliedBurst', { count: (r?.apply?.started || []).reduce((s, x) => s + (x.queued || 0), 0) }))
      await load()
    } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }

  const triggerJoinSession = async () => {
    setBusy(true)
    try { await api.orchestratorJoinSession(); toast.success(t('orchestrator.joinSessionFired')) }
    catch (e) { toast.error(e.message) } finally { setBusy(false); load() }
  }

  const triggerDiscovery = async () => {
    setBusy(true)
    try { await api.orchestratorDiscoverySession(); toast.success(t('orchestrator.discoveryFired')) }
    catch (e) { toast.error(e.message) } finally { setBusy(false); load() }
  }

  const triggerFailover = async () => {
    setBusy(true)
    try { const r = await api.orchestratorFailoverScan(); toast.success(t('orchestrator.failoverFired', { n: r?.checked ?? 0 })) }
    catch (e) { toast.error(e.message) } finally { setBusy(false); load() }
  }

  const fleet = status?.fleet
  const cov = status?.coverage
  const totals = cov?.totals || {}
  const util = cov?.fleet_utilization_pct ?? 0
  const bottleneck = cov?.bottleneck

  return (
    <div className="space-y-5">
      <PageHeader
        title={<span className="flex items-center gap-2"><Cpu size={20} className="text-brand-300" />{t('orchestrator.title')}</span>}
        subtitle={t('orchestrator.subtitle')}
        live={live}
        actions={<>
          <Button size="sm" variant="ghost" icon={<RefreshCw size={14} />} onClick={load} busy={busy}>
            {t('common.refresh')}
          </Button>
          <Button size="sm" variant="secondary" icon={<SettingsIcon size={14} />} onClick={() => setSettingsOpen(true)}>
            {t('common.settings')}
          </Button>
          <Link to="/orchestrator/journal" className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-ink-800 hover:bg-ink-700 text-sm text-ink-200 transition-colors">
            <BookOpen size={13} /> {t('orchestrator.journal')}
          </Link>
        </>}
      />

      {/* Главные toggles */}
      {cfg && (
        <Card title={t('orchestrator.toggles.title')}>
          <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
            {[
              ['auto_failover_enabled', 'orchestrator.toggles.failover'],
              ['auto_join_enabled',     'orchestrator.toggles.autoJoin'],
              ['auto_promote_enabled',  'orchestrator.toggles.promote'],
              ['auto_demote_on_ban_enabled', 'orchestrator.toggles.demoteOnBan'],
              ['discovery_autopilot_enabled', 'orchestrator.toggles.discoveryAutopilot'],
              ['warmup_isolation_enabled',    'orchestrator.toggles.warmupIsolation'],
            ].map(([key, label]) => (
              <ToggleRow key={key} label={t(label)} value={cfg[key]} onChange={async (v) => {
                try { const c = await api.orchestratorSettingsSave({ [key]: v }); setCfg(c); toast.success(t('common.saved')) }
                catch (e) { toast.error(e.message) }
              }} />
            ))}
          </div>
        </Card>
      )}

      {/* KPI ряд */}
      {fleet && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <Kpi label={t('orchestrator.kpi.healthyCrawlers')}
               value={`${fleet.totals.healthy_crawlers}/${fleet.totals.total_crawlers}`}
               tone="emerald" icon={<Shield size={14} />} />
          <Kpi label={t('orchestrator.kpi.warming')}
               value={fleet.totals.warming} tone="amber" icon={<Activity size={14} />} />
          <Kpi label={t('orchestrator.kpi.utilization')}
               value={`${util}%`} tone="brand" icon={<Network size={14} />}
               sub={bottleneck ? t('orchestrator.bottleneck.' + bottleneck) : null} />
          <Kpi label={t('orchestrator.kpi.uncovered')}
               value={totals.uncovered ?? 0}
               tone={(totals.uncovered ?? 0) > 0 ? 'rose' : 'ink'}
               icon={<AlertTriangle size={14} />} />
        </div>
      )}

      {/* Действия */}
      <Card title={t('orchestrator.actions.title')}>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="primary" icon={<PlayCircle size={14} />}
                  onClick={recompute} busy={busy}>
            {t('orchestrator.actions.recompute')}
          </Button>
          <Button size="sm" variant="secondary" icon={<Zap size={14} />}
                  onClick={applyBurst} busy={busy}>
            {t('orchestrator.actions.applyBurst')}
          </Button>
          <Button size="sm" variant="ghost" onClick={triggerJoinSession} busy={busy}>
            {t('orchestrator.actions.joinSession')}
          </Button>
          <Button size="sm" variant="ghost" onClick={triggerDiscovery} busy={busy}>
            {t('orchestrator.actions.discoverySession')}
          </Button>
          <Button size="sm" variant="ghost" onClick={triggerFailover} busy={busy}>
            {t('orchestrator.actions.failoverScan')}
          </Button>
          <Button size="sm" variant="ghost" onClick={async () => { setBusy(true); try { const r = await api.orchestratorAuditReserves(); toast.success(`audit_reserves: started=${(r?.started || []).length}`) } catch (e) { toast.error(e.message) } finally { setBusy(false); load() } }} busy={busy}>
            {t('orchestrator.actions.auditReserves')}
          </Button>
        </div>
      </Card>

      {/* Slots — утилизация по аккаунтам */}
      {plan?.slots && plan.slots.length > 0 && (
        <Card title={t('orchestrator.slots.title', { count: plan.slots.length })}>
          <div className="overflow-x-auto">
            <table className="w-full text-sm tabular">
              <thead className="text-2xs uppercase text-ink-400">
                <tr>
                  <th className="text-left py-1.5 px-2">{t('orchestrator.slots.account')}</th>
                  <th className="text-left py-1 px-2">{t('orchestrator.slots.role')}</th>
                  <th className="text-left py-1 px-2">{t('orchestrator.slots.status')}</th>
                  <th className="text-right py-1 px-2">{t('orchestrator.slots.load')}</th>
                  <th className="text-right py-1 px-2">{t('orchestrator.slots.target')}</th>
                  <th className="text-right py-1 px-2">{t('orchestrator.slots.quota')}</th>
                  <th className="text-left py-1 px-2 w-32">{t('orchestrator.slots.bar')}</th>
                  <th className="text-center py-1 px-2 w-72">{t('orchestrator.slots.actions')}</th>
                </tr>
              </thead>
              <tbody>
                {plan.slots.map((sl) => (
                  <SlotRow key={sl.account_id} sl={sl} t={t} onChanged={load} />
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* Coverage gaps */}
      {plan?.actions && plan.actions.length > 0 && (
        <Card title={t('orchestrator.actionsPlanned.title', { count: plan.actions.length })}>
          <div className="text-2xs uppercase text-ink-400 mb-1">{t('orchestrator.actionsPlanned.hint')}</div>
          <div className="max-h-96 overflow-y-auto divide-y divide-ink-800/60">
            {plan.actions.slice(0, 200).map((a, i) => (
              <div key={i} className="flex items-center gap-2 py-1.5 text-sm">
                <span className="text-2xs text-ink-500 w-12 tabular">#{a.account_id}</span>
                <span className="text-ink-100 truncate flex-1">{a.title || a.username}</span>
                <span className="text-2xs text-ink-500">{a.username ? '@' + a.username : ''}</span>
                <span className="text-2xs px-1.5 py-0.5 rounded bg-brand-500/10 text-brand-300">{a.reason}</span>
              </div>
            ))}
            {plan.actions.length > 200 && (
              <div className="py-2 text-2xs text-ink-500 text-center">{t('orchestrator.actionsPlanned.truncated', { total: plan.actions.length })}</div>
            )}
          </div>
        </Card>
      )}

      {settingsOpen && cfg && (
        <SettingsModal cfg={cfg} onClose={() => setSettingsOpen(false)} onSaved={(c) => { setCfg(c); load() }} />
      )}
    </div>
  )
}

function SlotRow({ sl, t, onChanged }) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const [role, setRole] = useState(sl.role)

  const wrap = async (fn) => {
    setBusy(true)
    try { await fn() } catch (e) { toast.error(e.message) } finally { setBusy(false); onChanged?.() }
  }

  const togglePause = () => wrap(async () => {
    await api.accountPatch(sl.account_id, { orchestrator_ignore: !sl.ignored })
    toast.success(sl.ignored ? t('orchestrator.slots.resumed') : t('orchestrator.slots.paused'))
  })
  const reassign = () => wrap(async () => {
    const r = await api.orchestratorReassign(sl.account_id)
    toast.success(t('orchestrator.slots.reassignDone', { n: r?.actions_planned ?? 0 }))
  })
  const clearState = () => wrap(async () => {
    const r = await api.accountClearOrchestratorState(sl.account_id)
    toast.success(t('orchestrator.slots.cleared', { what: (r?.cleared || []).join(', ') || '—' }))
  })
  const changeRole = (newRole) => {
    if (newRole === sl.role) return
    setRole(newRole)
    wrap(async () => {
      await api.accountPatch(sl.account_id, { role: newRole })
      toast.success(t('orchestrator.slots.roleChanged', { role: newRole }))
    })
  }

  return (
    <tr className={`border-t border-ink-800/60 hover:bg-ink-800/20 ${sl.ignored ? 'opacity-60' : ''}`}>
      <td className="px-2 py-1 text-ink-100">
        #{sl.account_id} <span className="text-ink-500">{sl.phone || ''}</span>
      </td>
      <td className="px-2 py-1">
        <select value={role} onChange={(e) => changeRole(e.target.value)} disabled={busy}
                className="px-1.5 py-0.5 bg-ink-950/60 border border-ink-800 rounded text-2xs text-ink-200 focus:border-brand-500 focus:outline-none">
          {['crawler','outreach','personal','reserve'].map((r) => (
            <option key={r} value={r}>{r}</option>
          ))}
        </select>
      </td>
      <td className="px-2 py-1">
        {sl.warming  && <span className="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 text-2xs mr-1">warming</span>}
        {sl.ignored  && <span className="px-1.5 py-0.5 rounded bg-ink-700 text-ink-300 text-2xs mr-1">ignored</span>}
        {sl.flood_until && <span className="px-1.5 py-0.5 rounded bg-rose-500/15 text-rose-300 text-2xs mr-1">flood</span>}
        <span className={sl.online ? 'text-emerald-300' : 'text-ink-500'}>{sl.status}</span>
      </td>
      <td className="px-2 py-1 text-right text-ink-200">{sl.load}</td>
      <td className="px-2 py-1 text-right text-ink-400">{sl.target_capacity} <span className="text-2xs">/ {sl.max_groups}</span></td>
      <td className="px-2 py-1 text-right text-ink-400">{sl.quota_left}/{sl.daily_quota}</td>
      <td className="px-2 py-1">
        <div className="h-1.5 rounded-full bg-ink-800 overflow-hidden">
          <div className={`h-full ${sl.utilization_pct > 100 ? 'bg-rose-400' : sl.utilization_pct > 80 ? 'bg-amber-400' : 'bg-emerald-400'}`}
               style={{ width: `${Math.min(100, sl.utilization_pct)}%` }} />
        </div>
      </td>
      <td className="px-2 py-1">
        <div className="flex items-center justify-center gap-1">
          <button onClick={togglePause} disabled={busy}
                  title={sl.ignored ? t('orchestrator.slots.resume') : t('orchestrator.slots.pause')}
                  className={`p-1 rounded text-2xs ${sl.ignored
                    ? 'bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                    : 'bg-ink-800 hover:bg-ink-700 text-ink-300 border border-ink-700'}`}>
            {sl.ignored ? <Play size={12} /> : <Pause size={12} />}
          </button>
          <button onClick={reassign} disabled={busy}
                  title={t('orchestrator.slots.reassign')}
                  className="p-1 rounded text-2xs bg-amber-500/10 hover:bg-amber-500/20 text-amber-300 border border-amber-500/30">
            <Wand2 size={12} />
          </button>
          <button onClick={clearState} disabled={busy || (!sl.flood_until && !sl.ignored)}
                  title={t('orchestrator.slots.clearState')}
                  className="p-1 rounded text-2xs bg-ink-800 hover:bg-ink-700 text-ink-300 border border-ink-700 disabled:opacity-40">
            <RotateCcw size={12} />
          </button>
          <Link to={`/accounts`} className="p-1 rounded text-2xs bg-ink-800 hover:bg-ink-700 text-ink-300 border border-ink-700"
                title={t('orchestrator.slots.openAccounts')}>
            <Cpu size={12} />
          </Link>
        </div>
      </td>
    </tr>
  )
}


function Kpi({ label, value, tone = 'ink', sub, icon }) {
  const toneCls = {
    emerald: 'border-emerald-500/30 bg-emerald-500/5 text-emerald-300',
    amber:   'border-amber-500/30 bg-amber-500/5 text-amber-300',
    brand:   'border-brand-500/30 bg-brand-500/5 text-brand-300',
    rose:    'border-rose-500/30 bg-rose-500/5 text-rose-300',
    ink:     'border-ink-700 bg-ink-900/40 text-ink-200',
  }[tone]
  return (
    <div className={`rounded-lg border ${toneCls} p-3`}>
      <div className="flex items-center gap-1.5 text-2xs uppercase opacity-80">{icon}{label}</div>
      <div className="text-2xl font-semibold tabular mt-1">{value}</div>
      {sub && <div className="text-2xs text-ink-400 mt-1">{sub}</div>}
    </div>
  )
}

function ToggleRow({ label, value, onChange }) {
  return (
    <label className="flex items-center justify-between gap-2 px-3 py-2 rounded-md border border-ink-800 bg-ink-900/40 cursor-pointer hover:border-ink-700">
      <span className="text-sm text-ink-200">{label}</span>
      <input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)}
             className="accent-brand-500" />
    </label>
  )
}

function SettingsModal({ cfg, onClose, onSaved }) {
  const { t } = useTranslation()
  const toast = useToast()
  const [draft, setDraft] = useState({ ...cfg })
  const set = (k, v) => setDraft((p) => ({ ...p, [k]: v }))

  const save = async () => {
    try { const c = await api.orchestratorSettingsSave(draft); onSaved(c); toast.success(t('common.saved')); onClose() }
    catch (e) { toast.error(e.message) }
  }

  return (
    <Modal onClose={onClose} title={t('orchestrator.settings.title')} size="lg">
      <div className="space-y-4 max-h-[70vh] overflow-y-auto pr-2">
        <Section title={t('orchestrator.settings.coverage')}>
          <NumField label={t('orchestrator.settings.targetCoveragePct')}
                    value={draft.target_coverage_pct} min={1} max={100}
                    onChange={(v) => set('target_coverage_pct', v)} />
          <NumField label={t('orchestrator.settings.redundancyFactor')}
                    value={draft.redundancy_factor} min={1} max={20}
                    onChange={(v) => set('redundancy_factor', v)} />
          <NumField label={t('orchestrator.settings.minRedundancy')}
                    value={draft.min_redundancy} min={0} max={20}
                    onChange={(v) => set('min_redundancy', v)} />
          <NumField label={t('orchestrator.settings.coverageTickMin')}
                    value={draft.coverage_tick_interval_min} min={1} max={1440}
                    onChange={(v) => set('coverage_tick_interval_min', v)} />
        </Section>

        <Section title={t('orchestrator.settings.reserve')}>
          <NumField label={t('orchestrator.settings.reserveActivateThreshold')}
                    value={draft.reserve_activate_threshold} step={0.05} min={0} max={1}
                    onChange={(v) => set('reserve_activate_threshold', v)} />
          <NumField label={t('orchestrator.settings.reservePoolPct')}
                    value={draft.reserve_pool_size_pct} min={0} max={100}
                    onChange={(v) => set('reserve_pool_size_pct', v)} />
        </Section>

        <Section title={t('orchestrator.settings.discovery')}>
          <NumField label={t('orchestrator.settings.discoverySessionsPerDay')}
                    value={draft.discovery_sessions_per_day} min={1} max={96}
                    onChange={(v) => set('discovery_sessions_per_day', v)} />
          <NumField label={t('orchestrator.settings.discoveryQueriesPerSession')}
                    value={draft.discovery_queries_per_session} min={1} max={200}
                    onChange={(v) => set('discovery_queries_per_session', v)} />
          <NumField label={t('orchestrator.settings.discoveryActiveFrom')}
                    value={draft.discovery_active_hour_from} min={0} max={23}
                    onChange={(v) => set('discovery_active_hour_from', v)} />
          <NumField label={t('orchestrator.settings.discoveryActiveTo')}
                    value={draft.discovery_active_hour_to} min={1} max={24}
                    onChange={(v) => set('discovery_active_hour_to', v)} />
          <SelectField label={t('orchestrator.settings.discoveryRotation')}
                       value={draft.discovery_rotation}
                       options={['round_robin','least_floodwait','least_load']}
                       onChange={(v) => set('discovery_rotation', v)} />
        </Section>

        <Section title={t('orchestrator.settings.failover')}>
          <NumField label={t('orchestrator.settings.failoverGraceSec')}
                    value={draft.failover_grace_sec} min={10} max={86400}
                    onChange={(v) => set('failover_grace_sec', v)} />
          <NumField label={t('orchestrator.settings.failoverMaxConcurrent')}
                    value={draft.failover_max_concurrent} min={1} max={1000}
                    onChange={(v) => set('failover_max_concurrent', v)} />
          <NumField label={t('orchestrator.settings.failoverAntiFlap')}
                    value={draft.failover_anti_flap_min} min={0} max={1440}
                    onChange={(v) => set('failover_anti_flap_min', v)} />
        </Section>

        <Section title={t('orchestrator.settings.joins')}>
          <NumField label={t('orchestrator.settings.joinSizeMin')}
                    value={draft.join_session_size_min} min={1} max={100}
                    onChange={(v) => set('join_session_size_min', v)} />
          <NumField label={t('orchestrator.settings.joinSizeMax')}
                    value={draft.join_session_size_max} min={1} max={1000}
                    onChange={(v) => set('join_session_size_max', v)} />
          <NumField label={t('orchestrator.settings.joinBreakMin')}
                    value={draft.join_session_break_min} min={0} max={1440}
                    onChange={(v) => set('join_session_break_min', v)} />
          <NumField label={t('orchestrator.settings.joinBreakMax')}
                    value={draft.join_session_break_max} min={0} max={1440}
                    onChange={(v) => set('join_session_break_max', v)} />
          <NumField label={t('orchestrator.settings.joinDailyCapPct')}
                    value={draft.join_daily_cap_pct} min={1} max={100}
                    onChange={(v) => set('join_daily_cap_pct', v)} />
        </Section>
      </div>

      <div className="flex justify-end gap-2 mt-4 pt-3 border-t border-ink-800">
        <Button variant="ghost" onClick={onClose}>{t('common.cancel')}</Button>
        <Button variant="primary" onClick={save}>{t('common.save')}</Button>
      </div>
    </Modal>
  )
}

function Section({ title, children }) {
  return (
    <div>
      <div className="text-2xs uppercase tracking-wider text-ink-400 mb-2">{title}</div>
      <div className="grid grid-cols-2 gap-2">{children}</div>
    </div>
  )
}

function NumField({ label, value, onChange, min, max, step }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-2xs text-ink-400">{label}</span>
      <input type="number" value={value ?? ''} min={min} max={max} step={step ?? 1}
             onChange={(e) => onChange(Number(e.target.value))}
             className="px-2 py-1.5 bg-ink-950/60 border border-ink-800 rounded-md text-sm text-ink-100 focus:border-brand-500 focus:outline-none" />
    </label>
  )
}

function SelectField({ label, value, options, onChange }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-2xs text-ink-400">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)}
              className="px-2 py-1.5 bg-ink-950/60 border border-ink-800 rounded-md text-sm text-ink-100 focus:border-brand-500 focus:outline-none">
        {options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    </label>
  )
}
