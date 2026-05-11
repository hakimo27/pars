import asyncio
import json
import logging
from typing import Any

from fastapi import WebSocket

from redis_bus import bus

logger = logging.getLogger(__name__)


class ConnectionManager:
    """WS connection manager + Redis pub/sub bridge.

    broadcast() публикует через Redis (если доступен) — все процессы FastAPI
    получают событие и доставляют своим WS-клиентам. Это позволяет
    масштабироваться горизонтально без липких соединений.
    """

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._clients.add(ws)
        logger.info("ws connected (total=%d)", len(self._clients))

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.discard(ws)
        logger.info("ws disconnected (total=%d)", len(self._clients))

    async def broadcast(self, event: str, payload: Any) -> None:
        msg = {"event": event, "data": payload}
        if bus.available:
            # Redis subscriber доставит локальным клиентам этого процесса
            await bus.publish(msg)
        else:
            await self._deliver_local(msg)

    async def on_redis_event(self, msg: dict) -> None:
        await self._deliver_local(msg)

    async def _deliver_local(self, msg: dict) -> None:
        if not self._clients:
            return
        text = json.dumps(msg, default=str, ensure_ascii=False)
        dead: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._clients.discard(ws)


manager = ConnectionManager()
