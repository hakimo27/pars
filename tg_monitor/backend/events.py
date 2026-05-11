"""Единый эмиттер WebSocket-событий.

Тонкая обёртка поверх `websocket_service.manager.broadcast`, через которую
проходят ВСЕ новые события (по плану — постепенно и старые тоже). Здесь же
центральная точка для будущих фильтров: tenant-isolation, rate-limit,
truncate, метрики.

TODO(tenant-isolation): добавить параметр `tenant_id` и фильтровать в
`websocket_service.ConnectionManager._deliver_local`. Пока модель Lead/ChatList
имеет `tenant_id`, но `ConnectionManager` его не знает.

Использование:
    from events import emit, emit_change

    await emit("lead_changed", {"ids": [1,2], "action": "claim"})
    await emit_change("account", ids=[5,6], action="patch")
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, Iterable

from websocket_service import manager as ws_manager

logger = logging.getLogger(__name__)


# Максимум, до которого режем строковые поля payload (text сообщений и пр.)
MAX_TEXT_LEN = 1024


def _truncate_strings(payload: Any, max_len: int = MAX_TEXT_LEN) -> Any:
    """Усечь длинные строки в payload — защита от того, чтобы один длинный
    пост залил все WS-сокеты. Глубина 2 — payload это dict, значения — скаляры
    или короткие списки скаляров. Глубже не лезем (это уже не WS-payload).
    """
    if isinstance(payload, dict):
        out = {}
        for k, v in payload.items():
            if isinstance(v, str) and len(v) > max_len:
                out[k] = v[:max_len] + "…"
            else:
                out[k] = v
        return out
    return payload


async def emit(event: str, payload: dict | None = None, *, tenant_id: int | None = None) -> None:
    """Опубликовать событие всем подписчикам.

    payload автоматически дополняется техническими полями `_id` (uuid4) и `_ts`
    (epoch ms) — фронт может дедуплицировать по `_id` и считать latency по `_ts`.

    `tenant_id` пока только пишется в payload (для будущей фильтрации) —
    `ConnectionManager` его не использует.
    """
    body = dict(payload or {})
    body.setdefault("_id", uuid.uuid4().hex[:12])
    body.setdefault("_ts", int(time.time() * 1000))
    if tenant_id is not None:
        body["_tenant_id"] = tenant_id
    body = _truncate_strings(body)
    try:
        await ws_manager.broadcast(event, body)
    except Exception:
        logger.exception("ws emit failed event=%s", event)


def emit_nowait(event: str, payload: dict | None = None, *, tenant_id: int | None = None) -> None:
    """Безопасный fire-and-forget вариант — для синхронных контекстов
    (FastAPI route handler возвращает значение, а нам надо не блокировать его
    отправкой). Запускает emit в текущем loop как task.
    """
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(emit(event, payload, tenant_id=tenant_id))
    except RuntimeError:
        # нет running loop — просто логируем, не критично
        logger.warning("emit_nowait: no running loop, dropping event=%s", event)


# =============================================================================
# Удобный шорткат для CRUD-доменов (account/group/keyword/proxy/list).
# Сводит копипасту во многих обработчиках к одному вызову.
# =============================================================================

async def emit_change(domain: str, *, ids: Iterable[int] | None = None,
                       action: str = "patch", **extra: Any) -> None:
    """domain → событие `<domain>_changed`. ids приводятся к list[int].

    Примеры:
        await emit_change("account", ids=[1,2], action="patch")
        await emit_change("proxy",   ids=[5],   action="delete")
        await emit_change("keyword", ids=None,  action="bulk_delete")  # без id (всё перезагрузить)
    """
    payload = {"action": action}
    if ids is not None:
        payload["ids"] = [int(i) for i in ids]
    payload.update(extra)
    await emit(f"{domain}_changed", payload)
