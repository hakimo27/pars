import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Sparkles, Search, Filter, RefreshCw, Hand, CheckCircle2,
  XCircle, Clock, ExternalLink, User as UserIcon, Hash,
  TrendingUp, Database, Tag, Trash2,
} from 'lucide-react'

import PageHeader from '../components/PageHeader.jsx'
import Card from '../components/Card.jsx'
import Button from '../components/Button.jsx'
import Modal from '../components/Modal.jsx'
import EmptyState from '../components/EmptyState.jsx'
import BulkBar, { SelCheckbox } from '../components/BulkBar.jsx'
import useBulkSelection from '../hooks/useBulkSelection.js'
import { useToast } from '../components/Toast.jsx'
import { useConfirm } from '../components/ConfirmDialog.jsx'
import { api } from '../api.js'
import { subscribe } from '../socket.js'
import useSocketStatus from '../hooks/useSocketStatus.js'
import { auth } from '../auth.js'

const MAX_LEADS = 200
const STATUSES = ['new', 'claimed', 'done', 'rejected']

const STATUS_TONE = {
  new:      { dot: 'bg-brand-400', text: 'text-brand-300', border: 'border-brand-500/30', bg: 'bg-brand-500/10' },
  claimed:  { dot: 'bg-amber-400', text: 'text-amber-300', border: 'border-amber-500/30', bg: 'bg-amber-500/10' },
  done:     { dot: 'bg-emerald-400', text: 'text-emerald-300', border: 'border-emerald-500/30', bg: 'bg-emerald-500/10' },
  rejected: { dot: 'bg-ink-500',  text: 'text-ink-400',   border: 'border-ink-700',         bg: 'bg-ink-800/40' },
}

function scoreColor(s) {
  if (s >= 80) return 'text-emerald-300'
  if (s >= 60) return 'text-brand-300'
  if (s >= 40) return 'text-amber-300'
  return 'text-ink-400'
}

