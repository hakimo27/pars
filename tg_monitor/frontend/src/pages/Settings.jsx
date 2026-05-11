import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { api } from '../api.js'

const FIELD_KEYS = [
  ['tg_api_id', 'tg_api_id_hint'],
  ['tg_api_hash'],
  ['tg_session_path'],
  ['reconnect_delay'],
  ['flood_wait_max'],
  ['message_queue_size'],
  ['notify_bot_token'],
  ['notify_chat_id'],
  ['webhook_url'],
]

export default function Settings() {
  const { t } = useTranslation()
  const [values, setValues] = useState({})
  const [saved, setSaved] = useState(false)

  const [pools, setPools] = useState([])
  useEffect(() => { api.settings().then(setValues).catch(() => {}) }, [])
  useEffect(() => { api.pools().then(setPools).catch(() => setPools([])) }, [])

  const save = async () => {
    const items = Object.entries(values).map(([key, value]) => ({ key, value: String(value ?? '') }))
    await api.settingsSave(items)
    setSaved(true)
    setTimeout(() => setSaved(false), 2000)
  }

  return (
    <div className="space-y-4 max-w-2xl">
      <h1 className="text-xl font-semibold">{t('settings.title')}</h1>
      <p className="text-sm text-zinc-500">{t('settings.subtitle')}</p>
      <PoolsCard pools={pools} />
      <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 divide-y divide-zinc-800">
        {FIELD_KEYS.map(([k, hintK]) => (
          <div key={k} className="p-4 flex flex-col md:flex-row md:items-center gap-2">
            <div className="md:w-64">
              <div className="text-sm text-zinc-200">{t(`settings.fields.${k}`)}</div>
              {hintK && <div className="text-xs text-zinc-500 mt-0.5">{t(`settings.fields.${hintK}`)}</div>}
            </div>
            <input value={values[k] ?? ''} onChange={(e) => setValues({ ...values, [k]: e.target.value })}
                   className="flex-1 px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm font-mono" />
          </div>
        ))}
      </div>
      <div className="flex items-center gap-3">
        <button onClick={save} className="px-4 py-2 rounded bg-emerald-700 hover:bg-emerald-600 text-sm">{t('settings.save')}</button>
        {saved && <span className="text-sm text-emerald-400">{t('settings.saved')}</span>}
      </div>
    </div>
  )
}

function PoolsCard({ pools }) {
  const { t } = useTranslation()
  const KINDS = ['first_name', 'last_name', 'username', 'photo']
  const totals = KINDS.reduce((acc, k) => {
    const ps = pools.filter((p) => p.kind === k)
    acc[k] = { count: ps.length, free: ps.reduce((a, p) => a + (p.total - p.used), 0), total: ps.reduce((a, p) => a + p.total, 0) }
    return acc
  }, {})
  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4 space-y-3">
      <div className="flex items-center gap-3 flex-wrap">
        <div className="flex-1">
          <div className="text-sm text-zinc-100 font-medium">{t('settings.poolsCard.title')}</div>
          <div className="text-xs text-zinc-500">{t('settings.poolsCard.desc')}</div>
        </div>
        <Link to="/pools" className="text-xs px-3 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 text-white">
          {t('settings.poolsCard.open')} →
        </Link>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs">
        {KINDS.map((k) => {
          const r = totals[k]
          return (
            <div key={k} className="rounded border border-zinc-800 p-2">
              <div className="text-zinc-300">{t(`pools.kinds.${k}`)}</div>
              {r.count > 0 ? (
                <>
                  <div className="text-emerald-400">{r.free}/{r.total} {t('pools.free')}</div>
                  <div className="text-zinc-500 text-[10px]">{r.count} {r.count === 1 ? t('settings.poolsCard.title').toLowerCase().split(' ')[0] : ''}</div>
                </>
              ) : (
                <div className="text-zinc-600">{t('settings.poolsCard.noPools')}</div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

