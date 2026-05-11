import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Flame } from 'lucide-react'
import { useToast } from '../components/Toast.jsx'
import { useConfirm } from '../components/ConfirmDialog.jsx'
import { usePrompt } from '../components/PromptDialog.jsx'
import BulkBar, { SelCheckbox } from '../components/BulkBar.jsx'
import useBulkSelection from '../hooks/useBulkSelection.js'
import useSocketStatus from '../hooks/useSocketStatus.js'
import { api } from '../api.js'
import { subscribe } from '../socket.js'

const STATUS_COLOR = {
  online: 'bg-emerald-900/40 text-emerald-300',
  connecting: 'bg-sky-900/40 text-sky-300',
  offline: 'bg-zinc-800 text-zinc-400',
  flood: 'bg-amber-900/40 text-amber-300',
  banned: 'bg-rose-900/40 text-rose-300',
  error: 'bg-rose-900/40 text-rose-300',
}

export default function Accounts() {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const askPrompt = usePrompt()
  const live = useSocketStatus()
  const [items, setItems] = useState([])
  const [importOpen, setImportOpen] = useState(false)
  const [massOpen, setMassOpen] = useState(false)
  const [groupsOpen, setGroupsOpen] = useState(null)
  const [profileOpen, setProfileOpen] = useState(null)
  const [leaveOpen, setLeaveOpen] = useState(null)
  const [leaveStatuses, setLeaveStatuses] = useState({})
  const debRef = useRef(null)

  const load = () => api.accounts().then(setItems).catch(() => {})
  useEffect(() => { load(); const ti = setInterval(load, 60000); return () => clearInterval(ti) }, [])

  const sel = useBulkSelection(items, 'id')

  useEffect(() => subscribe((m) => {
    if (m.event === 'account_status') {
      setItems((prev) => prev.map((a) => a.id === m.data.account_id ? { ...a, status: m.data.status, last_error: m.data.error || a.last_error } : a))
      return
    }
    if (m.event === 'leave_status' && m.data?.account_id) {
      setLeaveStatuses((prev) => ({ ...prev, [m.data.account_id]: m.data }))
      return
    }
    if (m.event === 'account_changed' || m.event === 'proxy_changed') {
      // bulk-edit / proxy-привязка от любой сессии — debounced refetch
      if (debRef.current) clearTimeout(debRef.current)
      debRef.current = setTimeout(() => { debRef.current = null; load() }, 400)
    }
  }), [])

  const toggle = async (a) => { await api.accountPatch(a.id, { enabled: !a.enabled }); load() }
  const sync = async (a) => { try { await api.accountSync(a.id); load() } catch (e) { toast.error(e.message) } }
  const remove = async (a) => {
    if (!await confirm({ title: t('accounts.deleteConfirm', { name: a.phone || a.id }), kind: 'danger', confirmText: t('common.delete') })) return
    try { await api.accountDelete(a.id); load() } catch (e) { toast.error(e.message) }
  }
  const setProxy = async (a) => {
    const v = await askPrompt({
      title: t('accounts.proxyPrompt'),
      defaultValue: a.proxy || '',
      placeholder: 'socks5://user:pass@host:port',
      confirmText: t('common.confirm'),
      validate: () => true,
    })
    if (v === null) return
    try { await api.accountPatch(a.id, { proxy: v }); load() } catch (e) { toast.error(e.message) }
  }

  const onBulk = async (action, params = {}) => {
    const ids = sel.ids
    if (!ids.length) return
    if (action === 'delete' && !await confirm({
      title: t('bulk.confirmDelete', { count: ids.length }),
      kind: 'danger', confirmText: t('common.delete'),
    })) return
    try {
      if (action === 'delete') {
        const r = await api.accountsBulkDelete(ids)
        toast.success(t('bulk.actionDone', { action: t('bulk.delete'), count: r.affected }))
      } else if (action === 'warmup') {
        const r = await api.warmupBulkStart(ids, params.program || 'standard_14d')
        toast.success(t('warmup.bulkStart.done', { started: r.started, resumed: r.resumed, failed: r.failed?.length || 0 }))
      } else {
        const r = await api.accountsBulkPatch({ ids, ...params })
        toast.success(t('bulk.actionDone', { action, count: r.affected }))
      }
      sel.clear()
      load()
    } catch (e) { toast.error(e.message) }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 flex-wrap">
        <h1 className="text-xl font-semibold">{t('accounts.title')}</h1>
        <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-2xs border ${live ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300' : 'border-rose-500/30 bg-rose-500/10 text-rose-300'}`}>
          <span className={`w-1.5 h-1.5 rounded-full ${live ? 'bg-emerald-400 animate-pulse shadow-[0_0_6px_rgba(16,185,129,0.6)]' : 'bg-rose-400'}`} />
          {live ? t('common.live') : t('common.offline')}
        </span>
        <span className="text-sm text-zinc-500">{t('accounts.summary', { total: items.length, online: items.filter((a) => a.status === 'online').length })}</span>
        <div className="flex-1" />
        <button onClick={() => setMassOpen(true)} className="px-3 py-1.5 rounded bg-indigo-700 hover:bg-indigo-600 text-sm">
          {t('accounts.massImport')}
        </button>
        <button onClick={() => setImportOpen(true)} className="px-3 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 text-sm">
          {t('accounts.import')}
        </button>
      </div>

      <div className="rounded-lg border border-zinc-800 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-zinc-900 text-zinc-400 text-xs uppercase">
            <tr>
              <th className="text-center px-2 py-2 w-8">
                <SelCheckbox checked={sel.allVisibleSelected}
                             indeterminate={sel.someVisibleSelected && !sel.allVisibleSelected}
                             onChange={sel.toggleAllVisible} />
              </th>
              <th className="text-left px-2 py-2 w-10">#</th>
              <th className="text-left px-2 py-2 w-36">{t('accounts.phone')}</th>
              <th className="text-left px-2 py-2">{t('accounts.user')}</th>
              <th className="text-left px-2 py-2 w-10">{t('accounts.dc')}</th>
              <th className="text-left px-2 py-2 w-24">{t('accounts.status')}</th>
              <th className="text-left px-2 py-2">{t('accounts.proxy')}</th>
              <th className="text-right px-2 py-2 w-16">{t('accounts.groupsCount')}</th>
              <th className="text-center px-2 py-2 w-12">{t('accounts.on')}</th>
              <th className="text-center px-2 py-2">{t('common.actions')}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((a) => {
              const lv = leaveStatuses[a.id]
              const isSel = sel.isSelected(a)
              return (
                <tr key={a.id} className={`border-t border-zinc-800/60 align-top ${isSel ? 'bg-brand-500/5' : ''}`}>
                  <td className="px-2 py-2 text-center">
                    <SelCheckbox checked={isSel} onChange={() => sel.toggle(a)} />
                  </td>
                  <td className="px-2 py-2 text-zinc-400">{a.id}</td>
                  <td className="px-2 py-2 text-zinc-100">{a.phone || '—'}</td>
                  <td className="px-2 py-2 text-zinc-300">
                    {a.first_name || '—'}{a.username && <span className="text-zinc-500"> @{a.username}</span>}
                    <div className="text-xs text-zinc-500">id {a.user_id}</div>
                  </td>
                  <td className="px-2 py-2 text-zinc-400">{a.dc_id ?? '—'}</td>
                  <td className="px-2 py-2">
                    <span className={`px-2 py-0.5 rounded text-xs ${STATUS_COLOR[a.status] || 'bg-zinc-800 text-zinc-400'}`}>{t(`common.statuses.${a.status}`, { defaultValue: a.status })}</span>
                    {a.last_error && <div className="text-xs text-rose-400 truncate max-w-[180px]" title={a.last_error}>{a.last_error}</div>}
                    {lv?.running && <div className="text-xs text-amber-400 mt-1">leave: {lv.done}/{lv.total} ✓{lv.left}</div>}
                  </td>
                  <td className="px-2 py-2">
                    <button onClick={() => setProxy(a)} className="text-xs px-2 py-0.5 rounded bg-zinc-800 hover:bg-zinc-700 truncate max-w-[180px]">
                      {a.proxy ? a.proxy.replace(/(:\/\/)([^@]+)@/, '$1***@') : t('accounts.addProxy')}
                    </button>
                  </td>
                  <td className="px-2 py-2 text-right text-zinc-300">
                    <button onClick={() => setGroupsOpen(a)} className="text-sky-400 hover:underline">{a.groups_count}</button>
                  </td>
                  <td className="px-2 py-2 text-center">
                    <button onClick={() => toggle(a)} className={`px-2 py-0.5 rounded text-xs ${a.enabled ? 'bg-emerald-900/50 text-emerald-300' : 'bg-zinc-800 text-zinc-400'}`}>
                      {a.enabled ? 'on' : 'off'}
                    </button>
                  </td>
                  <td className="px-2 py-2">
                    <div className="flex gap-1 flex-wrap justify-center">
                      <button onClick={() => sync(a)} disabled={!a.running} className="text-xs px-2 py-0.5 rounded bg-sky-800 hover:bg-sky-700 disabled:opacity-40">{t('accounts.sync')}</button>
                      <button onClick={() => setProfileOpen(a)} disabled={!a.running} className="text-xs px-2 py-0.5 rounded bg-indigo-800 hover:bg-indigo-700 disabled:opacity-40">{t('accounts.profile')}</button>
                      <button onClick={() => setLeaveOpen(a)} disabled={!a.running} className="text-xs px-2 py-0.5 rounded bg-amber-800 hover:bg-amber-700 disabled:opacity-40">{t('accounts.leaveAll')}</button>
                      <button onClick={() => remove(a)} className="text-xs px-2 py-0.5 rounded bg-rose-900/60 hover:bg-rose-800">×</button>
                    </div>
                  </td>
                </tr>
              )
            })}
            {items.length === 0 && <tr><td colSpan={10} className="px-3 py-10 text-center text-zinc-500">{t('accounts.empty')}</td></tr>}
          </tbody>
        </table>
      </div>

      {importOpen && <ImportModal onClose={() => { setImportOpen(false); load() }} />}
      {massOpen && <MassImportModal onClose={() => { setMassOpen(false); load() }} />}
      {groupsOpen && <GroupsModal account={groupsOpen} onClose={() => setGroupsOpen(null)} />}
      {profileOpen && <ProfileModal account={profileOpen} onClose={() => { setProfileOpen(null); load() }} />}
      {leaveOpen && <LeaveModal account={leaveOpen} onClose={() => setLeaveOpen(null)} status={leaveStatuses[leaveOpen.id]} />}

      <BulkBar
        selection={sel}
        actions={[
          { label: t('bulk.enable'),  variant: 'success', onClick: () => onBulk('enable', { enabled: true }) },
          { label: t('bulk.disable'),                     onClick: () => onBulk('disable', { enabled: false }) },
          { label: t('warmup.bulkStartBtn'), variant: 'primary', icon: <Flame size={13} />, onClick: () => onBulk('warmup', { program: 'standard_14d' }) },
          { label: t('bulk.delete'),  variant: 'danger',  onClick: () => onBulk('delete') },
        ]}
      />
    </div>
  )
}

