import { useEffect, useState } from 'react'
import { subscribe } from '../socket.js'

/**
 * Возвращает текущий статус WebSocket-подключения. Подписывается на
 * `__status`-события (socket.js немедленно отправляет текущее состояние
 * новому подписчику). Используется live-индикаторами в шапках страниц.
 */
export default function useSocketStatus() {
  const [connected, setConnected] = useState(false)
  useEffect(() => subscribe((m) => {
    if (m.event === '__status') setConnected(!!m.data?.connected)
  }), [])
  return connected
}
