"""Per-account TelegramService. На каждый Account — свой клиент."""
import asyncio
import logging
import random
import re
from datetime import datetime

from sqlalchemy import delete as sa_delete, select
from telethon import TelegramClient, events
from telethon.errors import (
    AuthKeyUnregisteredError,
    ChannelPrivateError,
    ChannelsTooMuchError,
    FloodWaitError,
    InviteHashExpiredError,
    InviteHashInvalidError,
    UserAlreadyParticipantError,
    UserDeactivatedBanError,
    UsernameNotOccupiedError,
)
from telethon.network import ConnectionTcpAbridged

from proxy_util import parse_proxy_for_telethon
from telethon.tl.functions.account import SetPrivacyRequest, UpdateProfileRequest, UpdateUsernameRequest
from telethon.tl.types import (
    InputPrivacyKeyAddedByPhone,
    InputPrivacyKeyPhoneCall,
    InputPrivacyKeyPhoneNumber,
    InputPrivacyValueAllowContacts,
    InputPrivacyValueDisallowAll,
)
from telethon.tl.functions.photos import DeletePhotosRequest, UploadProfilePhotoRequest
from telethon.tl.functions.channels import JoinChannelRequest, LeaveChannelRequest
from telethon.tl.functions.messages import DeleteChatUserRequest, ImportChatInviteRequest
from telethon.tl.types import Channel, Chat, User

from config import settings
from database import AsyncSessionLocal
from keyword_engine import engine as keyword_engine
from models import Account, AccountGroup, Group, JoinLog, Lead, Message
from notifications import notify_lead
from redis_bus import KEY_ACC_STATUS, KEY_JOIN_STATUS, bus
from websocket_service import manager as ws_manager
from events import emit as ws_emit

logger = logging.getLogger(__name__)


_PHONE_RE = re.compile(r"(?:\+?\d[\s\-()]?){7,}")


def _score_lead(text: str, keyword: str) -> int:
    """Грубая эвристика 0..100. База 50, бонусы за качественные признаки.

    Используется как первый сигнал для сортировки/фильтрации лидов в UI.
    Точная ML-оценка — отдельный шаг (Phase F).
    """
    if not text:
        return 30
    score = 50
    t = text.strip()
    n = len(t)
    if n >= 80:
        score += 10
    if n >= 200:
        score += 5
    if "?" in t:
        score += 15
    if "@" in t:
        score += 10
    if _PHONE_RE.search(t):
        score += 15
    # несколько вхождений ключа = более релевантно
    try:
        hits = t.lower().count(keyword.lower())
        if hits > 1:
            score += min(10, (hits - 1) * 5)
    except Exception:
        pass
    return max(0, min(100, score))


