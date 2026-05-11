import { auth } from './auth.js'

const listeners = new Set()
let ws = null
let reconnectTimer = null
let connected = false

function url() {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  const token = auth.getToken() || ''
  return `${proto}://${location.host}/api/ws?token=${encodeURIComponent(token)}`
}

function connect() {
  if (!auth.getToken()) return
  try { ws = new WebSocket(url()) } catch { scheduleReconnect(); return }
  ws.onopen = () => { connected = true; emit({ event: '__status', data: { connected: true } }) }
  ws.onclose = (e) => {
    connected = false
    emit({ event: '__status', data: { connected: false, code: e.code } })
    if (e.code !== 4401) scheduleReconnect()
  }
  ws.onerror = () => { try { ws.close() } catch {} }
  ws.onmessage = (e) => { try { emit(JSON.parse(e.data)) } catch {} }
}

function scheduleReconnect() {
  if (reconnectTimer) return
  reconnectTimer = setTimeout(() => { reconnectTimer = null; connect() }, 2000)
}

function emit(msg) { listeners.forEach((cb) => { try { cb(msg) } catch {} }) }

export function subscribe(cb) {
  listeners.add(cb)
  if (!ws) connect()
  // отдаём новому подписчику текущий статус сразу, иначе он пропустит
  // onopen/onclose, которые уже отыграли до его монтирования (HMR, late mount)
  try { cb({ event: '__status', data: { connected } }) } catch {}
  return () => listeners.delete(cb)
}

export function reconnectSocket() {
  try { ws?.close() } catch {}
  ws = null
  connect()
}

export const socketStatus = () => connected
