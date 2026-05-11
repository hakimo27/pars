import { useEffect, useState } from 'react'
import { Image as ImgIcon, Loader2, FileText, Mic, Video, Sticker } from 'lucide-react'
import { api } from '../api.js'

const ICON = {
  photo: ImgIcon,
  video: Video,
  voice: Mic,
  audio: Mic,
  sticker: Sticker,
  document: FileText,
  gif: Video,
}

const LABEL = {
  photo: 'Photo',
  video: 'Video',
  voice: 'Voice',
  audio: 'Audio',
  sticker: 'Sticker',
  document: 'File',
  gif: 'GIF',
}

const _cache = new Map()  // `${chat}:${msg}` -> blob URL | 'err'
const _inflight = new Map()

function loadMedia(chatId, msgId, accountId) {
  const key = `${chatId}:${msgId}`
  if (_cache.has(key)) return Promise.resolve(_cache.get(key))
  if (_inflight.has(key)) return _inflight.get(key)
  const path = `/inbox/messages/${chatId}/${msgId}/media` + (accountId ? `?account_id=${accountId}` : '')
  const p = api.inboxFetchBlobUrl(path)
    .then((url) => { _cache.set(key, url); _inflight.delete(key); return url })
    .catch(() => { _cache.set(key, 'err'); _inflight.delete(key); return 'err' })
  _inflight.set(key, p)
  return p
}

/** Inline media preview in chat message. Inline-loads photos and stickers; others — just a chip. */
export default function MediaPreview({ chatId, tgMessageId, mediaType, accountId, isOutgoing }) {
  const [src, setSrc] = useState(null)
  const [err, setErr] = useState(false)
  const [loading, setLoading] = useState(false)

  const inline = mediaType === 'photo' || mediaType === 'sticker'

  useEffect(() => {
    if (!inline || !chatId || !tgMessageId) return
    let live = true
    setLoading(true); setErr(false)
    loadMedia(chatId, tgMessageId, accountId).then((url) => {
      if (!live) return
      if (url === 'err') setErr(true)
      else setSrc(url)
      setLoading(false)
    })
    return () => { live = false }
  }, [chatId, tgMessageId, accountId, inline])

  if (!mediaType) return null

  if (inline) {
    if (loading) {
      return (
        <div className={`mb-1 flex items-center gap-2 text-xs ${isOutgoing ? 'text-sky-300' : 'text-zinc-400'}`}>
          <Loader2 size={14} className="animate-spin" /> {LABEL[mediaType] || mediaType}
        </div>
      )
    }
    if (err || !src) {
      return <Chip mediaType={mediaType} isOutgoing={isOutgoing} note="failed" />
    }
    return (
      <a href={src} target="_blank" rel="noreferrer" className="block mb-1">
        <img src={src} alt={mediaType}
             className={`rounded-md max-h-60 max-w-full object-cover ${mediaType === 'sticker' ? 'bg-transparent' : 'bg-zinc-900'}`} />
      </a>
    )
  }

  return <Chip mediaType={mediaType} isOutgoing={isOutgoing} />
}

function Chip({ mediaType, isOutgoing, note }) {
  const Icon = ICON[mediaType] || FileText
  return (
    <div className={`mb-1 inline-flex items-center gap-1.5 text-xs px-2 py-1 rounded ${isOutgoing ? 'bg-sky-800/40 text-sky-200' : 'bg-zinc-700/50 text-zinc-200'}`}>
      <Icon size={14} /> {LABEL[mediaType] || mediaType}{note ? ` · ${note}` : ''}
    </div>
  )
}
