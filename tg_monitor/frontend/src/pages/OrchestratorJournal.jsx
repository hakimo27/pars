import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowLeft, RefreshCw } from 'lucide-react'

import PageHeader from '../components/PageHeader.jsx'
import Card from '../components/Card.jsx'
import Button from '../components/Button.jsx'
import { useToast } from '../components/Toast.jsx'
import useSocketStatus from '../hooks/useSocketStatus.js'
import { subscribe } from '../socket.js'
import { api } from '../api.js'

const KIND_TONE = {
  reassign:        { label: 'Reassign',         cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30' },
  promote:         { label: 'Promote',          cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30' },
  demote:          { label: 'Demote',           cls: 'bg-rose-500/15 text-rose-300 border-rose-500/30' },
  reserve_activate:{ label: 'Reserve activate', cls: 'bg-brand-500/15 text-brand-300 border-brand-500/30' },
  coverage_alert:  { label: 'Alert',            cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30' },
  cooldown_set:    { label: 'Cooldown',         cls: 'bg-ink-700 text-ink-300 border-ink-600' },
}

export default function OrchestratorJournal() {
  const { t } = useTranslation()
  const toast = useToast()
  const live = useSocketStatus()
  const [items, setItems] = useState([])
  const [kind, setKind] = useState('')
  const [accountId, setAccountId] = useState('')
  const debRef = useRef(null)

  const load = async () => {
    try {
      const p = { limit: 200 }
      if (kind) p.kind = kind
      if (accountId) p.account_id = accountId
      setItems(await api.orchestratorJournal(p))
    } catch (e) { toast.error(e.message) }
  }
  useEffect(() => { load() /* eslint-disable-next-line */ }, [kind, accountId])

  useEffect(() => subscribe((m) => {
    if (m.event !== 'failover_event') return
    if (debRef.current) clearTimeout(debRef.current)
    debRef.current = setTimeout(() => { debRef.current = null; load() }, 400)
    /* eslint-disable-next-line */
  }), [kind, accountId])

  return (
    <div className="space-y-4">
      <PageHeader
        title={t('orchestrator.journal')}
        subtitle={t('orchestrator.journalSubtitle')}
        live={live}
        actions={<>
          <Link to="/orchestrator" className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-ink-800 hover:bg-ink-700 text-sm text-ink-200">
            <ArrowLeft size={13} /> {t('common.back')}
          </Link>
          <Button size="sm" variant="ghost" icon={<RefreshCw size={14} />} onClick={load}>{t('common.refresh')}</Button>
        </>}
      />

      <div className="flex items-center gap-2 flex-wrap">
        <select value={kind} onChange={(e) => setKind(e.target.value)}
                className="px-3 py-1.5 bg-ink-950 border border-ink-800 rounded-md text-sm">
          <option value="">{t('orchestrator.journalAllKinds')}</option>
          {Object.keys(KIND_TONE).map((k) => <option key={k} value={k}>{KIND_TONE[k].label}</option>)}
        </select>
        <input value={accountId} onChange={(e) => setAccountId(e.target.value.replace(/[^\d]/g, ''))}
               placeholder={t('orchestrator.journalFilterAcc')}
               className="px-3 py-1.5 bg-ink-950 border border-ink-800 rounded-md text-sm w-32 tabular" />
        <span className="text-2xs text-ink-500">{items.length}</span>
      </div>

      <Card>
        <div className="divide-y divide-ink-800/60">
          {items.length === 0 && <div className="px-3 py-6 text-center text-ink-500 text-sm">{t('common.noData')}</div>}
          {items.map((ev) => {
            const tone = KIND_TONE[ev.kind] || { label: ev.kind, cls: 'bg-ink-700 text-ink-300 border-ink-600' }
            const d = ev.details || {}
            return (
              <div key={ev.id} className="px-3 py-2 flex items-start gap-3 text-sm hover:bg-ink-800/20">
                <span className="text-2xs text-ink-500 tabular w-32 shrink-0">{new Date(ev.at).toLocaleString()}</span>
                <span className={`px-1.5 py-0.5 rounded border text-2xs shrink-0 ${tone.cls}`}>{tone.label}</span>
                <span className="text-2xs text-ink-500 w-12 shrink-0 tabular">{ev.account_id ? `#${ev.account_id}` : '—'}</span>
                <pre className="text-2xs text-ink-300 truncate flex-1 font-mono">{JSON.stringify(d)}</pre>
              </div>
            )
          })}
        </div>
      </Card>
    </div>
  )
}
