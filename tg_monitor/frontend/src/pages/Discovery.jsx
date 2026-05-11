import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Radar as RadarIcon, Play, Settings as SettingsIcon, MapPin, Trash2, Check, X as XIcon, Plus } from 'lucide-react'
import { api } from '../api.js'
import { subscribe } from '../socket.js'
import useSocketStatus from '../hooks/useSocketStatus.js'
import ChatTypeBadge from '../components/ChatTypeBadge.jsx'
import PageHeader from '../components/PageHeader.jsx'
import BulkBar, { SelCheckbox } from '../components/BulkBar.jsx'
import AutopilotPanel from '../components/AutopilotPanel.jsx'
import { useToast } from '../components/Toast.jsx'
import { useConfirm } from '../components/ConfirmDialog.jsx'

export default function Discovery() {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const live = useSocketStatus()
  const [tab, setTab] = useState('results')
  const [stats, setStats] = useState(null)
  const [status, setStatus] = useState(null)
  const [busy, setBusy] = useState(false)
  const [runResult, setRunResult] = useState(null)
  const [progress, setProgress] = useState(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [geoOpen, setGeoOpen] = useState(false)
  const refetchRef = useRef({})

  const loadStats  = () => api.discoveryStats().then(setStats).catch(() => {})
  const loadStatus = () => api.discoveryStatus().then(setStatus).catch(() => {})
  refetchRef.current.stats = loadStats
  refetchRef.current.status = loadStatus

  useEffect(() => { loadStats(); loadStatus() }, [])
  useEffect(() => {
    // safety net: 60s вместо 10s, основной канал — WS
    const ti = setInterval(loadStatus, 60000)
    return () => clearInterval(ti)
  }, [])

  // realtime: discovery_run/progress/done/result + account_status (для status-полоски)
  useEffect(() => subscribe((m) => {
    if (m.event === 'discovery_run') {
      setProgress({ scanned: 0, found: 0, current_term: null, max_queries: m.data?.max_queries })
      refetchRef.current.status?.()
      return
    }
    if (m.event === 'discovery_progress') {
      setProgress(m.data)
      return
    }
    if (m.event === 'discovery_done') {
      setProgress(null)
      setRunResult(m.data)
      refetchRef.current.stats?.()
      refetchRef.current.status?.()
      return
    }
    if (m.event === 'discovery_result' || m.event === 'discovery_result_changed' || m.event === 'discovery_query_changed') {
      refetchRef.current.stats?.()
      return
    }
    if (m.event === 'account_status') {
      refetchRef.current.status?.()
    }
  }), [])

  const runNow = async () => {
    setBusy(true); setRunResult(null)
    // показываем полоску сразу — max_queries фиксируем локально,
    // чтобы прогресс рисовался даже до прихода первого WS-события
    setProgress({ scanned: 0, found: 0, current_term: null, max_queries: 20 })
    try {
      const r = await api.discoveryRun({ max_queries: 20, per_query_limit: 30 })
      setRunResult(r)
      // финальная картинка — на случай если WS не дошёл
      setProgress({ scanned: r.scanned ?? 20, found: r.found ?? 0, current_term: null, max_queries: 20 })
      loadStats(); loadStatus()
    }
    catch (e) { setRunResult({ ok: false, error: e.message }) }
    finally {
      setBusy(false)
      // даём 1.5с чтобы пользователь увидел финальный прогресс, потом скрываем
      setTimeout(() => setProgress(null), 1500)
    }
  }

  const seed = async () => {
    const ok = await confirm({ title: t('discovery.confirmSeed'), confirmText: t('common.confirm') })
    if (!ok) return
    try {
      const r = await api.discoverySeedDefaults()
      toast.success(t('discovery.seedDone', { added: r.added, total: r.total }))
      loadStats()
    } catch (e) { toast.error(e.message) }
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title={t('discovery.title')}
        subtitle={t('discovery.subtitle')}
        live={live}
        actions={<>
          <button onClick={() => setGeoOpen(true)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-ink-800 hover:bg-ink-700 text-sm text-ink-200 transition-colors">
            <MapPin size={14} /> {t('discovery.geoPackBtn')}
          </button>
          <button onClick={seed}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-ink-800 hover:bg-ink-700 text-sm text-ink-200 transition-colors">
            <Plus size={14} /> {t('discovery.seedDefaultsBtn')}
          </button>
          <button onClick={() => setSettingsOpen(true)}
                  className="p-2 rounded-md bg-ink-800 hover:bg-ink-700 text-ink-300 transition-colors"
                  title={t('discovery.settingsBtn')}>
            <SettingsIcon size={14} />
          </button>
          <button onClick={runNow} disabled={busy}
                  title={t('discovery.runNowHint')}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-ink-800 hover:bg-ink-700 disabled:opacity-50 text-sm text-ink-200 border border-ink-700 transition-colors">
            {busy ? <span className="w-3 h-3 border-2 border-white/30 border-t-white rounded-full animate-spin" /> : <Play size={14} />}
            {t('discovery.runNowBtn')}
          </button>
        </>}
      />

      <AutopilotPanel />

      <StatusStrip status={status} />

      {progress && (
        <div className="rounded-lg border border-brand-500/30 bg-brand-500/5 px-4 py-2.5 text-sm text-brand-100 flex items-center gap-3">
          <span className="w-2 h-2 rounded-full bg-brand-400 animate-pulse shadow-[0_0_8px_rgba(99,102,241,0.8)]" />
          <span className="tabular">
            {t('discovery.runOk', { scanned: progress.scanned ?? 0, found: progress.found ?? 0, account: '—' })}
          </span>
          {progress.current_term && (
            <span className="text-2xs text-ink-400 truncate">→ <code className="text-ink-200">{progress.current_term}</code></span>
          )}
          {progress.max_queries > 0 && (
            <div className="flex-1 h-1 rounded-full bg-ink-800 overflow-hidden ml-3">
              <div className="h-full bg-brand-400 transition-all"
                   style={{ width: `${Math.min(100, ((progress.scanned ?? 0) / progress.max_queries) * 100)}%` }} />
            </div>
          )}
        </div>
      )}

      {stats && (
        <div className="grid grid-cols-2 md:grid-cols-6 gap-2 text-sm">
          {[
            ['queries.total', stats.queries.total, 'default'],
            ['queries.enabled', stats.queries.enabled, 'brand'],
            ['results.total', stats.results.total, 'default'],
            ['results.pending', stats.results.pending, 'warning'],
            ['results.imported', stats.results.imported, 'success'],
            ['results.rejected', stats.results.rejected, 'muted'],
          ].map(([k, v, tone]) => (
            <div key={k} className={`rounded-lg border p-3 ${
              tone === 'brand' ? 'border-brand-500/30 bg-brand-500/5'
              : tone === 'success' ? 'border-emerald-500/30 bg-emerald-500/5'
              : tone === 'warning' ? 'border-amber-500/30 bg-amber-500/5'
              : 'border-ink-800 bg-ink-900/40'
            }`}>
              <div className="text-2xs uppercase tracking-wider text-ink-500">{t(`discovery.stats.${k}`)}</div>
              <div className="text-xl font-semibold text-ink-100 tabular mt-0.5">{v ?? 0}</div>
            </div>
          ))}
        </div>
      )}

      {runResult && (
        <div className={`rounded-lg border p-3 text-sm ${runResult.ok
          ? 'border-emerald-500/30 bg-emerald-500/5 text-emerald-200'
          : 'border-rose-500/30 bg-rose-500/5 text-rose-200'}`}>
          <div>
            {runResult.ok
              ? t('discovery.runOk', { scanned: runResult.scanned ?? 0, found: runResult.found ?? 0, account: runResult.account_id ?? '?' })
              : t('discovery.runFail', { error: runResult.error || 'unknown' })}
          </div>
          {!runResult.ok && runResult.hint && (
            <div className="mt-1 text-2xs text-rose-300/80">💡 {runResult.hint}</div>
          )}
          {runResult.ok && runResult.warning === 'fallback_to_non_crawler' && (
            <div className="mt-1 text-2xs text-amber-300/90">ℹ {t('discovery.diag.fallbackUsed')}</div>
          )}
        </div>
      )}

      <div className="flex gap-2 bg-ink-900/60 border border-ink-800 rounded-md p-1 w-fit">
        {[
          ['results', t('discovery.tabs.results')],
          ['queries', t('discovery.tabs.queries')],
        ].map(([k, label]) => (
          <button key={k} onClick={() => setTab(k)}
                  className={`px-3 py-1 rounded text-sm transition-colors ${
                    tab === k ? 'bg-brand-500/15 text-brand-200 ring-1 ring-inset ring-brand-500/20'
                              : 'text-ink-400 hover:text-ink-100'
                  }`}>
            {label}
          </button>
        ))}
      </div>

      {tab === 'results' ? <ResultsView onChange={() => { loadStats(); loadStatus() }} /> : <QueriesView onChange={loadStats} />}

      {settingsOpen && <SettingsModal onClose={() => { setSettingsOpen(false); loadStatus() }} />}
      {geoOpen && <GeoPackModal onClose={() => { setGeoOpen(false); loadStats() }} />}
    </div>
  )
}


function StatusStrip({ status }) {
  const { t } = useTranslation()
  if (!status) {
    return (
      <div className="rounded-xl border border-ink-800 bg-ink-900/40 px-4 py-3 text-sm text-ink-400">
        {t('discovery.status.loading')}…
      </div>
    )
  }
  const online = status.online_crawlers || []
  const onlineAny = status.online_any || []
  const last = status.last_run
  const running = status.is_running
  const canRun = status.can_run !== false
  const reason = status.reason
  const fallbackOnly = reason === 'fallback_only'

  const reasonText = ({
    no_accounts:       t('discovery.diag.noAccounts'),
    no_online_account: t('discovery.diag.noOnline'),
    fallback_only:     t('discovery.diag.fallback', { count: onlineAny.length }),
  })[reason]

  return (
    <div className="space-y-2">
      <div className="rounded-xl border border-ink-800 bg-ink-900/40 px-4 py-3 shadow-card">
        <div className="flex items-center gap-4 flex-wrap text-sm">
          <div className="flex items-center gap-2">
            <span className={`w-2 h-2 rounded-full ${
              running ? 'bg-brand-500 animate-pulse shadow-[0_0_8px_rgba(99,102,241,0.8)]'
              : online.length > 0 ? 'bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.6)]'
              : fallbackOnly      ? 'bg-amber-500'
              :                     'bg-rose-500'
            }`} />
            <span className="font-medium text-ink-100">
              {running ? t('discovery.status.running')
               : online.length > 0 ? t('discovery.status.ready')
               : fallbackOnly       ? t('discovery.status.fallback')
               :                      t('discovery.status.offline')}
            </span>
          </div>

          <span className="text-ink-700">·</span>

          <div>
            <span className="text-2xs uppercase text-ink-500">{t('discovery.status.crawlers')}</span>
            <span className="ml-2 text-ink-100 tabular">{online.length}</span>
            {online.length > 0 && (
              <span className="ml-2 text-2xs text-ink-400">
                {online.slice(0, 3).map((a) => `#${a.id}`).join(' ')}
                {online.length > 3 && ` +${online.length - 3}`}
              </span>
            )}
            {status.accounts_by_role && Object.keys(status.accounts_by_role).length > 0 && (
              <span className="ml-3 text-2xs text-ink-500">
                {Object.entries(status.accounts_by_role).map(([r, n]) => `${r}:${n}`).join(' · ')}
              </span>
            )}
          </div>

          <span className="text-ink-700">·</span>

          <div>
            <span className="text-2xs uppercase text-ink-500">{t('discovery.status.nextTick')}</span>
            <span className="ml-2 text-ink-100 tabular">
              {status.next_tick_at ? new Date(status.next_tick_at).toLocaleTimeString() : '—'}
            </span>
          </div>

          <div className="flex-1" />

          {last && (
            <div className="text-2xs text-ink-400">
              {t('discovery.status.lastRun')}:
              <span className="ml-1 text-ink-200 tabular">
                {last.at ? new Date(last.at).toLocaleString() : '—'}
              </span>
              {last.ok && (
                <>
                  <span className="mx-1.5 text-ink-700">·</span>
                  <span className="text-ink-300 tabular">
                    {t('discovery.status.scanned', { count: last.scanned ?? 0 })} · {t('discovery.status.found', { count: last.found ?? 0 })}
                  </span>
                </>
              )}
              {!last.ok && last.error && (
                <span className="ml-2 text-rose-400">⚠ {last.error}</span>
              )}
            </div>
          )}
        </div>
      </div>

      {!canRun && reason && (
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/5 px-4 py-2.5 text-xs text-rose-200">
          ⚠ {reasonText}
          {reason === 'no_accounts' && <a href="/accounts" className="ml-2 underline">{t('discovery.diag.goAccounts')}</a>}
        </div>
      )}
      {fallbackOnly && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-2.5 text-xs text-amber-200">
          ℹ {reasonText}
        </div>
      )}
    </div>
  )
}


function SettingsModal({ onClose }) {
  const { t } = useTranslation()
  const toast = useToast()
  const [cfg, setCfg] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { api.discoverySettings().then(setCfg).catch(() => setCfg({})) }, [])

  const save = async () => {
    setBusy(true)
    try { await api.discoverySettingsSave(cfg); toast.success(t('common.saved')); onClose() }
    catch (e) { toast.error(e.message); setBusy(false) }
  }

  if (!cfg) return null
  const set = (k, v) => setCfg({ ...cfg, [k]: v })

  return (
    <Modal title={t('discovery.settings.title')} onClose={onClose}>
      <div className="text-xs text-ink-400">{t('discovery.settings.hint')}</div>

      <div className="grid grid-cols-2 gap-3">
        <Field label={t('discovery.settings.maxQueriesPerTick')} hint={t('discovery.settings.maxQueriesPerTickHint')}>
          <input type="number" min={1} max={100} value={cfg.max_queries_per_tick ?? 20}
                 onChange={(e) => set('max_queries_per_tick', +e.target.value)}
                 className="w-full px-3 py-2 bg-ink-950 border border-ink-700 rounded-md text-sm text-ink-100 focus:border-brand-500 focus:outline-none" />
        </Field>
        <Field label={t('discovery.settings.perQueryLimit')} hint={t('discovery.settings.perQueryLimitHint')}>
          <input type="number" min={5} max={100} value={cfg.per_query_limit ?? 30}
                 onChange={(e) => set('per_query_limit', +e.target.value)}
                 className="w-full px-3 py-2 bg-ink-950 border border-ink-700 rounded-md text-sm text-ink-100 focus:border-brand-500 focus:outline-none" />
        </Field>
        <Field label={t('discovery.settings.minDelay')}>
          <input type="number" step="0.5" min={0.5} max={30} value={cfg.min_delay ?? 1.5}
                 onChange={(e) => set('min_delay', +e.target.value)}
                 className="w-full px-3 py-2 bg-ink-950 border border-ink-700 rounded-md text-sm text-ink-100 focus:border-brand-500 focus:outline-none" />
        </Field>
        <Field label={t('discovery.settings.maxDelay')}>
          <input type="number" step="0.5" min={0.5} max={30} value={cfg.max_delay ?? 3.5}
                 onChange={(e) => set('max_delay', +e.target.value)}
                 className="w-full px-3 py-2 bg-ink-950 border border-ink-700 rounded-md text-sm text-ink-100 focus:border-brand-500 focus:outline-none" />
        </Field>
        <Field label={t('discovery.settings.activeFrom')} hint={t('discovery.settings.utcHint')}>
          <input type="number" min={0} max={23} value={cfg.active_hour_from ?? 9}
                 onChange={(e) => set('active_hour_from', +e.target.value)}
                 className="w-full px-3 py-2 bg-ink-950 border border-ink-700 rounded-md text-sm text-ink-100 focus:border-brand-500 focus:outline-none" />
        </Field>
        <Field label={t('discovery.settings.activeTo')} hint={t('discovery.settings.utcHint')}>
          <input type="number" min={0} max={23} value={cfg.active_hour_to ?? 23}
                 onChange={(e) => set('active_hour_to', +e.target.value)}
                 className="w-full px-3 py-2 bg-ink-950 border border-ink-700 rounded-md text-sm text-ink-100 focus:border-brand-500 focus:outline-none" />
        </Field>
        <Field label={t('discovery.settings.autoApprove')} hint={t('discovery.settings.autoApproveHint')} full>
          <input type="range" min={0} max={100} step={5} value={cfg.auto_approve_score ?? 0}
                 onChange={(e) => set('auto_approve_score', +e.target.value)}
                 className="w-full" />
          <div className="text-2xs text-ink-400 tabular mt-1">
            {cfg.auto_approve_score === 0 ? t('discovery.settings.autoApproveOff') : `≥ ${cfg.auto_approve_score}`}
          </div>
        </Field>
      </div>

      <div className="flex justify-end gap-2 pt-2">
        <button onClick={onClose} className="px-3 py-1.5 rounded-md bg-ink-800 hover:bg-ink-700 text-sm text-ink-200">
          {t('common.cancel')}
        </button>
        <button onClick={save} disabled={busy}
                className="px-3 py-1.5 rounded-md bg-brand-600 hover:bg-brand-500 disabled:opacity-50 text-sm text-white">
          {busy ? '…' : t('common.save')}
        </button>
      </div>
    </Modal>
  )
}


