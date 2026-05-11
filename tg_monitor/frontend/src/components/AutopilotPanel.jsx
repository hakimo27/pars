import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Activity, Clock, Moon, Sun, Zap, AlertCircle, Pause, CheckCircle2, XCircle, PlayCircle } from 'lucide-react'
import { api } from '../api.js'
import { subscribe } from '../socket.js'

// Авто-обновление: 30с safety-net + мгновенно по WS-событиям автопилота.
const REFRESH_MS = 30000

export default function AutopilotPanel({ compact = false }) {
  const { t } = useTranslation()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [tick, setTick] = useState(0) // для countdown'а — пересчитываем каждые 1с локально
  const refetchRef = useRef(null)

  const refetch = () => api.orchestratorAutopilotTimeline()
    .then((r) => { setData(r); setLoading(false) })
    .catch(() => setLoading(false))
  refetchRef.current = refetch

  useEffect(() => {
    refetch()
    const ti = setInterval(refetch, REFRESH_MS)
    return () => clearInterval(ti)
  }, [])

  useEffect(() => {
    const id = setInterval(() => setTick((x) => x + 1), 1000)
    return () => clearInterval(id)
  }, [])

  useEffect(() => subscribe((m) => {
    if (!m?.event) return
    if ([
      'discovery_run', 'discovery_done', 'discovery_progress',
      'orchestrator_status', 'orchestrator_join_session',
      'coverage_alert', 'failover_event', 'orchestrator_settings_changed',
      'account_status', 'warmup_session',
    ].includes(m.event)) {
      // лёгкий debounce — не спамим
      clearTimeout(window.__apTimer)
      window.__apTimer = setTimeout(() => refetchRef.current?.(), 250)
    }
  }), [])

  if (loading || !data) {
    return (
      <div className="rounded-xl border border-ink-800 bg-ink-900/40 px-4 py-3 text-sm text-ink-400">
        {t('autopilot.loading')}…
      </div>
    )
  }

  const inWindow = data.in_active_hours
  const nextSess = data.next_due || data.next_future
  const nextAt = nextSess?.fires_at ? new Date(nextSess.fires_at) : null
  const now = new Date()
  // tick — чтобы пересчитывался каждую секунду
  void tick
  const countdownMs = nextAt ? nextAt.getTime() - now.getTime() : null

  const sessions = data.sessions || []
  const totals = data.totals || {}

  return (
    <div className="space-y-3">
      {/* Главная плашка статуса */}
      <div className={`rounded-xl border px-4 py-3 shadow-card ${
        inWindow
          ? 'border-emerald-500/30 bg-emerald-500/5'
          : 'border-amber-500/30 bg-amber-500/5'
      }`}>
        <div className="flex items-center gap-3 flex-wrap">
          <div className="flex items-center gap-2">
            {inWindow
              ? <Sun size={16} className="text-emerald-300" />
              : <Moon size={16} className="text-amber-300" />}
            <span className={`text-sm font-medium ${inWindow ? 'text-emerald-100' : 'text-amber-100'}`}>
              {inWindow ? t('autopilot.windowOpen') : t('autopilot.windowClosed')}
            </span>
          </div>
          <span className="text-2xs text-ink-500">
            {t('autopilot.windowHours', { from: data.active_hour_from, to: data.active_hour_to })}
          </span>

          <span className="text-ink-700">·</span>

          <div className="flex items-center gap-1.5">
            <Activity size={14} className={data.autopilot_enabled ? 'text-brand-300' : 'text-ink-500'} />
            <span className="text-2xs uppercase text-ink-500">{t('autopilot.discovery')}</span>
            <span className={`text-xs font-medium ${data.autopilot_enabled ? 'text-ink-100' : 'text-ink-500'}`}>
              {data.autopilot_enabled ? t('autopilot.on') : t('autopilot.off')}
            </span>
          </div>

          <div className="flex items-center gap-1.5">
            <Zap size={14} className={data.auto_join_enabled ? 'text-brand-300' : 'text-ink-500'} />
            <span className="text-2xs uppercase text-ink-500">{t('autopilot.autojoin')}</span>
            <span className={`text-xs font-medium ${data.auto_join_enabled ? 'text-ink-100' : 'text-ink-500'}`}>
              {data.auto_join_enabled ? t('autopilot.on') : t('autopilot.off')}
            </span>
          </div>

          <div className="flex-1" />

          {nextAt && countdownMs !== null && (
            <div className="flex items-center gap-2 text-xs">
              <Clock size={14} className="text-ink-400" />
              <span className="text-2xs uppercase text-ink-500">{t('autopilot.nextSession')}</span>
              <span className="text-ink-100 tabular font-medium">
                {countdownMs <= 0
                  ? t('autopilot.dueNow')
                  : formatCountdown(countdownMs)}
              </span>
              <span className="text-ink-500 tabular">
                ({nextAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })})
              </span>
            </div>
          )}
        </div>
      </div>

      {/* KPI-полоса */}
      <div className="grid grid-cols-2 md:grid-cols-6 gap-2 text-sm">
        <Kpi label={t('autopilot.kpi.planned')} value={totals.planned} hint={t('autopilot.kpi.plannedHint', { n: data.sessions_per_day })} />
        <Kpi label={t('autopilot.kpi.done')}    value={totals.done}    tone="success" />
        <Kpi label={t('autopilot.kpi.scanned')} value={totals.scanned} tone="brand" />
        <Kpi label={t('autopilot.kpi.found')}   value={totals.found}   tone="brand" />
        <Kpi label={t('autopilot.kpi.queue')}   value={data.join_queue_size} tone={data.join_queue_size > 0 ? 'warning' : 'muted'} hint={t('autopilot.kpi.queueHint')} />
        <Kpi label={t('autopilot.kpi.warming')} value={data.active_warmup_sessions} tone="muted" hint={t('autopilot.kpi.warmingHint')} />
      </div>

      {/* Таймлайн сессий дня */}
      {sessions.length > 0 && (
        <div className="rounded-xl border border-ink-800 bg-ink-900/40 p-3">
          <div className="flex items-center gap-2 mb-2">
            <span className="text-2xs uppercase tracking-wider text-ink-500 font-medium">
              {t('autopilot.timelineTitle')}
            </span>
            <span className="text-2xs text-ink-600">·</span>
            <span className="text-2xs text-ink-500 tabular">{data.day} UTC</span>
          </div>
          {!compact ? (
            <TimelineRows rows={sessions} t={t} />
          ) : (
            <TimelineStrip rows={sessions} t={t} hourFrom={data.active_hour_from} hourTo={data.active_hour_to} />
          )}
        </div>
      )}

      {sessions.length === 0 && (
        <div className="rounded-xl border border-ink-800 bg-ink-900/30 px-4 py-4 text-center text-xs text-ink-500">
          {data.autopilot_enabled
            ? t('autopilot.noPlanYet')
            : t('autopilot.disabledHint')}
        </div>
      )}
    </div>
  )
}