class TelegramService:
    """Сервис мониторинга для одного аккаунта."""

    def __init__(self, account: Account, proxy_url: str | None = None) -> None:
        self.account_id = account.id
        self.account_phone = account.phone or (f"id{account.user_id}" if account.user_id else f"acc{account.id}")
        self.session_path = account.session_path
        self.proxy_str = proxy_url
        self.client: TelegramClient | None = None
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=settings.message_queue_size)
        self._worker_task: asyncio.Task | None = None
        self._run_task: asyncio.Task | None = None

        self._join_task: asyncio.Task | None = None
        self._join_stop = asyncio.Event()
        self.join_status = self._fresh_join_status()
        self._leave_task: asyncio.Task | None = None
        self._leave_stop = asyncio.Event()
        self.leave_status = self._fresh_leave_status()

    @staticmethod
    def _fresh_join_status() -> dict:
        return {
            "running": False, "total": 0, "done": 0, "joined": 0,
            "skipped": 0, "errors": 0, "current": None, "last_error": None,
        }

    @staticmethod
    def _fresh_leave_status() -> dict:
        return {
            "running": False, "total": 0, "done": 0, "left": 0,
            "skipped": 0, "errors": 0, "current": None, "last_error": None,
        }

    async def start(self) -> bool:
        try:
            proxy_tuple, conn_cls = parse_proxy_for_telethon(self.proxy_str)
        except Exception as e:
            await self._set_status("error", f"bad proxy: {e}")
            return False
        self.client = TelegramClient(
            self.session_path,
            settings.tg_api_id,
            settings.tg_api_hash,
            connection=conn_cls,
            proxy=proxy_tuple,
            connection_retries=None,
            retry_delay=settings.reconnect_delay,
            auto_reconnect=True,
            timeout=15,
        )
        await self._set_status("connecting")
        try:
            await self.client.connect()
        except Exception as e:
            await self._set_status("error", str(e))
            return False

        if not await self.client.is_user_authorized():
            await self._set_status("banned", "not authorized")
            return False

        self.client.add_event_handler(self._on_new_message, events.NewMessage(incoming=True))
        self.client.add_event_handler(self._on_outgoing_message, events.NewMessage(outgoing=True, from_users='me'))
        self.client.add_event_handler(self._on_user_update, events.UserUpdate)
        self.client.add_event_handler(self._on_message_read, events.MessageRead)
        try:
            await self.sync_dialogs()
        except Exception:
            logger.exception("[%s] sync_dialogs failed", self.account_phone)

        self._worker_task = asyncio.create_task(self._worker(), name=f"tg-worker-{self.account_id}")
        self._run_task = asyncio.create_task(self.client.run_until_disconnected(), name=f"tg-loop-{self.account_id}")
        await self._set_status("online")
        logger.info("✅ [%s] online", self.account_phone)
        return True

    async def stop(self) -> None:
        self._join_stop.set()
        for t in (self._worker_task, self._run_task, self._join_task):
            if t and not t.done():
                t.cancel()
        if self.client:
            try:
                await self.client.disconnect()
            except Exception:
                pass
        await self._set_status("offline")

    async def sync_dialogs(self) -> int:
        if not self.client:
            return 0
        count = 0
        async with AsyncSessionLocal() as s:
            async for dialog in self.client.iter_dialogs():
                ent = dialog.entity
                ct = self._chat_type(ent)
                if ct == "unknown":
                    continue
                chat_id = dialog.id
                username = getattr(ent, "username", None)
                if ct == "user":
                    title = self._sender_name(ent) or (username or f"id{chat_id}")
                else:
                    title = getattr(ent, "title", "") or ""
                grp = await s.get(Group, chat_id)
                if grp:
                    grp.title = title
                    grp.username = username
                    grp.chat_type = ct
                else:
                    s.add(Group(chat_id=chat_id, title=title, username=username, chat_type=ct))
                # membership
                exists = (await s.execute(
                    select(AccountGroup).where(AccountGroup.account_id == self.account_id, AccountGroup.chat_id == chat_id)
                )).scalar_one_or_none()
                if not exists:
                    s.add(AccountGroup(account_id=self.account_id, chat_id=chat_id))
                count += 1
            await s.commit()
        return count

    @staticmethod
    def _chat_type(ent) -> str:
        if isinstance(ent, Channel):
            return "channel" if ent.broadcast else "supergroup"
        if isinstance(ent, Chat):
            return "group"
        if isinstance(ent, User):
            return "user"
        return "unknown"

    async def _on_new_message(self, event) -> None:
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            logger.warning("[%s] queue full — drop", self.account_phone)

    async def _on_outgoing_message(self, event) -> None:
        """Ловим свои исходящие сообщения (отправленные с других устройств)."""
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            logger.warning("[%s] queue full — drop outgoing", self.account_phone)

    async def _on_user_update(self, event) -> None:
        """Typing-indicator: транслируем в WS, ничего не персистим."""
        try:
            if not getattr(event, "typing", False):
                return
            chat_id = event.chat_id
            user_id = getattr(event, "user_id", None)
            if chat_id is None:
                return
            await ws_emit("typing", {
                "account_id": self.account_id,
                "chat_id": chat_id,
                "user_id": user_id,
            })
        except Exception:
            logger.debug("[%s] typing emit failed", self.account_phone, exc_info=True)

    async def _on_message_read(self, event) -> None:
        """Read-receipts: собеседник прочитал наши сообщения до max_id."""
        try:
            chat_id = event.chat_id
            max_id = getattr(event, "max_id", None)
            if chat_id is None or max_id is None:
                return
            # outbox=True → это нас прочитали (наши outgoing); inbox — мы прочитали
            outbox = bool(getattr(event, "outbox", False))
            if not outbox:
                return  # двойные галочки рисуем только когда НАС прочитали
            await ws_emit("read_state", {
                "account_id": self.account_id,
                "chat_id": chat_id,
                "max_id": int(max_id),
            })
        except Exception:
            logger.debug("[%s] read_state emit failed", self.account_phone, exc_info=True)

    async def _worker(self) -> None:
        while True:
            event = await self._queue.get()
            try:
                await self._handle(event)
            except FloodWaitError as e:
                wait = min(e.seconds, settings.flood_wait_max)
                logger.warning("[%s] flood wait %ss", self.account_phone, wait)
                await self._set_status("flood", f"flood {wait}s")
                await asyncio.sleep(wait)
                await self._set_status("online")
            except AuthKeyUnregisteredError:
                await self._set_status("banned", "auth_key_unregistered")
                break
            except Exception:
                logger.exception("[%s] handle error", self.account_phone)
            finally:
                self._queue.task_done()

    async def _handle(self, event) -> None:
        chat = await event.get_chat()
        chat_type = self._chat_type(chat)
        if chat_type == "unknown":
            return

        chat_id = event.chat_id
        text = event.raw_text or ""
        is_outgoing = bool(getattr(event, "out", False))
        # outgoing — наши собственные сообщения (с других устройств); keyword-matching не применяем
        # для DM (user) тоже не применяем — личка всегда «лид»
        keyword = keyword_engine.match(text, chat_id) if (chat_type != "user" and not is_outgoing) else None
        media_type = self._detect_media_type(getattr(event, "message", None) or event)

        username = getattr(chat, "username", None)
        if chat_type == "user":
            # для DM title = имя собеседника
            title = self._sender_name(chat) or (username or f"id{chat_id}")
        else:
            title = getattr(chat, "title", "") or ""
        sender = await event.get_sender() if event.sender_id else None
        sender_name = self._sender_name(sender) if sender else None
        sender_username = getattr(sender, "username", None) if sender else None
        link = self._build_link(username, event.id, chat_id)

        async with AsyncSessionLocal() as s:
            grp = await s.get(Group, chat_id)
            if not grp:
                grp = Group(chat_id=chat_id, title=title, username=username, chat_type=chat_type)
                s.add(grp)
            else:
                grp.title = title
                grp.username = username
                grp.chat_type = chat_type
            grp.message_count = (grp.message_count or 0) + 1
            grp.last_activity = datetime.utcnow()

            # self-healing: если пришло сообщение — значит аккаунт в чате, гарантируем AccountGroup
            ag = (await s.execute(
                select(AccountGroup).where(
                    AccountGroup.account_id == self.account_id,
                    AccountGroup.chat_id == chat_id,
                )
            )).scalar_one_or_none()
            if not ag:
                s.add(AccountGroup(account_id=self.account_id, chat_id=chat_id))
                logger.info("[%s] auto-linked to chat %s (%s)", self.account_phone, chat_id, title[:40])

            # Inbox: пишем все сообщения из enabled+non-muted групп (не только keyword-hits)
            store = grp.enabled and not grp.muted
            lead_id: int | None = None
            lead_score: int | None = None
            if store or keyword:
                msg = Message(
                    account_id=self.account_id,
                    tg_message_id=event.id,
                    chat_id=chat_id,
                    chat_title=title,
                    chat_username=username,
                    chat_type=chat_type,
                    sender_id=event.sender_id,
                    sender_name=sender_name,
                    text=text,
                    keyword=keyword,
                    link=link,
                    is_outgoing=is_outgoing,
                    reply_to_id=getattr(getattr(event, "reply_to", None), "reply_to_msg_id", None),
                    media_type=media_type,
                    date=event.date or datetime.utcnow(),
                )
                s.add(msg)
                try:
                    await s.flush()  # получить msg.id и поймать uq_msg
                    if keyword:
                        lead_score = _score_lead(text, keyword)
                        lead = Lead(
                            message_id=msg.id,
                            account_id=self.account_id,
                            chat_id=chat_id,
                            chat_title=title,
                            chat_username=username,
                            sender_id=event.sender_id,
                            sender_name=sender_name,
                            text=text,
                            keyword=keyword,
                            link=link,
                            score=lead_score,
                            status="new",
                        )
                        s.add(lead)
                        await s.flush()
                        lead_id = lead.id
                    await s.commit()
                except Exception:
                    await s.rollback()  # дубль по uq_msg / uq_lead_message — ок
                    lead_id = None
            else:
                try:
                    await s.commit()
                except Exception:
                    await s.rollback()

        # обновляем last_seen аккаунта (in-memory, без I/O на каждое сообщ.)
        payload = {
            "account_id": self.account_id,
            "tg_message_id": event.id,
            "chat_id": chat_id,
            "chat_title": title,
            "chat_username": username,
            "chat_type": chat_type,
            "sender_id": event.sender_id,
            "sender_name": sender_name,
            "sender_username": sender_username,
            "text": text,
            "keyword": keyword,
            "link": link,
            "is_outgoing": is_outgoing,
            "media_type": media_type,
            "reply_to_id": getattr(getattr(event, "reply_to", None), "reply_to_msg_id", None),
            "date": (event.date or datetime.utcnow()).isoformat(),
        }
        await ws_emit("message", payload)
        if keyword:
            logger.info("[%s] 🎯 lead [%s] %s", self.account_phone, keyword, text[:120])
            lead_payload = {**payload, "lead_id": lead_id, "score": lead_score, "status": "new"}
            await ws_emit("lead", lead_payload)
            asyncio.create_task(notify_lead(lead_payload))

    @staticmethod
    def _sender_name(sender) -> str:
        if isinstance(sender, User):
            full = " ".join(p for p in [sender.first_name or "", sender.last_name or ""] if p).strip()
            return full or (sender.username or f"id{sender.id}")
        return getattr(sender, "title", "") or ""

    @staticmethod
    def _build_link(username: str | None, msg_id: int, chat_id: int) -> str | None:
        if username:
            return f"https://t.me/{username}/{msg_id}"
        cid = str(chat_id)
        if cid.startswith("-100"):
            return f"https://t.me/c/{cid[4:]}/{msg_id}"
        return None

    async def _set_status(self, status: str, error: str | None = None) -> None:
        async with AsyncSessionLocal() as s:
            acc = await s.get(Account, self.account_id)
            if not acc:
                return
            prev_status = acc.status
            acc.status = status
            if error is not None:
                acc.last_error = error[:500]
            if status == "online":
                acc.last_seen = datetime.utcnow()
                acc.last_error = None
            await s.commit()
        payload = {"account_id": self.account_id, "status": status, "error": error}
        await ws_emit("account_status", payload)
        await bus.set_json(KEY_ACC_STATUS.format(account_id=self.account_id), payload, ttl=86400)
        # Хук «акк вернулся в online» — будит warmup-сессии, отложенные на
        # 45-90с из-за реконнекта, чтобы не висели до next_action_at.
        if status == "online" and prev_status != "online":
            try:
                from warmup_engine import on_account_online
                asyncio.create_task(on_account_online(self.account_id))
            except Exception:
                pass

    # ====== auto-join ======
    async def join_one(self, target: str) -> tuple[bool, str]:
        """target: '@username', 'username', или invite-link 't.me/+abc...'."""
        if not self.client or not self.client.is_connected():
            return False, "client not connected"

        t = target.strip().lstrip("@")
        try:
            if "joinchat/" in t or t.startswith("+") or "t.me/+" in t:
                # invite hash
                hash_part = t.split("/")[-1].lstrip("+")
                result = await self.client(ImportChatInviteRequest(hash_part))
                entity = result.chats[0] if getattr(result, "chats", None) else None
            else:
                entity = await self.client.get_entity(t)
                await self.client(JoinChannelRequest(entity))
            await asyncio.sleep(random.uniform(1, 2.5))
            if entity:
                await self._upsert_joined(entity)
            return True, "ok"
        except UserAlreadyParticipantError:
            try:
                entity = await self.client.get_entity(t)
                await self._upsert_joined(entity)
            except Exception:
                pass
            return True, "already"
        except FloodWaitError as e:
            await self._set_status("flood", f"flood {e.seconds}s")
            return False, f"flood_wait:{e.seconds}"
        except (ChannelsTooMuchError, UserDeactivatedBanError, AuthKeyUnregisteredError) as e:
            await self._set_status("banned", type(e).__name__)
            return False, f"hard_stop:{type(e).__name__}"
        except (UsernameNotOccupiedError, ChannelPrivateError, InviteHashExpiredError, InviteHashInvalidError, ValueError) as e:
            return False, f"skip:{type(e).__name__}"
        except Exception as e:
            return False, f"err:{type(e).__name__}:{e}"

    async def _upsert_joined(self, entity) -> None:
        chat_id = getattr(entity, "id", None)
        if isinstance(entity, Channel):
            chat_id = int(f"-100{entity.id}")
        elif isinstance(entity, Chat):
            chat_id = -entity.id
        if chat_id is None:
            return
        title = getattr(entity, "title", "") or ""
        username = getattr(entity, "username", None)
        ct = self._chat_type(entity)
        async with AsyncSessionLocal() as s:
            # удалить старые stub'ы (chat_id < 0 заглушки) с тем же username
            if username:
                stale = (await s.execute(
                    select(Group).where(Group.username == username, Group.chat_id != chat_id, Group.chat_id < 0)
                )).scalars().all()
                for g in stale:
                    await s.execute(sa_delete(Group).where(Group.chat_id == g.chat_id))
            existing = await s.get(Group, chat_id)
            if existing:
                existing.title = title
                existing.username = username
                existing.chat_type = ct
                existing.enabled = True
            else:
                s.add(Group(chat_id=chat_id, title=title, username=username, chat_type=ct, enabled=True))
            ag = (await s.execute(
                select(AccountGroup).where(AccountGroup.account_id == self.account_id, AccountGroup.chat_id == chat_id)
            )).scalar_one_or_none()
            if not ag:
                s.add(AccountGroup(account_id=self.account_id, chat_id=chat_id))
            await s.commit()

    def join_is_running(self) -> bool:
        return self._join_task is not None and not self._join_task.done()

    async def stop_join(self) -> None:
        self._join_stop.set()

    async def start_auto_join(self, targets: list[str], min_delay: int, max_delay: int, max_joins: int, human_mode: bool = False) -> None:
        if self.join_is_running():
            raise RuntimeError("join already running")
        self._join_stop.clear()
        self.join_status = self._fresh_join_status() | {
            "running": True, "total": len(targets), "max_joins": max_joins,
            "min_delay": min_delay, "max_delay": max_delay, "account_id": self.account_id,
            "human_mode": human_mode,
        }
        self._join_task = asyncio.create_task(self._join_worker(targets, min_delay, max_delay, max_joins, human_mode))

    async def _join_worker(self, targets: list[str], min_delay: int, max_delay: int, max_joins: int, human_mode: bool = False) -> None:
        try:
            await ws_emit("join_status", self.join_status)
            joins_in_burst = 0
            for target in targets:
                if self._join_stop.is_set():
                    self.join_status["last_error"] = "stopped by user"
                    break
                if self.join_status["joined"] >= max_joins:
                    self.join_status["last_error"] = f"reached max_joins={max_joins}"
                    break
                self.join_status["current"] = target
                await ws_emit("join_status", self.join_status)
                await bus.set_json(KEY_JOIN_STATUS.format(account_id=self.account_id), self.join_status, ttl=86400)

                ok, reason = await self.join_one(target)
                # лог в JoinLog
                try:
                    async with AsyncSessionLocal() as ses:
                        ses.add(JoinLog(
                            account_id=self.account_id,
                            target=target[:256],
                            ok=ok,
                            reason=reason[:256] if reason else None,
                        ))
                        await ses.commit()
                except Exception:
                    pass
                # human-mode: иногда «прочитать» случайный диалог после успешного join
                if ok and human_mode and self.client and self.client.is_connected():
                    if random.random() < 0.2:
                        try:
                            dialogs = []
                            async for d in self.client.iter_dialogs(limit=20):
                                dialogs.append(d)
                            if dialogs:
                                pick = random.choice(dialogs)
                                await self.client.send_read_acknowledge(pick.entity)
                        except Exception:
                            pass
                    if random.random() < 0.1:
                        try:
                            dialogs = []
                            async for d in self.client.iter_dialogs(limit=10):
                                if d.is_group or d.is_channel:
                                    dialogs.append(d)
                            if dialogs:
                                pick = random.choice(dialogs)
                                async with self.client.action(pick.entity, "typing"):
                                    await asyncio.sleep(random.uniform(2, 5))
                        except Exception:
                            pass
                joins_in_burst += 1 if ok else 0
                # human-mode: rest period каждые 3-5 join
                if human_mode and joins_in_burst >= random.randint(3, 5):
                    rest = random.uniform(300, 900)  # 5-15 мин
                    self.join_status["current"] = f"resting {int(rest)}s"
                    await ws_emit("join_status", self.join_status)
                    try:
                        await asyncio.wait_for(self._join_stop.wait(), timeout=rest)
                        break
                    except asyncio.TimeoutError:
                        pass
                    joins_in_burst = 0
                self.join_status["done"] += 1
                if ok:
                    self.join_status["joined"] += 1
                    logger.info("[%s] ✅ joined %s (%s)", self.account_phone, target, reason)
                else:
                    if reason.startswith("hard_stop"):
                        logger.error("[%s] ⛔ %s", self.account_phone, reason)
                        self.join_status["last_error"] = reason
                        self.join_status["errors"] += 1
                        break
                    if reason.startswith("flood_wait:"):
                        wait = int(reason.split(":")[1])
                        logger.warning("[%s] flood %ss — pause", self.account_phone, wait)
                        self.join_status["last_error"] = reason
                        self.join_status["errors"] += 1
                        if wait > 600:
                            break
                        try:
                            await asyncio.wait_for(self._join_stop.wait(), timeout=wait)
                            break
                        except asyncio.TimeoutError:
                            pass
                        continue
                    if reason.startswith("skip:"):
                        self.join_status["skipped"] += 1
                    else:
                        self.join_status["errors"] += 1
                        self.join_status["last_error"] = reason
                await ws_emit("join_status", self.join_status)

                try:
                    await asyncio.wait_for(self._join_stop.wait(), timeout=random.uniform(min_delay, max_delay))
                    break
                except asyncio.TimeoutError:
                    pass
        finally:
            self.join_status["running"] = False
            self.join_status["current"] = None
            # post-join resync: подтянуть все реальные chat_id (invite-link joins + edge cases)
            if self.join_status.get("joined", 0) > 0:
                try:
                    n = await self.sync_dialogs()
                    logger.info("[%s] post-join sync_dialogs → %d", self.account_phone, n)
                except Exception as e:
                    logger.warning("[%s] post-join sync failed: %s", self.account_phone, e)
            await ws_emit("join_status", self.join_status)
            await bus.set_json(KEY_JOIN_STATUS.format(account_id=self.account_id), self.join_status, ttl=86400)
            logger.info("[%s] auto-join finished: %s", self.account_phone, self.join_status)

    # ====== leave (отписка от групп/каналов) ======
    async def leave_one(self, chat_id: int) -> tuple[bool, str]:
        if not self.client or not self.client.is_connected():
            return False, "client not connected"
        try:
            entity = await self.client.get_entity(chat_id)
            if isinstance(entity, Channel):
                await self.client(LeaveChannelRequest(entity))
            elif isinstance(entity, Chat):
                me = await self.client.get_me()
                await self.client(DeleteChatUserRequest(chat_id=entity.id, user_id=me))
            else:
                return False, "skip:not_a_group"
            await asyncio.sleep(random.uniform(0.5, 1.5))
            async with AsyncSessionLocal() as s:
                from sqlalchemy import delete as sa_delete
                await s.execute(sa_delete(AccountGroup).where(
                    AccountGroup.account_id == self.account_id,
                    AccountGroup.chat_id == chat_id,
                ))
                await s.commit()
            return True, "ok"
        except FloodWaitError as e:
            await self._set_status("flood", f"flood {e.seconds}s")
            return False, f"flood_wait:{e.seconds}"
        except (AuthKeyUnregisteredError, UserDeactivatedBanError) as e:
            await self._set_status("banned", type(e).__name__)
            return False, f"hard_stop:{type(e).__name__}"
        except Exception as e:
            return False, f"err:{type(e).__name__}:{e}"

    def leave_is_running(self) -> bool:
        return self._leave_task is not None and not self._leave_task.done()

    async def stop_leave(self) -> None:
        self._leave_stop.set()

    async def start_leave_all(self, exclude_chat_ids: list[int] | None = None,
                              min_delay: int = 5, max_delay: int = 12,
                              max_leaves: int = 200) -> None:
        if self.leave_is_running():
            raise RuntimeError("leave already running")
        if not self.client:
            raise RuntimeError("client not running")
        # собрать диалоги
        targets: list[int] = []
        excl = set(exclude_chat_ids or [])
        async for d in self.client.iter_dialogs():
            ent = d.entity
            if isinstance(ent, (Channel, Chat)) and d.id not in excl:
                targets.append(d.id)
        self._leave_stop.clear()
        self.leave_status = self._fresh_leave_status() | {
            "running": True, "total": len(targets), "max_leaves": max_leaves,
            "min_delay": min_delay, "max_delay": max_delay, "account_id": self.account_id,
        }
        self._leave_task = asyncio.create_task(self._leave_worker(targets, min_delay, max_delay, max_leaves))

    async def _leave_worker(self, targets: list[int], min_delay: int, max_delay: int, max_leaves: int) -> None:
        try:
            await ws_emit("leave_status", self.leave_status)
            for chat_id in targets:
                if self._leave_stop.is_set():
                    self.leave_status["last_error"] = "stopped by user"
                    break
                if self.leave_status["left"] >= max_leaves:
                    self.leave_status["last_error"] = f"reached max_leaves={max_leaves}"
                    break
                self.leave_status["current"] = str(chat_id)
                await ws_emit("leave_status", self.leave_status)
                ok, reason = await self.leave_one(chat_id)
                self.leave_status["done"] += 1
                if ok:
                    self.leave_status["left"] += 1
                    logger.info("[%s] ⤴ left %s (%s)", self.account_phone, chat_id, reason)
                else:
                    if reason.startswith("hard_stop"):
                        self.leave_status["last_error"] = reason
                        self.leave_status["errors"] += 1
                        break
                    if reason.startswith("flood_wait:"):
                        wait = int(reason.split(":")[1])
                        self.leave_status["last_error"] = reason
                        self.leave_status["errors"] += 1
                        if wait > 600:
                            break
                        try:
                            await asyncio.wait_for(self._leave_stop.wait(), timeout=wait)
                            break
                        except asyncio.TimeoutError:
                            pass
                        continue
                    if reason.startswith("skip:"):
                        self.leave_status["skipped"] += 1
                    else:
                        self.leave_status["errors"] += 1
                        self.leave_status["last_error"] = reason
                await ws_emit("leave_status", self.leave_status)
                try:
                    await asyncio.wait_for(self._leave_stop.wait(), timeout=random.uniform(min_delay, max_delay))
                    break
                except asyncio.TimeoutError:
                    pass
        finally:
            self.leave_status["running"] = False
            self.leave_status["current"] = None
            await ws_emit("leave_status", self.leave_status)
            logger.info("[%s] leave-all finished: %s", self.account_phone, self.leave_status)

    # ====== profile / username ======
    async def update_profile(self, first_name: str | None, last_name: str | None, about: str | None) -> dict:
        if not self.client or not self.client.is_connected():
            raise RuntimeError("client not connected")
        kwargs = {}
        if first_name is not None: kwargs["first_name"] = first_name
        if last_name is not None: kwargs["last_name"] = last_name
        if about is not None: kwargs["about"] = about
        if not kwargs:
            return {"ok": False, "error": "nothing to update"}
        await self.client(UpdateProfileRequest(**kwargs))
        # обновим запись в БД
        async with AsyncSessionLocal() as s:
            acc = await s.get(Account, self.account_id)
            if acc:
                if first_name is not None: acc.first_name = first_name
                await s.commit()
        return {"ok": True}

    async def update_username(self, username: str) -> dict:
        if not self.client or not self.client.is_connected():
            raise RuntimeError("client not connected")
        u = (username or "").strip().lstrip("@")
        await self.client(UpdateUsernameRequest(u))
        async with AsyncSessionLocal() as s:
            acc = await s.get(Account, self.account_id)
            if acc:
                acc.username = u or None
                await s.commit()
        return {"ok": True, "username": u}
    async def set_phone_privacy(self, hide_all: bool = True) -> dict:
        """Скрыть номер телефона: PhoneNumber / AddedByPhone / PhoneCall → DisallowAll (или Contacts)."""
        if not self.client or not self.client.is_connected():
            raise RuntimeError("client not connected")
        rule = InputPrivacyValueDisallowAll() if hide_all else InputPrivacyValueAllowContacts()
        results = {}
        for key_name, key_cls in (
            ("phone_number", InputPrivacyKeyPhoneNumber),
            ("added_by_phone", InputPrivacyKeyAddedByPhone),
            ("phone_call", InputPrivacyKeyPhoneCall),
        ):
            try:
                await self.client(SetPrivacyRequest(key=key_cls(), rules=[rule]))
                results[key_name] = "ok"
            except Exception as e:
                results[key_name] = f"err:{type(e).__name__}"
        return {"ok": True, "results": results}

    async def update_photo(self, file_path: str) -> dict:
        if not self.client or not self.client.is_connected():
            raise RuntimeError("client not connected")
        jpeg_path = self._normalize_avatar(file_path)
        try:
            file = await self.client.upload_file(jpeg_path)
            try:
                await self.client(UploadProfilePhotoRequest(file=file))
            except FloodWaitError as e:
                raise RuntimeError(f"flood_wait:{e.seconds}")
        finally:
            if jpeg_path != file_path:
                try:
                    import os as _os
                    _os.unlink(jpeg_path)
                except Exception:
                    pass
        return {"ok": True}

    @staticmethod
    def _normalize_avatar(file_path: str) -> str:
        """Конвертит вход (jpg/png/webp) в квадратный JPEG 640x640.
        Telegram принимает только JPEG; PNG/WEBP/непропорциональные часто отклоняет."""
        try:
            from PIL import Image
        except Exception:
            return file_path  # без Pillow — отдадим как есть, пусть TG ругнётся
        import os as _os
        import tempfile as _tempfile
        try:
            img = Image.open(file_path)
            img.load()
        except Exception:
            return file_path
        if img.mode not in ("RGB",):
            img = img.convert("RGB")
        w, h = img.size
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        img = img.crop((left, top, left + side, top + side))
        if side > 640:
            img = img.resize((640, 640), Image.LANCZOS)
        fd, out = _tempfile.mkstemp(suffix=".jpg")
        _os.close(fd)
        img.save(out, format="JPEG", quality=92, optimize=True)
        return out

    # ====== inbox: send/history ======
    async def send_message(self, chat_id: int, text: str, reply_to_id: int | None = None) -> dict:
        if not self.client or not self.client.is_connected():
            raise RuntimeError("client not connected")
        if not text or not text.strip():
            raise ValueError("empty text")
        try:
            entity = await self.client.get_entity(chat_id)
        except Exception as e:
            raise RuntimeError(f"entity_lookup_failed:{e}")
        try:
            sent = await self.client.send_message(entity, text, reply_to=reply_to_id)
        except FloodWaitError as e:
            await self._set_status("flood", f"flood {e.seconds}s")
            raise RuntimeError(f"flood_wait:{e.seconds}")
        except (AuthKeyUnregisteredError, UserDeactivatedBanError) as e:
            await self._set_status("banned", type(e).__name__)
            raise RuntimeError(f"hard_stop:{type(e).__name__}")
        chat_username = getattr(entity, "username", None)
        chat_type = self._chat_type(entity)
        if chat_type == "user":
            chat_title = self._sender_name(entity) or (chat_username or f"id{chat_id}")
        else:
            chat_title = getattr(entity, "title", "") or ""
        link = self._build_link(chat_username, sent.id, chat_id)
        date_val = sent.date or datetime.utcnow()
        async with AsyncSessionLocal() as ses:
            grp = await ses.get(Group, chat_id)
            if not grp:
                ses.add(Group(chat_id=chat_id, title=chat_title, username=chat_username, chat_type=chat_type))
            else:
                grp.title = chat_title
                grp.username = chat_username
                grp.chat_type = chat_type
            ag = (await ses.execute(
                select(AccountGroup).where(
                    AccountGroup.account_id == self.account_id,
                    AccountGroup.chat_id == chat_id,
                )
            )).scalar_one_or_none()
            if not ag:
                ses.add(AccountGroup(account_id=self.account_id, chat_id=chat_id))
            row = Message(
                account_id=self.account_id,
                tg_message_id=sent.id,
                chat_id=chat_id,
                chat_title=chat_title,
                chat_username=chat_username,
                chat_type=chat_type,
                sender_id=None,
                sender_name=None,
                text=text,
                keyword=None,
                link=link,
                is_outgoing=True,
                reply_to_id=reply_to_id,
                media_type=None,
                date=date_val,
            )
            ses.add(row)
            try:
                await ses.commit()
            except Exception:
                await ses.rollback()
        payload = {
            "account_id": self.account_id,
            "tg_message_id": sent.id,
            "chat_id": chat_id,
            "chat_title": chat_title,
            "chat_username": chat_username,
            "chat_type": chat_type,
            "sender_id": None,
            "sender_name": None,
            "text": text,
            "keyword": None,
            "link": link,
            "is_outgoing": True,
            "reply_to_id": reply_to_id,
            "date": date_val.isoformat(),
        }
        await ws_emit("message", payload)
        return {"ok": True, "tg_message_id": sent.id, "date": date_val.isoformat()}

    async def send_media(self, chat_id: int, file_path: str, caption: str | None = None,
                         reply_to_id: int | None = None, force_document: bool = False) -> dict:
        if not self.client or not self.client.is_connected():
            raise RuntimeError("client not connected")
        try:
            entity = await self.client.get_entity(chat_id)
        except Exception as e:
            raise RuntimeError(f"entity_lookup_failed:{e}")
        try:
            sent = await self.client.send_file(
                entity, file_path,
                caption=caption or None,
                reply_to=reply_to_id,
                force_document=force_document,
            )
        except FloodWaitError as e:
            await self._set_status("flood", f"flood {e.seconds}s")
            raise RuntimeError(f"flood_wait:{e.seconds}")
        except (AuthKeyUnregisteredError, UserDeactivatedBanError) as e:
            await self._set_status("banned", type(e).__name__)
            raise RuntimeError(f"hard_stop:{type(e).__name__}")
        chat_username = getattr(entity, "username", None)
        chat_type = self._chat_type(entity)
        if chat_type == "user":
            chat_title = self._sender_name(entity) or (chat_username or f"id{chat_id}")
        else:
            chat_title = getattr(entity, "title", "") or ""
        link = self._build_link(chat_username, sent.id, chat_id)
        date_val = sent.date or datetime.utcnow()
        media_type = self._detect_media_type(sent)
        async with AsyncSessionLocal() as ses:
            grp = await ses.get(Group, chat_id)
            if not grp:
                ses.add(Group(chat_id=chat_id, title=chat_title, username=chat_username, chat_type=chat_type))
            else:
                grp.title = chat_title
                grp.username = chat_username
                grp.chat_type = chat_type
            ag = (await ses.execute(
                select(AccountGroup).where(
                    AccountGroup.account_id == self.account_id,
                    AccountGroup.chat_id == chat_id,
                )
            )).scalar_one_or_none()
            if not ag:
                ses.add(AccountGroup(account_id=self.account_id, chat_id=chat_id))
            row = Message(
                account_id=self.account_id,
                tg_message_id=sent.id,
                chat_id=chat_id,
                chat_title=chat_title,
                chat_username=chat_username,
                chat_type=chat_type,
                sender_id=None,
                sender_name=None,
                text=caption or "",
                keyword=None,
                link=link,
                is_outgoing=True,
                reply_to_id=reply_to_id,
                media_type=media_type,
                date=date_val,
            )
            ses.add(row)
            try:
                await ses.commit()
            except Exception:
                await ses.rollback()
        payload = {
            "account_id": self.account_id,
            "tg_message_id": sent.id,
            "chat_id": chat_id,
            "chat_title": chat_title,
            "chat_username": chat_username,
            "chat_type": chat_type,
            "sender_id": None,
            "sender_name": None,
            "text": caption or "",
            "keyword": None,
            "link": link,
            "is_outgoing": True,
            "media_type": media_type,
            "reply_to_id": reply_to_id,
            "date": date_val.isoformat(),
        }
        await ws_emit("message", payload)
        return {"ok": True, "tg_message_id": sent.id, "date": date_val.isoformat(), "media_type": media_type}

    async def send_media_album(self, chat_id: int, file_paths: list[str], caption: str | None = None,
                               reply_to_id: int | None = None) -> dict:
        """Отправка альбомом (несколько медиа в одном сообщении). Telethon сам группирует."""
        if not self.client or not self.client.is_connected():
            raise RuntimeError("client not connected")
        if not file_paths:
            raise ValueError("no files")
        try:
            entity = await self.client.get_entity(chat_id)
        except Exception as e:
            raise RuntimeError(f"entity_lookup_failed:{e}")
        try:
            sent_list = await self.client.send_file(
                entity, file_paths,
                caption=caption or None,
                reply_to=reply_to_id,
            )
        except FloodWaitError as e:
            await self._set_status("flood", f"flood {e.seconds}s")
            raise RuntimeError(f"flood_wait:{e.seconds}")
        except (AuthKeyUnregisteredError, UserDeactivatedBanError) as e:
            await self._set_status("banned", type(e).__name__)
            raise RuntimeError(f"hard_stop:{type(e).__name__}")
        if not isinstance(sent_list, (list, tuple)):
            sent_list = [sent_list]
        chat_username = getattr(entity, "username", None)
        chat_type = self._chat_type(entity)
        if chat_type == "user":
            chat_title = self._sender_name(entity) or (chat_username or f"id{chat_id}")
        else:
            chat_title = getattr(entity, "title", "") or ""
        results = []
        for i, sent in enumerate(sent_list):
            link = self._build_link(chat_username, sent.id, chat_id)
            date_val = sent.date or datetime.utcnow()
            media_type = self._detect_media_type(sent)
            this_caption = (caption or "") if i == 0 else ""
            async with AsyncSessionLocal() as ses:
                grp = await ses.get(Group, chat_id)
                if not grp:
                    ses.add(Group(chat_id=chat_id, title=chat_title, username=chat_username, chat_type=chat_type))
                row = Message(
                    account_id=self.account_id,
                    tg_message_id=sent.id,
                    chat_id=chat_id,
                    chat_title=chat_title,
                    chat_username=chat_username,
                    chat_type=chat_type,
                    sender_id=None,
                    sender_name=None,
                    text=this_caption,
                    keyword=None,
                    link=link,
                    is_outgoing=True,
                    reply_to_id=reply_to_id,
                    media_type=media_type,
                    date=date_val,
                )
                ses.add(row)
                try:
                    await ses.commit()
                except Exception:
                    await ses.rollback()
            payload = {
                "account_id": self.account_id,
                "tg_message_id": sent.id,
                "chat_id": chat_id,
                "chat_title": chat_title,
                "chat_username": chat_username,
                "chat_type": chat_type,
                "sender_id": None,
                "sender_name": None,
                "text": this_caption,
                "keyword": None,
                "link": link,
                "is_outgoing": True,
                "media_type": media_type,
                "reply_to_id": reply_to_id,
                "date": date_val.isoformat(),
            }
            await ws_emit("message", payload)
            results.append({"tg_message_id": sent.id, "media_type": media_type, "date": date_val.isoformat()})
        return {"ok": True, "count": len(results), "items": results}

    async def fetch_history(self, chat_id: int, limit: int = 50, before_id: int | None = None) -> list[dict]:
        if not self.client or not self.client.is_connected():
            raise RuntimeError("client not connected")
        try:
            entity = await self.client.get_entity(chat_id)
        except Exception as e:
            raise RuntimeError(f"entity_lookup_failed:{e}")
        out: list[dict] = []
        kwargs = {"limit": limit}
        if before_id:
            kwargs["max_id"] = before_id
        me_id = (await self.client.get_me()).id
        async for m in self.client.iter_messages(entity, **kwargs):
            sender = await m.get_sender() if m.sender_id else None
            sender_name = self._sender_name(sender) if sender else None
            out.append({
                "tg_message_id": m.id,
                "chat_id": chat_id,
                "sender_id": m.sender_id,
                "sender_name": sender_name,
                "text": m.raw_text or "",
                "is_outgoing": (m.sender_id == me_id),
                "reply_to_id": getattr(getattr(m, "reply_to", None), "reply_to_msg_id", None),
                "media_type": self._detect_media_type(m),
                "date": (m.date or datetime.utcnow()).isoformat(),
            })
        return out

    async def delete_photo(self) -> dict:
        if not self.client or not self.client.is_connected():
            raise RuntimeError("client not connected")
        photos = await self.client.get_profile_photos("me")
        if not photos:
            return {"ok": True, "deleted": 0}
        await self.client(DeletePhotosRequest(id=list(photos)))
        return {"ok": True, "deleted": len(photos)}

    # ====== media / avatars / profile ======
    @staticmethod
    def _detect_media_type(m) -> str | None:
        """Определяет тип медиа из telethon-сообщения. None если медиа нет."""
        if not m:
            return None
        try:
            if getattr(m, "photo", None):
                return "photo"
            if getattr(m, "voice", None):
                return "voice"
            if getattr(m, "video", None) or getattr(m, "video_note", None):
                return "video"
            if getattr(m, "sticker", None):
                return "sticker"
            if getattr(m, "audio", None):
                return "audio"
            if getattr(m, "gif", None):
                return "gif"
            if getattr(m, "document", None):
                return "document"
        except Exception:
            return None
        return None

    async def download_message_media(self, chat_id: int, tg_message_id: int) -> tuple[bytes | None, str | None]:
        """Скачивает медиа конкретного сообщения. Возвращает (bytes, mime)."""
        if not self.client or not self.client.is_connected():
            raise RuntimeError("client not connected")
        try:
            entity = await self.client.get_entity(chat_id)
        except Exception as e:
            raise RuntimeError(f"entity_lookup_failed:{e}")
        msg = await self.client.get_messages(entity, ids=tg_message_id)
        if not msg or not getattr(msg, "media", None):
            return None, None
        import io
        buf = io.BytesIO()
        await self.client.download_media(msg, file=buf)
        data = buf.getvalue()
        mime = "application/octet-stream"
        if getattr(msg, "photo", None):
            mime = "image/jpeg"
        elif getattr(msg, "video", None):
            mime = "video/mp4"
        elif getattr(msg, "voice", None):
            mime = "audio/ogg"
        elif getattr(msg, "audio", None):
            mime = "audio/mpeg"
        elif getattr(msg, "sticker", None):
            mime = "image/webp"
        return data, mime

    async def download_avatar(self, peer_id: int) -> bytes | None:
        """Скачивает текущий аватар пользователя/чата. None если нет."""
        if not self.client or not self.client.is_connected():
            raise RuntimeError("client not connected")
        try:
            entity = await self.client.get_entity(peer_id)
        except Exception:
            return None
        import io
        buf = io.BytesIO()
        try:
            res = await self.client.download_profile_photo(entity, file=buf, download_big=False)
        except Exception:
            return None
        if not res:
            return None
        data = buf.getvalue()
        return data or None

    async def fetch_user_profile(self, user_id: int) -> dict:
        """Полный профиль пользователя через Telethon (имя, bio, common chats, статус)."""
        if not self.client or not self.client.is_connected():
            raise RuntimeError("client not connected")
        from telethon.tl.functions.users import GetFullUserRequest
        try:
            full = await self.client(GetFullUserRequest(user_id))
        except Exception as e:
            raise RuntimeError(f"profile_fetch_failed:{e}")
        u = None
        for usr in (full.users or []):
            if usr.id == (full.full_user.id if hasattr(full, "full_user") else user_id):
                u = usr; break
        if not u and full.users:
            u = full.users[0]
        fu = full.full_user
        status = None
        try:
            st = getattr(u, "status", None)
            if st is not None:
                status = type(st).__name__
        except Exception:
            pass
        return {
            "user_id": u.id if u else user_id,
            "first_name": getattr(u, "first_name", None) if u else None,
            "last_name": getattr(u, "last_name", None) if u else None,
            "username": getattr(u, "username", None) if u else None,
            "phone": getattr(u, "phone", None) if u else None,
            "bio": getattr(fu, "about", None),
            "common_chats_count": getattr(fu, "common_chats_count", 0),
            "is_premium": bool(getattr(u, "premium", False)) if u else False,
            "is_bot": bool(getattr(u, "bot", False)) if u else False,
            "is_verified": bool(getattr(u, "verified", False)) if u else False,
            "is_scam": bool(getattr(u, "scam", False)) if u else False,
            "status": status,
            "has_photo": bool(getattr(u, "photo", None)) if u else False,
        }

