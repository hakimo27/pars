import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import {
  Sparkles, MessageSquare, Users, Radar as RadarIcon,
  TrendingUp, AlertTriangle, Flame, ArrowRight, Activity,
  CheckCircle2, Circle,
} from 'lucide-react'
import StatCard from '../components/StatCard.jsx'
import PageHeader from '../components/PageHeader.jsx'
import Card from '../components/Card.jsx'
import EmptyState from '../components/EmptyState.jsx'
import Sparkline from '../components/Sparkline.jsx'
import ProgressCard from '../components/ProgressCard.jsx'
import { api } from '../api.js'
import { subscribe } from '../socket.js'
import { auth } from '../auth.js'

const MAX_FEED = 30

export default function Dashboard() {
  const { t } = useTranslation()
  const user = auth.getUser()
  const [stats, setStats] = useState(null)
  const [discStatus, setDiscStatus] = useState(null)
  const [warmup, setWarmup] = useState(null)
  const [feed, setFeed] = useState([])
  const feedRef = useRef([])
  const [hourly, setHourly] = useState({ msgs: [], leads: [] })

  useEffect(() => {
    let alive = true
    const load = () => Promise.all([api.stats(), api.discoveryStatus().catch(() => null), api.warmupSummary().catch(() => null)])
      .then(([s, d, w]) => { if (alive) { setStats(s); setDiscStatus(d); setWarmup(w) } })
      .catch(() => {})
    load()
    // safety net 30s — основной канал WS
    const ti = setInterval(load, 30000)
    return () => { alive = false; clearInterval(ti) }
  }, [])

  // дебаунс-обновление сводок при WS-событиях из других доменов
  const refetchSummaries = useRef(null)
  useEffect(() => {
    let timer = null
    refetchSummaries.current = () => {
      if (timer) clearTimeout(timer)
      timer = setTimeout(() => {
        timer = null
        Promise.all([api.stats(), api.discoveryStatus().catch(() => null), api.warmupSummary().catch(() => null)])
          .then(([s, d, w]) => { setStats(s); setDiscStatus(d); setWarmup(w) }).catch(() => {})
      }, 600)
    }
    return () => { if (timer) clearTimeout(timer) }
  }, [])

  useEffect(() => subscribe((m) => {
    if (m.event === 'message' || m.event === 'lead') {
      const item = { ...m.data, _kind: m.event, _t: Date.now() }
      feedRef.current = [item, ...feedRef.current].slice(0, MAX_FEED)
      setFeed([...feedRef.current])
      // обновляем спарклайн
      setHourly((h) => {
        const msgs = [...h.msgs.slice(-23), (h.msgs[h.msgs.length - 1] || 0) + (m.event === 'message' ? 1 : 0)]
        const leads = [...h.leads.slice(-23), (h.leads[h.leads.length - 1] || 0) + (m.event === 'lead' ? 1 : 0)]
        return { msgs, leads }
      })
      return
    }
    if (
      m.event === 'account_status' || m.event === 'account_changed' ||
      m.event === 'warmup_session' || m.event === 'warmup_action' ||
      m.event === 'discovery_progress' || m.event === 'discovery_done' ||
      m.event === 'lead_changed' || m.event === 'group_changed' ||
      m.event === 'keyword_changed' || m.event === 'proxy_changed' || m.event === 'proxy_status'
    ) {
      refetchSummaries.current?.()
    }
  }), [])

  const greeting = useMemo(() => {
    const h = new Date().getHours()
    if (h < 6) return t('dashboard.greet.night')
    if (h < 12) return t('dashboard.greet.morning')
    if (h < 18) return t('dashboard.greet.day')
    return t('dashboard.greet.evening')
  }, [t])

  const onlineAcc = stats?.accounts_online ?? 0
  const totalAcc = stats?.accounts_total ?? 0
  const isLive = onlineAcc > 0
  const leadsToday = stats?.leads_today ?? 0
  const groupsTotal = stats?.groups_total ?? 0
  const groupsEnabled = stats?.groups_enabled ?? 0

  // synthetic onboarding state
  const checklist = [
    { key: 'account', done: totalAcc > 0, label: t('dashboard.onboarding.account'), to: '/accounts' },
    { key: 'keywords', done: (stats?.keywords_total ?? 0) > 0, label: t('dashboard.onboarding.keywords'), to: '/keywords' },
    { key: 'chats',    done: groupsEnabled > 0, label: t('dashboard.onboarding.chats'), to: '/groups' },
    { key: 'delivery', done: false, label: t('dashboard.onboarding.delivery'), to: '/delivery' },
  ]
  const checklistComplete = checklist.every((c) => c.done)
  const checklistProgress = checklist.filter((c) => c.done).length

  const alerts = []
  if (totalAcc > 0 && onlineAcc === 0) alerts.push({ kind: 'danger', text: t('dashboard.alert.allOffline'), to: '/accounts' })
  if (totalAcc > 0 && (totalAcc - onlineAcc) > 0) alerts.push({ kind: 'warning', text: t('dashboard.alert.someOffline', { count: totalAcc - onlineAcc }), to: '/accounts' })
  if ((stats?.proxies_dead ?? 0) > 0) alerts.push({ kind: 'warning', text: t('dashboard.alert.proxiesDead', { count: stats.proxies_dead }), to: '/proxies' })
  if ((discStatus?.last_run?.found ?? 0) > 0) alerts.push({ kind: 'info', text: t('dashboard.alert.discoveryFound', { count: discStatus.last_run.found }), to: '/radar' })

  return (
    <div className="space-y-5">
      {/* Личное приветствие */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-2xl font-semibold text-ink-100 tracking-tight">
            {greeting}{user?.username ? `, ${user.username}` : ''}
          </h1>
          <p className="text-sm text-ink-400 mt-1">
            {leadsToday > 0
              ? t('dashboard.welcome.leads', { count: leadsToday })
              : t('dashboard.welcome.empty')}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className={`pill ${isLive ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' : 'border-rose-500/30 bg-rose-500/10 text-rose-300'}`}>
            <span className={`w-1.5 h-1.5 rounded-full ${isLive ? 'bg-emerald-400 shadow-[0_0_6px_rgba(16,185,129,0.7)]' : 'bg-rose-400'}`} />
            {isLive ? t('dashboard.status.live') : t('dashboard.status.idle')}
          </div>
          <div className="pill border-brand-500/30 bg-brand-500/10 text-brand-300">
            {t('dashboard.plan.free')}
          </div>
        </div>
      </div>

      {/* Онбординг чеклист */}
      {!checklistComplete && (
        <div className="rounded-xl border border-brand-500/30 bg-gradient-to-br from-brand-500/10 to-brand-700/5 p-4">
          <div className="flex items-center gap-3 mb-3">
            <div className="w-9 h-9 rounded-lg bg-brand-500/20 border border-brand-500/30 flex items-center justify-center text-brand-300">
              <Sparkles size={18} />
            </div>
            <div className="flex-1">
              <div className="text-sm font-semibold text-ink-100">{t('dashboard.onboarding.title')}</div>
              <div className="text-2xs text-ink-400">{t('dashboard.onboarding.progress', { done: checklistProgress, total: checklist.length })}</div>
            </div>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
            {checklist.map((c) => (
              <Link key={c.key} to={c.to}
                    className={`group flex items-center gap-2 rounded-lg border px-3 py-2 transition-all ${
                      c.done
                        ? 'border-emerald-500/30 bg-emerald-500/5 text-ink-300'
                        : 'border-ink-800 bg-ink-950/40 text-ink-200 hover:border-brand-500/40 hover:bg-brand-500/5'
                    }`}>
                {c.done
                  ? <CheckCircle2 size={16} className="text-emerald-400 shrink-0" />
                  : <Circle size={16} className="text-ink-500 shrink-0" />}
                <span className="text-xs flex-1 truncate">{c.label}</span>
                {!c.done && <ArrowRight size={14} className="text-ink-500 group-hover:text-brand-300 group-hover:translate-x-0.5 transition-all" />}
              </Link>
            ))}
          </div>
        </div>
      )}

      {/* Главные KPI */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <KpiCard
          label={t('dashboard.kpi.leadsToday')}
          value={leadsToday}
          accent="success"
          icon={<Sparkles size={16} />}
          sparkline={hourly.leads}
          sparklineColor="rgb(110 231 183)"
        />
        <KpiCard
          label={t('dashboard.kpi.messages')}
          value={stats?.messages_today ?? 0}
          accent="info"
          icon={<MessageSquare size={16} />}
          sparkline={hourly.msgs}
          sparklineColor="rgb(125 211 252)"
        />
        <KpiCard
          label={t('dashboard.kpi.bots')}
          value={`${onlineAcc}/${totalAcc || '—'}`}
          accent={isLive ? 'brand' : 'danger'}
          icon={<Users size={16} />}
          progress={totalAcc ? (onlineAcc / totalAcc) * 100 : 0}
        />
        <KpiCard
          label={t('dashboard.kpi.coverage')}
          value={groupsEnabled || groupsTotal}
          hint={t('dashboard.kpi.coverageHint', { total: groupsTotal })}
          accent="default"
          icon={<RadarIcon size={16} />}
        />
      </div>

      {/* Тревоги */}
      {alerts.length > 0 && (
        <Card title={<span className="flex items-center gap-2"><AlertTriangle size={14} className="text-amber-400" />{t('dashboard.alerts.title')}</span>} padded={false}>
          <div className="divide-y divide-ink-800/60">
            {alerts.map((a, i) => (
              <Link key={i} to={a.to}
                    className="group flex items-center gap-3 px-4 py-2.5 hover:bg-ink-800/30 transition-colors">
                <span className={`w-1.5 h-1.5 rounded-full ${
                  a.kind === 'danger' ? 'bg-rose-400'
                  : a.kind === 'warning' ? 'bg-amber-400'
                  : 'bg-brand-400'
                }`} />
                <span className="text-sm text-ink-200 flex-1">{a.text}</span>
                <ArrowRight size={14} className="text-ink-500 group-hover:text-ink-200 group-hover:translate-x-0.5 transition-all" />
              </Link>
            ))}
          </div>
        </Card>
      )}

      {/* 2-колоночная сетка: Прогрев + Radar */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card
          title={<span className="flex items-center gap-2"><Flame size={14} className="text-amber-400" />{t('dashboard.warmup.title')}</span>}
          actions={<Link to="/warmup" className="text-2xs text-ink-400 hover:text-ink-100 inline-flex items-center gap-1">{t('common.viewAll')} <ArrowRight size={12} /></Link>}
        >
          <WarmupMini summary={warmup} />
        </Card>

        <Card
          title={<span className="flex items-center gap-2"><RadarIcon size={14} className="text-brand-400" />{t('dashboard.radar.title')}</span>}
          actions={<Link to="/radar" className="text-2xs text-ink-400 hover:text-ink-100 inline-flex items-center gap-1">{t('common.viewAll')} <ArrowRight size={12} /></Link>}
        >
          <RadarMini status={discStatus} />
        </Card>
      </div>

      {/* Realtime feed */}
      <Card
        title={<span className="flex items-center gap-2"><Activity size={14} className={feed.length ? 'text-brand-400 animate-pulse' : 'text-ink-500'} />{t('dashboard.feed.title')}</span>}
        subtitle={feed.length ? t('dashboard.feed.subtitle', { count: feed.length }) : null}
        padded={false} scroll maxH="50vh"
      >
        {feed.length === 0 ? (
          <EmptyState icon="⏱" title={t('dashboard.feed.empty')} hint={t('dashboard.feed.emptyHint')} />
        ) : (
          <div className="divide-y divide-ink-800/60">
            {feed.map((m, i) => <FeedRow key={i} item={m} />)}
          </div>
        )}
      </Card>
    </div>
  )
}

function KpiCard({ label, value, hint, accent, icon, sparkline, sparklineColor, progress }) {
  const accents = {
    default: 'text-ink-100',
    brand:   'text-brand-300',
    success: 'text-emerald-300',
    warning: 'text-amber-300',
    danger:  'text-rose-300',
    info:    'text-sky-300',
  }
  return (
    <div className="rounded-xl border border-ink-800 bg-ink-900/50 p-4 shadow-card hover:border-ink-700 transition-colors">
      <div className="flex items-center justify-between text-2xs uppercase tracking-wider text-ink-400 font-medium">
        <span>{label}</span>
        <span className="text-ink-500">{icon}</span>
      </div>
      <div className={`mt-2 text-2xl font-semibold tabular ${accents[accent] || accents.default}`}>{value ?? '—'}</div>
      {sparkline && sparkline.length > 1 && (
        <div className="mt-2" style={{ color: sparklineColor }}>
          <Sparkline values={sparkline} width={140} height={24} fill={`${sparklineColor.replace('rgb', 'rgba').replace(')', ', 0.15)')}`} />
        </div>
      )}
      {progress !== undefined && (
        <div className="mt-3 h-1 rounded-full bg-ink-800 overflow-hidden">
          <div className="h-full bg-current transition-all duration-500" style={{ width: `${progress}%` }} />
        </div>
      )}
      {hint && <div className="mt-1.5 text-2xs text-ink-500">{hint}</div>}
    </div>
  )
}

function RadarMini({ status }) {
  const { t } = useTranslation()
  if (!status) {
    return <div className="text-sm text-ink-400">{t('common.loading')}…</div>
  }
  const last = status.last_run
  const online = status.online_crawlers || []
  const next = status.next_tick_at ? new Date(status.next_tick_at) : null
  const minLeft = next ? Math.max(0, Math.round((next - Date.now()) / 60000)) : null
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <div>
          <div className="text-2xs uppercase text-ink-500">{t('dashboard.radar.nextTick')}</div>
          <div className="text-lg font-semibold text-ink-100 tabular mt-0.5">
            {minLeft !== null ? t('dashboard.radar.inMinutes', { min: minLeft }) : '—'}
          </div>
        </div>
        <div>
          <div className="text-2xs uppercase text-ink-500">{t('dashboard.radar.crawlers')}</div>
          <div className="text-lg font-semibold tabular mt-0.5">
            <span className={online.length > 0 ? 'text-emerald-300' : 'text-rose-300'}>{online.length}</span>
            <span className="text-ink-500 text-sm ml-1">{t('dashboard.radar.ready')}</span>
          </div>
        </div>
      </div>
      {last?.ok && (
        <div className="text-2xs text-ink-400 border-t border-ink-800 pt-2">
          {t('dashboard.radar.lastRun', { found: last.found ?? 0, scanned: last.scanned ?? 0 })}
        </div>
      )}
    </div>
  )
}

function WarmupMini({ summary }) {
  const { t } = useTranslation()
  if (!summary) {
    return <div className="text-sm text-ink-400">{t('common.loading')}…</div>
  }
  const running = summary.running_total ?? 0
  const completed = summary.completed_total ?? 0
  const paused = summary.paused_total ?? 0
  const avg = summary.avg_progress_pct ?? 0
  const acts = summary.actions_24h ?? 0
  const actsOk = summary.actions_ok_24h ?? 0
  const phases = summary.running_by_phase || {}
  if (running === 0 && completed === 0 && paused === 0) {
    return (
      <EmptyState
        icon="🌱"
        title={t('dashboard.warmup.empty')}
        hint={t('dashboard.warmup.emptyHint')}
      />
    )
  }
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-3 gap-3">
        <div>
          <div className="text-2xs uppercase text-ink-500">{t('warmup.kpi.running')}</div>
          <div className="text-lg font-semibold text-brand-300 tabular mt-0.5">{running}</div>
        </div>
        <div>
          <div className="text-2xs uppercase text-ink-500">{t('warmup.kpi.completed')}</div>
          <div className="text-lg font-semibold text-emerald-300 tabular mt-0.5">{completed}</div>
        </div>
        <div>
          <div className="text-2xs uppercase text-ink-500">{t('warmup.kpi.actions24h')}</div>
          <div className="text-lg font-semibold text-ink-100 tabular mt-0.5">
            {acts}
            <span className="ml-1 text-2xs text-emerald-400">✓{actsOk}</span>
          </div>
        </div>
      </div>
      <div>
        <div className="flex items-center justify-between text-2xs text-ink-400 mb-1">
          <span>{t('warmup.kpi.avgProgress')}</span>
          <span className="tabular">{avg}%</span>
        </div>
        <div className="h-1.5 rounded-full bg-ink-800 overflow-hidden">
          <div className="h-full bg-amber-400 transition-all" style={{ width: `${avg}%` }} />
        </div>
      </div>
      {Object.keys(phases).length > 0 && (
        <div className="flex gap-1.5 flex-wrap text-2xs">
          {['lurk', 'engage', 'active'].map((p) => phases[p] ? (
            <span key={p} className="px-1.5 py-0.5 rounded bg-ink-800 text-ink-300">
              {t(`warmup.phase.${p}`)} <span className="tabular text-ink-100 ml-0.5">{phases[p]}</span>
            </span>
          ) : null)}
        </div>
      )}
    </div>
  )
}

function FeedRow({ item }) {
  const isLead = item._kind === 'lead'
  return (
    <div className={`px-4 py-2.5 flex gap-3 hover:bg-ink-800/30 transition-colors ${isLead ? 'bg-emerald-500/[0.04]' : ''}`}>
      <div className="w-12 text-2xs text-ink-500 shrink-0 tabular pt-0.5">
        {item.date ? new Date(item.date).toLocaleTimeString().slice(0, 5) : '—'}
      </div>
      <div className="w-44 text-sm text-ink-200 truncate shrink-0" title={item.chat_title}>
        {item.chat_title || item.chat_username || `id${item.chat_id}`}
      </div>
      {item.keyword && (
        <span className="pill border-emerald-500/30 bg-emerald-500/15 text-emerald-300 h-fit shrink-0">
          <Sparkles size={10} /> {item.keyword}
        </span>
      )}
      <div className="text-sm text-ink-100 truncate flex-1">{item.text}</div>
      {item.link && (
        <a href={item.link} target="_blank" rel="noreferrer"
           className="text-brand-400 hover:text-brand-300 shrink-0 text-sm">↗</a>
      )}
    </div>
  )
}