function GeoPackModal({ onClose }) {
  const { t } = useTranslation()
  const toast = useToast()
  const [catalog, setCatalog] = useState(null)
  const [selRegions, setSelRegions] = useState(new Set())
  const [selCities, setSelCities] = useState(new Set())
  const [selCats, setSelCats] = useState(new Set())
  const [preview, setPreview] = useState(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => { api.discoveryCatalog().then(setCatalog).catch(() => {}) }, [])

  const toggle = (set, setFn, v) => {
    const next = new Set(set)
    if (next.has(v)) next.delete(v); else next.add(v)
    setFn(next)
  }

  const payload = () => ({
    regions: Array.from(selRegions),
    cities: Array.from(selCities),
    categories: Array.from(selCats),
  })

  const doPreview = async () => {
    setBusy(true)
    try { setPreview(await api.discoveryGeoGenerate({ ...payload(), dry_run: true })) }
    catch (e) { toast.error(e.message) }
    finally { setBusy(false) }
  }

  const doCreate = async () => {
    setBusy(true)
    try {
      const r = await api.discoveryGeoGenerate({ ...payload(), dry_run: false })
      toast.success(t('discovery.geo.done', { added: r.added, skipped: r.skipped, total: r.total_requested }))
      onClose()
    } catch (e) { toast.error(e.message); setBusy(false) }
  }

  if (!catalog) return null

  return (
    <Modal title={t('discovery.geo.title')} onClose={onClose} wide>
      <div className="text-xs text-ink-400">{t('discovery.geo.hint')}</div>

      <div className="grid grid-cols-3 gap-3">
        <div>
          <div className="text-2xs uppercase text-ink-500 mb-1.5 font-medium">{t('discovery.geo.regions')}</div>
          <div className="space-y-1 max-h-56 overflow-auto rounded-md border border-ink-800 bg-ink-950 p-2">
            {catalog.regions.map((r) => (
              <label key={r.name} className="flex items-center gap-2 text-xs cursor-pointer hover:bg-ink-800/50 px-1 py-0.5 rounded">
                <input type="checkbox" checked={selRegions.has(r.name)}
                       onChange={() => { toggle(selRegions, setSelRegions, r.name); setPreview(null) }} />
                <span className="text-ink-100 flex-1">{r.name}</span>
                <span className="text-ink-500 tabular">{r.cities.length}</span>
              </label>
            ))}
          </div>
        </div>
        <div>
          <div className="text-2xs uppercase text-ink-500 mb-1.5 font-medium">{t('discovery.geo.cities')}</div>
          <div className="space-y-1 max-h-56 overflow-auto rounded-md border border-ink-800 bg-ink-950 p-2">
            {catalog.all_cities.map((c) => (
              <label key={c} className="flex items-center gap-2 text-xs cursor-pointer hover:bg-ink-800/50 px-1 py-0.5 rounded">
                <input type="checkbox" checked={selCities.has(c)}
                       onChange={() => { toggle(selCities, setSelCities, c); setPreview(null) }} />
                <span className="text-ink-100">{c}</span>
              </label>
            ))}
          </div>
        </div>
        <div>
          <div className="text-2xs uppercase text-ink-500 mb-1.5 font-medium">{t('discovery.geo.categories')}</div>
          <div className="space-y-1 max-h-56 overflow-auto rounded-md border border-ink-800 bg-ink-950 p-2">
            {catalog.categories.map((c) => (
              <label key={c} className="flex items-center gap-2 text-xs cursor-pointer hover:bg-ink-800/50 px-1 py-0.5 rounded">
                <input type="checkbox" checked={selCats.has(c)}
                       onChange={() => { toggle(selCats, setSelCats, c); setPreview(null) }} />
                <span className="text-ink-100">{c}</span>
              </label>
            ))}
          </div>
        </div>
      </div>

      {preview && (
        <div className="rounded-lg border border-ink-800 bg-ink-950/40 p-3">
          <div className="grid grid-cols-3 gap-2 mb-2">
            <div className="rounded border border-ink-700 px-3 py-1.5">
              <div className="text-2xs uppercase text-ink-500">{t('discovery.geo.preview.total')}</div>
              <div className="text-lg font-semibold text-ink-100 tabular">{preview.total_requested}</div>
            </div>
            <div className="rounded border border-amber-500/30 bg-amber-500/5 px-3 py-1.5">
              <div className="text-2xs uppercase text-amber-300/80">{t('discovery.geo.preview.exists')}</div>
              <div className="text-lg font-semibold text-amber-200 tabular">{preview.already_exists}</div>
            </div>
            <div className="rounded border border-emerald-500/30 bg-emerald-500/5 px-3 py-1.5">
              <div className="text-2xs uppercase text-emerald-300/80">{t('discovery.geo.preview.new')}</div>
              <div className="text-lg font-semibold text-emerald-200 tabular">{preview.new}</div>
            </div>
          </div>
          {preview.preview?.length > 0 && (
            <div className="flex flex-wrap gap-1 max-h-24 overflow-auto">
              {preview.preview.slice(0, 60).map((q) => (
                <span key={q.term} className="pill text-ink-300 border-ink-700 bg-ink-800 text-2xs">
                  {q.term}
                </span>
              ))}
              {preview.preview.length > 60 && (
                <span className="pill text-ink-400 text-2xs">+{preview.preview.length - 60}</span>
              )}
            </div>
          )}
        </div>
      )}

      <div className="flex justify-end gap-2 pt-2">
        <button onClick={onClose} className="px-3 py-1.5 rounded-md bg-ink-800 hover:bg-ink-700 text-sm text-ink-200">
          {t('common.cancel')}
        </button>
        {!preview && (
          <button onClick={doPreview} disabled={busy}
                  className="px-3 py-1.5 rounded-md bg-brand-600 hover:bg-brand-500 disabled:opacity-50 text-sm text-white">
            {busy ? '…' : t('discovery.geo.previewBtn')}
          </button>
        )}
        {preview && (
          <>
            <button onClick={() => setPreview(null)} className="px-3 py-1.5 rounded-md bg-ink-800 hover:bg-ink-700 text-sm text-ink-200">
              ← {t('common.back')}
            </button>
            <button onClick={doCreate} disabled={busy || preview.new === 0}
                    className="px-3 py-1.5 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-sm text-white">
              {busy ? '…' : t('discovery.geo.createBtn', { count: preview.new })}
            </button>
          </>
        )}
      </div>
    </Modal>
  )
}


