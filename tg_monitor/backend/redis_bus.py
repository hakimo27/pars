"""Redis-bus: pub/sub для WebSocket-broadcast + общее состояние.

Если Redis недоступен — падаем на in-memory pub/sub, чтобы система не вставала.
Это даёт:
  • броадкаст событий между несколькими процессами FastAPI/воркерами
  • персист join_status / account_status (переживает рестарт)
  • готовность к горизонтальному шардированию (account → worker)
"""
import asyncio
import json
import logging
from typing import Any, Awaitable, Callable

import redis.asyncio as redis

from config import settings

logger = logging.getLogger(__name__)

CHANNEL_EVENTS = "tg:events"   # все realtime-события на UI
KEY_JOIN_STATUS = "tg:join_status:{account_id}"
KEY_ACC_STATUS = "tg:acc_status:{account_id}"
KEY_RATE = "tg:rate:{scope}:{key}"  # rate-limit бакеты


class RedisBus:
    def __init__(self) -> None:
        self.client: redis.Redis | None = None
        self._available = False
        self._listener_task: asyncio.Task | None = None
        self._handlers: list[Callable[[dict], Awaitable[None]]] = []

    async def connect(self) -> None:
        try:
            self.client = redis.from_url(settings.redis_url, encoding="utf-8", decode_responses=True)
            await self.client.ping()
            self._available = True
            logger.info("✅ redis connected: %s", settings.redis_url)
        except Exception as e:
            self._available = False
            self.client = None
            logger.warning("⚠ redis unavailable, falling back to in-memory: %s", e)

    @property
    def available(self) -> bool:
        return self._available

    # ===== pub/sub =====
    async def publish(self, event: dict) -> None:
        if not self._available or not self.client:
            return
        try:
            await self.client.publish(CHANNEL_EVENTS, json.dumps(event, default=str, ensure_ascii=False))
        except Exception as e:
            logger.warning("redis publish failed: %s", e)

    async def start_subscriber(self, on_event: Callable[[dict], Awaitable[None]]) -> None:
        self._handlers.append(on_event)
        if self._listener_task and not self._listener_task.done():
            return
        if not self._available or not self.client:
            return
        self._listener_task = asyncio.create_task(self._subscriber_loop(), name="redis-sub")

    async def _subscriber_loop(self) -> None:
        assert self.client
        pubsub = self.client.pubsub()
        await pubsub.subscribe(CHANNEL_EVENTS)
        try:
            async for msg in pubsub.listen():
                if msg.get("type") != "message":
                    continue
                try:
                    payload = json.loads(msg["data"])
                except Exception:
                    continue
                for h in list(self._handlers):
                    try:
                        await h(payload)
                    except Exception:
                        logger.exception("redis handler error")
        except asyncio.CancelledError:
            pass
        finally:
            try:
                await pubsub.unsubscribe(CHANNEL_EVENTS)
                await pubsub.close()
            except Exception:
                pass

    # ===== key-value (status persistence) =====
    async def set_json(self, key: str, value: Any, ttl: int | None = None) -> None:
        if not self._available or not self.client:
            return
        try:
            data = json.dumps(value, default=str, ensure_ascii=False)
            if ttl:
                await self.client.set(key, data, ex=ttl)
            else:
                await self.client.set(key, data)
        except Exception as e:
            logger.warning("redis set failed: %s", e)

    async def get_json(self, key: str) -> Any:
        if not self._available or not self.client:
            return None
        try:
            data = await self.client.get(key)
            return json.loads(data) if data else None
        except Exception:
            return None

    async def delete(self, key: str) -> None:
        if not self._available or not self.client:
            return
        try:
            await self.client.delete(key)
        except Exception:
            pass

    # ===== rate limit (sliding window via INCR + EX) =====
    async def rate_check(self, scope: str, key: str, limit: int, window_sec: int) -> tuple[bool, int]:
        """True если можно (не превышен лимит). Возвращает (allowed, current_count)."""
        if not self._available or not self.client:
            return True, 0
        rkey = KEY_RATE.format(scope=scope, key=key)
        try:
            count = await self.client.incr(rkey)
            if count == 1:
                await self.client.expire(rkey, window_sec)
            return count <= limit, count
        except Exception:
            return True, 0

    async def close(self) -> None:
        if self._listener_task:
            self._listener_task.cancel()
        if self.client:
            try:
                await self.client.aclose()
            except Exception:
                pass


bus = RedisBus()