export default function Leads() {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const me = auth.getUser()
  const live = useSocketStatus()

  const [leads, setLeads] = useState([])
  const leadsRef = useRef([])
  const [stats, setStats] = useState(null)
  const [busy, setBusy] = useState(false)

  // фильтры
  const [status, setStatus] = useState('')         // '' = все
  const [q, setQ] = useState('')
  const [minScore, setMinScore] = useState(0)
  const [hours, setHours] = useState('')           // '' = за всё время
  const [mine, setMine] = useState(false)

  const [active, setActive] = useState(null)       // выбранный лид для modal
  const sel = useBulkSelection(leads, 'id')

  const buildParams = () => {
    const p = {}
    if (status) p.status = status
    if (q.trim()) p.q = q.trim()
    if (minScore > 0) p.min_score = minScore
    if (hours) p.hours = hours
    if (mine) p.mine = true
    return p
  }

  const load = async () => {
    setBusy(true)
    try {
      const [list, s] = await Promise.all([
        api.leads({ ...buildParams(), limit: MAX_LEADS }),
        api.leadStats({ hours: hours || 24 }),
      ])
      leadsRef.current = list
      setLeads(list)
      setStats(s)
    } catch (e) {
      toast.error(e.message)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => { load() /* eslint-disable-next-line */ }, [status, q, minScore, hours, mine])

  // live updates: новый лид прилетает в начало списка (если соответствует текущим фильтрам)
  useEffect(() => subscribe(async (m) => {
    if (m.event === 'lead' && m.data?.lead_id) {
      try {
        const full = await api.leadGet(m.data.lead_id)
        if (status && full.status !== status) return
        if (minScore > 0 && (full.score ?? 0) < minScore) return
        if (mine && full.claimed_by_user_id !== me?.id) return
        leadsRef.current = [full, ...leadsRef.current.filter((x) => x.id !== full.id)].slice(0, MAX_LEADS)
        setLeads([...leadsRef.current])
        setStats((p) => p ? { ...p, recent_total: (p.recent_total || 0) + 1, by_status: { ...p.by_status, new: (p.by_status?.new || 0) + 1 } } : p)
      } catch {}
      return
    }
    // изменения от других сессий: claim/release/done/reject/note/delete/bulk
    if (m.event === 'lead_changed') {
      const ids = Array.isArray(m.data?.ids) ? m.data.ids : null
      if (m.data?.action === 'delete' || m.data?.action === 'bulk_delete') {
        if (ids) {
          const idset = new Set(ids)
          leadsRef.current = leadsRef.current.filter((x) => !idset.has(x.id))
          setLeads([...leadsRef.current])
        }
        load()
        return
      }
      if (ids && ids.length <= 50) {
        // мелкое изменение — подтянем именно эти id и patch-in-place
        try {
          const fresh = await Promise.all(ids.map((id) => api.leadGet(id).catch(() => null)))
          const map = new Map(fresh.filter(Boolean).map((l) => [l.id, l]))
          leadsRef.current = leadsRef.current.map((x) => map.get(x.id) || x)
          setLeads([...leadsRef.current])
          // если открыта модалка с одним из этих лидов — обновить её
          if (active && map.has(active.id)) setActive(map.get(active.id))
        } catch {}
        // лёгкий refresh stats
        api.leadStats({ hours: hours || 24 }).then(setStats).catch(() => {})
      } else {
        load()
      }
    }
  }), [status, minScore, mine, me?.id, active?.id, hours])

  const onClaim = async (lead) => {
    try {
      const r = await api.leadClaim(lead.id)
      replaceInList(r)
      if (active?.id === r.id) setActive(r)
      toast.success(t('leads.toast.claimed'))
    } catch (e) { toast.error(e.message) }
  }

  const onRelease = async (lead) => {
    try {
      const r = await api.leadRelease(lead.id)
      replaceInList(r)
      if (active?.id === r.id) setActive(r)
      toast.success(t('leads.toast.released'))
    } catch (e) { toast.error(e.message) }
  }

  const onStatusChange = async (lead, newStatus) => {
    try {
      const r = await api.leadPatch(lead.id, { status: newStatus })
      replaceInList(r)
      if (active?.id === r.id) setActive(r)
      toast.success(t(`leads.toast.status.${newStatus}`))
    } catch (e) { toast.error(e.message) }
  }

  const onNoteSave = async (lead, note) => {
    try {
      const r = await api.leadPatch(lead.id, { note })
      replaceInList(r)
      if (active?.id === r.id) setActive(r)
      toast.success(t('leads.toast.noteSaved'))
    } catch (e) { toast.error(e.message) }
  }

  const onBackfill = async () => {
    if (!await confirm({
      title: t('leads.confirmBackfill.title'),
      message: t('leads.confirmBackfill.hint'),
      confirmText: t('leads.confirmBackfill.confirm'),
    })) return
    try {
      const r = await api.leadBackfill()
      toast.success(t('leads.toast.backfillDone', { created: r.created, skipped: r.skipped_dup }))
      load()
    } catch (e) { toast.error(e.message) }
  }

  const replaceInList = (lead) => {
    leadsRef.current = leadsRef.current.map((x) => x.id === lead.id ? lead : x)
    setLeads([...leadsRef.current])
  }

  const onBulk = async (action, opts = {}) => {
    const ids = sel.ids
    if (!ids.length) return
    if (action === 'delete' && !await confirm({
      title: t('bulk.confirmDelete', { count: ids.length }),
      kind: 'danger', confirmText: t('common.delete'),
    })) return
    if (action === 'reject' && !await confirm({
      title: t('bulk.confirmReject', { count: ids.length }),
      confirmText: t('bulk.reject'),
    })) return
    try {
      const r = await api.leadsBulk({ ids, action, ...opts })
      toast.success(t('bulk.actionPartial', { affected: r.affected, skipped: r.skipped }))
      sel.clear()
      load()
    } catch (e) { toast.error(e.message) }
  }

  const counters = stats?.by_status || {}

  return (
    <div className="space-y-4">
      <PageHeader
        title={t('leads.title')}
        subtitle={t('leads.subtitle')}
        live={live}
        badge={stats ? t('leads.windowBadge', { hours: stats.window_hours, count: stats.recent_total }) : null}
        actions={
          <>
            <Button size="sm" variant="ghost" icon={<RefreshCw size={14} />} onClick={load} busy={busy}>
              {t('common.refresh')}
            </Button>
            <Button size="sm" variant="secondary" icon={<Database size={14} />} onClick={onBackfill}>
              {t('leads.backfillBtn')}
            </Button>
          </>
        }
      />

      {/* Сводные счётчики по статусам */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        <StatusCounter
          label={t('leads.kpi.recent', { hours: stats?.window_hours ?? 24 })}
          value={stats?.recent_total ?? 0}
          icon={<TrendingUp size={14} />}
          tone="brand"
          active={!status}
          onClick={() => setStatus('')}
        />
        {STATUSES.map((st) => (
          <StatusCounter
            key={st}
            label={t(`leads.status.${st}`)}
            value={counters[st] ?? 0}
            tone={st}
            active={status === st}
            onClick={() => setStatus(status === st ? '' : st)}
          />
        ))}
      </div>

      {/* Фильтры */}
      <Card padded={false}>
        <div className="flex flex-wrap items-center gap-2 px-3 py-2.5 border-b border-ink-800/60">
          <SelCheckbox
            checked={sel.allVisibleSelected}
            indeterminate={sel.someVisibleSelected && !sel.allVisibleSelected}
            onChange={sel.toggleAllVisible}
          />
          <div className="relative flex-1 min-w-[200px]">
            <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-500" />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder={t('leads.filter.searchPlaceholder')}
              className="w-full pl-8 pr-2 py-1.5 bg-ink-950/60 border border-ink-800 rounded-md text-sm text-ink-100 placeholder:text-ink-500 focus:border-brand-500 focus:outline-none"
            />
          </div>
          <select value={hours} onChange={(e) => setHours(e.target.value)}
                  className="px-2 py-1.5 bg-ink-950/60 border border-ink-800 rounded-md text-xs text-ink-200">
            <option value="">{t('leads.filter.allTime')}</option>
            <option value="1">{t('leads.filter.lastHour')}</option>
            <option value="24">{t('leads.filter.last24h')}</option>
            <option value="168">{t('leads.filter.last7d')}</option>
          </select>
          <label className="flex items-center gap-2 text-xs text-ink-300 px-2">
            <span>{t('leads.filter.minScore')}</span>
            <input type="range" min={0} max={100} step={10} value={minScore}
                   onChange={(e) => setMinScore(Number(e.target.value))}
                   className="accent-brand-500 w-24" />
            <span className="w-6 tabular text-ink-400">{minScore}</span>
          </label>
          <label className="flex items-center gap-1.5 text-xs text-ink-300 cursor-pointer">
            <input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)}
                   className="accent-brand-500" />
            <Hand size={12} className="text-ink-400" /> {t('leads.filter.mine')}
          </label>
        </div>

        {/* Список лидов */}
        {leads.length === 0 ? (
          <EmptyState
            icon="🎯"
            title={t('leads.empty.title')}
            hint={t('leads.empty.hint')}
          />
        ) : (
          <div className="divide-y divide-ink-800/40">
            {leads.map((l) => (
              <LeadRow
                key={l.id}
                lead={l}
                meId={me?.id}
                isSelected={sel.isSelected(l)}
                onToggle={() => sel.toggle(l)}
                onOpen={() => setActive(l)}
                onClaim={() => onClaim(l)}
              />
            ))}
          </div>
        )}
      </Card>

      {/* Топ-keyword список */}
      {stats?.top_keywords?.length > 0 && (
        <Card title={<span className="flex items-center gap-2"><Tag size={14} className="text-brand-400" />{t('leads.topKeywords')}</span>}>
          <div className="flex flex-wrap gap-2">
            {stats.top_keywords.map((k) => (
              <span key={k.keyword}
                    className="pill text-brand-200 border-brand-500/30 bg-brand-500/10 cursor-pointer hover:bg-brand-500/20"
                    onClick={() => setQ(k.keyword)}>
                {k.keyword} <span className="text-ink-400 ml-1">{k.count}</span>
              </span>
            ))}
          </div>
        </Card>
      )}

      {active && (
        <LeadModal
          lead={active}
          meId={me?.id}
          onClose={() => setActive(null)}
          onClaim={() => onClaim(active)}
          onRelease={() => onRelease(active)}
          onStatusChange={(s) => onStatusChange(active, s)}
          onNoteSave={(n) => onNoteSave(active, n)}
        />
      )}

      <BulkBar
        selection={sel}
        actions={[
          { label: t('bulk.claim'),    icon: <Hand size={13} />,        onClick: () => onBulk('claim') },
          { label: t('bulk.markDone'), icon: <CheckCircle2 size={13} />, variant: 'success', onClick: () => onBulk('done') },
          { label: t('bulk.reject'),   icon: <XCircle size={13} />,      variant: 'warning', onClick: () => onBulk('reject') },
          { label: t('bulk.release'),  onClick: () => onBulk('release') },
          { label: t('bulk.delete'),   icon: <Trash2 size={13} />,       variant: 'danger',  onClick: () => onBulk('delete') },
        ]}
      />
    </div>
  )
}

