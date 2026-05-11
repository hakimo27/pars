import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useToast } from '../components/Toast.jsx'
import { useConfirm } from '../components/ConfirmDialog.jsx'
import { usePrompt } from '../components/PromptDialog.jsx'
import useSocketStatus from '../hooks/useSocketStatus.js'
import { subscribe } from '../socket.js'
import { api } from '../api.js'

export default function Lists() {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const prompt = usePrompt()
  const live = useSocketStatus()
  const [lists, setLists] = useState([])
  const [active, setActive] = useState(null)
  const [importOpen, setImportOpen] = useState(false)
  const debRef = useRef(null)

  const load = () => api.lists().then(setLists).catch(() => {})
  useEffect(() => { load() }, [])

  useEffect(() => subscribe((m) => {
    if (m.event !== 'list_changed' && m.event !== 'list_member_changed') return
    if (debRef.current) clearTimeout(debRef.current)
    debRef.current = setTimeout(() => { debRef.current = null; load() }, 400)
  }), [])

  const create = async () => {
    const name = await prompt({
      title: t('lists.namePrompt'),
      placeholder: t('lists.namePlaceholder'),
      confirmText: t('common.confirm'),
      validate: (v) => v && v.trim().length >= 2,
    })
    if (!name) return
    const r = await api.listCreate({ name: name.trim(), is_public: false })
    load()
    setActive({ id: r.id, name: r.name })
  }

  const remove = async (l) => {
    if (!await confirm({ title: t('lists.confirmDelete', { name: l.name }), kind: 'danger', confirmText: t('common.delete') })) return
    await api.listDelete(l.id)
    if (active?.id === l.id) setActive(null)
    load()
  }

  const togglePublic = async (l) => {
    await api.listPatch(l.id, { is_public: !l.is_public })
    load()
  }

  const autotag = async () => {
    if (!await confirm({ title: t('lists.confirmAutotag'), confirmText: t('common.confirm') })) return
    try {
      const r = await api.listAutotag()
      toast.success(t('lists.autotagDone', { matched: r.matched ?? r.updated ?? 0 }))
    } catch (e) { toast.error(e.message) }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3 flex-wrap">
        <h1 className="text-xl font-semibold">{t('lists.title')}</h1>
        <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-2xs border ${live ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' : 'border-rose-500/30 bg-rose-500/10 text-rose-300'}`}>
          <span className={`w-1.5 h-1.5 rounded-full ${live ? 'bg-emerald-400 animate-pulse shadow-[0_0_6px_rgba(16,185,129,0.6)]' : 'bg-rose-400'}`} />
          {live ? t('common.live') : t('common.offline')}
        </span>
        <span className="text-sm text-zinc-500">{t('lists.subtitle')}</span>
        <div className="flex-1" />
        <button onClick={autotag} className="px-3 py-1.5 rounded bg-zinc-800 hover:bg-zinc-700 text-sm">
          {t('lists.autotagBtn')}
        </button>
        <button onClick={create} className="px-3 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 text-sm">
          + {t('lists.newList')}
        </button>
      </div>


      <div className="grid grid-cols-[340px_1fr] gap-4">
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/40 overflow-hidden">
          {lists.map((l) => (
            <button key={l.id} onClick={() => setActive(l)}
                    className={`w-full text-left px-3 py-2 border-b border-zinc-800/60 hover:bg-zinc-800/40 ${active?.id === l.id ? 'bg-zinc-800/60' : ''}`}>
              <div className="flex items-center gap-2">
                <span className="font-medium text-sm text-zinc-100 flex-1 truncate">{l.name}</span>
                {l.is_public ? (
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-sky-900/60 text-sky-300">{t('lists.public')}</span>
                ) : (
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-zinc-800 text-zinc-500">{t('lists.private')}</span>
                )}
              </div>
              <div className="text-xs text-zinc-500 mt-0.5">{l.members} {t('lists.members')}</div>
            </button>
          ))}
          {lists.length === 0 && <div className="p-6 text-center text-zinc-500 text-sm">{t('lists.empty')}</div>}
        </div>

        {active ? (
          <ListDetail listObj={active} onChanged={load} onDelete={() => remove(active)} onTogglePublic={() => togglePublic(active)} onOpenImport={() => setImportOpen(true)} />
        ) : (
          <div className="rounded-lg border border-zinc-800 bg-zinc-900/40 p-10 text-center text-zinc-500 text-sm">
            {t('lists.pickList')}
          </div>
        )}
      </div>

      {importOpen && active && <ImportModal listObj={active} onClose={() => { setImportOpen(false); load() }} />}
    </div>
  )
}

function ListDetail({ listObj, onChanged, onDelete, onTogglePublic, onOpenImport }) {
  const { t } = useTranslation()
  const confirm = useConfirm()
  const [groups, setGroups] = useState([])
  const [facets, setFacets] = useState({ cities: [], categories: [], regions: [] })
  const [city, setCity] = useState('')
  const [category, setCategory] = useState('')
  const [q, setQ] = useState('')

  const load = () => api.listGroups(listObj.id, {
    city: city || undefined, category: category || undefined, q: q || undefined,
  }).then(setGroups).catch(() => {})

  useEffect(() => { load() }, [listObj.id, city, category, q])
  useEffect(() => { api.listFacets().then(setFacets).catch(() => {}) }, [])

  const removeMember = async (chat_id) => {
    if (!await confirm({ title: t('lists.confirmRemoveMember'), kind: 'danger', confirmText: t('common.delete') })) return
    await api.listRemoveMembers(listObj.id, [chat_id])
    load(); onChanged()
  }

  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900/40 flex flex-col overflow-hidden">
      <div className="p-3 border-b border-zinc-800 flex items-center gap-2 flex-wrap">
        <div className="flex-1">
          <div className="font-semibold text-zinc-100">{listObj.name}</div>
          <div className="text-xs text-zinc-500">#{listObj.id} · {listObj.members ?? '?'} {t('lists.members')}</div>
        </div>
        <button onClick={onTogglePublic} className="text-xs px-2 py-1 rounded bg-zinc-800 hover:bg-zinc-700">
          {listObj.is_public ? t('lists.makePrivate') : t('lists.makePublic')}
        </button>
        <button onClick={onOpenImport} className="text-xs px-2 py-1 rounded bg-emerald-700 hover:bg-emerald-600">
          {t('lists.importBtn')}
        </button>
        <button onClick={onDelete} className="text-xs px-2 py-1 rounded bg-rose-900/60 hover:bg-rose-800">
          {t('common.delete')}
        </button>
      </div>

      <div className="p-3 border-b border-zinc-800 flex gap-2 flex-wrap">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('common.search')}
               className="flex-1 min-w-[180px] px-2 py-1.5 bg-zinc-950 border border-zinc-800 rounded text-sm" />
        <select value={city} onChange={(e) => setCity(e.target.value)}
                className="px-2 py-1 bg-zinc-950 border border-zinc-800 rounded text-xs">
          <option value="">{t('lists.allCities')}</option>
          {facets.cities.map((c) => <option key={c.value} value={c.value}>{c.value} ({c.count})</option>)}
        </select>
        <select value={category} onChange={(e) => setCategory(e.target.value)}
                className="px-2 py-1 bg-zinc-950 border border-zinc-800 rounded text-xs">
          <option value="">{t('lists.allCategories')}</option>
          {facets.categories.map((c) => <option key={c.value} value={c.value}>{t(`lists.cat.${c.value}`, { defaultValue: c.value })} ({c.count})</option>)}
        </select>
      </div>

      <div className="overflow-auto max-h-[60vh]">
        <table className="w-full text-sm">
          <thead className="bg-zinc-900/60 text-zinc-500 text-xs">
            <tr>
              <th className="text-left px-3 py-2">{t('lists.col.title')}</th>
              <th className="text-left px-3 py-2 w-40">{t('lists.col.username')}</th>
              <th className="text-left px-3 py-2 w-32">{t('lists.col.city')}</th>
              <th className="text-left px-3 py-2 w-28">{t('lists.col.category')}</th>
              <th className="text-center px-3 py-2 w-16"></th>
            </tr>
          </thead>
          <tbody>
            {groups.map((g) => (
              <tr key={g.chat_id} className="border-t border-zinc-800/60">
                <td className="px-3 py-2 text-zinc-100 truncate max-w-[300px]">
                  {g.title}
                  {g.client_only && <span className="ml-2 text-[10px] px-1 rounded bg-amber-900/60 text-amber-300">{t('lists.clientOnly')}</span>}
                </td>
                <td className="px-3 py-2 text-zinc-400">{g.username ? '@' + g.username : '—'}</td>
                <td className="px-3 py-2 text-zinc-400 text-xs">{g.city || '—'}</td>
                <td className="px-3 py-2 text-zinc-400 text-xs">{g.category ? t(`lists.cat.${g.category}`, { defaultValue: g.category }) : '—'}</td>
                <td className="px-3 py-2 text-center">
                  <button onClick={() => removeMember(g.chat_id)} className="text-xs px-1.5 py-0.5 rounded bg-rose-900/60 hover:bg-rose-800">×</button>
                </td>
              </tr>
            ))}
            {groups.length === 0 && (
              <tr><td colSpan={5} className="px-3 py-6 text-center text-zinc-500">{t('lists.noMembersYet')}</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function ImportModal({ listObj, onClose }) {
  const { t } = useTranslation()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [preview, setPreview] = useState(null)   // { already_in_list, existing_in_db, new_stubs, overlap, preview_existing, preview_new, total_input, total_unique }
  const [done, setDone] = useState(null)         // итог после confirm

  const runPreview = async () => {
    setBusy(true); setError(null)
    try {
      const r = await api.listImport(listObj.id, text, true)
      setPreview(r)
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }

  const confirm = async () => {
    setBusy(true); setError(null)
    try {
      const r = await api.listImport(listObj.id, text, false)
      setDone(r)
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }

  const reset = () => { setPreview(null); setDone(null); setError(null) }
  const nothingToAdd = preview && (preview.existing_in_db + preview.new_stubs) === 0

  return (
    <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-50 p-4 backdrop-blur-sm">
      <div className="bg-ink-900 border border-ink-800 rounded-xl shadow-card max-w-3xl w-full max-h-[90vh] overflow-hidden flex flex-col">
        <div className="px-5 py-4 border-b border-ink-800 flex items-center gap-3">
          <h2 className="text-base font-semibold text-ink-100">
            {t('lists.import.title', { name: listObj.name })}
          </h2>
          <span className="pill text-brand-300 border-brand-500/30 bg-brand-500/10">
            {preview ? (done ? t('lists.import.step.done') : t('lists.import.step.review')) : t('lists.import.step.paste')}
          </span>
          <div className="flex-1" />
          <button onClick={onClose} className="text-ink-500 hover:text-ink-200 transition-colors">✕</button>
        </div>

        <div className="flex-1 overflow-auto p-5 space-y-4">
          {!preview && !done && (
            <>
              <div className="text-xs text-ink-400">{t('lists.import.hint')}</div>
              <textarea value={text} onChange={(e) => setText(e.target.value)}
                        rows={12}
                        placeholder={t('lists.import.placeholder')}
                        className="w-full px-3 py-2 bg-ink-950 border border-ink-700 rounded-md text-sm text-ink-100 placeholder:text-ink-500 font-mono focus:border-brand-500 focus:outline-none resize-none" />
            </>
          )}

          {preview && !done && (
            <>
              {/* сводка счётчиков */}
              <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
                <PreviewStat label={t('lists.import.preview.total')} value={preview.total_unique} hint={`${preview.total_input} ${t('lists.import.preview.lines')}`} />
                <PreviewStat label={t('lists.import.preview.alreadyInList')} value={preview.already_in_list} tone="muted" />
                <PreviewStat label={t('lists.import.preview.existingInDb')} value={preview.existing_in_db} tone="brand" />
                <PreviewStat label={t('lists.import.preview.newStubs')} value={preview.new_stubs} tone="success" />
              </div>

              {preview.existing_in_db > 0 && (
                <Section title={t('lists.import.preview.existingTitle')} subtitle={t('lists.import.preview.existingHint')}>
                  <PreviewTable rows={preview.preview_existing} />
                </Section>
              )}

              {preview.new_stubs > 0 && (
                <Section title={t('lists.import.preview.newTitle')} subtitle={t('lists.import.preview.newHint')}>
                  <div className="flex flex-wrap gap-1.5 max-h-48 overflow-auto">
                    {preview.preview_new.map((u) => (
                      <span key={u} className="pill text-emerald-300 border-emerald-500/30 bg-emerald-500/10">@{u}</span>
                    ))}
                  </div>
                </Section>
              )}

              {preview.overlap.length > 0 && (
                <Section title={t('lists.import.preview.overlapTitle')} subtitle={t('lists.import.preview.overlapHint')}>
                  <div className="space-y-1.5 max-h-48 overflow-auto">
                    {preview.overlap.map((o) => (
                      <div key={o.username} className="flex items-center gap-2 text-xs">
                        <span className="text-ink-300 font-mono">@{o.username}</span>
                        <span className="text-ink-500">→</span>
                        <div className="flex flex-wrap gap-1">
                          {o.lists.map((ln, i) => (
                            <span key={i} className="pill text-ink-300 border-ink-700 bg-ink-800">{ln}</span>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                </Section>
              )}

              {nothingToAdd && (
                <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-xs text-amber-200">
                  {t('lists.import.preview.nothingToAdd')}
                </div>
              )}
            </>
          )}

          {done && (
            <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-4 space-y-2">
              <div className="text-sm font-medium text-emerald-200">
                ✓ {t('lists.import.done.title')}
              </div>
              <div className="text-xs text-ink-300 tabular">
                {t('lists.import.done.summary', {
                  added: done.added ?? 0,
                  new_stubs: done.new_stubs_created ?? 0,
                  already: done.already_in_list ?? 0,
                  total: done.total_unique ?? 0,
                })}
              </div>
            </div>
          )}

          {error && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/5 p-3 text-xs text-rose-200">
              {error}
            </div>
          )}
        </div>

        <div className="px-5 py-3 border-t border-ink-800 flex gap-2 justify-end items-center">
          {!preview && !done && (
            <>
              <button onClick={onClose} className="px-3 py-1.5 rounded-md bg-ink-800 hover:bg-ink-700 text-sm text-ink-200">
                {t('common.cancel')}
              </button>
              <button onClick={runPreview} disabled={busy || !text.trim()}
                      className="px-3 py-1.5 rounded-md bg-brand-600 hover:bg-brand-500 disabled:opacity-50 text-sm text-white">
                {busy ? '…' : t('lists.import.previewBtn')}
              </button>
            </>
          )}
          {preview && !done && (
            <>
              <button onClick={reset} className="px-3 py-1.5 rounded-md bg-ink-800 hover:bg-ink-700 text-sm text-ink-200">
                ← {t('lists.import.back')}
              </button>
              <button onClick={confirm} disabled={busy || nothingToAdd}
                      className="px-3 py-1.5 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-sm text-white shadow-glow-brand">
                {busy ? '…' : t('lists.import.confirmBtn', { count: (preview.existing_in_db + preview.new_stubs) || 0 })}
              </button>
            </>
          )}
          {done && (
            <button onClick={onClose} className="px-3 py-1.5 rounded-md bg-brand-600 hover:bg-brand-500 text-sm text-white">
              {t('common.close')}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}

function PreviewStat({ label, value, hint, tone = 'default' }) {
  const tones = {
    default: 'text-ink-100 border-ink-700',
    muted:   'text-ink-400 border-ink-800',
    brand:   'text-brand-300 border-brand-500/30 bg-brand-500/5',
    success: 'text-emerald-300 border-emerald-500/30 bg-emerald-500/5',
  }
  return (
    <div className={`rounded-lg border px-3 py-2 ${tones[tone]}`}>
      <div className="text-2xs uppercase tracking-wider text-ink-500">{label}</div>
      <div className="text-xl font-semibold tabular mt-0.5">{value}</div>
      {hint && <div className="text-2xs text-ink-500 mt-0.5">{hint}</div>}
    </div>
  )
}

function Section({ title, subtitle, children }) {
  return (
    <div className="space-y-2">
      <div>
        <div className="text-xs font-medium text-ink-200">{title}</div>
        {subtitle && <div className="text-2xs text-ink-500 mt-0.5">{subtitle}</div>}
      </div>
      {children}
    </div>
  )
}

function PreviewTable({ rows }) {
  const { t } = useTranslation()
  return (
    <div className="rounded-lg border border-ink-800 overflow-hidden max-h-64 overflow-y-auto">
      <table className="w-full text-xs">
        <thead className="bg-ink-900 text-ink-500 text-2xs uppercase sticky top-0">
          <tr>
            <th className="text-left px-2.5 py-1.5">{t('lists.import.preview.col.username')}</th>
            <th className="text-left px-2.5 py-1.5">{t('lists.import.preview.col.title')}</th>
            <th className="text-left px-2.5 py-1.5 w-20">{t('lists.import.preview.col.city')}</th>
            <th className="text-left px-2.5 py-1.5 w-20">{t('lists.import.preview.col.category')}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.chat_id} className="border-t border-ink-800/60">
              <td className="px-2.5 py-1.5 text-ink-300 font-mono">@{r.username}</td>
              <td className="px-2.5 py-1.5 text-ink-100 truncate max-w-[220px]">{r.title || '—'}</td>
              <td className="px-2.5 py-1.5 text-ink-400">{r.city || '—'}</td>
              <td className="px-2.5 py-1.5 text-ink-400">{r.category || '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
