"""Discovery: автопоиск публичных Telegram-групп/каналов через crawler-аккаунты.

Архитектура:
  • DiscoveryQuery — seed-запросы (term + region/city/category для контекста). Можно вручную
    или через seed_default_pack() заполнить из словарей городов × категорий geo_classifier.
  • run_cycle() — берёт enabled-запросы, через активный crawler-клиент делает contacts.SearchRequest,
    дедуплицирует против Group + DiscoveryResult, классифицирует через geo_classifier,
    сохраняет в discovery_results со статусом pending.
  • approve_result() — переводит DiscoveryResult.pending → imported и upsert-ит в Group.

Не вступает сам в чат (вступления — задача balancer.apply_plan на основе ChatList-членства).
"""
from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime
from typing import Iterable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import geo_classifier as gc
from database import AsyncSessionLocal
from events import emit
from models import (
    Account, ChatListMember, DiscoveryQuery, DiscoveryResult, Group,
)

logger = logging.getLogger(__name__)

# импорт telethon — внутри функций (FloodWaitError + raw types)
# чтобы модуль импортировался даже без активного Telethon-окружения (в тестах).


# ---------------------------------------------------------------------------
# seed-запросы

# для каждого крупного города делаем по запросу на категорию + общий запрос
DEFAULT_SEED_CITIES = [
    "Москва", "Санкт-Петербург", "Новосибирск", "Екатеринбург", "Казань",
    "Нижний Новгород", "Челябинск", "Самара", "Омск", "Ростов-на-Дону",
    "Уфа", "Красноярск", "Пермь", "Воронеж", "Краснодар", "Сочи",
    "Тюмень", "Калининград",
]

# в seed выписываем русское «человеческое» слово, не машинный код (Telegram-поиск умеет фразы)
SEED_CATEGORY_TERMS: list[tuple[str, str]] = [
    ("ЖК",            "жк"),
    ("соседи",        "соседи"),
    ("ремонт",        "ремонт"),
    ("услуги",        "услуги"),
    ("недвижимость",  "недвижимость"),
    ("аренда",        "аренда квартира"),
    ("локальные",     "чат города"),
    ("районные",      "район чат"),
    ("мамские",       "мамы"),
    ("барахолки",     "барахолка"),
]


def build_default_seed() -> list[dict]:
    """Возвращает list dict-ов под DiscoveryQuery: ~ city × category + чисто city."""
    out: list[dict] = []
    for city in DEFAULT_SEED_CITIES:
        out.append({"term": city, "city": city, "region": gc.CITY_TO_REGION.get(city), "category": None})
        for cat, word in SEED_CATEGORY_TERMS:
            out.append({
                "term": f"{word} {city.lower()}",
                "city": city,
                "region": gc.CITY_TO_REGION.get(city),
                "category": cat,
            })
    return out


async def seed_default_pack(s: AsyncSession) -> dict:
    pack = build_default_seed()
    existing_terms = set((await s.execute(select(DiscoveryQuery.term))).scalars().all())
    added = 0
    for q in pack:
        if q["term"] in existing_terms:
            continue
        s.add(DiscoveryQuery(**q))
        added += 1
    await s.commit()
    return {"added": added, "skipped": len(pack) - added, "total": len(pack)}


# ---------------------------------------------------------------------------
# выбор crawler-клиента

async def _pick_crawler_service(allow_any_online: bool = True, exclude_ids: set[int] | None = None):
    """Подбирает аккаунт для discovery-сёрча с учётом orchestrator-фильтров.

    Стратегия:
      1. ищем crawler/reserve, online, не warming, не на flood-cooldown,
         не помечен orchestrator_ignore;
      2. если в exclude_ids — пропускаем (round-robin при ротации);
      3. fallback на любой online (не personal), если allow_any_online.
    """
    from datetime import datetime as _dt
    from account_manager import manager
    services = manager.all()
    if not services:
        return None, "no accounts running"
    exclude_ids = exclude_ids or set()
    now = _dt.utcnow()
    fallback = None
    for svc in services:
        if svc.account_id in exclude_ids:
            continue
        try:
            if not svc.client or not svc.client.is_connected():
                continue
        except Exception:
            continue
        async with AsyncSessionLocal() as ses:
            row = await ses.get(Account, svc.account_id)
        if not row or row.status != "online":
            continue
        # orchestrator-фильтры
        if row.orchestrator_ignore:
            continue
        if row.flood_until and row.flood_until > now:
            continue
        if row.warmup_until and row.warmup_until > now:
            continue
        if row.role in ("crawler", "reserve"):
            return svc, None
        if row.role != "personal":
            fallback = fallback or svc
    if fallback and allow_any_online:
        return fallback, "fallback_to_non_crawler"
    return None, "no online crawler/reserve account"