function StatusCounter({ label, value, icon, tone = 'default', active, onClick }) {
  const tones = {
    default:  'border-ink-800 bg-ink-900/40',
    brand:    'border-brand-500/30 bg-brand-500/10',
    new:      'border-brand-500/30 bg-brand-500/10',
    claimed:  'border-amber-500/30 bg-amber-500/10',
    done:     'border-emerald-500/30 bg-emerald-500/10',
    rejected: 'border-ink-800 bg-ink-900/40',
  }
  const valueTones = {
    default:  'text-ink-100',
    brand:    'text-brand-200',
    new:      'text-brand-200',
    claimed:  'text-amber-200',
    done:     'text-emerald-200',
    rejected: 'text-ink-400',
  }
  return (
    <button onClick={onClick}
            className={`text-left rounded-xl border transition-all p-3 ${tones[tone] || tones.default}
                        ${active ? 'ring-2 ring-brand-500/40' : 'hover:border-ink-700'}`}>
      <div className="flex items-center justify-between text-2xs uppercase tracking-wider text-ink-400 font-medium">
        <span className="truncate">{label}</span>
        {icon && <span className="text-ink-500 shrink-0 ml-1">{icon}</span>}
      </div>
      <div className={`mt-1 text-2xl font-semibold tabular ${valueTones[tone] || valueTones.default}`}>
        {value}
      </div>
    </button>
  )
}