function ImportModal({ onClose }) {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const [tab, setTab] = useState('tdata') // tdata | session | string
  const [file, setFile] = useState(null)
  const [stringSess, setStringSess] = useState('')
  const [proxy, setProxy] = useState('')
  const [proxyId, setProxyId] = useState('')
  const [proxyList, setProxyList] = useState([])
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [poolsList, setPoolsList] = useState([])
  const [poolPicks, setPoolPicks] = useState({ first_name: '', last_name: '', username: '', photo: '' })
  const [hidePhone, setHidePhone] = useState(true)
  const [role, setRole] = useState('crawler')

  useEffect(() => { api.proxies().then(setProxyList).catch(() => setProxyList([])) }, [])
  useEffect(() => { api.pools().then(setPoolsList).catch(() => setPoolsList([])) }, [])

  // Сменили таб — сбросили файл/строку чтобы не отправить мусор
  useEffect(() => { setFile(null); setStringSess(''); setError(null) }, [tab])

  const validForSubmit = () => {
    if (tab === 'tdata' || tab === 'session') return !!file
    if (tab === 'string') return !!stringSess.trim()
    return false
  }

  const submit = async () => {
    if (!validForSubmit()) {
      setError(tab === 'string' ? t('accounts.import_modal.stringMissing') : t('accounts.import_modal.fileMissing'))
      return
    }
    setBusy(true); setError(null)
    try {
      let r
      if (tab === 'string') {
        r = await api.accountImportString({
          string: stringSess.trim(),
          proxy_id: proxyId ? Number(proxyId) : null,
          proxy: !proxyId && proxy ? proxy : null,
          note: note || null,
          role,
          pool_first_name_id: poolPicks.first_name ? Number(poolPicks.first_name) : null,
          pool_last_name_id:  poolPicks.last_name  ? Number(poolPicks.last_name)  : null,
          pool_username_id:   poolPicks.username   ? Number(poolPicks.username)   : null,
          pool_photo_id:      poolPicks.photo      ? Number(poolPicks.photo)      : null,
          hide_phone: hidePhone,
        })
      } else {
        const fd = new FormData()
        fd.append('file', file)
        if (proxyId) fd.append('proxy_id', String(proxyId))
        else if (proxy) fd.append('proxy', proxy)
        if (note) fd.append('note', note)
        if (poolPicks.first_name) fd.append('pool_first_name_id', poolPicks.first_name)
        if (poolPicks.last_name)  fd.append('pool_last_name_id',  poolPicks.last_name)
        if (poolPicks.username)   fd.append('pool_username_id',   poolPicks.username)
        if (poolPicks.photo)      fd.append('pool_photo_id',      poolPicks.photo)
        fd.append('hide_phone', hidePhone ? 'true' : 'false')
        fd.append('role', role)
        r = (tab === 'tdata')
          ? await api.accountImportTdata(fd)
          : await api.accountImportSession(fd)
      }
      toast.success(t('accounts.import_modal.imported', { name: r.phone || r.username || `id${r.user_id}` }))
      onClose()
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }

  const accept = tab === 'tdata' ? '.zip' : tab === 'session' ? '.session' : ''

  return (
    <Modal title={t('accounts.import_modal.title')} onClose={onClose}>
      <div className="flex gap-1 bg-zinc-950 border border-zinc-800 rounded p-0.5">
        {[
          ['tdata',   t('accounts.import_modal.tabs.tdata')],
          ['session', t('accounts.import_modal.tabs.session')],
          ['string',  t('accounts.import_modal.tabs.string')],
        ].map(([k, label]) => (
          <button key={k} type="button" onClick={() => setTab(k)}
                  className={`flex-1 px-3 py-1.5 rounded text-xs transition-colors ${
                    tab === k ? 'bg-brand-500/15 text-brand-200 ring-1 ring-inset ring-brand-500/30'
                              : 'text-zinc-400 hover:text-zinc-100'
                  }`}>{label}</button>
        ))}
      </div>

      <div className="px-3 py-1.5 bg-zinc-950 rounded text-2xs text-zinc-400 text-center">
        {t(`accounts.import_modal.hint_${tab}`)}
      </div>

      {tab !== 'string' ? (
        <label className="block">
          <div className="text-xs text-zinc-400 mb-1">{t('accounts.import_modal.fileLabel')}</div>
          <input type="file" accept={accept} onChange={(e) => setFile(e.target.files?.[0] || null)}
                 className="block w-full text-sm text-zinc-300 file:mr-3 file:px-3 file:py-1.5 file:bg-zinc-800 file:text-zinc-200 file:rounded file:border-0 file:cursor-pointer" />
          {file && <div className="text-xs text-zinc-500 mt-1">{file.name} · {(file.size / 1024).toFixed(1)} KB</div>}
        </label>
      ) : (
        <label className="block">
          <div className="text-xs text-zinc-400 mb-1">{t('accounts.import_modal.stringLabel')}</div>
          <textarea value={stringSess} onChange={(e) => setStringSess(e.target.value)}
                    placeholder="1ApWapzMBu..."
                    rows={4}
                    className="w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-xs font-mono break-all" />
          <div className="text-2xs text-zinc-500 mt-1">{t('accounts.import_modal.stringHint')}</div>
        </label>
      )}

      {proxyList.length > 0 && (
        <label className="block">
          <div className="text-xs text-zinc-400 mb-1">{t('accounts.import_modal.proxyExistingLabel')}</div>
          <select value={proxyId} onChange={(e) => { setProxyId(e.target.value); if (e.target.value) setProxy('') }}
                  className="w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm">
            <option value="">{t('accounts.import_modal.proxyExistingNone')}</option>
            {proxyList.map((p) => (
              <option key={p.id} value={p.id}>
                {(p.label || p.url_masked || p.url) + ' · ' + p.status + (p.country ? ' · ' + p.country : '')}
              </option>
            ))}
          </select>
        </label>
      )}
      <label className="block">
        <div className="text-xs text-zinc-400 mb-1">{t('accounts.import_modal.proxyLabel')}</div>
        <input value={proxy} onChange={(e) => { setProxy(e.target.value); if (e.target.value) setProxyId('') }}
               placeholder={t('accounts.import_modal.proxyPlaceholder')}
               disabled={!!proxyId}
               className="w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm font-mono disabled:opacity-50" />
      </label>
      <div>
        <div className="text-xs text-zinc-400 mb-1">{t('accounts.import_modal.roleLabel')}</div>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5">
          {['crawler', 'reserve', 'outreach', 'personal'].map((r) => (
            <button key={r} type="button" onClick={() => setRole(r)}
                    className={`px-2.5 py-1.5 rounded-md text-xs border transition-colors text-left ${
                      role === r
                        ? 'bg-brand-500/15 border-brand-500/40 text-brand-200 ring-1 ring-inset ring-brand-500/30'
                        : 'bg-zinc-950 border-zinc-800 text-zinc-400 hover:border-zinc-700'
                    }`}>
              <div className="font-medium">{t(`accounts.roles.${r}`)}</div>
              <div className="text-2xs text-zinc-500 mt-0.5">{t(`accounts.role_hint.${r}`)}</div>
            </button>
          ))}
        </div>
      </div>
      <label className="block">
        <div className="text-xs text-zinc-400 mb-1">{t('accounts.import_modal.noteLabel')}</div>
        <input value={note} onChange={(e) => setNote(e.target.value)}
               className="w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm" />
      </label>
      <div className="border-t border-zinc-800 pt-3 space-y-2">
        <div className="text-xs uppercase text-zinc-500">{t('accounts.mass_import.poolsSection')}</div>
        <div className="grid grid-cols-2 gap-2">
          {['first_name','last_name','username','photo'].map((kind) => (
            <label key={kind} className="block">
              <div className="text-xs text-zinc-400 mb-1">{t(`pools.kinds.${kind}`)}</div>
              <select value={poolPicks[kind]} onChange={(e) => setPoolPicks({ ...poolPicks, [kind]: e.target.value })}
                      className="w-full px-2 py-1.5 bg-zinc-950 border border-zinc-800 rounded text-sm">
                <option value="">— {t('accounts.mass_import.noPool')} —</option>
                {poolsList.filter((p) => p.kind === kind).map((p) => (
                  <option key={p.id} value={p.id}>{p.name} · free {p.total - p.used}/{p.total}</option>
                ))}
              </select>
            </label>
          ))}
        </div>
        <label className="flex items-center gap-2 text-sm text-zinc-300 cursor-pointer">
          <input type="checkbox" checked={hidePhone} onChange={(e) => setHidePhone(e.target.checked)} />
          {t('accounts.mass_import.hidePhone')}
        </label>
      </div>
      {error && <div className="text-sm text-rose-400 bg-rose-950/30 border border-rose-900/40 rounded p-2">{error}</div>}
      <div className="text-xs text-zinc-500 bg-zinc-950 rounded p-2">{t('accounts.import_modal.tdataNote')}</div>
      <div className="flex gap-2 justify-end">
        <button onClick={onClose} className="px-3 py-1.5 rounded bg-zinc-800 text-sm">{t('common.cancel')}</button>
        <button onClick={submit} disabled={busy || !validForSubmit()} className="px-3 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 text-sm">
          {busy ? t('accounts.import_modal.submitting') : t('accounts.import_modal.submit')}
        </button>
      </div>
    </Modal>
  )
}

function MassImportModal({ onClose }) {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const [files, setFiles] = useState([])
  const [proxyText, setProxyText] = useState('')
  const [usePool, setUsePool] = useState(false)
  const [poolAliveOnly, setPoolAliveOnly] = useState(true)
  const [proxyList, setProxyList] = useState([])
  const [delay, setDelay] = useState(3)
  const [running, setRunning] = useState(false)
  const [progress, setProgress] = useState({ done: 0, total: 0, ok: 0, err: 0, current: null, errors: [] })
  const [poolsList, setPoolsList] = useState([])
  const [poolPicks, setPoolPicks] = useState({ first_name: '', last_name: '', username: '', photo: '' })
  const [hidePhone, setHidePhone] = useState(true)
  const [role, setRole] = useState('crawler')

  useEffect(() => { api.proxies().then(setProxyList).catch(() => setProxyList([])) }, [])
  useEffect(() => { api.pools().then(setPoolsList).catch(() => setPoolsList([])) }, [])

  const proxies = proxyText.split('\n').map((p) => p.trim()).filter(Boolean)
  const pool = usePool
    ? proxyList.filter((p) => !poolAliveOnly || p.status === 'alive')
    : []

  const start = async () => {
    if (!files.length) return
    setRunning(true)
    setProgress({ done: 0, total: files.length, ok: 0, err: 0, current: null, errors: [] })
    for (let i = 0; i < files.length; i++) {
      const file = files[i]
      setProgress((p) => ({ ...p, current: file.name }))
      try {
        const fd = new FormData()
        fd.append('file', file)
        if (usePool && pool.length) {
          fd.append('proxy_id', String(pool[i % pool.length].id))
        } else {
          const proxy = proxies[i] || ''
          if (proxy) fd.append('proxy', proxy)
        }
        if (poolPicks.first_name) fd.append('pool_first_name_id', poolPicks.first_name)
        if (poolPicks.last_name) fd.append('pool_last_name_id', poolPicks.last_name)
        if (poolPicks.username) fd.append('pool_username_id', poolPicks.username)
        if (poolPicks.photo) fd.append('pool_photo_id', poolPicks.photo)
        fd.append('hide_phone', hidePhone ? 'true' : 'false')
        fd.append('role', role)
        await api.accountImportTdata(fd)
        setProgress((p) => ({ ...p, done: p.done + 1, ok: p.ok + 1 }))
      } catch (e) {
        setProgress((p) => ({ ...p, done: p.done + 1, err: p.err + 1, errors: [...p.errors, `${file.name}: ${e.message}`] }))
      }
      if (i < files.length - 1) {
        await new Promise((r) => setTimeout(r, delay * 1000))
      }
    }
    setProgress((p) => ({ ...p, current: null }))
    setRunning(false)
  }

  return (
    <Modal title={t('accounts.mass_import.title')} onClose={onClose} wide>
      <label className="block">
        <div className="text-xs text-zinc-400 mb-1">{t('accounts.mass_import.filesLabel')}</div>
        <input type="file" accept=".zip" multiple
               onChange={(e) => setFiles(Array.from(e.target.files || []))}
               className="block w-full text-sm text-zinc-300 file:mr-3 file:px-3 file:py-1.5 file:bg-zinc-800 file:text-zinc-200 file:rounded file:border-0 file:cursor-pointer" />
      </label>
      <div className="flex items-center gap-4 flex-wrap text-sm">
        <label className="flex items-center gap-2 text-zinc-300">
          <input type="checkbox" checked={usePool} onChange={(e) => setUsePool(e.target.checked)} />
          {t('accounts.mass_import.usePool')}
        </label>
        {usePool && (
          <label className="flex items-center gap-2 text-zinc-400 text-xs">
            <input type="checkbox" checked={poolAliveOnly} onChange={(e) => setPoolAliveOnly(e.target.checked)} />
            {t('accounts.mass_import.aliveOnly')}
          </label>
        )}
      </div>
      {!usePool && (
        <label className="block">
          <div className="text-xs text-zinc-400 mb-1">{t('accounts.mass_import.proxyListLabel')}</div>
          <textarea value={proxyText} onChange={(e) => setProxyText(e.target.value)}
                    rows={6}
                    placeholder={t('accounts.mass_import.proxyListPlaceholder')}
                    className="w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm font-mono resize-none" />
        </label>
      )}
      {usePool && (
        <div className="text-xs text-zinc-400 bg-zinc-950 border border-zinc-800 rounded p-2">
          {t('accounts.mass_import.poolInfo', { count: pool.length, total: proxyList.length })}
        </div>
      )}
      <div>
        <div className="text-xs text-zinc-400 mb-1">{t('accounts.import_modal.roleLabel')}</div>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5">
          {['crawler', 'reserve', 'outreach', 'personal'].map((r) => (
            <button key={r} type="button" onClick={() => setRole(r)}
                    className={`px-2.5 py-1.5 rounded-md text-xs border transition-colors text-left ${
                      role === r
                        ? 'bg-brand-500/15 border-brand-500/40 text-brand-200 ring-1 ring-inset ring-brand-500/30'
                        : 'bg-zinc-950 border-zinc-800 text-zinc-400 hover:border-zinc-700'
                    }`}>
              <div className="font-medium">{t(`accounts.roles.${r}`)}</div>
              <div className="text-2xs text-zinc-500 mt-0.5">{t(`accounts.role_hint.${r}`)}</div>
            </button>
          ))}
        </div>
      </div>
      <div className="border-t border-zinc-800 pt-3 space-y-2">
        <div className="text-xs uppercase text-zinc-500">{t('accounts.mass_import.poolsSection')}</div>
        <div className="grid grid-cols-2 gap-2">
          {['first_name','last_name','username','photo'].map((kind) => (
            <label key={kind} className="block">
              <div className="text-xs text-zinc-400 mb-1">{t(`pools.kinds.${kind}`)}</div>
              <select value={poolPicks[kind]} onChange={(e) => setPoolPicks({ ...poolPicks, [kind]: e.target.value })}
                      className="w-full px-2 py-1.5 bg-zinc-950 border border-zinc-800 rounded text-sm">
                <option value="">— {t('accounts.mass_import.noPool')} —</option>
                {poolsList.filter((p) => p.kind === kind).map((p) => (
                  <option key={p.id} value={p.id}>{p.name} · free {p.total - p.used}/{p.total}</option>
                ))}
              </select>
            </label>
          ))}
        </div>
        <label className="flex items-center gap-2 text-sm text-zinc-300 cursor-pointer">
          <input type="checkbox" checked={hidePhone} onChange={(e) => setHidePhone(e.target.checked)} />
          {t('accounts.mass_import.hidePhone')}
        </label>
      </div>
      <div className="flex items-center gap-3 text-sm">
        <span className="text-zinc-300">{t('accounts.mass_import.summary', { files: files.length, proxies: usePool ? pool.length : proxies.length })}</span>
        <label className="flex items-center gap-2 ml-auto text-zinc-400 text-xs">
          {t('accounts.mass_import.delayLabel')}
          <input type="number" min={1} value={delay} onChange={(e) => setDelay(Math.max(1, +e.target.value))}
                 className="w-16 bg-zinc-950 border border-zinc-800 rounded px-2 py-1" />
        </label>
      </div>
      {((!usePool && !proxies.length) || (usePool && !pool.length)) && files.length > 0 && (
        <div className="text-xs text-amber-400 bg-amber-950/30 border border-amber-900/40 rounded p-2">
          {t('accounts.mass_import.noProxiesWarn')}
        </div>
      )}
      {(running || progress.done > 0) && (
        <div className="rounded border border-amber-900/60 bg-amber-950/30 p-3 text-sm space-y-1">
          <div>{t('accounts.mass_import.running', { done: progress.done, total: progress.total, ok: progress.ok, err: progress.err })}</div>
          {progress.current && <div className="text-xs text-zinc-400">{t('accounts.mass_import.current', { name: progress.current })}</div>}
          {progress.errors.length > 0 && (
            <ul className="text-xs text-rose-400 max-h-32 overflow-auto">
              {progress.errors.slice(-10).map((e, i) => <li key={i}>{e}</li>)}
            </ul>
          )}
        </div>
      )}
      <div className="flex gap-2 justify-end">
        <button onClick={onClose} className="px-3 py-1.5 rounded bg-zinc-800 text-sm">{t('common.close')}</button>
        <button onClick={start} disabled={running || !files.length} className="px-3 py-1.5 rounded bg-indigo-700 hover:bg-indigo-600 disabled:opacity-50 text-sm">
          {running ? '…' : t('accounts.mass_import.start')}
        </button>
      </div>
    </Modal>
  )
}

function ProfileModal({ account, onClose }) {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const [firstName, setFirstName] = useState(account.first_name || '')
  const [lastName, setLastName] = useState('')
  const [about, setAbout] = useState('')
  const [username, setUsername] = useState(account.username || '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [okMsg, setOkMsg] = useState(null)

  const save = async () => {
    setBusy(true); setError(null); setOkMsg(null)
    try {
      const r = await api.setProfile(account.id, { first_name: firstName, last_name: lastName, about })
      if (!r.ok && r.error) throw new Error(r.error)
      setOkMsg(t('accounts.profile_modal.profileUpdated'))
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }
  const saveUsername = async () => {
    if (!await confirm({ title: t('accounts.profile_modal.usernameConfirm'), confirmText: t('common.confirm') })) return
    setBusy(true); setError(null); setOkMsg(null)
    try {
      await api.setUsername(account.id, username)
      setOkMsg(t('accounts.profile_modal.usernameUpdated'))
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }
  const uploadPhoto = async (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    setBusy(true); setError(null); setOkMsg(null)
    try {
      const fd = new FormData()
      fd.append('file', file)
      await api.setPhoto(account.id, fd)
      setOkMsg(t('accounts.profile_modal.photoUploaded'))
    } catch (er) { setError(er.message) }
    finally { setBusy(false); e.target.value = '' }
  }
  const deletePhotos = async () => {
    if (!await confirm({ title: t('accounts.profile_modal.photoDeleteConfirm'), kind: 'danger', confirmText: t('common.delete') })) return
    setBusy(true); setError(null); setOkMsg(null)
    try {
      const r = await api.delPhoto(account.id)
      setOkMsg(t('accounts.profile_modal.photoDeleted', { count: r.deleted ?? 0 }))
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }

  return (
    <Modal title={t('accounts.profile_modal.title', { id: account.id })} onClose={onClose}>
      <div className="text-xs text-amber-400 bg-amber-950/30 border border-amber-900/40 rounded p-2">
        {t('accounts.profile_modal.warning')}
      </div>
      <div className="grid grid-cols-2 gap-2">
        <label className="block">
          <span className="text-xs text-zinc-400">{t('accounts.profile_modal.firstName')}</span>
          <input value={firstName} onChange={(e) => setFirstName(e.target.value)}
                 className="mt-1 w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm" />
        </label>
        <label className="block">
          <span className="text-xs text-zinc-400">{t('accounts.profile_modal.lastName')}</span>
          <input value={lastName} onChange={(e) => setLastName(e.target.value)}
                 className="mt-1 w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm" />
        </label>
      </div>
      <label className="block">
        <span className="text-xs text-zinc-400">{t('accounts.profile_modal.about')}</span>
        <textarea value={about} onChange={(e) => setAbout(e.target.value.slice(0, 70))}
                  rows={2}
                  className="mt-1 w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm resize-none" />
      </label>
      <div className="flex gap-2 justify-end">
        <button onClick={save} disabled={busy} className="px-3 py-1.5 rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 text-sm">
          {t('accounts.profile_modal.saveProfile')}
        </button>
      </div>

      <div className="border-t border-zinc-800 pt-3 space-y-2">
        <div className="text-xs text-zinc-400">{t('accounts.profile_modal.photo')}</div>
        <div className="flex gap-2 items-center">
          <label className="px-3 py-1.5 rounded bg-sky-700 hover:bg-sky-600 text-sm cursor-pointer">
            {t('accounts.profile_modal.photoUpload')}
            <input type="file" accept="image/jpeg,image/png,image/webp" hidden onChange={uploadPhoto} />
          </label>
          <button onClick={deletePhotos} disabled={busy} className="px-3 py-1.5 rounded bg-rose-900/60 hover:bg-rose-800 text-sm">
            {t('accounts.profile_modal.photoDelete')}
          </button>
        </div>
      </div>

      <div className="border-t border-zinc-800 pt-3 space-y-2">
        <div className="text-xs text-zinc-400">{t('accounts.profile_modal.usernameSection')}</div>
        <div className="flex gap-2">
          <input value={username} onChange={(e) => setUsername(e.target.value)}
                 placeholder={t('accounts.profile_modal.usernamePlaceholder')}
                 className="flex-1 px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm font-mono" />
          <button onClick={saveUsername} disabled={busy || !username} className="px-3 py-1.5 rounded bg-rose-800 hover:bg-rose-700 disabled:opacity-50 text-sm">
            {t('accounts.profile_modal.changeUsername')}
          </button>
        </div>
      </div>

      {error && <div className="text-sm text-rose-400 bg-rose-950/30 border border-rose-900/40 rounded p-2">{error}</div>}
      {okMsg && <div className="text-sm text-emerald-400 bg-emerald-950/30 border border-emerald-900/40 rounded p-2">{okMsg}</div>}

      <div className="flex justify-end">
        <button onClick={onClose} className="px-3 py-1.5 rounded bg-zinc-800 text-sm">{t('common.close')}</button>
      </div>
    </Modal>
  )
}

function LeaveModal({ account, onClose, status }) {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const [maxLeaves, setMaxLeaves] = useState(50)
  const [minDelay, setMinDelay] = useState(5)
  const [maxDelay, setMaxDelay] = useState(12)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const start = async () => {
    if (!await confirm({ title: t('accounts.leave_modal.confirm', { id: account.id, count: account.groups_count }), kind: 'danger', confirmText: t('common.confirm') })) return
    setBusy(true); setError(null)
    try {
      await api.leaveAll(account.id, { min_delay: minDelay, max_delay: maxDelay, max_leaves: maxLeaves })
      onClose()
    } catch (e) { setError(e.message); setBusy(false) }
  }
  const stop = async () => { try { await api.leaveStop(account.id) } catch {} }

  return (
    <Modal title={t('accounts.leave_modal.title', { id: account.id })} onClose={onClose}>
      <div className="text-sm text-zinc-300 space-y-1">
        <p>{t('accounts.leave_modal.summary', { name: account.phone || account.username || account.id })}</p>
        <p>{t('accounts.leave_modal.info', { count: account.groups_count })}</p>
        <p className="text-zinc-500 text-xs">{t('accounts.leave_modal.leadsSafe')}</p>
      </div>
      {status?.running && (
        <div className="rounded border border-amber-900/60 bg-amber-950/30 p-3 text-sm space-y-1">
          <div>{status.done}/{status.total} · ✓ {status.left} · err {status.errors}</div>
          {status.current && <div className="text-xs text-zinc-400">{status.current}</div>}
          {status.last_error && <div className="text-xs text-rose-400">⚠ {status.last_error}</div>}
        </div>
      )}
      <div className="grid grid-cols-3 gap-2 text-sm">
        <label className="flex flex-col gap-1">
          <span className="text-zinc-400 text-xs">{t('accounts.leave_modal.maxLeaves')}</span>
          <input type="number" value={maxLeaves} onChange={(e) => setMaxLeaves(+e.target.value)} className="bg-zinc-950 border border-zinc-800 rounded px-2 py-1" />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-zinc-400 text-xs">{t('accounts.leave_modal.minDelay')}</span>
          <input type="number" value={minDelay} onChange={(e) => setMinDelay(+e.target.value)} className="bg-zinc-950 border border-zinc-800 rounded px-2 py-1" />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-zinc-400 text-xs">{t('accounts.leave_modal.maxDelay')}</span>
          <input type="number" value={maxDelay} onChange={(e) => setMaxDelay(+e.target.value)} className="bg-zinc-950 border border-zinc-800 rounded px-2 py-1" />
        </label>
      </div>
      {error && <div className="text-sm text-rose-400 bg-rose-950/30 border border-rose-900/40 rounded p-2">{error}</div>}
      <div className="flex gap-2 justify-end">
        <button onClick={onClose} className="px-3 py-1.5 rounded bg-zinc-800 text-sm">{t('common.close')}</button>
        {status?.running ? (
          <button onClick={stop} className="px-3 py-1.5 rounded bg-amber-700 hover:bg-amber-600 text-sm">{t('common.stop')}</button>
        ) : (
          <button onClick={start} disabled={busy} className="px-3 py-1.5 rounded bg-rose-700 hover:bg-rose-600 disabled:opacity-50 text-sm">
            {busy ? t('accounts.leave_modal.starting') : t('accounts.leave_modal.start')}
          </button>
        )}
      </div>
    </Modal>
  )
}

function GroupsModal({ account, onClose }) {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const [groups, setGroups] = useState([])
  const [busy, setBusy] = useState(null)
  const reload = () => api.accountGroups(account.id).then(setGroups).catch(() => {})
  useEffect(() => { reload() }, [account.id])
  const leaveOne = async (g) => {
    if (!await confirm({ title: t('accounts.leave_modal.leaveOneConfirm', { title: g.title }), kind: 'danger', confirmText: t('common.confirm') })) return
    setBusy(g.chat_id)
    try {
      const r = await api.leaveOne(account.id, g.chat_id)
      if (r.ok) reload(); else toast.error(r.reason)
    } catch (e) { toast.error(e.message) }
    finally { setBusy(null) }
  }
  return (
    <Modal title={t('accounts.groups_modal.title', { id: account.id, count: groups.length })} onClose={onClose} wide>
      <div className="max-h-[60vh] overflow-auto">
        <table className="w-full text-sm">
          <tbody>
            {groups.map((g) => (
              <tr key={g.chat_id} className="border-t border-zinc-800/60">
                <td className="px-3 py-2 text-zinc-100 truncate max-w-[260px]">{g.title}</td>
                <td className="px-3 py-2 text-zinc-400">{g.username ? '@' + g.username : '—'}</td>
                <td className="px-3 py-2 text-zinc-400 text-xs">{g.chat_type}</td>
                <td className="px-3 py-2 text-right text-zinc-400 text-xs">{g.message_count}</td>
                <td className="px-3 py-2 text-right">
                  <button onClick={() => leaveOne(g)} disabled={busy === g.chat_id}
                          className="text-xs px-2 py-0.5 rounded bg-rose-900/60 hover:bg-rose-800 disabled:opacity-40">
                    {t('accounts.groups_modal.leave')}
                  </button>
                </td>
              </tr>
            ))}
            {groups.length === 0 && <tr><td className="px-5 py-10 text-center text-zinc-500">{t('accounts.groups_modal.empty')}</td></tr>}
          </tbody>
        </table>
      </div>
    </Modal>
  )
}

function Modal({ title, children, onClose, wide }) {
  return (
    <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-50 p-4">
      <div className={`bg-zinc-900 border border-zinc-800 rounded-lg p-5 w-full ${wide ? 'max-w-3xl' : 'max-w-lg'} space-y-4 max-h-[90vh] overflow-auto`}>
        <div className="flex items-center">
          <h2 className="text-lg font-semibold">{title}</h2>
          <div className="flex-1" />
          <button onClick={onClose} className="text-zinc-500 hover:text-zinc-200">✕</button>
        </div>
        {children}
      </div>
    </div>
  )
}