# ---------------------------------------------------------------------------
# одна итерация поиска

async def _search_one(svc, term: str, limit: int = 30) -> list[dict]:
    """Делает contacts.search и возвращает список dict-ов c { username, title, about, type, members }."""
    from telethon.errors import FloodWaitError
    from telethon.tl.functions.contacts import SearchRequest
    from telethon.tl.functions.channels import GetFullChannelRequest
    from telethon.tl.types import Channel, Chat

    out: list[dict] = []
    try:
        result = await svc.client(SearchRequest(q=term, limit=limit))
    except FloodWaitError as e:
        logger.warning("discovery flood-wait: term=%s seconds=%s", term, e.seconds)
        # пишем cooldown в БД, чтобы picker и coverage-планер пропускали этот аккаунт
        try:
            from datetime import datetime as _dt, timedelta as _td
            async with AsyncSessionLocal() as ses:
                acc = await ses.get(Account, svc.account_id)
                if acc:
                    acc.flood_until = _dt.utcnow() + _td(seconds=int(e.seconds))
                    await ses.commit()
        except Exception:
            pass
        await asyncio.sleep(min(e.seconds, 30))
        return []
    except Exception as e:
        logger.warning("discovery search error: term=%s err=%s", term, e)
        return []

    chats = list(getattr(result, "chats", []) or [])
    for ch in chats:
        if not isinstance(ch, (Channel, Chat)):
            continue
        username = getattr(ch, "username", None)
        if not username:  # принимаем только публичные с @username
            continue
        title = (getattr(ch, "title", "") or "").strip()
        is_channel = isinstance(ch, Channel)
        is_megagroup = bool(getattr(ch, "megagroup", False))
        ctype = "supergroup" if is_megagroup else ("channel" if is_channel else "group")
        # Telegram chat_id формат:
        #   Channel/Megagroup: -100<id>
        #   Chat (basic):       -<id>
        raw_id = int(getattr(ch, "id", 0))
        if is_channel:
            tg_chat_id = int(f"-100{raw_id}")
        else:
            tg_chat_id = -raw_id
        # пытаемся получить about + участников через GetFullChannel (только для каналов/супергрупп)
        about = None
        members = None
        if isinstance(ch, Channel):
            try:
                full = await svc.client(GetFullChannelRequest(channel=ch))
                about = getattr(full.full_chat, "about", None) or None
                members = getattr(full.full_chat, "participants_count", None)
            except FloodWaitError as e:
                await asyncio.sleep(min(e.seconds, 15))
            except Exception:
                pass
        out.append({
            "chat_id": tg_chat_id,
            "username": username,
            "title": title,
            "about": about,
            "chat_type": ctype,
            "members_count": members,
        })
    return out


# ---------------------------------------------------------------------------
# полный цикл