function LeadRow({ lead, meId, isSelected, onToggle, onOpen, onClaim }) {
  const { t } = useTranslation()
  const tone = STATUS_TONE[lead.status] || STATUS_TONE.new
  const isMine = lead.claimed_by_user_id === meId
  const created = lead.created_at ? new Date(lead.created_at) : null

  return (
    <div onClick={onOpen}
         className={`px-4 py-3 flex gap-3 hover:bg-ink-800/20 transition-colors cursor-pointer group ${
           isSelected ? 'bg-brand-500/5' : ''
         }`}>
      <div className="shrink-0 flex items-start pt-0.5" onClick={(e) => e.stopPropagation()}>
        <SelCheckbox checked={isSelected} onChange={onToggle} />
      </div>
      <div className={`shrink-0 w-1 self-stretch rounded-full ${tone.dot}`} />
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 flex-wrap mb-1">
          <span className={`pill ${tone.border} ${tone.bg} ${tone.text}`}>
            <Sparkles size={10} /> {lead.keyword}
          </span>
          <span className={`text-2xs font-semibold tabular ${scoreColor(lead.score)}`}>
            {lead.score}/100
          </span>
          <span className="text-2xs text-ink-500 truncate">
            {lead.chat_title || lead.chat_username || `id${lead.chat_id}`}
          </span>
          {lead.claimed_by_username && (
            <span className={`pill text-2xs ${isMine ? 'text-emerald-300 border-emerald-500/30 bg-emerald-500/10' : 'text-ink-300 border-ink-700 bg-ink-800/60'}`}>
              <UserIcon size={9} /> {isMine ? t('leads.claimedByMe') : lead.claimed_by_username}
            </span>
          )}
          <span className="ml-auto text-2xs text-ink-500 tabular shrink-0">
            {created ? created.toLocaleString() : '—'}
          </span>
        </div>
        <div className="text-sm text-ink-100 line-clamp-2 leading-snug">
          {lead.text || <span className="text-ink-500 italic">{t('leads.noText')}</span>}
        </div>
        {lead.sender_name && (
          <div className="mt-1 text-2xs text-ink-500">
            <UserIcon size={10} className="inline -mt-px mr-1" />{lead.sender_name}
          </div>
        )}
      </div>
      <div className="shrink-0 flex flex-col items-end gap-1.5 opacity-0 group-hover:opacity-100 transition-opacity">
        {lead.status === 'new' && (
          <button onClick={(e) => { e.stopPropagation(); onClaim() }}
                  className="text-2xs px-2 py-1 rounded bg-brand-600 hover:bg-brand-500 text-white">
            {t('leads.claim')}
          </button>
        )}
        {lead.link && (
          <a href={lead.link} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}
             className="text-2xs px-2 py-1 rounded bg-ink-800 hover:bg-ink-700 text-ink-200 inline-flex items-center gap-1">
            <ExternalLink size={10} /> TG
          </a>
        )}
      </div>
    </div>
  )
}