function Modal({ title, children, onClose, wide }) {
  return (
    <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-center justify-center z-50 p-4">
      <div className={`bg-ink-900 border border-ink-800 rounded-xl shadow-card p-5 w-full ${wide ? 'max-w-4xl' : 'max-w-lg'} space-y-4 max-h-[90vh] overflow-auto`}>
        <div className="flex items-center">
          <h2 className="text-base font-semibold text-ink-100">{title}</h2>
          <div className="flex-1" />
          <button onClick={onClose} className="text-ink-500 hover:text-ink-200 transition-colors">✕</button>
        </div>
        {children}
      </div>
    </div>
  )
}

function Field({ label, hint, children, full }) {
  return (
    <label className={`block ${full ? 'col-span-2' : ''}`}>
      <div className="text-2xs uppercase tracking-wider text-ink-400 mb-1 font-medium">{label}</div>
      {children}
      {hint && <div className="text-2xs text-ink-500 mt-1">{hint}</div>}
    </label>
  )
}


function ResultsView({ onChange }) {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const [items, setItems] = useState([])
  const [status, setStatus] = useState('pending')
  const [city, setCity] = useState('')
  const [category, setCategory] = useState('')
  const [lists, setLists] = useState([])
  const [targetList, setTargetList] = useState(null)
  const [selected, setSelected] = useState(new Set())

  const load = () => api.discoveryResults({ status, city: city || undefined, category: category || undefined, limit: 300 })
    .then((rows) => { setItems(rows); setSelected(new Set()) }).catch(() => {})
  useEffect(() => { load() }, [status, city, category])
  useEffect(() => { api.lists().then(setLists).catch(() => {}) }, [])

  const cities = useMemo(() => Array.from(new Set(items.map((i) => i.city).filter(Boolean))).sort(), [items])
  const cats = useMemo(() => Array.from(new Set(items.map((i) => i.category).filter(Boolean))).sort(), [items])

  const allVisibleSelected = items.length > 0 && items.every((r) => selected.has(r.id))
  const someVisibleSelected = items.some((r) => selected.has(r.id))
  const toggleOne = (id) => setSelected((prev) => {
    const next = new Set(prev); next.has(id) ? next.delete(id) : next.add(id); return next
  })
  const toggleAll = () => setSelected(allVisibleSelected ? new Set() : new Set(items.map((i) => i.id)))

  const approve = async (r) => {
    try { await api.discoveryApprove(r.id, targetList); toast.success(t('discovery.results.approved', { name: r.username || r.title })); load(); onChange?.() }
    catch (e) { toast.error(e.message) }
  }
  const reject = async (r) => {
    try { await api.discoveryReject(r.id); load(); onChange?.() }
    catch (e) { toast.error(e.message) }
  }

  const bulk = async (action) => {
    const ids = Array.from(selected)
    if (!ids.length) return
    if (action === 'reject' && !await confirm({
      title: t('bulk.confirmReject', { count: ids.length }),
      confirmText: t('bulk.reject'),
    })) return
    if (action === 'delete' && !await confirm({
      title: t('bulk.confirmDelete', { count: ids.length }),
      kind: 'danger', confirmText: t('common.delete'),
    })) return
    try {
      const r = await api.discoveryResultsBulk({ ids, action, list_id: action === 'approve' ? targetList : undefined })
      toast.success(t('bulk.actionPartial', { affected: r.affected, skipped: r.errors?.length || 0 }))
      load(); onChange?.()
    } catch (e) { toast.error(e.message) }
  }

  return (
    <div className="space-y-3">
      <div className="flex gap-2 flex-wrap items-center">
        <div className="flex gap-1 bg-zinc-900 border border-zinc-800 rounded p-0.5">
          {['pending', 'imported', 'rejected'].map((v) => (
            <button key={v} onClick={() => setStatus(v)}
                    className={`px-3 py-1 text-xs rounded ${status === v ? 'bg-zinc-800' : 'text-zinc-400'}`}>
              {t(`discovery.status.${v}`)}
            </button>
          ))}
        </div>
        <select value={city} onChange={(e) => setCity(e.target.value)}
                className="px-2 py-1.5 bg-zinc-900 border border-zinc-800 rounded text-sm">
          <option value="">{t('discovery.allCities')}</option>
          {cities.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <select value={category} onChange={(e) => setCategory(e.target.value)}
                className="px-2 py-1.5 bg-zinc-900 border border-zinc-800 rounded text-sm">
          <option value="">{t('discovery.allCategories')}</option>
          {cats.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <div className="flex-1" />
        {status === 'pending' && (
          <label className="text-xs text-zinc-400 flex items-center gap-2">
            {t('discovery.targetList')}:
            <select value={targetList || ''} onChange={(e) => setTargetList(+e.target.value || null)}
                    className="px-2 py-1 bg-zinc-900 border border-zinc-800 rounded text-xs">
              <option value="">—</option>
              {lists.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </select>
          </label>
        )}
      </div>

      <div className="rounded-lg border border-zinc-800 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-zinc-900 text-zinc-400 text-xs uppercase">
            <tr>
              <th className="text-center px-2 py-2 w-8">
                <SelCheckbox checked={allVisibleSelected}
                             indeterminate={someVisibleSelected && !allVisibleSelected}
                             onChange={toggleAll} />
              </th>
              <th className="text-left px-3 py-2 w-20">{t('discovery.col.score')}</th>
              <th className="text-left px-3 py-2">{t('discovery.col.title')}</th>
              <th className="text-left px-3 py-2 w-40">{t('discovery.col.username')}</th>
              <th className="text-right px-3 py-2 w-20">{t('discovery.col.members')}</th>
              <th className="text-left px-3 py-2 w-32">{t('discovery.col.city')}</th>
              <th className="text-left px-3 py-2 w-28">{t('discovery.col.category')}</th>
              <th className="text-center px-3 py-2 w-44">{t('discovery.col.actions')}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((r) => (
              <tr key={r.id} className={`border-t border-zinc-800/60 ${selected.has(r.id) ? 'bg-brand-500/5' : ''}`}>
                <td className="px-2 py-2 text-center">
                  <SelCheckbox checked={selected.has(r.id)} onChange={() => toggleOne(r.id)} />
                </td>
                <td className="px-3 py-2 text-zinc-300">
                  <span className={`px-1.5 py-0.5 rounded text-xs ${
                    r.score >= 70 ? 'bg-emerald-900/50 text-emerald-300'
                    : r.score >= 40 ? 'bg-amber-900/50 text-amber-300'
                    : 'bg-zinc-800 text-zinc-400'}`}>{r.score}</span>
                </td>
                <td className="px-3 py-2 text-zinc-100 truncate max-w-[300px]" title={r.about || ''}>
                  <span className="inline-flex items-center gap-2">
                    <ChatTypeBadge type={r.chat_type} withLabel={false} size="xs" />
                    <span className="truncate">{r.title || '—'}</span>
                  </span>
                </td>
                <td className="px-3 py-2 text-zinc-400">
                  {r.username
                    ? <a href={`https://t.me/${r.username}`} target="_blank" rel="noreferrer"
                         className="text-sky-400 hover:text-sky-300">@{r.username}</a>
                    : '—'}
                </td>
                <td className="px-3 py-2 text-right text-zinc-300 text-xs">{r.members_count ?? '—'}</td>
                <td className="px-3 py-2 text-zinc-400 text-xs">{r.city || '—'}</td>
                <td className="px-3 py-2 text-zinc-400 text-xs">{r.category || '—'}</td>
                <td className="px-3 py-2 text-center">
                  {r.status === 'pending' && (
                    <div className="flex gap-1 justify-center">
                      <button onClick={() => approve(r)}
                              className="inline-flex items-center gap-1 text-xs px-2 py-1 rounded-md bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/30 transition-colors">
                        <Check size={12} /> {t('discovery.approve')}
                      </button>
                      <button onClick={() => reject(r)}
                              className="inline-flex items-center gap-1 text-xs px-2 py-1 rounded-md bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 border border-rose-500/30 transition-colors">
                        <XIcon size={12} /> {t('discovery.reject')}
                      </button>
                    </div>
                  )}
                  {r.status !== 'pending' && (
                    <span className="text-xs text-zinc-500">{t(`discovery.status.${r.status}`)}</span>
                  )}
                </td>
              </tr>
            ))}
            {items.length === 0 && (
              <tr><td colSpan={8} className="px-3 py-6 text-center text-zinc-500">{t('discovery.noResults')}</td></tr>
            )}
          </tbody>
        </table>
      </div>

      {selected.size > 0 && (
        <BulkBar
          selection={{ size: selected.size, clear: () => setSelected(new Set()) }}
          actions={[
            ...(status === 'pending' ? [
              { label: t('bulk.approve'),  variant: 'success', icon: <Check size={13} />,  onClick: () => bulk('approve') },
              { label: t('bulk.reject'),   variant: 'warning', icon: <XIcon size={13} />,  onClick: () => bulk('reject') },
            ] : []),
            { label: t('bulk.delete'),   variant: 'danger',  icon: <Trash2 size={13} />, onClick: () => bulk('delete') },
          ]}
        />
      )}
    </div>
  )
}


function QueriesView({ onChange }) {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const [items, setItems] = useState([])
  const [form, setForm] = useState({ term: '', city: '', category: '', region: '' })

  const load = () => api.discoveryQueries().then(setItems).catch(() => {})
  useEffect(() => { load() }, [])

  const create = async () => {
    if (!form.term.trim()) return
    try {
      await api.discoveryQueryCreate({
        term: form.term.trim(),
        city: form.city.trim() || null,
        category: form.category.trim() || null,
        region: form.region.trim() || null,
        enabled: true,
      })
      setForm({ term: '', city: '', category: '', region: '' })
      load()
    } catch (e) { toast.error(e.message) }
  }

  const toggle = async (q) => { await api.discoveryQueryPatch(q.id, { enabled: !q.enabled }); load() }
  const del = async (q) => {
    const ok = await confirm({ title: t('discovery.confirmDeleteQuery'), kind: 'danger', confirmText: t('common.delete') })
    if (!ok) return
    await api.discoveryQueryDelete(q.id); load()
  }

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-zinc-800 bg-zinc-900/40 p-3 grid grid-cols-1 md:grid-cols-5 gap-2 items-end">
        <label className="text-xs text-zinc-400 flex flex-col gap-1 md:col-span-2">
          {t('discovery.queries.term')}
          <input value={form.term} onChange={(e) => setForm({ ...form, term: e.target.value })}
                 className="px-2 py-1.5 bg-zinc-950 border border-zinc-800 rounded text-sm" />
        </label>
        <label className="text-xs text-zinc-400 flex flex-col gap-1">
          {t('discovery.queries.city')}
          <input value={form.city} onChange={(e) => setForm({ ...form, city: e.target.value })}
                 className="px-2 py-1.5 bg-zinc-950 border border-zinc-800 rounded text-sm" />
        </label>
        <label className="text-xs text-zinc-400 flex flex-col gap-1">
          {t('discovery.queries.category')}
          <input value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}
                 className="px-2 py-1.5 bg-zinc-950 border border-zinc-800 rounded text-sm" />
        </label>
        <button onClick={create} disabled={!form.term.trim()}
                className="px-3 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 text-sm">
          + {t('discovery.queries.add')}
        </button>
      </div>

      <div className="rounded-lg border border-zinc-800 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-zinc-900 text-zinc-400 text-xs uppercase">
            <tr>
              <th className="text-left px-3 py-2">{t('discovery.queries.term')}</th>
              <th className="text-left px-3 py-2 w-28">{t('discovery.queries.city')}</th>
              <th className="text-left px-3 py-2 w-28">{t('discovery.queries.category')}</th>
              <th className="text-right px-3 py-2 w-20">{t('discovery.queries.lastFound')}</th>
              <th className="text-right px-3 py-2 w-20">{t('discovery.queries.totalFound')}</th>
              <th className="text-left px-3 py-2 w-40">{t('discovery.queries.lastRunAt')}</th>
              <th className="text-center px-3 py-2 w-20">{t('discovery.queries.enabled')}</th>
              <th className="text-center px-3 py-2 w-16"></th>
            </tr>
          </thead>
          <tbody>
            {items.map((q) => (
              <tr key={q.id} className="border-t border-zinc-800/60">
                <td className="px-3 py-2 text-zinc-100 truncate max-w-[260px]">{q.term}</td>
                <td className="px-3 py-2 text-zinc-400 text-xs">{q.city || '—'}</td>
                <td className="px-3 py-2 text-zinc-400 text-xs">{q.category || '—'}</td>
                <td className="px-3 py-2 text-right text-zinc-300 text-xs">{q.last_found ?? 0}</td>
                <td className="px-3 py-2 text-right text-zinc-300 text-xs">{q.total_found ?? 0}</td>
                <td className="px-3 py-2 text-zinc-500 text-xs">
                  {q.last_run_at ? new Date(q.last_run_at).toLocaleString() : '—'}
                </td>
                <td className="px-3 py-2 text-center">
                  <button onClick={() => toggle(q)}
                          className={`text-xs px-2 py-0.5 rounded ${q.enabled ? 'bg-emerald-900/50 text-emerald-300' : 'bg-zinc-800 text-zinc-400'}`}>
                    {q.enabled ? 'on' : 'off'}
                  </button>
                </td>
                <td className="px-3 py-2 text-center">
                  <button onClick={() => del(q)}
                          className="p-1 rounded text-ink-500 hover:text-rose-300 hover:bg-rose-500/10 transition-colors"
                          title={t('common.delete')}>
                    <Trash2 size={14} />
                  </button>
                </td>
              </tr>
            ))}
            {items.length === 0 && (
              <tr><td colSpan={8} className="px-3 py-6 text-center text-zinc-500">{t('discovery.queries.empty')}</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