function Kpi({ label, value, hint, tone = 'default' }) {
  const ring = tone === 'success' ? 'border-emerald-500/30 bg-emerald-500/5'
    : tone === 'warning' ? 'border-amber-500/30 bg-amber-500/5'
    : tone === 'brand'   ? 'border-brand-500/30 bg-brand-500/5'
    : tone === 'muted'   ? 'border-ink-800 bg-ink-900/20'
    : 'border-ink-800 bg-ink-900/40'
  return (
    <div className={`rounded-lg border ${ring} p-3`}>
      <div className="text-2xs uppercase tracking-wider text-ink-500">{label}</div>
      <div className="text-xl font-semibold text-ink-100 tabular mt-0.5">{value ?? 0}</div>
      {hint && <div className="text-2xs text-ink-500 mt-0.5 leading-tight">{hint}</div>}
    </div>
  )
}


function statusIcon(status) {
  if (status === 'done') return <CheckCircle2 size={14} className="text-emerald-400" />
  if (status === 'running') return <PlayCircle size={14} className="text-brand-400 animate-pulse" />
  if (status === 'failed') return <XCircle size={14} className="text-rose-400" />
  if (status === 'skipped') return <AlertCircle size={14} className="text-amber-400" />
  return <Pause size={14} className="text-ink-500" />
}


function TimelineRows({ rows, t }) {
  return (
    <div className="space-y-1">
      {rows.map((s) => {
        const fires = s.fires_at ? new Date(s.fires_at) : null
        return (
          <div key={s.id} className="flex items-center gap-3 px-2 py-1.5 rounded hover:bg-ink-800/30 transition-colors text-xs">
            <div className="w-5 flex justify-center">{statusIcon(s.status)}</div>
            <span className="w-14 text-ink-100 tabular">
              {fires ? fires.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '—'}
            </span>
            <span className={`w-20 text-2xs uppercase font-medium ${
              s.status === 'done' ? 'text-emerald-300'
              : s.status === 'running' ? 'text-brand-300'
              : s.status === 'failed' ? 'text-rose-300'
              : s.status === 'skipped' ? 'text-amber-300'
              : 'text-ink-400'
            }`}>
              {t(`autopilot.status.${s.status}`)}
            </span>
            <span className="text-ink-400 truncate flex-1">
              {s.account_phone ? <code className="text-ink-200">{s.account_phone}</code> : t('autopilot.noAccount')}
            </span>
            <span className="text-ink-500 tabular">
              {t('autopilot.queriesShort')}: <span className="text-ink-200">{s.queries_count ?? '—'}</span>
            </span>
            {(s.scanned > 0 || s.found > 0) && (
              <span className="text-ink-500 tabular">
                {t('autopilot.scannedShort')}: <span className="text-ink-200">{s.scanned}</span> · {t('autopilot.foundShort')}: <span className="text-emerald-300">{s.found}</span>
              </span>
            )}
            {s.error && (
              <span className="text-2xs text-rose-400 truncate max-w-[180px]" title={s.error}>{s.error}</span>
            )}
          </div>
        )
      })}
    </div>
  )
}


function TimelineStrip({ rows, hourFrom, hourTo }) {
  // компактная горизонтальная полоса — для embed на Dashboard
  const span = Math.max(1, (hourTo - hourFrom)) * 60
  const start = hourFrom * 60
  return (
    <div className="relative h-9 rounded-md bg-ink-950/60 border border-ink-800 overflow-hidden">
      {rows.map((s) => {
        if (!s.fires_at) return null
        const dt = new Date(s.fires_at)
        const minOfDay = dt.getUTCHours() * 60 + dt.getUTCMinutes()
        const left = Math.max(0, Math.min(100, ((minOfDay - start) / span) * 100))
        const tone = s.status === 'done' ? 'bg-emerald-400'
          : s.status === 'running' ? 'bg-brand-400 animate-pulse'
          : s.status === 'failed' ? 'bg-rose-400'
          : s.status === 'skipped' ? 'bg-amber-400'
          : 'bg-ink-500'
        return (
          <div key={s.id} className={`absolute top-0 h-full w-[3px] ${tone}`}
               style={{ left: `${left}%` }} />
        )
      })}
    </div>
  )
}


function formatCountdown(ms) {
  if (ms <= 0) return '0s'
  const total = Math.floor(ms / 1000)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (h > 0) return `${h}h ${m}m`
  if (m > 0) return `${m}m ${s.toString().padStart(2, '0')}s`
  return `${s}s`
}
