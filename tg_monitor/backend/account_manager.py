"""Менеджер всех Telegram-аккаунтов: запускает по одному TelegramService на каждый."""
import asyncio
import logging
from pathlib import Path

from sqlalchemy import select

from database import AsyncSessionLocal
from keyword_engine import engine as keyword_engine
from models import Account, Group, Keyword, Proxy
from telegram_service import TelegramService

logger = logging.getLogger(__name__)


class AccountManager:
    def __init__(self) -> None:
        self._services: dict[int, TelegramService] = {}
        self._lock = asyncio.Lock()

    def get(self, account_id: int) -> TelegramService | None:
        return self._services.get(account_id)

    def all(self) -> list[TelegramService]:
        return list(self._services.values())

    async def start(self) -> None:
        await self._import_legacy_if_needed()
        await self._migrate_legacy_proxies()
        await self.reload_filters()
        async with AsyncSessionLocal() as s:
            accs = (await s.execute(select(Account).where(Account.enabled == True))).scalars().all()  # noqa: E712
        for acc in accs:
            asyncio.create_task(self._start_one(acc))

    async def _migrate_legacy_proxies(self) -> None:
        """Конвертируем старое Account.proxy (text) в записи Proxy + proxy_id."""
        async with AsyncSessionLocal() as s:
            accs = (await s.execute(select(Account).where(
                Account.proxy.is_not(None), Account.proxy_id.is_(None)
            ))).scalars().all()
            if not accs:
                return
            url_to_id: dict[str, int] = {}
            for row in (await s.execute(select(Proxy.url, Proxy.id))).all():
                url_to_id[row[0]] = row[1]
            new_count = 0
            for acc in accs:
                url = (acc.proxy or "").strip()
                if not url:
                    continue
                pid = url_to_id.get(url)
                if not pid:
                    typ = "mtproxy" if url.lower().startswith("mtproxy://") else (
                        "http" if url.lower().startswith(("http://", "https://")) else "socks5"
                    )
                    p = Proxy(url=url, type=typ, status="unknown")
                    s.add(p)
                    await s.flush()
                    pid = p.id
                    url_to_id[url] = pid
                    new_count += 1
                acc.proxy_id = pid
            await s.commit()
        if new_count:
            logger.info("✅ migrated legacy proxies: created %d Proxy rows", new_count)

    async def stop(self) -> None:
        for svc in list(self._services.values()):
            try:
                await svc.stop()
            except Exception:
                pass
        self._services.clear()

    async def _start_one(self, acc: Account) -> None:
        proxy_url = await self._resolve_proxy_url(acc)
        async with self._lock:
            if acc.id in self._services:
                return
            svc = TelegramService(acc, proxy_url=proxy_url)
            self._services[acc.id] = svc
        ok = False
        try:
            ok = await svc.start()
        except Exception as e:
            logger.exception("[acc=%s] start failed: %s", acc.id, e)
        if not ok:
            self._services.pop(acc.id, None)

    async def _resolve_proxy_url(self, acc: Account) -> str | None:
        if acc.proxy_id:
            async with AsyncSessionLocal() as s:
                p = await s.get(Proxy, acc.proxy_id)
                if p:
                    return p.url
        return acc.proxy or None

    async def start_account(self, account_id: int) -> bool:
        async with AsyncSessionLocal() as s:
            acc = await s.get(Account, account_id)
        if not acc:
            return False
        if account_id in self._services:
            return True
        await self._start_one(acc)
        return account_id in self._services

    async def stop_account(self, account_id: int) -> None:
        svc = self._services.pop(account_id, None)
        if svc:
            try:
                await svc.stop()
            except Exception:
                pass

    async def services_for_chat(self, chat_id: int) -> list[TelegramService]:
        """Все online сервисы, которые состоят в данной группе."""
        from models import AccountGroup
        async with AsyncSessionLocal() as s:
            rows = (await s.execute(
                select(AccountGroup.account_id).where(AccountGroup.chat_id == chat_id)
            )).all()
        ids = {r[0] for r in rows}
        return [svc for aid, svc in self._services.items() if aid in ids]

    async def first_service_for_chat(self, chat_id: int, prefer_account_id: int | None = None) -> TelegramService | None:
        services = await self.services_for_chat(chat_id)
        if prefer_account_id:
            for svc in services:
                if svc.account_id == prefer_account_id:
                    return svc
        return services[0] if services else None

    async def reload_filters(self) -> None:
        async with AsyncSessionLocal() as s:
            kws = (await s.execute(select(Keyword).where(Keyword.enabled == True, Keyword.is_blacklist == False))).scalars().all()  # noqa: E712
            bl = (await s.execute(select(Keyword).where(Keyword.enabled == True, Keyword.is_blacklist == True))).scalars().all()  # noqa: E712
            groups = (await s.execute(select(Group).where(Group.enabled == True))).scalars().all()  # noqa: E712

        enabled_ids = {g.chat_id for g in groups} or None
        keyword_engine.reload(
            keywords=[{"word": k.word, "is_regex": k.is_regex} for k in kws],
            blacklist=[{"word": k.word, "is_regex": k.is_regex} for k in bl],
            enabled_chat_ids=enabled_ids,
        )
        logger.info(
            "filters reloaded: keywords=%d blacklist=%d groups=%s",
            len(kws), len(bl), len(enabled_ids) if enabled_ids else "all",
        )

    async def _import_legacy_if_needed(self) -> None:
        async with AsyncSessionLocal() as s:
            count = (await s.execute(select(Account))).scalars().first()
            if count:
                return
        legacy = Path(__file__).parent / "tg_session.session"
        if not legacy.exists():
            return
        from account_import import validate_session
        info = await validate_session(str(legacy))
        if not info.get("ok"):
            logger.warning("legacy session valid-check failed (network?), creating without verification: %s", info.get("error"))
            info = {}
        async with AsyncSessionLocal() as s:
            acc = Account(
                phone=info.get("phone"),
                user_id=info.get("user_id"),
                username=info.get("username"),
                first_name=info.get("first_name"),
                dc_id=info.get("dc_id"),
                session_path=str(legacy.with_suffix("")),
                source="legacy",
                enabled=True,
            )
            s.add(acc)
            await s.commit()
        logger.info("✅ legacy session imported as Account #%s", acc.id)


manager = AccountManager()