async def run_cycle(max_queries: int = 20, per_query_limit: int = 30, min_delay: float = 1.5, max_delay: float = 3.5) -> dict:
    """Прогоняет до max_queries enabled-запросов через текущий crawler-аккаунт.

    Каждый Discovery-результат сохраняется как pending. Уже виденное (по username
    в discovery_results или groups) — пропускается.
    """
    svc, picker_warning = await _pick_crawler_service()
    if not svc:
        return {
            "ok": False,
            "error": picker_warning or "no online crawler/reserve account",
            "hint": "Проверь: у аккаунта role='crawler' или 'reserve', он включён, online и привязан к рабочему прокси.",
            "scanned": 0, "found": 0,
        }

    await emit("discovery_run", {
        "status": "started",
        "max_queries": max_queries,
        "account_id": svc.account_id,
        "warning": picker_warning,
    })

    async with AsyncSessionLocal() as s:
        # берём те запросы, которые давно не запускались
        rows = (await s.execute(
            select(DiscoveryQuery)
            .where(DiscoveryQuery.enabled == True)  # noqa: E712
            .order_by(DiscoveryQuery.last_run_at.is_(None).desc(), DiscoveryQuery.last_run_at.asc())
            .limit(max_queries)
        )).scalars().all()
        if not rows:
            return {"ok": True, "scanned": 0, "found": 0, "reason": "no queries"}

        seen_unames: set[str] = set((await s.execute(
            select(DiscoveryResult.username).where(DiscoveryResult.username.is_not(None))
        )).scalars().all())
        seen_unames |= set((await s.execute(
            select(Group.username).where(Group.username.is_not(None))
        )).scalars().all())

    scanned = found = 0
    for q in rows:
        scanned += 1
        candidates = await _search_one(svc, q.term, limit=per_query_limit)
        new_for_q = 0
        new_results: list[DiscoveryResult] = []
        async with AsyncSessionLocal() as s:
            for c in candidates:
                uname = (c.get("username") or "").lower()
                if not uname or uname in seen_unames:
                    continue
                seen_unames.add(uname)
                cls = gc.classify(title=c.get("title", ""), about=c.get("about") or "")
                # если seed-запрос несёт city/category и классификация не нашла — дотягиваем из seed
                city = cls.city or q.city
                region = cls.region or q.region
                cat = cls.category or q.category
                bonus = 5 if cat and (q.category == cat) else 0
                score = min(100, cls.score + bonus)
                row = DiscoveryResult(
                    query_id=q.id,
                    chat_id=c.get("chat_id"),
                    username=uname,
                    title=c.get("title") or uname,
                    about=c.get("about"),
                    chat_type=c.get("chat_type", "channel"),
                    members_count=c.get("members_count"),
                    region=region, city=city, category=cat,
                    score=score, status="pending",
                    found_via=f"contacts.search:{q.term}",
                )
                s.add(row)
                new_results.append(row)
                new_for_q += 1
                found += 1
            # обновляем счётчики самого запроса
            qrow = await s.get(DiscoveryQuery, q.id)
            if qrow:
                qrow.last_run_at = datetime.utcnow()
                qrow.last_found = new_for_q
                qrow.total_found = (qrow.total_found or 0) + new_for_q
            await s.commit()
            for row in new_results:
                await emit("discovery_result", {
                    "id": row.id,
                    "score": row.score,
                    "title": row.title,
                    "username": row.username,
                    "members_count": row.members_count,
                    "city": row.city,
                    "category": row.category,
                    "chat_type": row.chat_type,
                })
        await emit("discovery_progress", {
            "scanned": scanned,
            "found": found,
            "current_term": q.term,
            "max_queries": max_queries,
        })
        # человечная пауза между поисковыми запросами
        await asyncio.sleep(random.uniform(min_delay, max_delay))

    result = {"ok": True, "scanned": scanned, "found": found, "account_id": svc.account_id, "warning": picker_warning}
    await emit("discovery_done", result)
    return result


# ---------------------------------------------------------------------------
# approve / reject / import

async def approve_result(s: AsyncSession, result_id: int, target_list_id: int | None = None) -> dict:
    """approved → создать/обновить Group по чату; опционально добавить в ChatList."""
    r = await s.get(DiscoveryResult, result_id)
    if not r:
        return {"ok": False, "error": "not found"}
    # upsert Group по username (и заодно по chat_id если есть)
    g = None
    if r.username:
        g = (await s.execute(select(Group).where(Group.username == r.username))).scalar_one_or_none()
    if not g and r.chat_id:
        g = await s.get(Group, r.chat_id)

    if g:
        # обновляем недостающие поля
        if not g.title and r.title: g.title = r.title
        if not g.region and r.region: g.region = r.region
        if not g.city and r.city: g.city = r.city
        if not g.category and r.category: g.category = r.category
    else:
        # создаём новый Group; если chat_id неизвестен — генерим stub-id
        if r.chat_id:
            new_chat_id = r.chat_id
        else:
            last_stub = (await s.execute(
                select(Group.chat_id).where(Group.chat_id > -10000).order_by(Group.chat_id.asc()).limit(1)
            )).scalar_one_or_none()
            new_chat_id = (last_stub or -1) - 1
        g = Group(
            chat_id=new_chat_id,
            title=r.title or r.username or "",
            username=r.username,
            chat_type=r.chat_type or "channel",
            enabled=True,
            region=r.region, city=r.city, category=r.category,
            client_only=False,
        )
        s.add(g)
        await s.flush()

    if target_list_id:
        exists = (await s.execute(
            select(ChatListMember).where(
                ChatListMember.list_id == target_list_id,
                ChatListMember.chat_id == g.chat_id,
            )
        )).scalar_one_or_none()
        if not exists:
            s.add(ChatListMember(list_id=target_list_id, chat_id=g.chat_id))

    r.status = "imported"
    await s.commit()
    await emit("group_changed", {"chat_ids": [g.chat_id], "action": "approve"})
    await emit("discovery_result_changed", {"id": result_id, "status": "imported"})
    return {"ok": True, "chat_id": g.chat_id, "username": g.username}


