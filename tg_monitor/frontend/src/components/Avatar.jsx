import { useEffect, useState } from 'react'
import { api } from '../api.js'

const _cache = new Map()  // peer_id -> blob URL | 'none'
const _inflight = new Map()  // peer_id -> Promise<string|'none'>

function loadAvatar(peerId, accountId) {
  const key = String(peerId)
  if (_cache.has(key)) return Promise.resolve(_cache.get(key))
  if (_inflight.has(key)) return _inflight.get(key)
  const path = `/inbox/avatars/${peerId}` + (accountId ? `?account_id=${accountId}` : '')
  const p = api.inboxFetchBlobUrl(path)
    .then((url) => { _cache.set(key, url); _inflight.delete(key); return url })
    .catch(() => { _cache.set(key, 'none'); _inflight.delete(key); return 'none' })
  _inflight.set(key, p)
  return p
}

const COLORS = [
  'bg-rose-700', 'bg-pink-700', 'bg-fuchsia-700', 'bg-purple-700', 'bg-violet-700',
  'bg-indigo-700', 'bg-blue-700', 'bg-sky-700', 'bg-cyan-700', 'bg-teal-700',
  'bg-emerald-700', 'bg-green-700', 'bg-lime-700', 'bg-amber-700', 'bg-orange-700',
]

function colorFor(seed) {
  let s = String(seed || '?')
  let h = 0
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0
  return COLORS[Math.abs(h) % COLORS.length]
}

function initials(name) {
  if (!name) return '?'
  const parts = String(name).trim().split(/\s+/)
  const a = parts[0]?.[0] || ''
  const b = parts.length > 1 ? parts[parts.length - 1][0] : ''
  return (a + b).toUpperCase() || '?'
}

export default function Avatar({ peerId, name, accountId, size = 32, className = '', onClick }) {
  const [src, setSrc] = useState(null)

  useEffect(() => {
    let live = true
    setSrc(null)
    if (!peerId) return
    loadAvatar(peerId, accountId).then((url) => {
      if (!live) return
      setSrc(url === 'none' ? null : url)
    })
    return () => { live = false }
  }, [peerId, accountId])

  const px = `${size}px`
  const fontSize = Math.max(10, Math.floor(size * 0.4))
  const cls = `inline-flex items-center justify-center rounded-full overflow-hidden flex-shrink-0 select-none ${className}`
  const style = { width: px, height: px, fontSize: `${fontSize}px` }
  const handler = onClick ? { onClick, role: 'button', tabIndex: 0 } : {}

  if (src) {
    return (
      <span className={cls + (onClick ? ' cursor-pointer' : '')} style={style} {...handler}>
        <img src={src} alt={name || ''} className="w-full h-full object-cover" />
      </span>
    )
  }
  return (
    <span className={`${cls} text-white font-semibold ${colorFor(peerId || name)} ${onClick ? 'cursor-pointer' : ''}`}
          style={style} title={name || ''} {...handler}>
      {initials(name)}
    </span>
  )
}