function LeadModal({ lead, meId, onClose, onClaim, onRelease, onStatusChange, onNoteSave }) {
  const { t } = useTranslation()
  const [note, setNote] = useState(lead.note || '')
  useEffect(() => { setNote(lead.note || '') }, [lead.id, lead.note])
  const noteDirty = (lead.note || '') !== note
  const tone = STATUS_TONE[lead.status] || STATUS_TONE.new
  const isMine = lead.claimed_by_user_id === meId
  const claimedSomeoneElse = lead.claimed_by_user_id && !isMine

  return (
    <Modal
      title={
        <span className="flex items-center gap-2">
          <Sparkles size={16} className="text-brand-400" />
          {t('leads.modal.title')}
          <span className={`pill ml-1 ${tone.border} ${tone.bg} ${tone.text}`}>{t(`leads.status.${lead.status}`)}</span>
        </span>
      }
      subtitle={`#${lead.id} · ${lead.created_at ? new Date(lead.created_at).toLocaleString() : ''}`}
      wide
      onClose={onClose}
      footer={
        <>
          {!lead.claimed_by_user_id && (
            <Button variant="primary" size="sm" icon={<Hand size={14} />} onClick={onClaim}>
              {t('leads.claim')}
            </Button>
          )}
          {isMine && (
            <Button variant="ghost" size="sm" onClick={onRelease}>
              {t('leads.release')}
            </Button>
          )}
          {(isMine || !lead.claimed_by_user_id) && lead.status !== 'done' && (
            <Button variant="success" size="sm" icon={<CheckCircle2 size={14} />} onClick={() => onStatusChange('done')}>
              {t('leads.markDone')}
            </Button>
          )}
          {lead.status !== 'rejected' && (
            <Button variant="danger" size="sm" icon={<XCircle size={14} />} onClick={() => onStatusChange('rejected')}>
              {t('leads.reject')}
            </Button>
          )}
          <Button variant="secondary" size="sm" onClick={onClose}>{t('common.close')}</Button>
        </>
      }
    >
      <div className="grid grid-cols-3 gap-3 text-2xs">
        <Field label={t('leads.field.keyword')}>
          <span className="pill text-brand-300 border-brand-500/30 bg-brand-500/10">
            <Sparkles size={10} /> {lead.keyword}
          </span>
        </Field>
        <Field label={t('leads.field.score')}>
          <span className={`text-base font-semibold tabular ${scoreColor(lead.score)}`}>
            {lead.score}/100
          </span>
        </Field>
        <Field label={t('leads.field.chat')}>
          <div className="text-sm text-ink-100 truncate">
            {lead.chat_title || `id${lead.chat_id}`}
          </div>
          {lead.chat_username && (
            <div className="text-2xs text-ink-400">@{lead.chat_username}</div>
          )}
        </Field>
        <Field label={t('leads.field.sender')}>
          <div className="text-sm text-ink-100 truncate">
            {lead.sender_name || `id${lead.sender_id}` || '—'}
          </div>
        </Field>
        <Field label={t('leads.field.account')}>
          <div className="text-sm text-ink-200">acc#{lead.account_id || '—'}</div>
        </Field>
        <Field label={t('leads.field.tgLink')}>
          {lead.link
            ? <a href={lead.link} target="_blank" rel="noreferrer"
                 className="text-sm text-brand-300 hover:text-brand-200 inline-flex items-center gap-1">
                <ExternalLink size={12} /> {t('leads.openTg')}
              </a>
            : <span className="text-ink-500 text-sm">—</span>}
        </Field>
      </div>

      <div>
        <div className="text-2xs uppercase tracking-wider text-ink-400 mb-1.5">{t('leads.field.text')}</div>
        <div className="rounded-lg border border-ink-800 bg-ink-950/40 p-3 text-sm text-ink-100 whitespace-pre-wrap leading-relaxed max-h-64 overflow-auto">
          {lead.text || <span className="text-ink-500 italic">{t('leads.noText')}</span>}
        </div>
      </div>

      {claimedSomeoneElse && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-xs text-amber-200">
          {t('leads.claimedBy', { name: lead.claimed_by_username || `user#${lead.claimed_by_user_id}` })}
        </div>
      )}

      <div>
        <div className="text-2xs uppercase tracking-wider text-ink-400 mb-1.5">{t('leads.field.note')}</div>
        <textarea
          value={note}
          onChange={(e) => setNote(e.target.value)}
          rows={4}
          placeholder={t('leads.notePlaceholder')}
          className="w-full px-3 py-2 bg-ink-950/60 border border-ink-800 rounded-md text-sm text-ink-100 placeholder:text-ink-500 focus:border-brand-500 focus:outline-none resize-none"
        />
        {noteDirty && (
          <div className="mt-1.5 flex justify-end">
            <Button size="xs" variant="primary" onClick={() => onNoteSave(note)}>
              {t('common.save')}
            </Button>
          </div>
        )}
      </div>
    </Modal>
  )
}

function Field({ label, children }) {
  return (
    <div>
      <div className="text-2xs uppercase tracking-wider text-ink-500 mb-1">{label}</div>
      {children}
    </div>
  )
}