async def reject_result(s: AsyncSession, result_id: int) -> dict:
    r = await s.get(DiscoveryResult, result_id)
    if not r:
        return {"ok": False, "error": "not found"}
    r.status = "rejected"
    await s.commit()
    await emit("discovery_result_changed", {"id": result_id, "status": "rejected"})
    return {"ok": True}


async def stats(s: AsyncSession) -> dict:
    total = (await s.execute(select(func.count(DiscoveryResult.id)))).scalar_one()
    pending = (await s.execute(select(func.count(DiscoveryResult.id)).where(DiscoveryResult.status == "pending"))).scalar_one()
    imported = (await s.execute(select(func.count(DiscoveryResult.id)).where(DiscoveryResult.status == "imported"))).scalar_one()
    rejected = (await s.execute(select(func.count(DiscoveryResult.id)).where(DiscoveryResult.status == "rejected"))).scalar_one()
    queries = (await s.execute(select(func.count(DiscoveryQuery.id)))).scalar_one()
    enabled = (await s.execute(select(func.count(DiscoveryQuery.id)).where(DiscoveryQuery.enabled == True))).scalar_one()  # noqa: E712
    return {
        "results": {"total": total, "pending": pending, "imported": imported, "rejected": rejected},
        "queries": {"total": queries, "enabled": enabled},
    }

# ===========================================================================
# Настройки и статус

DEFAULT_SETTINGS = {
    "max_queries_per_tick": 20,
    "per_query_limit": 30,
    "min_delay": 1.5,
    "max_delay": 3.5,
    "active_hour_from": 9,   # UTC
    "active_hour_to": 23,    # UTC
    "auto_approve_score": 0, # 0 = никогда не авто-approve; >=50 — approve сразу если score выше
}
_SETTING_KEY = "discovery.config"
_LAST_RUN_KEY = "discovery.last_run"

_running_lock = asyncio.Lock()
_running_flag = False


async def get_settings(s: AsyncSession) -> dict:
    from models import Setting
    import json as _json
    row = await s.get(Setting, _SETTING_KEY)
    if not row:
        return dict(DEFAULT_SETTINGS)
    try:
        cfg = _json.loads(row.value)
    except Exception:
        return dict(DEFAULT_SETTINGS)
    out = dict(DEFAULT_SETTINGS)
    out.update({k: v for k, v in cfg.items() if k in DEFAULT_SETTINGS})
    return out


async def save_settings(s: AsyncSession, partial: dict) -> dict:
    from models import Setting
    import json as _json
    cur = await get_settings(s)
    cur.update({k: v for k, v in partial.items() if k in DEFAULT_SETTINGS})
    row = await s.get(Setting, _SETTING_KEY)
    if not row:
        row = Setting(key=_SETTING_KEY, value=_json.dumps(cur))
        s.add(row)
    else:
        row.value = _json.dumps(cur)
    await s.commit()
    return cur


async def _save_last_run(s: AsyncSession, result: dict) -> None:
    from models import Setting
    import json as _json
    from datetime import datetime as _dt
    payload = {**result, "at": _dt.utcnow().isoformat()}
    row = await s.get(Setting, _LAST_RUN_KEY)
    if not row:
        s.add(Setting(key=_LAST_RUN_KEY, value=_json.dumps(payload)))
    else:
        row.value = _json.dumps(payload)
    await s.commit()


async def _load_last_run(s: AsyncSession) -> dict | None:
    from models import Setting
    import json as _json
    row = await s.get(Setting, _LAST_RUN_KEY)
    if not row:
        return None
    try: return _json.loads(row.value)
    except Exception: return None


