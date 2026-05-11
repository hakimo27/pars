import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Flame, Play, Pause, X as XIcon, RefreshCw, Settings as SettingsIcon,
  CheckCircle2, AlertTriangle, Clock, Activity, Zap, Shield,
} from 'lucide-react'

import PageHeader from '../components/PageHeader.jsx'
import Card from '../components/Card.jsx'
import Button from '../components/Button.jsx'
import Modal from '../components/Modal.jsx'
import EmptyState from '../components/EmptyState.jsx'
import { useToast } from '../components/Toast.jsx'
import { useConfirm } from '../components/ConfirmDialog.jsx'
import useSocketStatus from '../hooks/useSocketStatus.js'
import { subscribe } from '../socket.js'
import { api } from '../api.js'

const PHASE_TONE = {
  lurk:   { color: 'text-sky-300', bg: 'bg-sky-500/10', border: 'border-sky-500/30', icon: <Shield size={11} /> },
  engage: { color: 'text-amber-300', bg: 'bg-amber-500/10', border: 'border-amber-500/30', icon: <Activity size={11} /> },
  active: { color: 'text-emerald-300', bg: 'bg-emerald-500/10', border: 'border-emerald-500/30', icon: <Zap size={11} /> },
}

const STATUS_TONE = {
  planned:   { color: 'text-ink-400', bg: 'bg-ink-800', dot: 'bg-ink-500' },
  running:   { color: 'text-brand-300', bg: 'bg-brand-500/10', dot: 'bg-brand-400 animate-pulse' },
  paused:    { color: 'text-amber-300', bg: 'bg-amber-500/10', dot: 'bg-amber-400' },
  completed: { color: 'text-emerald-300', bg: 'bg-emerald-500/10', dot: 'bg-emerald-400' },
  failed:    { color: 'text-rose-300', bg: 'bg-rose-500/10', dot: 'bg-rose-400' },
  cancelled: { color: 'text-ink-400', bg: 'bg-ink-800', dot: 'bg-ink-600' },
}

