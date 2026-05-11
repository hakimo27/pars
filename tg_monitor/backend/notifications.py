"""Telegram-бот уведомлений: rich-сообщения о лидах + long polling для /start.

Дизайн:
  * Подписчики хранятся в Setting под ключом 'notify.subscribers' (JSON list).
  * Любой человек, отправивший /start боту, добавляется в список и получает
    каждое новое сообщение с keyword.
  * Сообщение содержит всё: кто написал, откуда, текст, keyword, score,
    время, аккаунт-краулер. Плюс inline-кнопки «Открыть сообщение / чат / автора».
  * Long polling запускается из lifespan и работает рядом с FastAPI.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
from datetime import datetime
from typing import Any

import httpx

from config import settings
from database import AsyncSessionLocal
from models import Setting

logger = logging.getLogger(__name__)

_API_BASE = "https://api.telegram.org"
_SUBS_KEY = "notify.subscribers"

_state: dict[str, Any] = {"task": None, "stop": False, "offset": 0}


# ---- Подписчики ----

async def _load_subs() -> list[dict]:
    async with AsyncSessionLocal() as s:
        row = await s.get(Setting, _SUBS_KEY)
        if not row or not row.value:
            return []
        try:
            return json.loads(row.value)
        except Exception:
            return []


async def _save_subs(subs: list[dict]) -> None:
    async with AsyncSessionLocal() as s:
        row = await s.get(Setting, _SUBS_KEY)
        payload = json.dumps(subs, ensure_ascii=False)
        if row:
            row.value = payload
        else:
            s.add(Setting(key=_SUBS_KEY, value=payload))
        await s.commit()


async def _add_sub(chat_id: int, *, title: str | None, username: str | None, type_: str = "private") -> bool:
    subs = await _load_subs()
    if any(int(x.get("chat_id", 0)) == int(chat_id) for x in subs):
        return False
    subs.append({
        "chat_id": int(chat_id),
        "title": title,
        "username": username,
        "type": type_,
        "added_at": datetime.utcnow().isoformat(),
    })
    await _save_subs(subs)
    return True


async def _remove_sub(chat_id: int) -> bool:
    subs = await _load_subs()
    new = [x for x in subs if int(x.get("chat_id", 0)) != int(chat_id)]
    if len(new) == len(subs):
        return False
    await _save_subs(new)
    return True


# ---- Форматирование ----

def _esc(v: Any) -> str:
    return html.escape(str(v)) if v is not None else ""


def _build_lead_message(message: dict) -> tuple[str, list[list[dict]]]:
    chat_title = message.get("chat_title") or "—"
    chat_username = message.get("chat_username")
    chat_id = message.get("chat_id")
    chat_type = message.get("chat_type") or "—"
    sender_name = message.get("sender_name") or "—"
    sender_id = message.get("sender_id")
    sender_username = message.get("sender_username")
    text = (message.get("text") or "").strip()
    keyword = message.get("keyword") or "—"
    link = message.get("link")
    score = message.get("score")
    when = message.get("date")
    account_id = message.get("account_id")

    when_str = "—"
    if when:
        try:
            dt = datetime.fromisoformat(when.replace("Z", "")) if isinstance(when, str) else when
            when_str = dt.strftime("%Y-%m-%d %H:%M UTC")
        except Exception:
            when_str = str(when)

    if len(text) > 800:
        text = text[:800] + "…"

    chat_link = f"https://t.me/{chat_username}" if chat_username else None
    sender_link = (
        f"https://t.me/{sender_username}" if sender_username
        else (f"tg://user?id={sender_id}" if sender_id else None)
    )

    parts = [
        f"🎯 <b>Новый лид</b>  ·  <code>{_esc(keyword)}</code>"
        + (f"  ·  score <b>{score}</b>" if score is not None else ""),
        "",
        f"💬 <b>{_esc(chat_title)}</b>"
        + (f"  ·  <a href=\"{chat_link}\">@{_esc(chat_username)}</a>" if chat_username else "")
        + f"\n<i>тип: {_esc(chat_type)}</i>"
        + (f"\n<i>chat_id: <code>{_esc(chat_id)}</code></i>" if chat_id else ""),
        "",
        f"👤 <b>{_esc(sender_name)}</b>"
        + (f"  ·  <a href=\"{sender_link}\">@{_esc(sender_username)}</a>" if sender_username else "")
        + (f"\n<i>user_id: <code>{_esc(sender_id)}</code></i>" if sender_id else ""),
        "",
        f"📝 {_esc(text) if text else '<i>(пусто)</i>'}",
        "",
        f"🕐 {when_str}" + (f"  ·  📡 acc <code>#{account_id}</code>" if account_id else ""),
    ]
    body = "\n".join(parts)

    keyboard: list[list[dict]] = []
    row1: list[dict] = []
    if link:
        row1.append({"text": "📨 Открыть сообщение", "url": link})
    if chat_link:
        row1.append({"text": "💬 Открыть чат", "url": chat_link})
    if row1:
        keyboard.append(row1)
    if sender_link:
        keyboard.append([{"text": "👤 Открыть автора", "url": sender_link}])
    return body, keyboard


# ---- Bot API ----

async def _api(method: str, **params) -> dict | None:
    if not settings.notify_bot_token:
        return None
    url = f"{_API_BASE}/bot{settings.notify_bot_token}/{method}"
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(url, json=params)
            data = r.json()
            if not data.get("ok"):
                logger.warning("notify api %s failed: %s", method, data.get("description"))
                return data
            return data
    except Exception as e:
        logger.warning("notify api %s exception: %s", method, e)
        return None


async def _send_message(chat_id: int, text: str, keyboard: list[list[dict]] | None = None) -> dict | None:
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if keyboard:
        payload["reply_markup"] = {"inline_keyboard": keyboard}
    return await _api("sendMessage", **payload)


# ---- Public entry points ----

async def notify_lead(message: dict) -> None:
    """Вызывается из telegram_service когда сработал ключевик."""
    if not settings.notify_bot_token:
        return
    text, kb = _build_lead_message(message)

    subs = await _load_subs()
    targets: list[int] = [int(s["chat_id"]) for s in subs if s.get("chat_id")]

    if settings.notify_chat_id:
        try:
            extra = int(settings.notify_chat_id)
            if extra not in targets:
                targets.append(extra)
        except Exception:
            pass

    if settings.webhook_url:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(settings.webhook_url, json=message)
        except Exception as e:
            logger.warning("webhook failed: %s", e)

    if not targets:
        return

    sem = asyncio.Semaphore(20)

    async def _send(cid: int):
        async with sem:
            r = await _send_message(cid, text, kb)
            # Если пользователь заблокировал бота — удаляем из подписок
            if r and not r.get("ok") and isinstance(r.get("error_code"), int):
                if r["error_code"] in (403, 400):
                    desc = (r.get("description") or "").lower()
                    if "blocked" in desc or "chat not found" in desc or "deactivated" in desc:
                        await _remove_sub(cid)

    await asyncio.gather(*[_send(c) for c in targets], return_exceptions=True)


# ---- Long polling ----

_HELP_TEXT = (
    "<b>TG Monitor — бот лидов</b>\n\n"
    "Команды:\n"
    "  /start — подписаться на лиды\n"
    "  /stop — отписаться\n"
    "  /status — проверить подписку\n"
    "  /help — эта справка\n\n"
    "<i>После /start вы будете получать каждое сообщение, "
    "где сработал ключевик — со всей информацией: автор, чат, текст, время, ссылки.</i>"
)


async def _handle_update(update: dict) -> None:
    msg = update.get("message") or update.get("edited_message")
    if not msg:
        return
    chat = msg.get("chat") or {}
    chat_id = chat.get("id")
    if not chat_id:
        return
    text = (msg.get("text") or "").strip()
    cmd = text.split()[0].split("@")[0] if text else ""

    if cmd == "/start":
        added = await _add_sub(
            chat_id,
            title=chat.get("title") or chat.get("first_name"),
            username=chat.get("username"),
            type_=chat.get("type", "private"),
        )
        if added:
            await _send_message(chat_id,
                "✅ Подписка оформлена.\n\nТеперь вам будет приходить каждый лид со всей информацией.\n\n" + _HELP_TEXT)
        else:
            await _send_message(chat_id, "ℹ Вы уже подписаны.\n\n" + _HELP_TEXT)
    elif cmd in ("/stop", "/unsubscribe"):
        ok = await _remove_sub(chat_id)
        await _send_message(chat_id, "🔕 Отписка выполнена." if ok else "Вы и так не были подписаны.")
    elif cmd == "/status":
        subs = await _load_subs()
        active = any(int(x.get("chat_id", 0)) == int(chat_id) for x in subs)
        await _send_message(chat_id,
            ("✅ Вы подписаны." if active else "🔕 Вы не подписаны. Отправьте /start.")
            + f"\n\nВсего подписчиков: <b>{len(subs)}</b>")
    elif cmd in ("/help", "/?"):
        await _send_message(chat_id, _HELP_TEXT)
    elif text.startswith("/"):
        await _send_message(chat_id, "Неизвестная команда. /help — список.")


async def _polling_loop() -> None:
    if not settings.notify_bot_token:
        logger.info("notify bot: NOTIFY_BOT_TOKEN not set, polling disabled")
        return
    me = await _api("getMe")
    if not me or not me.get("ok"):
        logger.warning("notify bot: getMe failed, check NOTIFY_BOT_TOKEN")
        return
    bot_username = me["result"].get("username")
    logger.info("notify bot: started polling as @%s", bot_username)
    await _api("deleteWebhook", drop_pending_updates=False)

    while not _state["stop"]:
        try:
            r = await _api("getUpdates", offset=_state["offset"], timeout=25, allowed_updates=["message"])
            if not r or not r.get("ok"):
                await asyncio.sleep(3)
                continue
            for upd in r.get("result", []):
                _state["offset"] = upd["update_id"] + 1
                try:
                    await _handle_update(upd)
                except Exception as e:
                    logger.exception("handle_update failed: %s", e)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.warning("polling loop error: %s", e)
            await asyncio.sleep(3)
    logger.info("notify bot: polling stopped")


def start_polling() -> None:
    """Запускается из lifespan. Идемпотентно."""
    if _state.get("task") and not _state["task"].done():
        return
    _state["stop"] = False
    _state["task"] = asyncio.create_task(_polling_loop(), name="notify-bot-polling")


async def stop_polling() -> None:
    _state["stop"] = True
    t = _state.get("task")
    if t and not t.done():
        t.cancel()
        try:
            await t
        except (asyncio.CancelledError, Exception):
            pass


async def list_subscribers() -> list[dict]:
    return await _load_subs()


async def remove_subscriber(chat_id: int) -> bool:
    return await _remove_sub(chat_id)
