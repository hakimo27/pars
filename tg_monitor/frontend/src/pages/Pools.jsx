import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useToast } from '../components/Toast.jsx'
import { useConfirm } from '../components/ConfirmDialog.jsx'
import { usePrompt } from '../components/PromptDialog.jsx'
import { api } from '../api.js'

const KINDS = ['first_name', 'last_name', 'username', 'photo']

export default function Pools() {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const prompt = usePrompt()
  const [pools, setPools] = useState([])
  const [editPool, setEditPool] = useState(null)

  const load = () => api.pools().then(setPools).catch(() => {})
  useEffect(() => { load() }, [])

  const create = async (kind) => {
    const name = await prompt({
      title: t('pools.namePrompt', { kind: t(`pools.kinds.${kind}`) }),
      defaultValue: t(`pools.kinds.${kind}`),
      confirmText: t('common.confirm'),
      validate: (v) => v && v.trim().length >= 2,
    })
    if (!name) return
    await api.poolCreate({ kind, name: name.trim() })
    load()
  }
  const remove = async (p) => {
    if (!await confirm({ title: t('pools.confirmDelete', { name: p.name }), kind: 'danger', confirmText: t('common.delete') })) return
    await api.poolDelete(p.id); load()
  }
  const reset = async (p) => {
    if (!await confirm({ title: t('pools.confirmReset', { name: p.name }), confirmText: t('common.confirm') })) return
    await api.poolReset(p.id); load()
  }
  const clear = async (p) => {
    if (!await confirm({ title: t('pools.confirmClear', { name: p.name }), kind: 'danger', confirmText: t('common.confirm') })) return
    await api.poolClear(p.id); load()
  }

  const byKind = (k) => pools.filter((p) => p.kind === k)

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3 flex-wrap">
        <h1 className="text-xl font-semibold">{t('pools.title')}</h1>
        <span className="text-sm text-zinc-500">{t('pools.subtitle')}</span>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {KINDS.map((kind) => (
          <div key={kind} className="rounded-lg border border-zinc-800 bg-zinc-900/40 p-4 space-y-3">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold">{t(`pools.kinds.${kind}`)}</h2>
              <span className="text-xs text-zinc-500">{t(`pools.kindHint.${kind}`)}</span>
              <div className="flex-1" />
              <button onClick={() => create(kind)} className="text-xs px-2 py-1 rounded bg-emerald-700 hover:bg-emerald-600">
                + {t('pools.newPool')}
              </button>
            </div>
            <div className="space-y-2">
              {byKind(kind).map((p) => {
                const pct = p.total ? Math.round((p.used / p.total) * 100) : 0
                return (
                  <div key={p.id} className="rounded border border-zinc-800 p-3">
                    <div className="flex items-center gap-2">
                      <span className="font-medium text-sm text-zinc-100 flex-1 truncate">{p.name}</span>
                      <span className="text-[11px] text-zinc-500">#{p.id}</span>
                    </div>
                    <div className="h-1.5 bg-zinc-800 rounded overflow-hidden mt-2">
                      <div className={`h-full ${pct > 90 ? 'bg-rose-500' : pct > 70 ? 'bg-amber-500' : 'bg-emerald-500'}`} style={{ width: `${pct}%` }} />
                    </div>
                    <div className="flex gap-3 text-[11px] text-zinc-400 mt-1">
                      <span>{t('pools.total')}: {p.total}</span>
                      <span className="text-emerald-400">{t('pools.free')}: {p.total - p.used}</span>
                      <span className="text-zinc-500">{t('pools.used')}: {p.used}</span>
                    </div>
                    <div className="flex gap-1 mt-2 flex-wrap">
                      <button onClick={() => setEditPool(p)} className="text-xs px-2 py-0.5 rounded bg-sky-800 hover:bg-sky-700">
                        {t('pools.addEntries')}
                      </button>
                      <button onClick={() => reset(p)} className="text-xs px-2 py-0.5 rounded bg-amber-900/60 hover:bg-amber-800">
                        {t('pools.resetUsed')}
                      </button>
                      <button onClick={() => clear(p)} className="text-xs px-2 py-0.5 rounded bg-zinc-800 hover:bg-zinc-700">
                        {t('pools.clearAll')}
                      </button>
                      <button onClick={() => remove(p)} className="text-xs px-2 py-0.5 rounded bg-rose-900/60 hover:bg-rose-800">
                        {t('common.delete')}
                      </button>
                    </div>
                  </div>
                )
              })}
              {byKind(kind).length === 0 && (
                <div className="text-xs text-zinc-600 py-2 text-center">{t('pools.noneYet')}</div>
              )}
            </div>
          </div>
        ))}
      </div>

      {editPool && <EntriesModal pool={editPool} onClose={() => { setEditPool(null); load() }} />}
    </div>
  )
}

function EntriesModal({ pool, onClose }) {
  const { t } = useTranslation()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)
  const fileInput = useRef(null)

  const submitText = async () => {
    const values = text.split('\n').map((x) => x.trim()).filter(Boolean)
    if (!values.length) return
    setBusy(true)
    try {
      const r = await api.poolAddText(pool.id, values)
      setResult(t('pools.added', { count: r.added }))
      setText('')
    } catch (e) { setResult(e.message) }
    finally { setBusy(false) }
  }

  const submitFiles = async () => {
    const files = Array.from(fileInput.current?.files || [])
    if (!files.length) return
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    setBusy(true)
    try {
      const r = await api.poolAddFiles(pool.id, fd)
      setResult(t('pools.added', { count: r.added }))
      if (fileInput.current) fileInput.current.value = ''
    } catch (e) { setResult(e.message) }
    finally { setBusy(false) }
  }

  return (
    <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-50 p-4">
      <div className="bg-zinc-900 border border-zinc-800 rounded-lg p-5 max-w-2xl w-full space-y-4">
        <div className="flex items-center">
          <h2 className="text-lg font-semibold">{pool.name}</h2>
          <span className="text-xs text-zinc-500 ml-2">{t(`pools.kinds.${pool.kind}`)}</span>
          <div className="flex-1" />
          <button onClick={onClose} className="text-zinc-500 hover:text-zinc-200">✕</button>
        </div>
        {pool.kind === 'photo' ? (
          <div className="space-y-2">
            <div className="text-xs text-zinc-400">{t('pools.filesHint')}</div>
            <input ref={fileInput} type="file" multiple accept="image/jpeg,image/png,image/webp"
                   className="w-full text-sm" />
            <button onClick={submitFiles} disabled={busy}
                    className="px-3 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 text-sm">
              {busy ? '…' : t('pools.uploadFiles')}
            </button>
          </div>
        ) : (
          <div className="space-y-2">
            <div className="text-xs text-zinc-400">{t('pools.textHint')}</div>
            <textarea value={text} onChange={(e) => setText(e.target.value)}
                      rows={10}
                      placeholder={t(`pools.placeholder.${pool.kind}`)}
                      className="w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm font-mono resize-none" />
            <button onClick={submitText} disabled={busy || !text.trim()}
                    className="px-3 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 text-sm">
              {busy ? '…' : t('pools.addBtn')}
            </button>
          </div>
        )}
        {result && <div className="text-sm text-emerald-400">{result}</div>}
      </div>
    </div>
  )
}