export default function Warmup() {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const live = useSocketStatus()

  const [summary, setSummary] = useState(null)
  const [sessions, setSessions] = useState([])
  const [programs, setPrograms] = useState([])
  const [statusFilter, setStatusFilter] = useState('')
  const [active, setActive] = useState(null)        // selected session for modal
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [bulkOpen, setBulkOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const debounceRef = useRef(null)

  const load = async () => {
    try {
      const [sm, sess, prg] = await Promise.all([
        api.warmupSummary(),
        api.warmupSessions({ status: statusFilter || undefined, limit: 200 }),
        api.warmupPrograms(),
      ])
      setSummary(sm)
      setSessions(sess)
      setPrograms(prg.programs || [])
    } catch (e) { toast.error(e.message) }
  }

  useEffect(() => { load(); const ti = setInterval(load, 60000); return () => clearInterval(ti) /* eslint-disable-next-line */ }, [statusFilter])

  // realtime: warmup_session / warmup_action — debounce-рефетчим, чтобы бёрст
  // действий за тик не выливался в 50 параллельных HTTP-запросов
  useEffect(() => subscribe((m) => {
    if (m.event !== 'warmup_session' && m.event !== 'warmup_action') return
    if (debounceRef.current) clearTimeout(debounceRef.current)
    debounceRef.current = setTimeout(() => { debounceRef.current = null; load() }, 500)
    /* eslint-disable-next-line */
  }), [statusFilter])

  const onPause = async (sess) => {
    try { await api.warmupPause(sess.id); toast.success(t('warmup.toast.paused')); load() } catch (e) { toast.error(e.message) }
  }
  const onResume = async (sess) => {
    try { await api.warmupResume(sess.id); toast.success(t('warmup.toast.resumed')); load() } catch (e) { toast.error(e.message) }
  }
  const onCancel = async (sess) => {
    if (!await confirm({
      title: t('warmup.confirmCancel.title'),
      message: t('warmup.confirmCancel.hint', { acc: sess.phone || `#${sess.account_id}` }),
      kind: 'danger',
      confirmText: t('warmup.confirmCancel.confirm'),
    })) return
    try { await api.warmupCancel(sess.id); toast.success(t('warmup.toast.cancelled')); load() } catch (e) { toast.error(e.message) }
  }

  const onTickNow = async () => {
    setBusy(true)
    try {
      const r = await api.warmupTick(50)
      if (r.disabled) toast.warning(t('warmup.toast.disabled'))
      else if (r.inactive_window) toast.warning(t('warmup.toast.outsideHours', { hour: r.hour_utc }))
      else toast.success(t('warmup.toast.tickDone', { processed: r.processed ?? 0, actions: r.actions ?? 0, completed: r.completed ?? 0 }))
      load()
    } catch (e) { toast.error(e.message) }
    finally { setBusy(false) }
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title={<span className="flex items-center gap-2"><Flame size={20} className="text-amber-400" />{t('warmup.title')}</span>}
        subtitle={t('warmup.subtitle')}
        live={live}
        actions={
          <>
            <Button size="sm" variant="ghost" icon={<RefreshCw size={14} />} onClick={load}>
              {t('common.refresh')}
            </Button>
            <Button size="sm" variant="secondary" icon={<Zap size={14} />} onClick={onTickNow} busy={busy}>
              {t('warmup.tickNowBtn')}
            </Button>
            <Button size="sm" variant="secondary" icon={<SettingsIcon size={14} />} onClick={() => setSettingsOpen(true)}>
              {t('common.settings')}
            </Button>
            <Button size="sm" variant="primary" icon={<Play size={14} />} onClick={() => setBulkOpen(true)}>
              {t('warmup.bulkStartBtn')}
            </Button>
          </>
        }
      />

      {/* KPI */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        <Kpi label={t('warmup.kpi.running')} value={summary?.running_total ?? '—'} tone="brand" icon={<Activity size={14} />} />
        <Kpi label={t('warmup.kpi.completed')} value={summary?.completed_total ?? '—'} tone="success" icon={<CheckCircle2 size={14} />} />
        <Kpi label={t('warmup.kpi.paused')} value={summary?.paused_total ?? '—'} tone="warning" icon={<Pause size={14} />} />
        <Kpi label={t('warmup.kpi.actions24h')} value={summary?.actions_24h ?? '—'}
             hint={summary ? t('warmup.kpi.actionsOk', { ok: summary.actions_ok_24h }) : null}
             tone="info" icon={<Zap size={14} />} />
        <Kpi label={t('warmup.kpi.avgProgress')} value={summary ? `${summary.avg_progress_pct}%` : '—'}
             tone="default" icon={<Clock size={14} />} />
      </div>

      {/* Phase distribution */}
      {summary?.running_by_phase && Object.keys(summary.running_by_phase).length > 0 && (
        <Card title={t('warmup.phases.title')} subtitle={t('warmup.phases.subtitle')}>
          <div className="flex gap-2 flex-wrap">
            {['lurk', 'engage', 'active'].map((ph) => {
              const tone = PHASE_TONE[ph]
              const n = summary.running_by_phase[ph] || 0
              return (
                <div key={ph} className={`pill ${tone.border} ${tone.bg} ${tone.color}`}>
                  {tone.icon}
                  <span className="font-medium">{t(`warmup.phase.${ph}`)}</span>
                  <span className="tabular ml-1">{n}</span>
                </div>
              )
            })}
          </div>
        </Card>
      )}

      {/* Filters */}
      <div className="flex items-center gap-2 flex-wrap">
        <span className="text-2xs uppercase tracking-wider text-ink-500">{t('warmup.filter.status')}:</span>
        {[
          ['', t('common.all')],
          ['running', t('warmup.status.running')],
          ['paused', t('warmup.status.paused')],
          ['completed', t('warmup.status.completed')],
          ['failed', t('warmup.status.failed')],
          ['cancelled', t('warmup.status.cancelled')],
        ].map(([k, lbl]) => (
          <button key={k || 'all'}
                  onClick={() => setStatusFilter(k)}
                  className={`px-2 py-1 rounded text-xs transition-colors ${
                    statusFilter === k ? 'bg-brand-600 text-white' : 'bg-ink-800 text-ink-300 hover:bg-ink-700'
                  }`}>
            {lbl}
          </button>
        ))}
      </div>

      {/* Sessions list */}
      <Card padded={false}>
        {sessions.length === 0 ? (
          <EmptyState
            icon="🌱"
            title={t('warmup.empty.title')}
            hint={t('warmup.empty.hint')}
            action={
              <Button variant="primary" size="sm" icon={<Play size={14} />} onClick={() => setBulkOpen(true)}>
                {t('warmup.bulkStartBtn')}
              </Button>
            }
          />
        ) : (
          <div className="divide-y divide-ink-800/40">
            {sessions.map((s) => (
              <SessionRow key={s.id} sess={s}
                          onOpen={() => setActive(s)}
                          onPause={() => onPause(s)}
                          onResume={() => onResume(s)}
                          onCancel={() => onCancel(s)} />
            ))}
          </div>
        )}
      </Card>

      {active && (
        <SessionModal
          sessionId={active.id}
          onClose={() => setActive(null)}
          onChanged={() => { load() }}
        />
      )}

      {settingsOpen && (
        <SettingsModal onClose={() => setSettingsOpen(false)} />
      )}

      {bulkOpen && (
        <BulkStartModal programs={programs} onClose={() => setBulkOpen(false)} onDone={() => { setBulkOpen(false); load() }} />
      )}
    </div>
  )
}

function Kpi({ label, value, hint, tone = 'default', icon }) {
  const tones = {
    default: 'text-ink-100 border-ink-800',
    brand:   'text-brand-300 border-brand-500/30 bg-brand-500/5',
    success: 'text-emerald-300 border-emerald-500/30 bg-emerald-500/5',
    warning: 'text-amber-300 border-amber-500/30 bg-amber-500/5',
    info:    'text-sky-300 border-sky-500/30 bg-sky-500/5',
  }
  return (
    <div className={`rounded-xl border p-3 ${tones[tone]}`}>
      <div className="flex items-center justify-between text-2xs uppercase tracking-wider text-ink-400 font-medium">
        <span className="truncate">{label}</span>
        <span className="text-ink-500">{icon}</span>
      </div>
      <div className="mt-1 text-2xl font-semibold tabular">{value}</div>
      {hint && <div className="text-2xs text-ink-500 mt-0.5">{hint}</div>}
    </div>
  )
}

function SessionRow({ sess, onOpen, onPause, onResume, onCancel }) {
  const { t } = useTranslation()
  const phase = PHASE_TONE[sess.current_phase] || PHASE_TONE.lurk
  const status = STATUS_TONE[sess.status] || STATUS_TONE.planned
  const next = sess.next_action_at ? new Date(sess.next_action_at) : null
  const diffMs = next ? (next - Date.now()) : null
  const nextLabel = (() => {
    if (sess.status !== 'running') return null
    if (diffMs === null) return t('warmup.waitingTick')
    if (diffMs <= 0) return t('warmup.waitingTick')
    if (diffMs < 60000) return t('warmup.nextInSec', { sec: Math.max(1, Math.round(diffMs / 1000)) })
    return t('warmup.nextIn', { min: Math.round(diffMs / 60000) })
  })()

  return (
    <div className="px-4 py-3 flex items-center gap-3 hover:bg-ink-800/20 transition-colors cursor-pointer group" onClick={onOpen}>
      <div className={`w-1.5 h-1.5 rounded-full shrink-0 ${status.dot}`} />
      <div className="flex-1 min-w-0 grid grid-cols-12 gap-3 items-center">
        <div className="col-span-3 min-w-0">
          <div className="text-sm font-medium text-ink-100 truncate">
            {sess.phone || sess.username || `acc#${sess.account_id}`}
          </div>
          <div className="text-2xs text-ink-500 truncate">
            {sess.role || '—'} · {sess.acc_status || '—'}
          </div>
        </div>
        <div className="col-span-2">
          <span className={`pill ${phase.border} ${phase.bg} ${phase.color}`}>
            {phase.icon}
            {t(`warmup.phase.${sess.current_phase}`)}
          </span>
        </div>
        <div className="col-span-3">
          <div className="flex items-center gap-2 text-2xs text-ink-400">
            <span className="tabular">{t('warmup.dayOfTotal', { day: sess.current_day, total: sess.total_days })}</span>
            <span className="tabular">{sess.progress_pct}%</span>
          </div>
          <div className="mt-1 h-1 rounded-full bg-ink-800 overflow-hidden">
            <div className={`h-full ${phase.color.replace('text-', 'bg-')} transition-all`} style={{ width: `${sess.progress_pct}%` }} />
          </div>
        </div>
        <div className="col-span-2 text-2xs text-ink-400 tabular">
          {sess.status === 'running' && nextLabel ? (
            <>{nextLabel}</>
          ) : (
            <span className={status.color}>{t(`warmup.status.${sess.status}`)}</span>
          )}
          {sess.last_error && (
            <div className="text-rose-400 truncate" title={sess.last_error}>⚠ {sess.last_error}</div>
          )}
        </div>
        <div className="col-span-2 flex items-center gap-1 justify-end opacity-0 group-hover:opacity-100 transition-opacity" onClick={(e) => e.stopPropagation()}>
          {sess.status === 'running' && (
            <button onClick={onPause} title={t('warmup.actions.pause')} className="p-1.5 rounded text-ink-300 hover:text-amber-300 hover:bg-amber-500/10">
              <Pause size={13} />
            </button>
          )}
          {(sess.status === 'paused' || sess.status === 'failed') && (
            <button onClick={onResume} title={t('warmup.actions.resume')} className="p-1.5 rounded text-ink-300 hover:text-emerald-300 hover:bg-emerald-500/10">
              <Play size={13} />
            </button>
          )}
          {sess.status !== 'completed' && sess.status !== 'cancelled' && (
            <button onClick={onCancel} title={t('warmup.actions.cancel')} className="p-1.5 rounded text-ink-300 hover:text-rose-300 hover:bg-rose-500/10">
              <XIcon size={13} />
            </button>
          )}
        </div>
      </div>
    </div>
  )
}

function SessionModal({ sessionId, onClose, onChanged }) {
  const { t } = useTranslation()
  const [data, setData] = useState(null)
  const toast = useToast()
  const debRef = useRef(null)

  const load = () => api.warmupSession(sessionId).then(setData).catch((e) => toast.error(e.message))
  useEffect(() => { load(); const ti = setInterval(load, 30000); return () => clearInterval(ti) /* eslint-disable-next-line */ }, [sessionId])

  // realtime: реагируем только на события «своей» сессии
  useEffect(() => subscribe((m) => {
    if (m.event !== 'warmup_session' && m.event !== 'warmup_action') return
    if (m.data?.session_id !== sessionId) return
    if (debRef.current) clearTimeout(debRef.current)
    debRef.current = setTimeout(() => { debRef.current = null; load() }, 300)
    /* eslint-disable-next-line */
  }), [sessionId])

  if (!data) return null
  const status = STATUS_TONE[data.status] || STATUS_TONE.planned
  const phase = PHASE_TONE[data.current_phase] || PHASE_TONE.lurk
  const today = data.plan?.[data.current_day - 1]
  const todayStats = data.stats?.[`d${data.current_day}`] || {}

  const statKeys = ['joins', 'reads', 'reacts', 'views', 'dms', 'posts', 'profile_updates']
  const actionMap = { joins: 'join', reads: 'read_dialog', reacts: 'react', views: 'view', dms: 'send_dm', posts: 'post', profile_updates: 'profile_update' }

  return (
    <Modal
      title={
        <span className="flex items-center gap-2">
          <Flame size={16} className="text-amber-400" />
          {data.account.phone || data.account.username || `acc#${data.account.id}`}
          <span className={`pill ${status.bg} ${status.color}`}>{t(`warmup.status.${data.status}`)}</span>
        </span>
      }
      subtitle={`${data.program} · ${t('warmup.dayOfTotal', { day: data.current_day, total: data.total_days })} · ${data.progress_pct}%`}
      wide
      onClose={onClose}
    >
      {/* Today plan vs done */}
      {today && (
        <div className="rounded-lg border border-ink-800 bg-ink-950/40 p-3">
          <div className="flex items-center gap-2 mb-2">
            <span className={`pill ${phase.border} ${phase.bg} ${phase.color}`}>{phase.icon} {t(`warmup.phase.${data.current_phase}`)}</span>
            <div className="text-xs text-ink-400">{t('warmup.modal.todayPlan')}</div>
          </div>
          <div className="grid grid-cols-4 md:grid-cols-7 gap-2">
            {statKeys.map((k) => {
              const planned = today[k] || 0
              const done = todayStats[actionMap[k]] || 0
              if (planned === 0) return null
              const ratio = planned ? Math.min(100, (done / planned) * 100) : 0
              return (
                <div key={k} className="rounded border border-ink-800 bg-ink-900/40 p-2">
                  <div className="text-2xs uppercase tracking-wider text-ink-500">{t(`warmup.action.${k}`)}</div>
                  <div className="text-base font-semibold tabular text-ink-100 mt-0.5">{done}<span className="text-ink-500 text-xs">/{planned}</span></div>
                  <div className="mt-1 h-0.5 rounded-full bg-ink-800 overflow-hidden">
                    <div className={`h-full ${ratio >= 100 ? 'bg-emerald-500' : 'bg-brand-500'}`} style={{ width: `${ratio}%` }} />
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* Recent actions */}
      <div>
        <div className="text-xs uppercase tracking-wider text-ink-500 mb-2">{t('warmup.modal.recentActions')}</div>
        {data.recent_actions.length === 0 ? (
          <div className="text-sm text-ink-400">{t('warmup.modal.noActionsYet')}</div>
        ) : (
          <div className="rounded-lg border border-ink-800 overflow-hidden max-h-72 overflow-y-auto">
            <table className="w-full text-xs">
              <thead className="bg-ink-900 text-ink-500 text-2xs uppercase sticky top-0">
                <tr>
                  <th className="text-left px-2.5 py-1.5">{t('warmup.modal.col.at')}</th>
                  <th className="text-left px-2.5 py-1.5">{t('warmup.modal.col.day')}</th>
                  <th className="text-left px-2.5 py-1.5">{t('warmup.modal.col.action')}</th>
                  <th className="text-left px-2.5 py-1.5">{t('warmup.modal.col.target')}</th>
                  <th className="text-center px-2.5 py-1.5 w-14">{t('warmup.modal.col.ok')}</th>
                </tr>
              </thead>
              <tbody>
                {data.recent_actions.map((a, i) => (
                  <tr key={i} className="border-t border-ink-800/60">
                    <td className="px-2.5 py-1.5 text-ink-400 tabular">{a.at ? new Date(a.at).toLocaleTimeString() : '—'}</td>
                    <td className="px-2.5 py-1.5 text-ink-400">d{a.day} · {a.phase}</td>
                    <td className="px-2.5 py-1.5 text-ink-100">{a.action}</td>
                    <td className="px-2.5 py-1.5 text-ink-300 truncate max-w-[200px]">{a.target || '—'}</td>
                    <td className="px-2.5 py-1.5 text-center">
                      {a.ok
                        ? <CheckCircle2 size={13} className="text-emerald-400 inline" />
                        : <span title={a.error || ''}><AlertTriangle size={13} className="text-rose-400 inline" /></span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {data.last_error && (
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/5 px-3 py-2 text-xs text-rose-200">
          ⚠ {data.last_error}
        </div>
      )}
    </Modal>
  )
}

function SettingsModal({ onClose }) {
  const { t } = useTranslation()
  const toast = useToast()
  const [cfg, setCfg] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { api.warmupSettings().then(setCfg).catch((e) => toast.error(e.message)) /* eslint-disable-next-line */ }, [])
  if (!cfg) return null
  const setK = (k, v) => setCfg({ ...cfg, [k]: v })
  const save = async () => {
    setBusy(true)
    try { await api.warmupSettingsSave(cfg); toast.success(t('common.saved')); onClose() } catch (e) { toast.error(e.message) }
    finally { setBusy(false) }
  }
  return (
    <Modal
      title={<span className="flex items-center gap-2"><SettingsIcon size={16} />{t('warmup.settings.title')}</span>}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" size="sm" onClick={onClose}>{t('common.cancel')}</Button>
          <Button variant="primary" size="sm" onClick={save} busy={busy}>{t('common.save')}</Button>
        </>
      }
    >
      <Field label={t('warmup.settings.enabled')}>
        <label className="inline-flex items-center gap-2 text-sm">
          <input type="checkbox" checked={cfg.enabled} onChange={(e) => setK('enabled', e.target.checked)} className="accent-brand-500" />
          {cfg.enabled ? t('warmup.settings.enabledOn') : t('warmup.settings.enabledOff')}
        </label>
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <NumField label={t('warmup.settings.batchSize')} value={cfg.batch_size} onChange={(v) => setK('batch_size', v)} min={1} max={500} />
        <NumField label={t('warmup.settings.parallel')} value={cfg.parallel_workers} onChange={(v) => setK('parallel_workers', v)} min={1} max={64} />
        <NumField label={t('warmup.settings.activeStart')} value={cfg.active_hours_start} onChange={(v) => setK('active_hours_start', v)} min={0} max={23} />
        <NumField label={t('warmup.settings.activeEnd')} value={cfg.active_hours_end} onChange={(v) => setK('active_hours_end', v)} min={0} max={24} />
        <NumField label={t('warmup.settings.minPause')} value={cfg.min_action_pause_sec} onChange={(v) => setK('min_action_pause_sec', v)} min={10} max={3600} />
        <NumField label={t('warmup.settings.maxPause')} value={cfg.max_action_pause_sec} onChange={(v) => setK('max_action_pause_sec', v)} min={30} max={7200} />
      </div>
      <div className="text-2xs text-ink-500">{t('warmup.settings.hint')}</div>
    </Modal>
  )
}

function BulkStartModal({ programs, onClose, onDone }) {
  const { t } = useTranslation()
  const toast = useToast()
  const [accounts, setAccounts] = useState([])
  const [picked, setPicked] = useState(new Set())
  const [program, setProgram] = useState('standard_14d')
  const [filter, setFilter] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.accounts().then((rows) => {
      // показываем только аккаунты без активной сессии или paused/failed
      setAccounts(rows)
    }).catch((e) => toast.error(e.message))
  /* eslint-disable-next-line */ }, [])

  const filtered = useMemo(() => {
    const f = filter.toLowerCase()
    return accounts.filter((a) => !f || (a.phone || '').toLowerCase().includes(f) || (a.username || '').toLowerCase().includes(f) || (a.role || '').includes(f))
  }, [accounts, filter])

  const togglePick = (id) => {
    setPicked((prev) => { const next = new Set(prev); next.has(id) ? next.delete(id) : next.add(id); return next })
  }
  const pickAll = () => setPicked(new Set(filtered.map((a) => a.id)))
  const clearPick = () => setPicked(new Set())

  const start = async () => {
    if (picked.size === 0) return
    setBusy(true)
    try {
      const r = await api.warmupBulkStart(Array.from(picked), program)
      toast.success(t('warmup.bulkStart.done', { started: r.started, resumed: r.resumed, failed: r.failed?.length || 0 }))
      onDone()
    } catch (e) { toast.error(e.message) }
    finally { setBusy(false) }
  }

  return (
    <Modal
      title={<span className="flex items-center gap-2"><Play size={16} />{t('warmup.bulkStart.title')}</span>}
      subtitle={t('warmup.bulkStart.subtitle')}
      wide
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" size="sm" onClick={onClose}>{t('common.cancel')}</Button>
          <Button variant="primary" size="sm" onClick={start} disabled={picked.size === 0} busy={busy}>
            {t('warmup.bulkStart.startN', { n: picked.size })}
          </Button>
        </>
      }
    >
      <Field label={t('warmup.bulkStart.program')}>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
          {programs.map((p) => (
            <button key={p.name} onClick={() => setProgram(p.name)}
                    className={`text-left rounded-lg border p-3 transition-colors ${
                      program === p.name ? 'border-brand-500/50 bg-brand-500/10' : 'border-ink-800 bg-ink-900/40 hover:border-ink-700'
                    }`}>
              <div className="text-sm font-medium text-ink-100">{t(`warmup.programs.${p.name}.name`, { defaultValue: p.name })}</div>
              <div className="text-2xs text-ink-400 mt-1">
                {p.total_days} {t('warmup.bulkStart.days')} · {p.total_actions} {t('warmup.bulkStart.actions')}
              </div>
              <div className="text-2xs text-ink-500 mt-0.5">{t(`warmup.programs.${p.name}.desc`, { defaultValue: '' })}</div>
            </button>
          ))}
        </div>
      </Field>

      <Field label={t('warmup.bulkStart.pickAccounts')}>
        <div className="flex items-center gap-2 mb-2">
          <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder={t('common.search')}
                 className="flex-1 px-2 py-1.5 bg-ink-950/60 border border-ink-800 rounded-md text-sm text-ink-100 placeholder:text-ink-500 focus:border-brand-500 focus:outline-none" />
          <Button size="xs" variant="ghost" onClick={pickAll}>{t('warmup.bulkStart.selectAll')} ({filtered.length})</Button>
          <Button size="xs" variant="ghost" onClick={clearPick}>{t('common.deselect')}</Button>
        </div>
        <div className="rounded-lg border border-ink-800 max-h-72 overflow-y-auto divide-y divide-ink-800/40">
          {filtered.map((a) => (
            <label key={a.id} className="flex items-center gap-3 px-3 py-2 hover:bg-ink-800/30 cursor-pointer">
              <input type="checkbox" checked={picked.has(a.id)} onChange={() => togglePick(a.id)} className="accent-brand-500" />
              <span className="text-sm text-ink-100 flex-1 truncate">{a.phone || a.username || `acc#${a.id}`}</span>
              <span className="text-2xs text-ink-400">{a.role || '—'}</span>
              <span className="text-2xs text-ink-500">{a.status || '—'}</span>
            </label>
          ))}
          {filtered.length === 0 && (
            <div className="px-3 py-6 text-center text-ink-500 text-sm">{t('common.noData')}</div>
          )}
        </div>
      </Field>
    </Modal>
  )
}

function Field({ label, children }) {
  return (
    <div>
      <div className="text-2xs uppercase tracking-wider text-ink-400 mb-1.5">{label}</div>
      {children}
    </div>
  )
}

function NumField({ label, value, onChange, min, max }) {
  return (
    <Field label={label}>
      <input type="number" value={value} min={min} max={max}
             onChange={(e) => onChange(Number(e.target.value))}
             className="w-full px-2 py-1.5 bg-ink-950/60 border border-ink-800 rounded-md text-sm text-ink-100 focus:border-brand-500 focus:outline-none" />
    </Field>
  )
}
