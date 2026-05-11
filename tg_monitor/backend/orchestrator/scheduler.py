"""Paced scheduler — distributes discovery sessions and join actions over time
so the swarm behaves like humans, not bursts.

Two subsystems:

1) DiscoverySessionPlan — generates N sessions per day (jittered across
   active hours) every morning. Each tick checks if any due sessions exist
   and runs ONE through a rotated picker (round-robin / least-floodwait /
   least-load), respecting cooldowns.

2) Join queue (Redis hash) — coverage planner enqueues `add` actions here.
   The join_session_worker pulls a small random batch (size_min..size_max)
   per account at a time, fires `start_auto_join`, then sleeps the account
   for break_min..break_max minutes before next batch.

Daily caps and warmup-isolation are enforced in pickers.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from account_manager import manager as acc_manager
from database import AsyncSessionLocal
from events import emit
from models import Account, DiscoverySessionPlan, JoinLog

from . import settings as orch_settings

logger = logging.getLogger(__name__)


# Redis keys (если бус доступен — используем; иначе in-memory fallback).
_JOIN_QUEUE_KEY = "orchestrator:join_queue"        # list of JSON {chat_id, username, account_id, ...}
_ACCOUNT_SLEEP_KEY = "orchestrator:join_sleep:{aid}"  # value=ISO datetime до которой не трогаем
_RR_KEY = "orchestrator:rr_index"                  # round-robin указатель для discovery
_PROCESS_LOCK = "orchestrator:lock:{name}"         # короткие лок-флаги

# In-memory fallback на случай отсутствия Redis (single-process dev).
_LOCAL_QUEUE: list[dict] = []
_LOCAL_SLEEP: dict[int, datetime] = {}
_LOCAL_RR_IDX = {"i": 0}


# ---------------------------------------------------------------------------
# Active-hours guard — единая точка проверки «спим ли мы сейчас».
# Канон — orch_settings.in_active_hours; здесь только реэкспорт для
# обратной совместимости (некоторые модули могут импортировать отсюда).
in_active_hours = orch_settings.in_active_hours


async def queue_size() -> int:
    """Текущий размер join-очереди (Redis или in-memory fallback)."""
    bus = await _bus()
    if bus:
        try:
            return int(await bus.redis.llen(_JOIN_QUEUE_KEY))
        except Exception:
            pass
    return len(_LOCAL_QUEUE)


# ---------------------------------------------------------------------------
# Pickers

async def _eligible_pool(s: AsyncSession, *, role_in: tuple[str, ...] = ("crawler",)) -> list[Account]:
    """Возвращает аккаунты, годные для боевой задачи: enabled + role + не warming +
    не на flood-cooldown + не orchestrator_ignore + status=online."""
    cfg = await orch_settings.get_settings(s)
    iso = bool(cfg.get("warmup_isolation_enabled", True))
    now = datetime.utcnow()
    rows = (await s.execute(
        select(Account).where(
            Account.enabled == True,                               # noqa: E712
            Account.role.in_(role_in),
            Account.orchestrator_ignore == False,                  # noqa: E712
        )
    )).scalars().all()
    online = {svc.account_id for svc in acc_manager.all()
              if svc.client and svc.client.is_connected()}
    out: list[Account] = []
    for a in rows:
        if a.id not in online:
            continue
        if a.status != "online":
            continue
        if a.flood_until and a.flood_until > now:
            continue
        if iso and a.warmup_until and a.warmup_until > now:
            continue
        out.append(a)
    return out


async def _pick_for_discovery(s: AsyncSession, *, exclude_ids: set[int] | None = None) -> Account | None:
    """Выбор crawler-аккаунта для одной discovery-сессии.

    rotation: round_robin | least_floodwait | least_load
    """
    exclude_ids = exclude_ids or set()
    cfg = await orch_settings.get_settings(s)
    pool = await _eligible_pool(s, role_in=("crawler", "reserve"))
    pool = [a for a in pool if a.id not in exclude_ids]
    if not pool:
        return None

    rotation = cfg.get("discovery_rotation", "round_robin")
    if rotation == "least_load":
        # меньше всего AccountGroup-привязок — наименее «занятый» бот
        from models import AccountGroup
        loads = dict((await s.execute(
            select(AccountGroup.account_id, func.count(AccountGroup.id))
            .where(AccountGroup.account_id.in_([a.id for a in pool]))
            .group_by(AccountGroup.account_id)
        )).all())
        pool.sort(key=lambda a: (loads.get(a.id, 0), a.id))
        return pool[0]
    if rotation == "least_floodwait":
        pool.sort(key=lambda a: (a.flood_until or datetime.min, a.id))
        return pool[0]
    # round_robin (default)
    pool.sort(key=lambda a: a.id)
    idx = _LOCAL_RR_IDX["i"] % len(pool)
    _LOCAL_RR_IDX["i"] = (idx + 1) % max(1, len(pool))
    return pool[idx]


# ---------------------------------------------------------------------------
# Discovery — план дня

async def build_day_plan(s: AsyncSession, *, day: str | None = None) -> dict:
    """Идемпотентно создаёт план сессий на день. Если уже есть — не дублирует."""
    cfg = await orch_settings.get_settings(s)
    if not cfg.get("discovery_autopilot_enabled", True):
        return {"ok": True, "skipped": "autopilot_disabled"}
    day = day or datetime.utcnow().strftime("%Y-%m-%d")
    existing = (await s.execute(
        select(func.count(DiscoverySessionPlan.id)).where(DiscoverySessionPlan.day == day)
    )).scalar_one() or 0
    if existing > 0:
        return {"ok": True, "day": day, "existing": int(existing)}

    sessions = int(cfg.get("discovery_sessions_per_day", 6))
    h_from = int(cfg.get("discovery_active_hour_from", 9))
    h_to = int(cfg.get("discovery_active_hour_to", 23))
    if h_to <= h_from:
        h_to = h_from + 1
    queries = int(cfg.get("discovery_queries_per_session", 4))

    # равномерные интервалы + jitter ±30%
    base_today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    window_start = base_today + timedelta(hours=h_from)
    window_end = base_today + timedelta(hours=h_to)
    span_min = (window_end - window_start).total_seconds() / 60
    step = span_min / max(1, sessions)

    created = []
    for i in range(sessions):
        center = window_start + timedelta(minutes=step * (i + 0.5))
        jitter = random.uniform(-step * 0.3, step * 0.3)
        fires_at = center + timedelta(minutes=jitter)
        if fires_at < datetime.utcnow():
            # если день уже середина — подстраиваем чтобы fires_at был в будущем
            fires_at = datetime.utcnow() + timedelta(minutes=random.randint(5, 60))
        plan = DiscoverySessionPlan(
            day=day, session_idx=i, fires_at=fires_at,
            status="pending", queries_count=queries + random.randint(-1, 1),
        )
        s.add(plan)
        created.append({"i": i, "fires_at": fires_at.isoformat()})
    await s.commit()
    return {"ok": True, "day": day, "created": len(created), "sessions": created}


async def discovery_session_scheduler() -> dict:
    """Cron-tick (каждые 5 мин). Если есть due-сессии — запускает одну."""
    async with AsyncSessionLocal() as s:
        cfg = await orch_settings.get_settings(s)
        if not cfg.get("discovery_autopilot_enabled", True):
            return {"skipped": "autopilot_disabled"}
        # утром строим план
        day = datetime.utcnow().strftime("%Y-%m-%d")
        await build_day_plan(s, day=day)

        # выбираем самую раннюю due-сессию
        now = datetime.utcnow()
        due = (await s.execute(
            select(DiscoverySessionPlan).where(
                DiscoverySessionPlan.status == "pending",
                DiscoverySessionPlan.fires_at <= now,
            ).order_by(DiscoverySessionPlan.fires_at.asc()).limit(1)
        )).scalar_one_or_none()
        if not due:
            return {"skipped": "no_due"}

        acc = await _pick_for_discovery(s)
        if not acc:
            due.status = "skipped"
            due.error = "no eligible crawler"
            await s.commit()
            return {"skipped": "no_eligible_crawler", "session_id": due.id}

        due.status = "running"
        due.account_id = acc.id
        await s.commit()
        sid = due.id
        queries = due.queries_count

    # запускаем фактическую сессию (вне session — может занять минуты)
    try:
        # Используем существующий движок — он сам эмитит discovery_progress/result/done
        import discovery_engine as de
        from datetime import datetime as _dt
        # делаем небольшой delay-jitter перед стартом для естественности
        await asyncio.sleep(random.uniform(2, 10))
        result = await de.run_cycle(
            max_queries=int(queries),
            per_query_limit=30,
            min_delay=cfg.get("min_delay", 1.5) if isinstance(cfg.get("min_delay"), (int, float)) else 1.5,
            max_delay=cfg.get("max_delay", 3.5) if isinstance(cfg.get("max_delay"), (int, float)) else 3.5,
        )
    except Exception as e:
        result = {"ok": False, "error": str(e), "scanned": 0, "found": 0}

    async with AsyncSessionLocal() as s:
        plan = await s.get(DiscoverySessionPlan, sid)
        if plan:
            plan.status = "done" if result.get("ok") else "failed"
            plan.scanned = int(result.get("scanned") or 0)
            plan.found = int(result.get("found") or 0)
            if not result.get("ok"):
                plan.error = (result.get("error") or "")[:500]
            await s.commit()
    return {"ok": True, "session_id": sid, **result}


# ---------------------------------------------------------------------------
# Join queue (paced)

async def _bus():
    try:
        from redis_bus import bus
        if bus.available:
            return bus
    except Exception:
        pass
    return None


async def enqueue_join_actions(actions: list[dict]) -> int:
    """Кладёт actions в очередь (Redis или in-memory)."""
    if not actions:
        return 0
    bus = await _bus()
    queued = 0
    for a in actions:
        item = {
            "chat_id": a.get("chat_id"),
            "username": a.get("username"),
            "account_id": int(a.get("account_id")),
            "reason": a.get("reason", "gap"),
            "queued_at": datetime.utcnow().isoformat(),
        }
        if bus:
            try:
                await bus.redis.rpush(_JOIN_QUEUE_KEY, json.dumps(item))
            except Exception:
                _LOCAL_QUEUE.append(item)
        else:
            _LOCAL_QUEUE.append(item)
        queued += 1
    return queued


async def _drain_account_batch(aid: int, max_n: int) -> list[dict]:
    """Снимает до max_n задач для конкретного account_id."""
    bus = await _bus()
    out: list[dict] = []
    if bus:
        # читаем всю очередь (она короткая, ≤ N сотен) и фильтруем
        try:
            raw = await bus.redis.lrange(_JOIN_QUEUE_KEY, 0, -1)
            kept: list[bytes] = []
            for r in raw:
                try:
                    item = json.loads(r)
                except Exception:
                    continue
                if int(item.get("account_id", 0)) == aid and len(out) < max_n:
                    out.append(item)
                else:
                    kept.append(r)
            # перезаливаем «остаток» обратно атомарно (DEL+RPUSH в pipeline)
            pipe = bus.redis.pipeline()
            pipe.delete(_JOIN_QUEUE_KEY)
            if kept:
                pipe.rpush(_JOIN_QUEUE_KEY, *kept)
            await pipe.execute()
            return out
        except Exception:
            pass
    # in-memory fallback
    rest = []
    for it in _LOCAL_QUEUE:
        if int(it.get("account_id", 0)) == aid and len(out) < max_n:
            out.append(it)
        else:
            rest.append(it)
    _LOCAL_QUEUE.clear()
    _LOCAL_QUEUE.extend(rest)
    return out


async def _account_sleeping(aid: int) -> bool:
    bus = await _bus()
    now = datetime.utcnow()
    if bus:
        try:
            v = await bus.redis.get(_ACCOUNT_SLEEP_KEY.format(aid=aid))
            if v:
                try:
                    until = datetime.fromisoformat(v.decode() if isinstance(v, (bytes, bytearray)) else v)
                except Exception:
                    return False
                return until > now
        except Exception:
            pass
    until = _LOCAL_SLEEP.get(aid)
    return bool(until and until > now)


async def _set_account_sleep(aid: int, until: datetime) -> None:
    bus = await _bus()
    if bus:
        try:
            ttl = max(1, int((until - datetime.utcnow()).total_seconds()))
            await bus.redis.set(_ACCOUNT_SLEEP_KEY.format(aid=aid), until.isoformat(), ex=ttl)
            return
        except Exception:
            pass
    _LOCAL_SLEEP[aid] = until


async def _accounts_with_pending() -> list[int]:
    """Уникальные account_id из очереди."""
    bus = await _bus()
    ids: set[int] = set()
    if bus:
        try:
            raw = await bus.redis.lrange(_JOIN_QUEUE_KEY, 0, -1)
            for r in raw:
                try:
                    ids.add(int(json.loads(r).get("account_id", 0)))
                except Exception:
                    pass
            return [i for i in ids if i]
        except Exception:
            pass
    for it in _LOCAL_QUEUE:
        try:
            ids.add(int(it.get("account_id", 0)))
        except Exception:
            pass
    return [i for i in ids if i]


async def join_session_worker() -> dict:
    """Cron-tick (≈каждые 5 мин). Для каждого аккаунта с pending-задачами:
       - если он спит после прошлой пачки — пропускаем;
       - если auto_join_enabled=False — ничего не делаем;
       - если уже выполнен дневной cap — пропускаем;
       - иначе берём random(size_min..size_max) задач, дёргаем start_auto_join,
         выставляем sleep на random(break_min..break_max) минут.
    """
    async with AsyncSessionLocal() as s:
        cfg = await orch_settings.get_settings(s)
        if not cfg.get("auto_join_enabled", True):
            return {"skipped": "auto_join_disabled"}
        # активные часы — НИЧЕГО не дренируем ночью, иначе свежепрогретый
        # аккаунт пойдёт в работу в 4 утра. Очередь подождёт до окна.
        if cfg.get("respect_active_hours_for_joins", True) and not in_active_hours(cfg):
            return {"skipped": "outside_active_hours", "hour_utc": datetime.utcnow().hour}

        size_min = int(cfg.get("join_session_size_min", 3))
        size_max = int(cfg.get("join_session_size_max", 8))
        break_min = int(cfg.get("join_session_break_min", 15))
        break_max = int(cfg.get("join_session_break_max", 45))
        cap_pct = int(cfg.get("join_daily_cap_pct", 80))
        d_min = int(cfg.get("join_min_delay_sec", 6))
        d_max = int(cfg.get("join_max_delay_sec", 18))

        aids = await _accounts_with_pending()
        if not aids:
            return {"skipped": "no_queue"}

        today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        joins_today = dict((await s.execute(
            select(JoinLog.account_id, func.count(JoinLog.id))
            .where(JoinLog.account_id.in_(aids), JoinLog.joined_at >= today_start, JoinLog.ok == True)  # noqa: E712
            .group_by(JoinLog.account_id)
        )).all())

        results = []
        for aid in aids:
            if await _account_sleeping(aid):
                results.append({"account_id": aid, "skipped": "sleeping"}); continue
            acc = await s.get(Account, aid)
            if not acc or not acc.enabled:
                results.append({"account_id": aid, "skipped": "disabled"}); continue
            if acc.orchestrator_ignore:
                results.append({"account_id": aid, "skipped": "ignored"}); continue
            if acc.flood_until and acc.flood_until > datetime.utcnow():
                results.append({"account_id": aid, "skipped": "flood_cooldown"}); continue
            if cfg.get("warmup_isolation_enabled", True) and acc.warmup_until and acc.warmup_until > datetime.utcnow():
                results.append({"account_id": aid, "skipped": "warming"}); continue

            cap = int(int(acc.daily_quota or 0) * cap_pct / 100)
            done_today = int(joins_today.get(aid, 0) or 0)
            if cap > 0 and done_today >= cap:
                results.append({"account_id": aid, "skipped": "daily_cap_reached", "cap": cap, "done": done_today})
                continue
            remaining_cap = max(1, cap - done_today) if cap > 0 else size_max

            svc = acc_manager.get(aid)
            if not svc or svc.join_is_running():
                results.append({"account_id": aid, "skipped": "busy"}); continue

            n = min(random.randint(size_min, size_max), remaining_cap)
            batch = await _drain_account_batch(aid, n)
            if not batch:
                results.append({"account_id": aid, "skipped": "queue_empty"}); continue
            targets = []
            for it in batch:
                u = it.get("username") or ""
                if u:
                    targets.append(u if u.startswith("@") else "@" + u)
            if not targets:
                results.append({"account_id": aid, "skipped": "no_usernames"}); continue
            await svc.start_auto_join(
                targets, min_delay=d_min, max_delay=d_max,
                max_joins=len(targets), human_mode=True,
            )
            until = datetime.utcnow() + timedelta(minutes=random.randint(break_min, break_max))
            await _set_account_sleep(aid, until)
            results.append({
                "account_id": aid, "started": len(targets), "sleep_until": until.isoformat(),
            })
            await emit("orchestrator_join_session", {
                "account_id": aid, "started": len(targets),
                "sleep_until": until.isoformat(),
            })
        return {"ok": True, "results": results}
