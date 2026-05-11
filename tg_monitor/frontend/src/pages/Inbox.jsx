import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useToast } from '../components/Toast.jsx'
import { useConfirm } from '../components/ConfirmDialog.jsx'
import { useSearchParams } from 'react-router-dom'
import { ArrowDown, Check, CheckCheck, Paperclip, X } from 'lucide-react'
import { api } from '../api.js'
import { subscribe, reconnectSocket } from '../socket.js'
import ChatTypeBadge from '../components/ChatTypeBadge.jsx'
import Avatar from '../components/Avatar.jsx'
import ProfileModal from '../components/ProfileModal.jsx'
import MediaPreview from '../components/MediaPreview.jsx'

export default function Inbox() {
  const { t } = useTranslation()
  const toast = useToast()
  const confirm = useConfirm()
  const [params, setParams] = useSearchParams()
  const [threads, setThreads] = useState([])
  const [accounts, setAccounts] = useState([])
  const [q, setQ] = useState('')
  const [tag, setTag] = useState('')
  const [accFilter, setAccFilter] = useState('')
  const [unreadOnly, setUnreadOnly] = useState(false)
  const [activeId, setActiveId] = useState(null)
  const [thread, setThread] = useState(null)
  const [msgs, setMsgs] = useState([])
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [sendAs, setSendAs] = useState(null)
  const [source, setSource] = useState('local')
  const [live, setLive] = useState(false)
  const [unreadIncoming, setUnreadIncoming] = useState(0)
  const [profileOpen, setProfileOpen] = useState(null)  // { user_id, name } или null
  const [typing, setTyping] = useState({})  // { [chat_id]: { user_id, expires_at } }
  const [readState, setReadState] = useState({})  // { [chat_id]: max_id_outbox_read }
  const [pendingFiles, setPendingFiles] = useState([])  // [{file, previewUrl, isImage}]
  const [dragOver, setDragOver] = useState(false)
  const [attachBusy, setAttachBusy] = useState(false)
  const fileInputRef = useRef(null)
  const bottomRef = useRef(null)
  const scrollRef = useRef(null)
  const isAtBottomRef = useRef(true)
  const autoReadTimer = useRef(null)
  const activeIdRef = useRef(null)
  useEffect(() => { activeIdRef.current = activeId }, [activeId])
  const filtersRef = useRef({ q: '', tag: '', accFilter: '', unreadOnly: false })
  useEffect(() => { filtersRef.current = { q, tag, accFilter, unreadOnly } }, [q, tag, accFilter, unreadOnly])
  const refreshTimer = useRef(null)

  useEffect(() => { api.accounts().then(setAccounts).catch(() => {}) }, [])

  const loadThreads = useCallback(() => {
    const f = filtersRef.current
    const p = { limit: 200 }
    if (f.q) p.q = f.q
    if (f.tag) p.tag = f.tag
    if (f.accFilter) p.account_id = f.accFilter
    if (f.unreadOnly) p.only_unread = true
    api.inboxThreads(p).then((rows) => {
      rows.sort((a, b) => (b.last_activity || '').localeCompare(a.last_activity || ''))
      setThreads(rows)
    }).catch(() => {})
  }, [])

  const scheduleRefresh = useCallback(() => {
    if (refreshTimer.current) return
    refreshTimer.current = setTimeout(() => { refreshTimer.current = null; loadThreads() }, 600)
  }, [loadThreads])

  useEffect(() => { const ti = setTimeout(loadThreads, 200); return () => clearTimeout(ti) }, [q, tag, accFilter, unreadOnly, loadThreads])
  // safety net — if WS missed any event, refresh every 30s
  useEffect(() => { const t = setInterval(loadThreads, 30000); return () => clearInterval(t) }, [loadThreads])

  // realtime watchdog: при потере фокуса/видимости — реконнект WS + перезагрузка тредов и активного диалога
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState !== 'visible') return
      reconnectSocket()
      loadThreads()
      const cid = activeIdRef.current
      if (cid) loadHistory(cid)
    }
    const onFocus = () => onVisible()
    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener('focus', onFocus)
    return () => {
      document.removeEventListener('visibilitychange', onVisible)
      window.removeEventListener('focus', onFocus)
    }
  }, [loadThreads])

  // initial active from URL
  useEffect(() => {
    const cid = params.get('chat_id')
    if (cid && +cid !== activeId) setActiveId(+cid)
  }, [params])

  const loadHistory = async (chatId, pull = false) => {
    if (!chatId) return
    try {
      const r = await api.inboxMessages(chatId, { limit: 100, ...(pull ? { pull: true } : {}) })
      setThread({ chat_id: r.chat_id, title: r.title, username: r.username })
      setMsgs(r.messages || [])
      setSource(r.source || 'local')
      setUnreadIncoming(0)
      isAtBottomRef.current = true
      // jump-down принудительно при открытии треда
      setTimeout(() => {
        bottomRef.current?.scrollIntoView({ behavior: 'auto' })
        isAtBottomRef.current = true
      }, 50)
      try { await api.inboxRead(chatId) } catch {}
    } catch (e) { /* noop */ }
  }
  useEffect(() => { loadHistory(activeId) }, [activeId])

  // watchdog poller: каждые 6 сек тянем только НОВЕЕ последнего tg_message_id (after_id)
  // и мерджим — страховка на случай, если WS-event потерялся. Дешёвый запрос.
  useEffect(() => {
    if (!activeId) return
    const t = setInterval(async () => {
      if (document.visibilityState !== 'visible') return
      // вычислим max tg_message_id из текущих msgs (только числовые, optimistic игнорим)
      let maxId = 0
      setMsgs((prev) => {
        for (const m of prev) {
          if (typeof m.tg_message_id === 'number' && m.tg_message_id > maxId) maxId = m.tg_message_id
        }
        return prev
      })
      try {
        const params = { limit: 30 }
        if (maxId) params.after_id = maxId
        const r = await api.inboxMessages(activeId, params)
        const fresh = r.messages || []
        if (!fresh.length) return
        setMsgs((prev) => {
          const known = new Set(prev.map((x) => x.tg_message_id))
          const incoming = fresh.filter((m) => !known.has(m.tg_message_id))
          if (!incoming.length) return prev
          // подменим optimistic-дубликаты по тексту+is_outgoing
          let next = prev.slice()
          for (const m of incoming) {
            if (m.is_outgoing) {
              const idx = next.findIndex((x) => x._optimistic && x.is_outgoing && x.text === m.text)
              if (idx !== -1) { next[idx] = { ...m, _optimistic: false }; continue }
            }
            next.push(m)
          }
          next.sort((a, b) => (a.date || '').localeCompare(b.date || ''))
          return next
        })
      } catch {}
    }, 6000)
    return () => clearInterval(t)
  }, [activeId])

  // Smart-scroll guard: отслеживаем, у низа ли пользователь.
  // Порог 120px — даём комфортное окно «считаем что внизу».
  const onScroll = useCallback((e) => {
    const el = e.currentTarget
    const dist = el.scrollHeight - el.scrollTop - el.clientHeight
    const atBottom = dist < 120
    isAtBottomRef.current = atBottom
    if (atBottom) {
      setUnreadIncoming(0)
      // дочитал — пометим как прочитанное (debounce, чтобы не спамить API)
      if (autoReadTimer.current) clearTimeout(autoReadTimer.current)
      autoReadTimer.current = setTimeout(() => {
        autoReadTimer.current = null
        const cid = activeIdRef.current
        if (cid) api.inboxRead(cid).catch(() => {})
      }, 1500)
    }
  }, [])

  const jumpToLatest = useCallback(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
    isAtBottomRef.current = true
    setUnreadIncoming(0)
    const cid = activeIdRef.current
    if (cid) api.inboxRead(cid).catch(() => {})
  }, [])

  // pick default sendAs once thread/accounts known
  useEffect(() => {
    if (!activeId) return
    const th = threads.find((x) => x.chat_id === activeId)
    if (th?.account_ids?.length) {
      if (!sendAs || !th.account_ids.includes(sendAs)) setSendAs(th.account_ids[0])
    }
  }, [activeId, threads])

  // realtime — single subscriber that handles all relevant events
  useEffect(() => subscribe((m) => {
    if (m.event === '__status') { setLive(!!m.data?.connected); return }
    if (m.event === 'account_status') { scheduleRefresh(); return }
    if (m.event === 'typing') {
      const data = m.data || {}
      if (!data.chat_id) return
      setTyping((prev) => ({ ...prev, [data.chat_id]: { user_id: data.user_id, expires_at: Date.now() + 6000 } }))
      return
    }
    if (m.event === 'read_state') {
      const data = m.data || {}
      if (!data.chat_id || !data.max_id) return
      setReadState((prev) => {
        const cur = prev[data.chat_id] || 0
        if (data.max_id <= cur) return prev
        return { ...prev, [data.chat_id]: data.max_id }
      })
      return
    }
    if (m.event !== 'message') return

    const data = m.data
    const curActive = activeIdRef.current

    if (data?.chat_id === curActive) {
      setMsgs((prev) => {
        if (prev.some((x) => x.tg_message_id === data.tg_message_id)) return prev
        // если есть optimistic с тем же текстом + is_outgoing — подменим его, не создавая дубль
        if (data.is_outgoing) {
          const idx = prev.findIndex((x) => x._optimistic && x.is_outgoing && x.text === data.text)
          if (idx !== -1) {
            const next = prev.slice()
            next[idx] = {
              ...prev[idx],
              tg_message_id: data.tg_message_id,
              sender_id: data.sender_id,
              sender_name: data.sender_name,
              media_type: data.media_type || null,
              date: data.date || prev[idx].date,
              _optimistic: false,
            }
            return next
          }
        }
        return [...prev, {
          tg_message_id: data.tg_message_id,
          chat_id: data.chat_id,
          sender_id: data.sender_id,
          sender_name: data.sender_name,
          text: data.text,
          keyword: data.keyword,
          is_outgoing: !!data.is_outgoing,
          reply_to_id: data.reply_to_id || null,
          media_type: data.media_type || null,
          date: data.date,
        }]
      })
      // smart-scroll guard: если юзер у низа — едем за новым сообщением.
      // Иначе оставляем позицию и копим счётчик «↓ N новых».
      if (isAtBottomRef.current || data.is_outgoing) {
        setTimeout(() => bottomRef.current?.scrollIntoView({ behavior: 'smooth' }), 50)
      } else {
        setUnreadIncoming((n) => n + 1)
      }
    }

    setThreads((prev) => {
      const idx = prev.findIndex((th) => th.chat_id === data.chat_id)
      const preview = {
        tg_message_id: data.tg_message_id,
        text: (data.text || '').slice(0, 160),
        date: data.date,
        is_outgoing: !!data.is_outgoing,
        sender_name: data.sender_name,
      }
      let next
      if (idx === -1) {
        next = [{
          chat_id: data.chat_id,
          title: data.chat_title || data.chat_username || `id${data.chat_id}`,
          username: data.chat_username,
          chat_type: data.chat_type || 'group',
          tags: [],
          muted: false,
          enabled: true,
          account_ids: data.account_id ? [data.account_id] : [],
          message_count: 1,
          unread_count: data.is_outgoing ? 0 : 1,
          last_activity: data.date,
          last_message: preview,
        }, ...prev]
        scheduleRefresh()
      } else {
        const t0 = prev[idx]
        const isActive = data.chat_id === curActive
        const unread = (isActive || data.is_outgoing) ? t0.unread_count : (t0.unread_count || 0) + 1
        next = prev.map((th, i) => i === idx
          ? { ...th, last_activity: data.date, last_message: preview, unread_count: unread, message_count: (th.message_count || 0) + 1 }
          : th,
        )
      }
      next.sort((a, b) => (b.last_activity || '').localeCompare(a.last_activity || ''))
      return next
    })
  }), [scheduleRefresh])

  // typing indicator cleanup: каждые 2 сек удаляем истекшие записи
  useEffect(() => {
    const t = setInterval(() => {
      const now = Date.now()
      setTyping((prev) => {
        let changed = false
        const next = {}
        for (const [k, v] of Object.entries(prev)) {
          if (v && v.expires_at > now) next[k] = v
          else changed = true
        }
        return changed ? next : prev
      })
    }, 2000)
    return () => clearInterval(t)
  }, [])

  const uploadMedia = async (file) => {
    if (!activeId || !file) return
    setAttachBusy(true)
    const tempId = `local-media-${Date.now()}`
    const isImage = (file.type || '').startsWith('image/')
    const optimistic = {
      tg_message_id: tempId,
      chat_id: activeId,
      sender_id: null,
      sender_name: null,
      text: text.trim(),
      keyword: null,
      is_outgoing: true,
      reply_to_id: null,
      media_type: isImage ? 'photo' : 'document',
      date: new Date().toISOString(),
      _optimistic: true,
    }
    setMsgs((prev) => [...prev, optimistic])
    setTimeout(() => bottomRef.current?.scrollIntoView({ behavior: 'smooth' }), 30)
    try {
      const fd = new FormData()
      fd.append('file', file)
      if (text.trim()) fd.append('caption', text.trim())
      if (sendAs) fd.append('account_id', String(sendAs))
      const r = await api.inboxSendMedia(activeId, fd)
      setMsgs((prev) => prev.map((m) => m.tg_message_id === tempId
        ? { ...m, tg_message_id: r.tg_message_id, media_type: r.media_type || m.media_type, _optimistic: false }
        : m))
      setText('')
    } catch (e) {
      setMsgs((prev) => prev.filter((m) => m.tg_message_id !== tempId))
      toast.error(e.message)
    } finally {
      setAttachBusy(false)
    }
  }

  // ---- pending files: drag-drop / paste / file-picker → preview → send ----
  const addPendingFiles = (files) => {
    if (!files || !files.length) return
    const items = Array.from(files).map((file) => {
      const isImage = (file.type || '').startsWith('image/')
      const previewUrl = isImage ? URL.createObjectURL(file) : null
      return { file, previewUrl, isImage, key: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}` }
    })
    setPendingFiles((prev) => [...prev, ...items])
  }
  const removePendingFile = (key) => {
    setPendingFiles((prev) => {
      const out = []
      for (const it of prev) {
        if (it.key === key) { try { it.previewUrl && URL.revokeObjectURL(it.previewUrl) } catch {} ; continue }
        out.push(it)
      }
      return out
    })
  }
  const clearPendingFiles = () => {
    setPendingFiles((prev) => {
      for (const it of prev) { try { it.previewUrl && URL.revokeObjectURL(it.previewUrl) } catch {} }
      return []
    })
  }
  // при смене активного треда — сбрасываем pending
  useEffect(() => () => clearPendingFiles(), [activeId])  // eslint-disable-line react-hooks/exhaustive-deps

  const sendPending = async () => {
    if (!activeId || pendingFiles.length === 0) return
    setAttachBusy(true)
    const caption = text.trim()
    const optimisticItems = pendingFiles.map((pf) => ({
      tg_message_id: `local-media-${pf.key}`,
      chat_id: activeId,
      sender_id: null, sender_name: null,
      text: caption,  // caption отображаем у первого; для альбома backend сам решит
      keyword: null, is_outgoing: true, reply_to_id: null,
      media_type: pf.isImage ? 'photo' : 'document',
      date: new Date().toISOString(),
      _optimistic: true, _localPreviewUrl: pf.previewUrl,
    }))
    setMsgs((prev) => [...prev, ...optimisticItems])
    setTimeout(() => bottomRef.current?.scrollIntoView({ behavior: 'smooth' }), 30)
    try {
      const fd = new FormData()
      if (pendingFiles.length === 1) {
        fd.append('file', pendingFiles[0].file)
        if (caption) fd.append('caption', caption)
        if (sendAs) fd.append('account_id', String(sendAs))
        const r = await api.inboxSendMedia(activeId, fd)
        setMsgs((prev) => prev.map((m) => m.tg_message_id === optimisticItems[0].tg_message_id
          ? { ...m, tg_message_id: r.tg_message_id, media_type: r.media_type || m.media_type, _optimistic: false, _localPreviewUrl: undefined }
          : m))
      } else {
        for (const pf of pendingFiles) fd.append('files', pf.file)
        if (caption) fd.append('caption', caption)
        if (sendAs) fd.append('account_id', String(sendAs))
        const r = await api.inboxSendAlbum(activeId, fd)
        const items = r.items || []
        setMsgs((prev) => {
          const next = prev.slice()
          for (let i = 0; i < optimisticItems.length; i++) {
            const o = optimisticItems[i]
            const real = items[i]
            if (!real) continue
            const idx = next.findIndex((x) => x.tg_message_id === o.tg_message_id)
            if (idx !== -1) next[idx] = { ...next[idx], tg_message_id: real.tg_message_id, media_type: real.media_type || next[idx].media_type, _optimistic: false, _localPreviewUrl: undefined }
          }
          return next
        })
      }
      setText('')
      clearPendingFiles()
    } catch (e) {
      const tempIds = new Set(optimisticItems.map((x) => x.tg_message_id))
      setMsgs((prev) => prev.filter((m) => !tempIds.has(m.tg_message_id)))
      toast.error(e.message)
    } finally {
      setAttachBusy(false)
    }
  }

  // ---- drag-and-drop ----
  const onDragOver = (e) => { e.preventDefault(); if (!dragOver) setDragOver(true) }
  const onDragLeave = (e) => { e.preventDefault(); setDragOver(false) }
  const onDrop = (e) => {
    e.preventDefault()
    setDragOver(false)
    const files = e.dataTransfer?.files
    if (files && files.length) addPendingFiles(files)
  }

  // ---- paste image from clipboard ----
  const onPaste = (e) => {
    const items = e.clipboardData?.items || []
    const files = []
    for (const it of items) {
      if (it.kind === 'file') {
        const f = it.getAsFile()
        if (f) files.push(f)
      }
    }
    if (files.length) {
      e.preventDefault()
      addPendingFiles(files)
    }
  }

  const send = async () => {
    if (!activeId || !text.trim()) return
    const trimmed = text.trim()
    setSending(true)
    // optimistic add — мгновенный показ; реальный tg_message_id придёт по WS и заменит дубль
    const tempId = `local-${Date.now()}`
    const optimistic = {
      tg_message_id: tempId,
      chat_id: activeId,
      sender_id: null,
      sender_name: null,
      text: trimmed,
      keyword: null,
      is_outgoing: true,
      reply_to_id: null,
      media_type: null,
      date: new Date().toISOString(),
      _optimistic: true,
    }
    setMsgs((prev) => [...prev, optimistic])
    setText('')
    setTimeout(() => bottomRef.current?.scrollIntoView({ behavior: 'smooth' }), 30)
    try {
      const r = await api.inboxSend(activeId, { text: trimmed, account_id: sendAs || undefined })
      // заменим optimistic настоящим tg_message_id
      setMsgs((prev) => prev.map((m) => m.tg_message_id === tempId
        ? { ...m, tg_message_id: r.tg_message_id, date: r.date || m.date, _optimistic: false }
        : m))
    } catch (e) {
      setMsgs((prev) => prev.filter((m) => m.tg_message_id !== tempId))
      setText(trimmed)
      toast.error(e.message)
    }
    finally { setSending(false) }
  }

  const activeThread = useMemo(() => threads.find((th) => th.chat_id === activeId), [threads, activeId])
  const activeAccountIds = activeThread?.account_ids || []

  const openThread = (th) => {
    setActiveId(th.chat_id)
    setThreads((prev) => prev.map((x) => x.chat_id === th.chat_id ? { ...x, unread_count: 0 } : x))
    const next = new URLSearchParams(params)
    next.set('chat_id', String(th.chat_id))
    setParams(next, { replace: true })
  }

  return (
    <div className="grid grid-cols-[340px_1fr] gap-4 h-[calc(100vh-3rem)]">
      <aside className="rounded-lg border border-zinc-800 bg-zinc-900/40 flex flex-col overflow-hidden">
        <div className="p-3 border-b border-zinc-800 space-y-2">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold">{t('inbox.threads')}</h2>
            <span className="text-xs text-zinc-500">{threads.length}</span>
            <span title={live ? t('inbox.live') : t('inbox.offline')}
                  className={`w-2 h-2 rounded-full ${live ? 'bg-emerald-500' : 'bg-rose-500'}`} />
            <div className="flex-1" />
            <button onClick={async () => {
              try { const r = await api.accountsSyncAll(); loadThreads(); toast.success(t('inbox.syncAllDone', { count: (r.accounts || []).length })) }
              catch (e) { toast.error(e.message) }
            }} className="text-[10px] px-2 py-1 rounded bg-zinc-800 hover:bg-zinc-700">{t('inbox.syncAll')}</button>
          </div>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('common.search')}
                 className="w-full px-2 py-1.5 bg-zinc-950 border border-zinc-800 rounded text-sm" />
          <div className="flex gap-1">
            <select value={accFilter} onChange={(e) => setAccFilter(e.target.value)}
                    className="flex-1 px-2 py-1 bg-zinc-950 border border-zinc-800 rounded text-xs">
              <option value="">{t('inbox.allAccounts')}</option>
              {accounts.map((a) => <option key={a.id} value={a.id}>#{a.id} {a.phone || a.username || ''}</option>)}
            </select>
            <label className="flex items-center gap-1 px-2 py-1 bg-zinc-950 border border-zinc-800 rounded text-xs cursor-pointer">
              <input type="checkbox" checked={unreadOnly} onChange={(e) => setUnreadOnly(e.target.checked)} />
              {t('inbox.unreadOnly')}
            </label>
          </div>
        </div>
        <div className="flex-1 overflow-auto">
          {threads.map((th) => {
            const active = th.chat_id === activeId
            return (
              <button key={th.chat_id} onClick={() => openThread(th)}
                      className={`w-full text-left px-3 py-2 border-b border-zinc-800/60 hover:bg-zinc-800/40 ${active ? 'bg-zinc-800/60' : ''}`}>
                <div className="flex items-center gap-2">
                  <Avatar peerId={th.chat_id} name={th.title} accountId={th.account_ids?.[0]} size={32} />
                  <ChatTypeBadge type={th.chat_type} withLabel={false} size="xs" />
                  <div className="font-medium text-sm text-zinc-100 truncate flex-1">{th.title || '—'}</div>
                  {th.unread_count > 0 && <span className="text-xs px-1.5 py-0.5 rounded bg-rose-700 text-rose-100">{th.unread_count}</span>}
                </div>
                <div className="text-xs text-zinc-500 truncate pl-10">
                  {typing[th.chat_id]
                    ? <span className="text-emerald-400">{t('inbox.typing', 'typing…')}</span>
                    : th.last_message
                      ? <>{th.last_message.is_outgoing ? '↗ ' : ''}{th.last_message.sender_name ? `${th.last_message.sender_name}: ` : ''}{th.last_message.media_type ? `[${th.last_message.media_type}] ` : ''}{th.last_message.text}</>
                      : <span className="text-zinc-600">{t('inbox.noMessages')}</span>}
                </div>
                <div className="flex gap-1 mt-1 items-center text-[10px] text-zinc-500 pl-10">
                  {th.username && <span>@{th.username}</span>}
                  {th.account_ids?.length > 0 && <span className="text-emerald-500">acc {th.account_ids.map((id) => `#${id}`).join(' ')}</span>}
                  {th.tags?.map((tg) => <span key={tg} className="px-1 rounded bg-zinc-800 text-zinc-400">{tg}</span>)}
                </div>
              </button>
            )
          })}
          {threads.length === 0 && <div className="p-6 text-center text-zinc-500 text-sm">{t('inbox.empty')}</div>}
        </div>
      </aside>

      <section className="rounded-lg border border-zinc-800 bg-zinc-900/40 flex flex-col overflow-hidden relative"
               onDragOver={activeId ? onDragOver : undefined}
               onDragLeave={activeId ? onDragLeave : undefined}
               onDrop={activeId ? onDrop : undefined}>
        {dragOver && activeId && (
          <div className="absolute inset-0 z-30 bg-emerald-900/30 border-2 border-dashed border-emerald-500 rounded-lg flex items-center justify-center pointer-events-none">
            <div className="text-emerald-300 text-base font-semibold">{t('inbox.dropHere', 'Drop files to send')}</div>
          </div>
        )}
        {!activeId && (
          <div className="flex-1 flex items-center justify-center text-zinc-500 text-sm">{t('inbox.pickThread')}</div>
        )}
        {activeId && (
          <>
            <div className="p-3 border-b border-zinc-800 flex items-center gap-3 flex-wrap">
              <Avatar peerId={activeId} name={thread?.title} accountId={activeAccountIds?.[0]} size={40} />
              <div>
                <div className="font-semibold text-zinc-100">{thread?.title || '—'}</div>
                <div className="text-xs text-zinc-500">
                  {typing[activeId]
                    ? <span className="text-emerald-400">{t('inbox.typing', 'typing…')}</span>
                    : <>{thread?.username ? '@' + thread.username : `id ${activeId}`} · {t(`inbox.source.${source}`)}</>}
                </div>
              </div>
              <div className="flex-1" />
              <button onClick={() => loadHistory(activeId, true)}
                      className="px-2 py-1 text-xs rounded bg-zinc-800 hover:bg-zinc-700">{t('inbox.pullHistory')}</button>
            </div>

            <div ref={scrollRef} onScroll={onScroll} className="flex-1 overflow-auto p-4 space-y-2 relative">
              {msgs.map((m, i) => (
                <div key={`${m.tg_message_id}-${i}`} className={`flex items-end gap-2 ${m.is_outgoing ? 'justify-end' : 'justify-start'}`}>
                  {!m.is_outgoing && (
                    <Avatar peerId={m.sender_id || m.chat_id} name={m.sender_name} accountId={activeAccountIds?.[0]} size={28}
                            onClick={m.sender_id ? () => setProfileOpen({ user_id: m.sender_id, name: m.sender_name }) : undefined} />
                  )}
                  <div className={`max-w-[70%] rounded-lg px-3 py-2 text-sm ${m.is_outgoing ? 'bg-sky-900/50 text-sky-50' : 'bg-zinc-800 text-zinc-100'} ${m._optimistic ? 'opacity-60' : ''}`}>
                    {!m.is_outgoing && m.sender_name && (
                      <button onClick={() => m.sender_id && setProfileOpen({ user_id: m.sender_id, name: m.sender_name })}
                              className="text-xs text-zinc-400 mb-0.5 hover:text-sky-300 hover:underline">{m.sender_name}</button>
                    )}
                    {m.keyword && (
                      <div className="text-[10px] text-emerald-400 mb-0.5">🎯 {m.keyword}</div>
                    )}
                    {m.media_type && typeof m.tg_message_id === 'number' && (
                      <MediaPreview chatId={activeId} tgMessageId={m.tg_message_id}
                                    mediaType={m.media_type} accountId={activeAccountIds?.[0]} isOutgoing={m.is_outgoing} />
                    )}
                    {m.media_type && typeof m.tg_message_id !== 'number' && m._localPreviewUrl && (
                      <a href={m._localPreviewUrl} target="_blank" rel="noreferrer" className="block mb-1">
                        <img src={m._localPreviewUrl} alt="upload" className="rounded-md max-h-60 max-w-full object-cover bg-zinc-900" />
                      </a>
                    )}
                    {m.text && <div className="whitespace-pre-wrap break-words">{m.text}</div>}
                    <div className="text-[10px] text-zinc-500 mt-1 text-right flex items-center gap-1 justify-end">
                      {m._optimistic ? <span>⏳</span> : null}
                      <span>{m.date ? new Date(m.date).toLocaleString() : ''}</span>
                      {m.is_outgoing && !m._optimistic && typeof m.tg_message_id === 'number' && (
                        readState[activeId] && m.tg_message_id <= readState[activeId]
                          ? <CheckCheck size={12} className="text-sky-300" />
                          : <Check size={12} className="text-zinc-500" />
                      )}
                    </div>
                  </div>
                </div>
              ))}
              {msgs.length === 0 && (
                <div className="text-center text-zinc-500 text-sm py-10">{t('inbox.noMessages')}</div>
              )}
              <div ref={bottomRef} />
            </div>

            {unreadIncoming > 0 && (
              <button
                onClick={jumpToLatest}
                className="absolute right-6 bottom-28 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-emerald-600 hover:bg-emerald-500 text-white text-xs shadow-lg shadow-emerald-900/50 animate-in fade-in slide-in-from-bottom-2"
              >
                <ArrowDown size={14} /> {t('inbox.newMessages', { count: unreadIncoming })}
              </button>
            )}

            <div className="border-t border-zinc-800 p-3 space-y-2">
              <div className="flex items-center gap-2 text-xs">
                <span className="text-zinc-500">{t('inbox.sendAs')}</span>
                <select value={sendAs || ''} onChange={(e) => setSendAs(+e.target.value || null)}
                        className="px-2 py-1 bg-zinc-950 border border-zinc-800 rounded">
                  {activeAccountIds.length === 0 && <option value="">{t('inbox.noAccountInChat')}</option>}
                  {activeAccountIds.map((id) => {
                    const a = accounts.find((x) => x.id === id)
                    return <option key={id} value={id}>#{id} {a?.phone || a?.username || ''} · {t(`common.statuses.${a?.status}`, { defaultValue: a?.status || '?' })}</option>
                  })}
                </select>
                {activeAccountIds.length === 0 && <span className="text-rose-400">{t('inbox.noAccountInChat')}</span>}
              </div>
              <div className="flex gap-2 items-end">
                <input ref={fileInputRef} type="file" hidden multiple
                       accept="image/*,video/*,audio/*,application/pdf,.doc,.docx,.xls,.xlsx,.zip"
                       onChange={(e) => { const fs = e.target.files; if (fs && fs.length) addPendingFiles(fs); e.target.value = '' }} />
                <button onClick={() => fileInputRef.current?.click()}
                        disabled={attachBusy || activeAccountIds.length === 0}
                        title={t('inbox.attach', 'Attach file')}
                        className="px-3 py-2 rounded bg-zinc-800 hover:bg-zinc-700 disabled:opacity-40 text-zinc-300">
                  <Paperclip size={16} />
                </button>
                <textarea
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  onPaste={onPaste}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
                      e.preventDefault()
                      if (pendingFiles.length > 0) sendPending()
                      else send()
                    }
                  }}
                  placeholder={t('inbox.writeMessage')}
                  rows={2}
                  className="flex-1 bg-zinc-950 border border-zinc-800 rounded px-3 py-2 text-sm resize-none"
                />
                {pendingFiles.length > 0 ? (
                  <button onClick={sendPending} disabled={attachBusy || activeAccountIds.length === 0}
                          className="px-4 rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-40 text-sm">
                    {attachBusy ? '…' : t('inbox.sendN', { count: pendingFiles.length })}
                  </button>
                ) : (
                  <button onClick={send} disabled={sending || !text.trim() || activeAccountIds.length === 0}
                          className="px-4 rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-40 text-sm">
                    {sending ? '…' : t('inbox.send')}
                  </button>
                )}
              </div>
              {pendingFiles.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {pendingFiles.map((pf) => (
                    <div key={pf.key} className="relative group rounded border border-zinc-800 bg-zinc-950 p-1">
                      {pf.isImage && pf.previewUrl ? (
                        <img src={pf.previewUrl} alt={pf.file.name}
                             className="h-16 w-16 object-cover rounded" />
                      ) : (
                        <div className="h-16 w-32 px-2 flex flex-col justify-center text-2xs text-zinc-300 truncate">
                          <div className="truncate">{pf.file.name}</div>
                          <div className="text-zinc-500">{(pf.file.size / 1024).toFixed(1)} KB</div>
                        </div>
                      )}
                      <button onClick={() => removePendingFile(pf.key)}
                              className="absolute -top-2 -right-2 w-5 h-5 rounded-full bg-rose-600 hover:bg-rose-500 text-white text-xs flex items-center justify-center">
                        <X size={12} />
                      </button>
                    </div>
                  ))}
                  <button onClick={clearPendingFiles}
                          className="text-2xs px-2 self-center text-zinc-500 hover:text-rose-400">
                    {t('inbox.clearAttachments', 'Clear all')}
                  </button>
                </div>
              )}
              <div className="text-[10px] text-zinc-600">{t('inbox.shortcutHint')}</div>
            </div>
          </>
        )}
      </section>
      {profileOpen && (
        <ProfileModal
          userId={profileOpen.user_id}
          name={profileOpen.name}
          accountId={activeAccountIds?.[0]}
          onClose={() => setProfileOpen(null)}
        />
      )}
    </div>
  )
}