async def status_snapshot(s: AsyncSession) -> dict:
    """Полный статус для UI: онлайн-crawlers, last_run, is_running, next_tick, настройки."""
    from account_manager import manager
    from models import Account

    cfg = await get_settings(s)
    last = await _load_last_run(s)

    # все аккаунты — для диагностики, чтобы UI мог показать «почему нет crawler»
    all_accs = (await s.execute(select(Account))).scalars().all()
    by_role: dict[str, int] = {}
    for a in all_accs:
        by_role[a.role or "crawler"] = by_role.get(a.role or "crawler", 0) + 1

    # онлайн crawler/reserve
    online = []
    online_any = []  # любой online (для fallback-инфо)
    for svc in manager.all():
        try:
            if not svc.client or not svc.client.is_connected():
                continue
        except Exception:
            continue
        acc = await s.get(Account, svc.account_id)
        if not acc or acc.status != "online":
            continue
        info = {
            "id": acc.id, "phone": acc.phone, "username": acc.username,
            "role": acc.role, "daily_quota": acc.daily_quota,
        }
        online_any.append(info)
        if acc.role in ("crawler", "reserve"):
            online.append(info)

    # причина «почему нельзя запустить» — самопонятная для UI
    can_run = bool(online) or bool(online_any)
    reason = None
    if not online and not online_any:
        if not all_accs:
            reason = "no_accounts"
        else:
            reason = "no_online_account"
    elif not online and online_any:
        reason = "fallback_only"  # запуск возможен, но через не-crawler

    # следующий tick у cron — :15 каждого часа
    from datetime import datetime as _dt, timedelta as _td
    now = _dt.utcnow()
    next_at = now.replace(minute=15, second=0, microsecond=0)
    if next_at <= now:
        next_at = next_at + _td(hours=1)

    return {
        "is_running": _running_flag,
        "online_crawlers": online,
        "online_any": online_any,
        "accounts_by_role": by_role,
        "can_run": can_run,
        "reason": reason,
        "last_run": last,
        "next_tick_at": next_at.isoformat(),
        "settings": cfg,
    }


# оборачиваем run_cycle так, чтобы он брал параметры из настроек + писал last_run
async def run_cycle_from_settings() -> dict:
    global _running_flag
    if _running_flag:
        return {"ok": False, "error": "already running", "scanned": 0, "found": 0}
    async with _running_lock:
        _running_flag = True
        try:
            async with AsyncSessionLocal() as s:
                cfg = await get_settings(s)
            res = await run_cycle(
                max_queries=int(cfg["max_queries_per_tick"]),
                per_query_limit=int(cfg["per_query_limit"]),
                min_delay=float(cfg["min_delay"]),
                max_delay=float(cfg["max_delay"]),
            )
            async with AsyncSessionLocal() as s:
                await _save_last_run(s, res)
            return res
        finally:
            _running_flag = False


# ===========================================================================
# Геnerator по конкретным регионам/городам/категориям

async def generate_geo_pack(
    s: AsyncSession,
    cities: list[str] | None = None,
    regions: list[str] | None = None,
    categories: list[str] | None = None,
    dry_run: bool = False,
) -> dict:
    """Генерирует seed-запросы только для выбранных cities/regions × categories.

    Если cities и regions пустые — берём все из DEFAULT_SEED_CITIES.
    Если categories пустой — берём все SEED_CATEGORY_TERMS.
    Если хоть одно регион указано, подбираем все города этого региона.
    """
    # собираем итоговый список городов
    target_cities: list[str] = list(cities or [])
    if regions:
        for city, region in gc.CITY_TO_REGION.items():
            if region in regions and city not in target_cities:
                target_cities.append(city)
    if not target_cities:
        target_cities = list(DEFAULT_SEED_CITIES)

    # категории
    cat_map = dict(SEED_CATEGORY_TERMS)
    target_cats = [(c, cat_map[c]) for c in (categories or []) if c in cat_map]
    if not target_cats:
        target_cats = list(SEED_CATEGORY_TERMS)

    # строим набор query-объектов
    preview: list[dict] = []
    for city in target_cities:
        reg = gc.CITY_TO_REGION.get(city)
        # city-only запрос — только если НЕ был указан conкретный category-фильтр
        if not categories:
            preview.append({"term": city, "city": city, "region": reg, "category": None})
        for cat_name, word in target_cats:
            preview.append({
                "term": f"{word} {city.lower()}",
                "city": city, "region": reg, "category": cat_name,
            })

    # дедуп по term
    seen_terms = set()
    unique_preview = []
    for q in preview:
        if q["term"] in seen_terms:
            continue
        seen_terms.add(q["term"])
        unique_preview.append(q)

    existing_terms = set((await s.execute(select(DiscoveryQuery.term))).scalars().all())
    new_items = [q for q in unique_preview if q["term"] not in existing_terms]
    overlap = len(unique_preview) - len(new_items)

    if dry_run:
        return {
            "ok": True, "dry_run": True,
            "total_requested": len(unique_preview),
            "already_exists": overlap,
            "new": len(new_items),
            "preview": new_items[:200],
            "target_cities": target_cities,
            "target_categories": [c for c, _ in target_cats],
        }

    added = 0
    for q in new_items:
        s.add(DiscoveryQuery(**q))
        added += 1
    await s.commit()
    return {
        "ok": True, "dry_run": False,
        "added": added, "skipped": overlap,
        "total_requested": len(unique_preview),
    }
